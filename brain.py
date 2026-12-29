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
import sites
from academic import PREFIX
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
        self._restore_after = 0

    @property
    def conf(self):
        """lastcopy.conf, overridden by the values saved from the page."""
        p = self.sources.preferences()
        on_its_own = p["automatic"]
        return replace(self.defaults, **self.user_settings, **{k: p[k] for k in FROM_CONF if p[k] is not None},
                       names={**self.defaults.names, **self.sources.names()},
                       approved=self.sources.approved(self.defaults.approved, self.defaults.blocked),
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

    def reading_due(self, now):
        upcoming = self.next_reading()
        return now >= float(self.store.note("retry_after", 0)) and (not upcoming or now >= upcoming)

    def next_reading(self):
        """Not always at the same interval: many Lastcopy installations must not end up reading the sites together."""
        u = self.store.last_reading()
        return u and u["ts"] + self.reading_interval() + self.chance(f"reading {u['ts']}") * SPREAD

    def reading_done(self, now, uploads, collections):
        with self.lock:
            self.store.save_reading(now, uploads, collections)
            self.store.set_note("sciop_error", "")
            self.store.set_note("failed_readings", 0)
            self.propose(now)

    def reading_failed(self, now, error):
        with self.lock:
            log.warning("SciOp not read: %s", error)
            self.store.set_note("sciop_error", error)
            # Each time the wait doubles, up to half the time between two readings, plus as much again at random.
            failures = int(self.store.note("failed_readings", 0))
            waiting = min(RETRY * 2 ** min(failures, 10), self.reading_interval() / 2)
            self.store.set_note("failed_readings", failures + 1)
            self.store.set_note("retry_after", now + waiting * (1 + self.chance(f"retry {now}")))

    def fresh_data(self, now):
        u = self.store.last_reading()
        return bool(u) and now - u["ts"] <= self.max_age()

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
        approved = self.conf.approved  # only once: conf is recomputed at every use
        return [t for t in self.store.current() if t["collection"] in approved]

    def short_history(self):
        """True until the readings cover 24 hours: nothing is proposed before that."""
        e = self.store.one("SELECT MAX(ts)-MIN(ts) d FROM readings")["d"]
        return e is None or e < SPAN

    def candidates(self, now, conf=None, provisional=False):
        """provisional=True skips the 24 hours of history: it is only for the preview on the page."""
        conf = conf or self.conf
        decided = {s["hash"] for s in self.store.choices("approved", "kept", "rejected", "released", "given_up")}
        good, is_rare = [], range(1, self.sources.preferences()["rare_up_to"] + 1)
        for t in self.allowed():
            if t["hash"] in decided or t["seeders"] not in is_rare or t["size"] > conf.max_per_torrent:
                continue
            history = self.store.history(t["hash"], now - WINDOW)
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
        # With old data nothing new is searched: only what no longer fits is removed.
        plan = self._fill(self.candidates(now) if self.fresh_data(now) else before.values(), self.conf)
        with self.store.db:
            self.store.db.execute("DELETE FROM choices WHERE state='proposed'")
            for n, c in enumerate(plan, 1):
                v = before.get(c["hash"], {})
                self.store.db.execute("INSERT INTO choices(hash,state,position,reason,proposed_at,notified) "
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

    def without_seeders(self):
        return [t for t in self.allowed() if t["seeders"] == 0]

    def too_large(self):
        maximum = self.conf.max_per_torrent
        return sorted((t for t in self.allowed()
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
                ok = sum(self.store.write("UPDATE choices SET state='approved', since=? WHERE hash=? AND state='proposed'",
                                          now, h) for h in hash_.split())
                if not ok:
                    return NOT_FOUND
                return "Approved" if self.engine_ready() else "Approved: it starts when downloads are on"
            if action == "reject":
                ok = self.store.write("UPDATE choices SET state='rejected', ended=? WHERE hash=? AND state='proposed'",
                                      now, hash_)
                self.propose(now)
                return "Rejected" if ok else NOT_FOUND
            if action == "undo":
                ok = sum(self.store.write("DELETE FROM choices WHERE hash=? AND state IN ('approved','rejected')", h)
                         for h in hash_.split())
                self.propose(now)
                return "Undone" if ok else NOT_FOUND
            if action == "release":
                asked = {s["hash"]: s for s in self.to_release(now)
                         + [s for s in self.store.choices("kept") if s["asks_release"]]}
                if hash_ not in asked:
                    return NOT_FOUND
                self.store.write("UPDATE choices SET release_ok=1 WHERE hash=?", hash_)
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
                self.store.write("UPDATE choices SET state='released', ended=?, asks_release=0, paused=0 WHERE hash=?", now, hash_)
                was_link = self.store.write("DELETE FROM notes WHERE key=?", "link:" + hash_)
                self.propose(now)
                return "No longer shared, your files are untouched" if was_link else "Removed, the files are deleted"
            if action == "reconsider":
                ok = self.store.write("DELETE FROM choices WHERE hash=? AND state IN ('released','given_up')", hash_)
                self.propose(now)
                return "Put back among the candidates" if ok else NOT_FOUND
            return "Unknown command"

    def change_engine(self, action, d):
        with self.lock:
            busy = bool(self.store.choices("approved", "kept") or self.jobs())
            message = self.connection.command(action, d, busy)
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
            free, ready = self.free(), self.engine_ready()
            # One GB of margin before restarting, so it does not keep switching on and off.
            was_low = self.store.note("alert:space") == "yes"
            fault = free is None
            low_space = fault or free < self.conf.min_free + (GB if was_low else 0)
            if ready:
                try:
                    links, absent, kept = self.links(), self.absent(), self.store.choices("kept")
                    self.engine.stop(download=low_space, everything=fault or self.is_paused(),
                                     stopped=[s["hash"] for s in kept if s["paused"] or s["hash"] in absent or (s["hash"] in links and s["missing"])],
                                     leave=[h for h, j in self.jobs().items() if j["step"] in ("files", "check")]
                                     + [s["hash"] for s in kept if s["hash"] in links and s["verifying"]])
                    self.engine.limits(self.conf.upload_kbs(time.localtime(now).tm_hour), self.conf.max_peers,
                                       self.sources.preferences()["download"])
                    self._update_kept(now, 0 if low_space or self.is_paused() else elapsed)
                    self._sign()
                    # Stopping it interrupts the verification: that one does not count and is done again.
                    self.store.write("UPDATE choices SET verifying=NULL WHERE verifying AND (paused OR ?)", int(fault or self.is_paused()))
                    if not (fault or self.is_paused()):
                        self._verify(now)
                    if not self.is_paused():
                        if not low_space:
                            self._restore(now)
                            self._fetch(now)
                        self._consider_releases(now)
                except (EngineError, OSError) as e:
                    log.warning("engine: %s", e)
                    ready = False
            self._alerts(now, low_space, ready, fault)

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
            if site and site.approximate_size and m.get("total", 0) > s["size"] * SIZE_TOLERANCE:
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
                damaged = now if state[s["hash"]]["missing"] else None
                if damaged:
                    log.error("damaged files: %s", s["hash"])
                self.store.write("UPDATE choices SET verifying=NULL, verified_at=?, damaged=? WHERE hash=?", now, damaged, s["hash"])
                return
        if not self.conf.night(time.localtime(now).tm_hour):  # it can keep the disk busy for hours
            return
        every = self.sources.preferences()["verify_days"] * DAY
        links, absent = self.links(), self.absent()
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

    def _sign(self):
        """Puts the user's Academic Torrents account on one torrent per tick, only once for each."""
        for s in self.store.choices("kept"):
            if self.store.note("sign:" + s["hash"]) is not None:
                continue
            try:
                done = self.engine.sign(s["hash"])
            except (EngineError, OSError) as e:  # without the address in the log: it contains the key
                log.warning("account not added: %s", type(e).__name__)
                return
            if done is not None:
                self.store.set_note("sign:" + s["hash"], "yes" if done else "no")
            return

    def _restore(self, now):
        """If the power goes out, Transmission can forget a torrent. It verifies the files already on the disk by itself."""
        if now < self._restore_after:
            return
        state, absent = self.engine.state(), self.absent()
        for s in self.store.choices("kept"):
            if s["hash"] in state or s["paused"] or s["hash"] in absent:
                continue
            try:
                if s["hash"] in self.links():
                    self.engine.add(s, paused=True)
                    self.engine.verify(s["hash"])
                    self.store.write("UPDATE choices SET verifying=? WHERE hash=?", now, s["hash"])
                else:
                    self.engine.add(s)
                log.warning("Transmission had lost it, added again: %s", s["hash"])
            except (EngineError, OSError) as e:
                log.warning("lost and not added again, trying in an hour: %s", e)
                self._restore_after = now + HOUR

    def _fetch(self, now):
        if not self.fresh_data(now):
            return
        if self.conf.automatic:
            self.store.write("UPDATE choices SET state='approved', since=? WHERE state='proposed'", now)
        latest = {t["hash"]: t for t in self.allowed()}
        for s in self.store.choices("approved"):
            t = latest.get(s["hash"])
            if t and t["seeders"] and self._fits(t["size"], self.conf, *self._commitments("kept")):
                try:
                    self.engine.add(s)
                except (EngineError, OSError) as e:  # a bad one does not block the others, it is tried again at the next tick
                    log.warning("not added: %s", e)
                    continue
                self.store.write("UPDATE choices SET state='kept', since=? WHERE hash=?", now, s["hash"])

    def other_keepers(self, s, now):
        """Complete copies besides this one, from the last reading. None if unknown."""
        history = self.store.history(s["hash"], now - self.max_age())
        if not history or history[-1]["seeders"] is None or history[-1]["ts"] != self.store.last_reading()["ts"]:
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
        return self.chance(f"exit {s['hash']} {self.store.last_reading()['ts']}") < surplus * self.reading_interval() / EXIT_TIME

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
        if p["seed"] == "always" or not s["completed"] or s["uploaded"] < p["goal"] * s["size"]:
            return False
        others = self.other_keepers(s, now)
        return not p["keep_rare"] or (others is not None and others >= 3)

    def _consider_releases(self, now):
        for_space = {s["hash"] for s in self.to_release(now)}
        for s in self.store.choices("kept"):
            if s["release_ok"] and (s["hash"] in for_space or self.can_go(s, now)):
                self._release(s, now, "released", on_its_own=False)
                continue
            if s["release_ok"]:  # the reason is gone, and so is the agreement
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

    def _release(self, s, now, state, on_its_own=True):
        changes = self.store.one("SELECT COUNT(*) n FROM choices WHERE state IN ('released','given_up') AND ended>?",
                                 now - DAY)["n"]
        if changes or not self.engine_ready():
            return False
        if on_its_own and s["completed"]:
            others = self.confirmed_copies(s, now)
            if others is None or others < 3:  # this would be one of the last 3 complete copies
                return False
        try:
            self.engine.remove(s["hash"])
        except (EngineError, OSError) as e:
            log.warning("not released: %s", e)
            return False
        self.store.write("UPDATE choices SET state=?, ended=?, asks_release=0 WHERE hash=?", state, now, s["hash"])
        self.store.write("DELETE FROM notes WHERE key=?", "link:" + s["hash"])
        return True

    def lacks_backup(self, now):
        """True if the history has not been backed up for days."""
        last = self.last_backup() or self.store.one("SELECT MIN(ts) ts FROM readings")["ts"]
        return last is not None and now - last > OLD_BACKUP

    # ---------- alerts: only fixed sentences, never names ----------
    def _alerts(self, now, low_space, ready, fault):
        if not self.sources.preferences()["alerts"]:
            return
        u = self.store.last_reading()
        self._once("disk", fault, "Lastcopy: the disk is not responding, everything is stopped")
        self._once("disk_errors", self.disk_errors() > 0, "Lastcopy: the disk has recorded errors, please check it")
        self._once("backup", not fault and self.lacks_backup(now), "Lastcopy: the history has not been backed up for three days")
        self._once("damaged", bool(self.store.one("SELECT 1 x FROM choices WHERE state='kept' AND damaged AND missing>0 "
                                                       "AND 'link:'||hash NOT IN (SELECT key FROM notes)")),
                   "Lastcopy: I found damaged files, downloading them again")
        self._once("space", low_space and not fault, "Lastcopy: low disk space, downloads stopped")
        self._once("sciop", bool(u) and now - u["ts"] > DAY, "Lastcopy: SciOp has not responded for a day")
        if self.engine.configured:
            self._once("vpn", not ready and not fault, "Lastcopy: the download service is not responding, everything is stopped")
        if self.store.one("SELECT 1 x FROM choices WHERE state='proposed' AND notified=0"):
            if self._alert("Lastcopy: there is a choice to look at"):
                self.store.write("UPDATE choices SET notified=1 WHERE state='proposed'")
        self._once("release", bool(self.to_release(now) or self.store.one(
                            "SELECT 1 x FROM choices WHERE state='kept' AND asks_release")),
                   "Lastcopy: there is a choice to look at")

    def _once(self, key, active, text):
        already = self.store.note("alert:" + key) == "yes"
        if active and not already and self._alert(text):
            self.store.set_note("alert:" + key, "yes")
        elif not active and already:
            self.store.set_note("alert:" + key, "no")
