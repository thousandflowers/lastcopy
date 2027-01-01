"""The decisions. It knows nothing about the network or the VPN: it receives data, a store and an engine."""
import hashlib
import http.client
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import replace
from itertools import zip_longest

import contents
import pauses
import sites
import sources
from academic import PREFIX, title
from config import GB, ConfigError, check_space
from sources import FROM_CONF, Sources, rank
from languages import translate
from engine import EngineError, fetch_torrent

HOUR, DAY = 3600, 86400
SIZE_TOLERANCE = 1.15  # sites round their numbers, and a GB can be 1000 or 1024 MB
KEEP_PEERS = 90 * DAY
RETRY = HOUR / 2
SPREAD = HOUR / 2               # each reading is delayed at random by up to this much
EXIT_TIME = 3.5 * DAY          # how long, on average, a surplus copy takes to leave
PORT_EVERY = 12 * HOUR
OLD_BACKUP = 3 * DAY
CHECK_STARTS = 60  # a program can take a moment to say that it is checking
LISTINGS = 100  # contents of archives remembered while the service is on
WINDOW = 36 * HOUR            # where low readings are searched
SPAN = 23.5 * HOUR          # between the first and the last low reading ("over 24 hours")
NOT_FOUND = "choice not found or already changed"
log = logging.getLogger("lastcopy")


def gb(b):
    return f"{b / GB:.1f}"+ " GB"


def phrase(c, history, position):
    seeders = "only one complete copy" if c["seeders"] == 1 else f"only {c['seeders']} complete copies"
    numbers = ", ".join("?" if s["seeders"] is None else str(s["seeders"]) for s in history)
    waiting = {0: "nobody waiting", 1: "1 person waiting"}.get(c["waiting"], f"{c['waiting']} people waiting")
    return (f"Number {position}: it has {seeders} (last readings: {numbers}), {waiting}, and takes {gb(c['size'])}, so it fits.")


class Brain:
    def __init__(self, store, engine, alert, space, conf, disk_errors=lambda: 0, last_backup=lambda: None):
        """space() -> (free bytes, total bytes) of the disk, OSError if it cannot be used. disk_errors() -> how many."""
        self.disk_errors, self.last_backup = disk_errors, last_backup
        self.store, self.engine, self.defaults = store, engine, conf
        self._space = space
        self._alert = lambda text: alert(translate(text, self.sources.preferences()["language"]))
        self.user_settings = json.loads(store.note("settings") or "{}")
        self.sources = Sources(store)
        self.lock = threading.RLock()
        self.fetch, self._inside, self._looking = fetch_torrent, {}, threading.Lock()
        self.connection = None  # which program downloads, see connection.py
        self.mine = None  # the files the user already has, see mine.py
        self._chance_seed = store.note("chance_seed") or secrets.token_hex(16)
        store.set_note("chance_seed", self._chance_seed)
        self._last_tick = None
        self._fault = ""
        self._port_after = 0
        self._ready, self._low_space = False, False
        self._again = {}  # hash -> when to try it again
        self._asked = {}  # site -> when it was asked something for the last time
        self._work, self._pending = threading.Event(), {}

    @property
    def conf(self):
        """lastcopy.conf, overridden by the values saved from the page."""
        p = self.sources.preferences()
        on_its_own = p["automatic"]
        return replace(self.defaults, **self.user_settings, **{k: p[k] for k in FROM_CONF if p[k] is not None},
                       names={**self.defaults.names, **self.sources.names()},
                       approved=self.sources.approved(self.defaults.approved | (sources.RECOMMENDED if self.defaults.updates else frozenset()), self.defaults.blocked),
                       automatic=self.defaults.automatic if on_its_own is None else on_its_own)

    # ---------- readings ----------
    def chance(self, what):
        """A number from 0 to 1 (excluded), always the same for the same thing but different in every Lastcopy."""
        return int.from_bytes(hashlib.sha256(f"{self._chance_seed}:{what}".encode()).digest()[:6], "big") / 2**48

    def reading_interval(self):
        return self.sources.preferences()["reading_hours"] * HOUR

    def max_age(self):
        """Past this age the data is old: nothing is taken and nothing is released."""
        return 2 * self.reading_interval() + HOUR

    def _wanted(self):
        """The lists to read, by site. SciOp is always one of them: the page shows what it has."""
        by_host = {sites.SCIOP: [sites.SCIOP]}
        for c in sorted(self.conf.approved | self.sources.curated(self.defaults.blocked)):
            if sites.host(c) != sites.SCIOP:
                by_host.setdefault(sites.host(c), []).append(c)
        return by_host

    def _next_at(self, ts):
        """Not always at the same interval: many Lastcopy installations must not end up reading the sites together."""
        return ts + self.reading_interval() + self.chance(f"reading {ts}") * SPREAD

    def due(self, now):
        """{site: its lists to read now}."""
        with self.lock:
            read_at, found = self.store.read_at(), {}
            for host, lists in self._wanted().items():
                if now >= max(float(self.store.note(k + host, 0)) for k in ("retry:", "quiet:")):
                    late = [c for c in lists if c not in read_at or now >= self._next_at(read_at[c])]
                    if late:
                        found[host] = late
            return found

    def next_reading(self):
        read_at = self.store.read_at()
        times = [max(self._next_at(read_at[c]), float(self.store.note("retry:" + host, 0)), float(self.store.note("quiet:" + host, 0)))
                 for host, lists in self._wanted().items() for c in lists if c in read_at]
        return min(times, default=None)

    def reading_done(self, now, uploads, collections, sources=(sites.SCIOP,)):
        with self.lock:
            # A torrent known from a site that comes first stays there, as long as that site answers.
            order = [sites.SCIOP, PREFIX, *(s.prefix for s in sites.SITES)]
            place = lambda c: order.index(sites.host(c))
            owner = {t["hash"]: place(t["collection"]) for t in self.store.current()
                     if self.is_fresh(t["read_at"], now) and sites.source(t["collection"]) not in sources}
            self.store.save_reading(now, [u for u in uploads if owner.get(u["hash"], 99) >= place(u["collection"])], collections, sources)
            self.propose(now)

    def site_answered(self, host):
        with self.lock:
            for k in ("error:", "failed:", "retry:", "refusals:"):
                self.store.write("DELETE FROM notes WHERE key=?", k + host)

    def reading_failed(self, now, error, host=sites.SCIOP, asked=None):
        """asked: the seconds the site asks to wait, if it refused."""
        with self.lock:
            log.warning("%s not read: %s", host, error)
            self.store.set_note("error:" + host, f"Academic Torrents not read, {error}" if host == PREFIX else error)
            if asked is not None:
                self._leave_alone(host, now, asked)
            # Each time the wait doubles, up to half the time between two readings, plus as much again at random.
            failures = int(self.store.note("failed:" + host, 0))
            waiting = min(RETRY * 2 ** min(failures, 10), self.reading_interval() / 2)
            self.store.set_note("failed:" + host, failures + 1)
            self.store.set_note("retry:" + host, now + waiting * (1 + self.chance(f"retry {now}")))

    def lists_missing(self, read, missing):
        """Remembers which lists did not answer, until they do."""
        with self.lock:
            self.store.write_each("DELETE FROM notes WHERE key=?", [("missing:" + c,) for c in read])
            self.store.write_each("INSERT OR REPLACE INTO notes VALUES(?,'yes')", [("missing:" + c,) for c in missing])

    def errors(self):
        """What was not read, for the page: the name of each list, or the whole site if none of its lists answered."""
        missing, said = {r["key"][8:] for r in self.store.rows("SELECT key FROM notes WHERE key LIKE 'missing:%'")}, []
        for host, lists in self._wanted().items():
            absent, error = [c for c in lists if c in missing], self.store.note("error:" + host)
            if absent and (len(absent) < len(lists) or not error):
                said.append(f"Not read: {', '.join(map(self._list_name, absent))}. What you keep from there stays")
            elif error:
                said.append(error)
        return "; ".join(said)

    def _list_name(self, slug):
        known = self.store.one("SELECT title FROM catalog WHERE slug=?", slug)
        return self.conf.names.get(slug) or (known and known["title"]) or (title(slug) if slug.startswith(PREFIX) else slug)

    def is_fresh(self, ts, now):
        return ts is not None and now - ts <= self.max_age()

    def fresh_data(self, now):
        """True if at least one of the lists turned on is recent."""
        read_at = self.store.read_at()
        return any(self.is_fresh(read_at.get(sites.source(c)), now) for c in self.conf.approved | self.sources.curated(self.defaults.blocked))

    # ---------- space ----------
    def free(self):
        """Free bytes, None if the disk is not mounted."""
        return self.disk()[0]

    def disk(self):
        try:
            return self._space()
        except OSError as e:
            if str(e) != self._fault:  # the page asks every few seconds: this is logged once
                log.error("%s", e)
            self._fault = str(e)
            return None, None

    def _fits(self, size, conf, used, to_download):
        free = self.free()
        return (free is not None and size <= conf.max_per_torrent and used + size <= conf.max_total
                and free - to_download - size >= conf.min_free)

    def _commitments(self, *states):
        """(bytes used once downloads finish, bytes still to download)."""
        links = self.links()
        ss = [s for s in self.store.choices(*states) if s["hash"] not in links]
        return sum(s["size"] for s in ss), sum(s["size"] if s["missing"] is None else s["missing"] for s in ss)

    def links(self):
        """{hash: place} of the archives shared from the user's own files: they take none of Lastcopy's space."""
        return {r["key"][5:]: r["value"] for r in self.store.rows("SELECT * FROM notes WHERE key LIKE 'link:%'")}

    def absent(self):
        """Those whose files are not there now: the disk is unplugged. Transmission notices only when somebody asks for them."""
        return {h for h, place in self.links().items() if not os.path.exists(place)}

    def jobs(self):
        """{hash: job} of the user's files being copied or checked, see mine.py."""
        return {r["key"][4:]: json.loads(r["value"]) for r in self.store.rows("SELECT * FROM notes WHERE key LIKE 'job:%'")}

    def to_release(self, now, conf=None):
        """What to release to fit in the space again. First those already agreed, then the safest ones."""
        excess = self._commitments("kept")[0] - (conf or self.conf).max_total
        if excess <= 0:
            return []

        def key(s):  # with SciOp down, the last known number counts
            return not s["release_ok"], (1 if s["completed"] else 0) - self.store.last_seeders(s["hash"])
        items, links = [], self.links()
        for s in sorted((s for s in self.store.choices("kept") if s["hash"] not in links), key=key):
            if excess > 0:
                items.append(s)
                excess -= s["size"]
        for s in list(items):  # drop those that turn out not to be needed to fit
            if not s["release_ok"] and excess + s["size"] <= 0:
                items.remove(s)
                excess += s["size"]
        return items

    # ---------- choice ----------
    def allowed(self):
        return list(filter(self._chooser(), self.store.current()))

    def _in_sources(self):
        """t -> whether its source is on, or it was chosen by hand and the mode wants those."""
        approved, curated = self.conf.approved, self.sources.curated(self.defaults.blocked)  # only once: conf is recomputed at every use
        return lambda t: ((t["collection"] in approved or (t["collection"] in curated and self.sources.is_curated(t["hash"])))
                          and not sites.listed(t["hash"], t["name"], t["label"], t["collection"], t["title"])[0])

    def _noted(self, what):
        return {r["key"][len(what):]: r["value"] for r in self.store.rows("SELECT * FROM notes WHERE key LIKE ?", what + "%")}

    def _which_people(self):
        """t -> which dataset of people.json it is, None for the others. Some were recognized only by the files inside."""
        inside = self._noted("people:")
        return lambda t: inside.get(t["hash"]) or sites.listed(t["hash"], t["name"], t["label"], t["collection"], t["title"])[1]

    def _chooser(self):
        """t -> whether it can be chosen. One with recognizable people only if the user took it."""
        in_sources, which_people, taken = self._in_sources(), self._which_people(), self._noted("taken:")
        return lambda t: in_sources(t) and (t["hash"] in taken or not which_people(t))

    def people(self):
        """[(torrent, which dataset)] of those the user can still take."""
        in_sources, which_people, taken = self._in_sources(), self._which_people(), self._noted("taken:")
        decided = {s["hash"] for s in self.store.choices("kept", "rejected", "released", "given_up")} | set(taken)
        return [(t, which) for t in self.store.current() if t["hash"] not in decided and in_sources(t) and (which := which_people(t))]

    def notice(self, which):
        """What the page says before one is chosen. told: it has already been said for this dataset."""
        w = sites.PEOPLE.get(which)
        return w and {"id": which, **{k: w[k] for k in ("name", "by", "when", "why", "source")}, "told": self.store.note("told:" + which) == "yes"}

    def _take(self, hash_, now):
        t, which = next(((t, w) for t, w in self.people() if t["hash"] == hash_), (None, None))
        if not t or not t["seeders"]:
            return NOT_FOUND
        if not self.notice(which)["told"]:
            return "It is about real people: read the notice first"
        if not self._fits(t["size"], self.conf, *self._commitments("approved", "kept")):
            return "It does not fit in the space you chose"
        self.store.set_note("taken:" + hash_, "yes")
        self.store.write("INSERT OR REPLACE INTO choices(hash,state,position,reason,proposed_at,since,notified) VALUES(?,'approved',0,'Chosen by you',?,?,1)",
                         hash_, now, now)
        self.propose(now)
        return "Approved" if self.engine_ready() else "Approved: it starts when downloads are on"

    def _not_taken(self, hashes):
        self.store.write_each("DELETE FROM notes WHERE key=?", [("taken:" + h,) for h in hashes])

    def short_history(self):
        """True until the readings cover 24 hours: nothing is proposed before that."""
        e = self.store.one("SELECT MAX(ts)-MIN(ts) d FROM readings")["d"]
        return e is None or e < SPAN

    def candidates(self, now, conf=None, provisional=False, allowed=None):
        """provisional=True skips the 24 hours of history: it is only for the preview on the page."""
        conf = conf or self.conf
        decided = {s["hash"] for s in self.store.choices("approved", "kept", "rejected", "released", "given_up")}
        # Let go because it was no longer needed: it can come back, but only with fewer copies than it left, or it would come and go.
        # Removed by the user: it has no "left:" note and stays out. release_ok: let go with a yes by a version that did not write the note.
        left = self._noted("left:")
        ended = {s["hash"]: s["ended"] for s in self.store.choices("released") if s["hash"] in left or s["release_ok"]}
        decided -= ended.keys()
        good, is_rare = [], range(1, self.sources.preferences()["rare_up_to"] + 1)
        oldest = now - self.max_age()  # only once: the settings are read again at every use
        for t in self.allowed() if allowed is None else allowed:
            if t["read_at"] < oldest or t["hash"] in decided or t["seeders"] not in is_rare or t["size"] > conf.max_per_torrent:
                continue
            if t["hash"] in left and t["seeders"] >= int(left[t["hash"]]):
                continue
            history = self.store.history(t["hash"], max(now - WINDOW, ended.get(t["hash"], 0)))  # the readings before it left do not count
            low = [s["ts"] for s in history if s["seeders"] in is_rare]
            if provisional or (len(low) >= 3 and low[-1] - low[0] >= SPAN):
                good.append({**t, "history": history})
        # Each source can have its own mode: the lists take turns, so none is always last.
        general, by_source, lists = self.sources.preferences()["priority"], self.sources.priority_by_source(), {}
        for t in good:
            lists.setdefault(by_source.get(t["collection"], general), []).append(t)
        ordered = [rank(lists[k], k, self.chance) for k in sorted(lists, key=lambda k: k != general)]
        return [t for lane in zip_longest(*ordered) for t in lane if t]

    def _fill(self, items, conf):
        """Takes them in order; one that does not fit leaves its place to the smaller ones that follow."""
        used, to_download = self._commitments("approved", "kept")
        plan = []
        for c in items:
            if self._fits(c["size"], conf, used, to_download):
                used, to_download = used + c["size"], to_download + c["size"]
                plan.append(c)
        return plan

    def propose(self, now):
        """Rebuilds the list of proposals. Those already decided by the user are not touched."""
        before = {s["hash"]: s for s in self.store.choices("proposed")}
        # Approved by a version that did not know who is inside: they go back to the list, for the user to choose.
        unread = {t["hash"] for t, _ in self.people()}
        self.store.write_each("DELETE FROM choices WHERE hash=? AND state='approved'", [(h,) for h in unread])
        # From a site with old data nothing new is searched: what was already proposed stays, if it fits.
        read_at, can_choose = self.store.read_at(), self._chooser()
        old = [s for s in before.values() if can_choose(s) and not self.is_fresh(read_at.get(sites.source(s["collection"])), now)]
        plan = self._fill([*self.candidates(now), *old], self.conf)
        with self.store.lock, self.store.db:
            self.store.db.execute("DELETE FROM choices WHERE state='proposed'")
            for n, c in enumerate(plan, 1):
                v = before.get(c["hash"], {})
                self.store.db.execute("INSERT OR REPLACE INTO choices(hash,state,position,reason,proposed_at,notified) "
                                      "VALUES(?,'proposed',?,?,?,?)",
                                      (c["hash"], n, phrase(c, c["history"], n) if "history" in c else c["reason"],
                                       v.get("proposed_at", now), v.get("notified", 0)))

    # ---------- settings ----------
    def _validate(self, texts):
        capacity = self.disk()[1]
        if capacity is None:
            raise ConfigError("the disk is not responding, try again later")
        return check_space(texts, capacity)

    def save_settings(self, texts, now):
        """texts=None goes back to the starting values."""
        with self.lock:
            new_values = {} if texts is None else self._validate(texts)
            self.store.set_note("settings", json.dumps(new_values))
            self.user_settings = new_values
            self.propose(now)
            self.tick(now)
            done = "Saved" if new_values else "Defaults restored"
            if self.to_release(now):
                return done + ". I am using more than the new maximum: the list shows what I would let go, waiting for your OK"
            return done

    def change_sources(self, action, d, now):
        """Sources and modes from the page. ConfigError if the value is wrong."""
        slug = d.get("id", "")
        if action == "add_source":
            slug = self.sources.recognize(d.get("link", ""))
            self.sources.discover(slug, now)  # it can take a while: outside the lock
        with self.lock:
            if action == "preferences":
                self.sources.save_preferences(d)
                self.tick(now)  # speeds and hours apply at once
                done = "Saved"
            elif action == "reset_preferences":
                self.sources.reset_preferences()
                self.tick(now)
                done = "Defaults restored"
            elif action == "topics":
                self.sources.choose_topics(slug.split(), self.conf)
                done = "Saved"
            elif action == "source_name":
                self.sources.rename(slug, d.get("name", ""))
                done = "Saved"
            elif action == "source_priority":
                self.sources.set_priority(slug, d.get("priority", ""))
                done = "Saved"
            else:
                enabled = action == "add_source" or d.get("enabled") == "yes"
                self.sources.enable(slug, enabled, self.defaults.blocked)
                done = ("Source off, what you already have stays" if not enabled
                        else "Source on, first proposals in about a day" if slug.startswith(PREFIX) or sites.of(slug)
                        else "Source on")
            self.propose(now)
            return done

    def without_seeders(self, allowed=None):
        return [t for t in (self.allowed() if allowed is None else allowed) if t["seeders"] == 0]

    def too_large(self, allowed=None):
        maximum = self.conf.max_per_torrent
        return sorted((t for t in (self.allowed() if allowed is None else allowed)
                       if t["seeders"] == 1 and t["size"] > maximum),
                      key=lambda t: (-t["waiting"], t["size"]))

    def contents(self, hash_):
        """What is inside an archive of the lists, None if it cannot be known now. One question at a time to the sites."""
        with self._looking:
            if hash_ in self._inside:
                return self._inside[hash_]
            with self.lock:
                kept = [s["hash"] for s in self.store.choices("kept")]
                t = self.store.one("SELECT * FROM torrent WHERE hash=?", hash_)
            if not t:
                return None
            c = None
            try:  # what is on the disk is known even if the site is gone
                c = contents.summary(self.engine.files(hash_)) if hash_ in kept else None
            except (EngineError, OSError) as e:
                log.info("listing not read from the disk: %s", e)
            try:
                if not c:
                    data = self.fetch(dict(t))  # without the user's key: this only looks
                    c = None if isinstance(data, str) else contents.summary(contents.files(data))
            except (EngineError, OSError, ValueError, http.client.HTTPException) as e:
                log.info("listing not read: %s", e)
            if c:
                if len(self._inside) >= LISTINGS:
                    self._inside.pop(next(iter(self._inside)))
                self._inside[hash_] = c
            return c

    # ---------- commands from the page ----------
    def command(self, action, hash_, now):
        """Returns a sentence for the page. approve and undo accept several ids separated by spaces."""
        with self.lock:
            if action in ("pause", "resume"):
                self.store.set_note("paused", "yes" if action == "pause" else "no")
                return "Paused" if action == "pause" else "Resumed"
            if action == "begin":  # the first screen is done: from now on the page shows the wait
                self.store.set_note("begun", "yes")
                return "Started"
            if action == "approve":
                ok = self.store.write_each("UPDATE choices SET state='approved', since=? WHERE hash=? AND state='proposed'",
                                           [(now, h) for h in hash_.split()])
                if not ok:
                    return NOT_FOUND
                return "Approved" if self.engine_ready() else "Approved: it starts when downloads are on"
            if action == "told":  # the user has read the notice of a dataset: it is not said again
                if hash_ not in sites.PEOPLE:
                    return NOT_FOUND
                self.store.set_note("told:" + hash_, "yes")
                return "Saved"
            if action == "take":
                return self._take(hash_, now)
            if action == "reject":
                ok = self.store.write("UPDATE choices SET state='rejected', ended=? WHERE hash=? AND state='proposed'",
                                      now, hash_)
                self.propose(now)
                return "Rejected" if ok else NOT_FOUND
            if action == "undo":
                ok = self.store.write_each("DELETE FROM choices WHERE hash=? AND state IN ('approved','rejected')",
                                           [(h,) for h in hash_.split()])
                self._not_taken(hash_.split())
                self.propose(now)
                return "Undone" if ok else NOT_FOUND
            if action in ("release", "remove") and self.free() is None:
                return "The disk is not responding, nothing was deleted"
            if action == "release":
                asked = {s["hash"]: s for s in self.to_release(now)
                         + [s for s in self.store.choices("kept") if s["asks_release"]]}
                if hash_ not in asked:
                    return NOT_FOUND
                others = self.other_keepers(asked[hash_], now)
                self.store.write("UPDATE choices SET release_ok=? WHERE hash=?", 1 if others is None else 2 + others, hash_)
                if self._release(asked[hash_], now, "released", on_its_own=False):
                    return "It was let go"
                return "Noted: I will let it go as soon as I can, at most one a day"
            if action in ("stop", "start"):
                ok = self.store.write("UPDATE choices SET paused=? WHERE hash=? AND state='kept'", int(action == "stop"), hash_)
                self.tick(now)
                return NOT_FOUND if not ok else "Stopped" if action == "stop" else "Resumed"
            if action == "remove":  # requested and confirmed by the user: at once, without the waits of _release
                s = next((s for s in self.store.choices("kept") if s["hash"] == hash_), None)
                if not s:
                    return NOT_FOUND
                try:
                    self.engine.remove(hash_)
                except (EngineError, OSError) as e:
                    log.warning("not removed: %s", e)
                    return "The download service is not responding, nothing was deleted"
                self.store.write("UPDATE choices SET state='released', ended=?, asks_release=0, release_ok=0, paused=0 WHERE hash=?", now, hash_)
                self.store.write("DELETE FROM notes WHERE key=?", "left:" + hash_)  # the user's own decision: it does not come back by itself
                was_link = self.store.write("DELETE FROM notes WHERE key=?", "link:" + hash_)
                self.propose(now)
                return "No longer shared, your files are untouched" if was_link else "Removed, the files are deleted"
            if action == "reconsider":
                ok = self.store.write("DELETE FROM choices WHERE hash=? AND state IN ('released','given_up')", hash_)
                self.store.write("DELETE FROM notes WHERE key=?", "left:" + hash_)
                self._not_taken([hash_])
                self.propose(now)
                return "Put back among the candidates" if ok else NOT_FOUND
            return "Unknown command"

    def is_busy(self):
        """There are archives in care: the program that holds them cannot be taken away."""
        return bool(self.store.choices("approved", "kept") or self.jobs())

    def change_engine(self, action, d):
        app = self.connection.try_app(d) if action == "engine_connect" else None  # over the network: without the lock
        with self.lock:
            message = self.connection.command(action, app, self.is_busy())
            self.engine = self.connection.engine()
            self._port_after = 0
            return message

    def is_paused(self):
        return self.conf.paused or self.store.note("paused") == "yes"

    # ---------- one tick every 5 minutes ----------
    def engine_ready(self):
        try:
            return bool(self.engine.ready())
        except (EngineError, OSError):
            return False

    def wants_port(self):
        """The check goes through an outside service. Until the user chooses: on without a VPN, off with one."""
        p = self.sources.preferences()["check_port"]
        return not self.engine.vpn if p is None else p

    def check_port(self, now):
        """It can take a minute: call it without holding the lock."""
        if not self.wants_port():
            self._port_after = 0  # if it is turned on again, it runs at the next tick
            return
        if now < self._port_after:
            return
        try:
            outcome = self.engine.reachable()
        except (EngineError, OSError) as e:
            log.warning("port not checked: %s", e)
            outcome = None
        known = bool(outcome) and (outcome["ipv4"], outcome["ipv6"]) != (None, None)
        self._port_after = now + (PORT_EVERY if known else HOUR)
        with self.lock:
            self.store.set_note("from_outside", json.dumps(outcome and {**outcome, "when": now}))

    def tick(self, now):
        with self.lock:
            elapsed = min(now - self._last_tick, 900) if self._last_tick else 0
            self._last_tick = now
            self.store.forget_future(now + DAY)
            free, ready = self.free(), self.engine_ready()
            # One GB of margin before restarting, so it does not keep switching on and off.
            was_low = self.store.note("alert:space") == "yes"
            fault = free is None
            low_space = fault or free < self.conf.min_free + (GB if was_low else 0)
            if ready:
                try:
                    links, absent = self.links(), self.absent()
                    if not (fault or self.is_paused()):
                        self._check_returned(now, links, absent)
                    kept, state = self.store.choices("kept"), self.engine.state()
                    not_whole = {h for h in links if h in state and state[h]["missing"]}  # what the history says can be old
                    self.engine.stop(download=low_space, everything=fault or self.is_paused(),
                                     stopped=[s["hash"] for s in kept if s["paused"] or s["hash"] in absent or (s["hash"] in links and s["missing"]) or s["hash"] in not_whole],
                                     leave=[h for h, j in self.jobs().items() if j["step"] in ("files", "check")]
                                     + [s["hash"] for s in kept if s["hash"] in links and s["verifying"]])
                    if not (fault or self.is_paused()):
                        self.engine.wake()
                    self.engine.limits(self.conf.upload_kbs(time.localtime(now).tm_hour), self.conf.max_peers,
                                       self.sources.preferences()["download"])
                    # Without internet nothing advances: that is not a reason to give up.
                    self._update_kept(now, 0 if low_space or self.is_paused() or not self.fresh_data(now) else elapsed)
                    # Stopping it interrupts the verification: that one does not count and is done again.
                    self.store.write("UPDATE choices SET verifying=NULL WHERE verifying AND (paused OR ?)", int(fault or self.is_paused()))
                    if not (fault or self.is_paused()):
                        self._verify(now)
                    if not (fault or self.is_paused()):
                        if not low_space:
                            self._approve_all(now)
                        self._consider_releases(now)
                except (EngineError, OSError) as e:
                    log.warning("engine: %s", e)
                    ready = False
            self._ready, self._low_space = ready, low_space
            self._alerts(now, low_space, ready, fault)
        self._work.set()

    def _check_returned(self, now, links, absent):
        """The user's files may have changed while their disk was away: they are read again before being shared.
        ponytail: noticed only if a tick sees them absent. A disk away for less than 5 minutes waits for the usual check."""
        for h in absent:
            self.store.set_note("away:" + h, "yes")
        state = self.engine.state()
        for s in self.store.choices("kept"):
            h = s["hash"]
            if h in links and h not in absent and h in state and not s["paused"] and self.store.note("away:" + h):
                self.engine.hold(h)  # stopped, or it could start writing over them
                self.engine.verify(h)
                self.store.write("UPDATE choices SET verifying=? WHERE hash=?", now, h)
                self.store.write("DELETE FROM notes WHERE key=?", "away:" + h)

    def live(self):
        """The state of the engine, with what is missing in SciOp's measure, which does not count padding."""
        size = {s["hash"]: s["size"] for s in self.store.choices("kept")}
        return {h: {**t, "missing": size.get(h, 0) if t["missing"] is None else -(-t["missing"] * min(size.get(h, t["total"]), t["total"]) // t["total"])
                    if t.get("total") else t["missing"]} for h, t in self.engine.state().items()}

    def _update_kept(self, now, elapsed):
        state = self.live()
        self.store.record_peers(now, {h: t.get("peer", 0) for h, t in state.items()}, now - KEEP_PEERS)
        for s in self.store.choices("kept"):
            m = state.get(s["hash"])
            if not m:
                continue
            site = sites.of(s["collection"])
            # Only while it downloads: that size is written by hand on a public page, and must not delete a complete copy.
            if site and site.approximate_size and not s["completed"] and m.get("total", 0) > s["size"] * SIZE_TOLERANCE:
                self.engine.remove(s["hash"])
                self.store.write("UPDATE choices SET state='given_up', ended=?, reason=? WHERE hash=?",
                                 now, "larger than the page said", s["hash"])
                continue
            if m.get("verifying"):  # the numbers change while it verifies: they count at the end
                continue
            advancing = s["missing"] is None or m["missing"] < s["missing"]
            completed = s["completed"] or (now if m["missing"] == 0 else None)
            stalled = 0 if advancing or completed else s["stalled"] + (0 if s["paused"] else elapsed)
            self.store.write("UPDATE choices SET missing=?, uploaded=?, completed=?, stalled=? WHERE hash=?",
                             m["missing"], m["uploaded"], completed, stalled, s["hash"])

    def _verify(self, now):
        """Verifies one archive at a time: a disk can damage files without saying anything.
        It starts one only at night. The first time is after a day: if the power goes out, the last pieces may not have reached the disk."""
        state, kept = self.live(), self.store.choices("kept")
        if any(t.get("verifying") for t in state.values()):
            return
        for s in kept:
            if s["verifying"] and s["hash"] in state:
                if abs(now - s["verifying"]) < CHECK_STARTS:  # abs: the clock can go back
                    return
                damaged = now if state[s["hash"]]["missing"] else None
                if damaged:
                    log.error("damaged files: %s", s["hash"])
                self.store.write("UPDATE choices SET verifying=NULL, verified_at=?, damaged=? WHERE hash=?", now, damaged, s["hash"])
                return
        links, absent = self.links(), self.absent()
        # The files are gone, for example the disk was unplugged just after a download: once checked, they are downloaded again.
        for s in kept:
            if state.get(s["hash"], {}).get("lost") and s["hash"] not in links and not s["paused"] and abs(now - (s["damaged"] or 0)) >= HOUR:
                self.engine.verify(s["hash"])
                self.store.write("UPDATE choices SET verifying=? WHERE hash=?", now, s["hash"])
                return
        if not self.conf.night(time.localtime(now).tm_hour):  # it can keep the disk busy for hours
            return
        every = self.sources.preferences()["verify_days"] * DAY
        # The user may put a changed file back: those are checked again every night.
        due = [s for s in kept if every and s["completed"] and not s["paused"] and s["hash"] in state and s["hash"] not in absent
               and (s["missing"] == 0 or s["hash"] in links)
               and now - max(s["completed"], s["verified_at"] or 0) >= (every if s["verified_at"] and not s["missing"] else min(every, DAY))]
        if due:
            s = min(due, key=lambda s: max(s["completed"], s["verified_at"] or 0))
            if s["hash"] in links:  # stopped, or it could start writing over the user's files
                self.engine.hold(s["hash"])
            self.engine.verify(s["hash"])
            self.store.write("UPDATE choices SET verifying=? WHERE hash=?", now, s["hash"])

    # ---------- downloads: one at a time, in a thread of their own ----------
    def run_downloads(self):
        while True:
            self._work.wait()
            self._work.clear()
            try:
                self._sign(time.time())
                while (waiting := self.download_one(time.time())) is not None:
                    time.sleep(waiting)
            except Exception:  # one bad archive must not stop the others
                log.exception("download failed")

    def _leave_alone(self, host, now, asked=0):
        times = int(self.store.note("refusals:" + host, 0))
        self.store.set_note("refusals:" + host, times + 1)
        self.store.set_note("quiet:" + host, now + pauses.wait(asked, times))

    def _request(self, host, now, what):
        """Asks a site for something, without the lock. Remembers the pause, and how long to stay away if it refuses."""
        self._asked[host] = now
        try:
            answer = what()
        except (EngineError, OSError, http.client.HTTPException) as e:
            with self.lock:
                asked = pauses.refusal(e)
                if asked is not None or pauses.unreachable(e):
                    self._leave_alone(host, now, asked)
            raise
        with self.lock:
            self.store.write("DELETE FROM notes WHERE key=?", "refusals:" + host)
        return answer

    def _sign(self, now):
        """Puts the user's Academic Torrents account on one torrent per tick, only once for each."""
        with self.lock:
            s = next((s for s in self.store.choices("kept") if self.store.note("sign:" + s["hash"]) is None), None)
            if not s or not self._ready or now < float(self.store.note("quiet:" + PREFIX, 0)):
                return
        try:
            done = self._request(PREFIX, now, lambda: self.engine.sign(s["hash"]))
        except (EngineError, OSError, http.client.HTTPException) as e:  # without the address in the log: it contains the key
            log.warning("account not added: %s", type(e).__name__)
            return
        if done is not None:
            with self.lock:
                self.store.set_note("sign:" + s["hash"], "yes" if done else "no")

    def _approve_all(self, now):
        if self.conf.automatic and self.fresh_data(now):
            self.store.write("UPDATE choices SET state='approved', since=? WHERE state='proposed'", now)

    def _to_add(self, now):
        """First what Transmission lost: if the power goes out it can forget a torrent. Then the approved ones that fit."""
        if not self._ready or self._low_space or self.is_paused():
            return
        state, absent, jobs, conf = self.engine.state(), self.absent(), self.jobs(), self.conf
        for s in self.store.choices("kept"):
            if s["hash"] not in state and not s["paused"] and s["hash"] not in absent:
                yield s
        used, can_choose = self._commitments("kept"), self._chooser()
        for s in self.store.choices("approved"):
            t = next(iter(self.store.current(s["hash"])), None)
            if (t and t["seeders"] and can_choose(t) and self.is_fresh(t["read_at"], now) and s["hash"] not in jobs
                    and self._fits(t["size"], conf, *used)):
                yield s

    def download_one(self, now):
        """Asks for one .torrent file and starts it. The lock is free while the site answers.
        Returns the seconds to wait before the next one, None if there is nothing to do until the next tick."""
        with self.lock:
            chosen, waits = None, []
            try:
                for s in self._to_add(now):
                    host = sites.host(s["collection"])
                    if now < max(self._again.get(s["hash"], 0), float(self.store.note("quiet:" + host, 0))):
                        continue
                    waits.append(self._asked.get(host, 0) + pauses.GAP - now)
                    if waits[-1] <= 0:
                        chosen = s
                        break
            except (EngineError, OSError) as e:
                log.warning("engine: %s", e)
                return None
        if not chosen:
            return min(waits, default=None)
        h = chosen["hash"]
        try:
            data = self._request(host, now, lambda: self.engine.fetch(chosen))
            with self.lock:  # while it was arriving, the user may have changed their mind or the space may be gone
                s = next((s for s in self._to_add(now) if s["hash"] == h), None)
                if s:
                    self._start(s, data, now)
        except (EngineError, OSError, http.client.HTTPException) as e:
            log.warning("not added: %s", e)
            self._again[h] = now + HOUR
        return pauses.GAP

    def _start(self, s, data, now):
        if s["state"] == "approved":
            names = self._names(data)
            if sites.never(*names):
                log.warning("left out, inside there is a dataset that is never kept: %s", s["hash"])
                self.store.write("UPDATE choices SET state='rejected', ended=? WHERE hash=?", now, s["hash"])
                return
            which = sites.people(*names)
            if which and not self.store.note("taken:" + s["hash"]):
                log.warning("not started, inside there are recognizable people: %s", s["hash"])
                self.store.set_note("people:" + s["hash"], which)
                self.store.write("DELETE FROM choices WHERE hash=?", s["hash"])
                return
            self.engine.add(s, data=data)
            self.store.write("UPDATE choices SET state='kept', since=? WHERE hash=?", now, s["hash"])
            return
        if s["hash"] in self.links():
            self.engine.add(s, paused=True, data=data)
            self.engine.verify(s["hash"])
            self.store.write("UPDATE choices SET verifying=? WHERE hash=?", now, s["hash"])
        else:  # it verifies the files already on the disk by itself
            self.engine.add(s, data=data)
        log.warning("the torrent program had lost it, added again: %s", s["hash"])

    @staticmethod
    def _names(data):
        """The lists only give the name of the archive: what is inside is known when its .torrent file arrives."""
        try:
            return [] if isinstance(data, str) else list(contents.names(data))
        except (ValueError, IndexError):  # the torrent program will say what is wrong with it
            return []

    def _read_at(self, s):
        return self.store.read_at().get(sites.source(s["collection"]))

    def other_keepers(self, s, now):
        """Complete copies besides this one, from the last reading. None if unknown."""
        history = self.store.history(s["hash"], now - self.max_age())
        if not history or history[-1]["seeders"] is None or history[-1]["ts"] != self._read_at(s):
            return None
        return max(0, history[-1]["seeders"] - (1 if s["completed"] else 0))

    def confirmed_copies(self, s, now):
        """Copies besides this one according to the sources AND at least two trackers: a single one can inflate. None if unknown."""
        others = self.other_keepers(s, now)
        if others is None:
            return None
        try:
            seen = self.engine.copies(s["hash"])
        except (EngineError, OSError) as e:
            log.warning("copies not checked: %s", e)
            return None
        if not seen:
            return None
        second = seen[-2:][0]  # the second highest, or the only one
        return min(others, max(0, second - (1 if s["completed"] else 0)))

    def _confirmed(self, s, now):
        """The last check before releasing, after can_go."""
        p = self.sources.preferences()
        if p["seed"] == "goal" and not p["keep_rare"]:
            return True
        threshold = p["safe_copies"] if p["seed"] == "needed" else 3
        if not self._my_turn(s, threshold, now):
            return False
        copies = self.confirmed_copies(s, now)
        return copies is not None and copies >= threshold

    def _my_turn(self, s, threshold, now):
        """A draw at every reading. Many Lastcopy installations see the same copies: if they all left, the archive would become
        rare again. The fewer the surplus copies, the less likely it is to leave: so a few leave at a time and then they stop."""
        others = self.other_keepers(s, now)
        if others is None:
            return False
        surplus = (others + 1 - threshold) / (others + 1)
        return self.chance(f"exit {s['hash']} {self._read_at(s)}") < surplus * self.reading_interval() / EXIT_TIME

    def is_safe(self, s, now):
        p = self.sources.preferences()
        if not s["completed"] or now - s["completed"] < p["min_keep_days"] * DAY or self.other_keepers(s, now) is None:
            return False
        history = self.store.history(s["hash"], now - p["safe_days"] * DAY)
        expected = p["safe_days"] * DAY / self.reading_interval()  # some may be missing, 30%
        return (len(history) >= expected * 0.7
                and all(x["seeders"] is not None and x["seeders"] - 1 >= p["safe_copies"] for x in history))

    def can_go(self, s, now):
        """Whether to propose releasing it, according to the sharing mode chosen on the page."""
        p = self.sources.preferences()
        if p["seed"] == "needed":
            return self.is_safe(s, now)
        others = self.other_keepers(s, now)
        if p["seed"] == "always" or not s["completed"] or s["uploaded"] < p["goal"] * s["size"] or others is None:
            return False
        return not p["keep_rare"] or others >= 3

    def _consider_releases(self, now):
        for_space = {s["hash"] for s in self.to_release(now)}
        for s in self.store.choices("kept"):
            if s["release_ok"] and (s["hash"] in for_space or self.can_go(s, now)) and not self._fewer_than_agreed(s, now):
                self._release(s, now, "released", on_its_own=False)
                continue
            if s["release_ok"]:  # the reason is gone, or the copies are: and so is the agreement
                self.store.write("UPDATE choices SET release_ok=0 WHERE hash=?", s["hash"])
            if not s["completed"] and s["stalled"] >= self.sources.preferences()["max_stall_days"] * DAY:
                self._release(s, now, "given_up")
            elif self.can_go(s, now):
                # A question already asked stays: trackers come and go, and the alert would fire again every time.
                if (self.conf.automatic or not s["asks_release"]) and not self._confirmed(s, now):
                    continue
                if self.conf.automatic:
                    self._release(s, now, "released")
                else:
                    self.store.write("UPDATE choices SET asks_release=1 WHERE hash=?", s["hash"])
            elif s["asks_release"]:
                self.store.write("UPDATE choices SET asks_release=0 WHERE hash=?", s["hash"])

    def _fewer_than_agreed(self, s, now):
        """A yes can wait for days, one archive a day. If meanwhile the archive became rare, the user is asked again.
        release_ok is 2 + the copies of others when the user agreed, 1 if they were not known."""
        others = self.other_keepers(s, now)
        return bool(s["completed"]) and others is not None and others < min(3, s["release_ok"] - 2 if s["release_ok"] > 1 else 3)

    def _release(self, s, now, state, on_its_own=True):
        """One complete archive a day. Those never completed are nobody's copy: they can all go together."""
        if s["completed"] and self.store.one("SELECT COUNT(*) n FROM choices WHERE state IN ('released','given_up') AND completed AND ended>? AND ended<?",
                                             now - DAY, now + DAY)["n"]:
            return False
        if not self.engine_ready():
            return False
        if on_its_own and s["completed"]:
            others = self.confirmed_copies(s, now)
            if others is None or others < 3:  # this would be one of the last 3 complete copies
                return False
        remaining = self.other_keepers(s, now)
        if remaining is None:  # the last known number
            remaining = max(0, self.store.last_seeders(s["hash"]) - (1 if s["completed"] else 0))
        try:
            self.engine.remove(s["hash"])
        except (EngineError, OSError) as e:
            log.warning("not released: %s", e)
            return False
        self.store.write("UPDATE choices SET state=?, ended=?, asks_release=0 WHERE hash=?", state, now, s["hash"])
        self.store.write("DELETE FROM notes WHERE key=?", "link:" + s["hash"])
        if state == "released":
            self.store.set_note("left:" + s["hash"], remaining)
            self._not_taken([s["hash"]])  # recognizable people: only the user can choose it again
        return True

    def lacks_backup(self, now):
        """True if the history has not been backed up for days."""
        last = self.last_backup() or self.store.one("SELECT MIN(ts) ts FROM readings")["ts"]
        return last is not None and now - last > OLD_BACKUP

    # ---------- alerts: only fixed sentences, never names ----------
    def _alerts(self, now, low_space, ready, fault):
        if not self.sources.preferences()["alerts"]:
            return
        read_at, uses_sciop = self.store.read_at().get(sites.SCIOP), any(sites.host(c) == sites.SCIOP for c in self.conf.approved)
        self._once("disk", fault, "Lastcopy: the disk is not responding, everything is stopped")
        self._once("disk_errors", self.disk_errors() > 0, "Lastcopy: the disk has recorded errors, please check it")
        self._once("backup", not fault and self.lacks_backup(now), "Lastcopy: the history has not been backed up for three days")
        self._once("damaged", bool(self.store.one("SELECT 1 x FROM choices WHERE state='kept' AND damaged AND missing>0 "
                                                       "AND 'link:'||hash NOT IN (SELECT key FROM notes)")),
                   "Lastcopy: I found damaged files, downloading them again")
        self._once("space", low_space and not fault, "Lastcopy: low disk space, downloads stopped")
        self._once("sciop", uses_sciop and read_at is not None and now - read_at > DAY, "Lastcopy: SciOp has not responded for a day")
        if self.engine.configured:
            self._once("vpn", not ready and not fault, "Lastcopy: the download service is not responding, everything is stopped")
        if self.store.one("SELECT 1 x FROM choices WHERE state='proposed' AND notified=0"):
            self._pending["choices"] = "Lastcopy: there is a choice to look at"
        self._once("release", bool(self.to_release(now) or self.store.one(
                            "SELECT 1 x FROM choices WHERE state='kept' AND asks_release")),
                   "Lastcopy: there is a choice to look at")

    def _once(self, key, active, text):
        already = self.store.note("alert:" + key) == "yes"
        if not active:
            self._pending.pop(key, None)
        if active and not already:
            self._pending[key] = text
        elif not active and already:
            self.store.set_note("alert:" + key, "no")

    def send_alerts(self):
        """Over the network: call it without holding the lock. What does not leave is tried again at the next tick."""
        with self.lock:
            pending, self._pending = self._pending, {}
        for key, text in pending.items():
            if not self._alert(text):
                continue
            with self.lock:
                if key == "choices":
                    self.store.write("UPDATE choices SET notified=1 WHERE state='proposed'")
                else:
                    self.store.set_note("alert:" + key, "yes")
