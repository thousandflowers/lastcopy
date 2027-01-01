"""The sources turned on from the page, the catalog to search them in, and the choice and sharing modes."""
import json
import logging
import math
import os
import re
import urllib.parse
from itertools import zip_longest

import academic
import topics
import sites
from academic import PREFIX
from config import GB, ConfigError
from languages import LANGUAGES

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "citations.json"), encoding="utf-8") as f:
    CITATIONS = json.load(f)  # {hash: [times cited, doi]}, written by count_citations.py. Not there: unknown, not zero
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "recommended.json"), encoding="utf-8") as f:
    RECOMMENDED = frozenset(json.load(f))  # sources on from the start, besides those in lastcopy.conf

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "curated.json"), encoding="utf-8") as f:
    CURATED = json.load(f)  # {hash: {by, from, topics, paper, why}}: hard to make or to get again, chosen by a curator. "why" in the order of LANGUAGES

PRIORITIES = ("rare", "wanted", "many", "efficient", "cited", "hard", "mix")
WITH_CURATED = ("hard", "mix")
BY_HAND = "hand"  # in place of the topics: no source is on from the start, only the ones turned on one by one
SEED = ("needed", "always", "goal")
# Whole numbers: starting value (None = the one in lastcopy.conf), minimum, maximum.
NUMBERS = {"upload_day": (None, 10, 100_000), "upload_night": (None, 10, 100_000), "night_from": (None, 0, 23),
           "night_to": (None, 0, 24), "download": (0, 0, 100_000), "max_peers": (None, 5, 500),
           "rare_up_to": (3, 1, 10), "safe_copies": (5, 3, 50), "safe_days": (7, 1, 30),
           "min_keep_days": (14, 0, 365), "max_stall_days": (7, 1, 90), "reading_hours": (6, 3, 12),
           "verify_days": (30, 0, 365)}
FROM_CONF = ("upload_day", "upload_night", "night_from", "night_to", "max_peers")
DEFAULTS = {"priority": "mix", "seed": "needed", "goal": 2.0, "keep_rare": True, "automatic": None, "check_port": None,
            "alerts": True, "language": "en", **{k: v[0] for k, v in NUMBERS.items()}}
MAX_GOAL = 100
CATALOG_EVERY = 7 * 86400
LINK = re.compile(r"(?:https?://)?(?:www\.)?(academictorrents\.com/collection|sciop\.net/datasets)/([\w.&-]{1,150}?)"
                  r"(?:\.(?:csv|xml))?/?(?:[?#].*)?", re.ASCII)
log = logging.getLogger("lastcopy")


def _cost(t):
    """How much space it costs to save it compared with how much it is needed: fewer copies and more people waiting lower it.
    Below 1 GB the size does not count: otherwise tiny files would always come first."""
    return max(t["size"], GB) * t["seeders"] / (1 + t["waiting"])


def rank(torrent, priority, chance=lambda hash_: 0):
    """Ranks the candidates of one mode. They are already only the rare ones.
    It is a weighted draw: the most useful come first more often, but each Lastcopy has its own chance (from 0 to 1),
    so that many of them do not all take the same archive. With chance 0 the exact order remains."""
    def weighted(t, cost):
        return -math.log(1 - chance(t["hash"])) * cost
    times = lambda t: CITATIONS[t["hash"]][0]
    keys = {"rare": lambda t: (t["seeders"] != 1, weighted(t, 1 / (1 + t["waiting"])), -t["waiting"], t["seeders"], t["size"], t["hash"]),
            "wanted": lambda t: (weighted(t, 1 / (1 + t["waiting"])), -t["waiting"], t["seeders"], t["size"], t["hash"]),
            "many": lambda t: (weighted(t, t["size"]), t["size"], t["seeders"], t["hash"]),
            "efficient": lambda t: (weighted(t, _cost(t)), _cost(t), t["seeders"], t["hash"]),
            "cited": lambda t: (False, weighted(t, 1 / (1 + times(t))), -times(t), t["seeders"], t["hash"]) if t["hash"] in CITATIONS
                     else (True, *keys["rare"](t)),
            "hard": lambda t: (False, weighted(t, t["seeders"]), t["seeders"], t["hash"]) if t["hash"] in CURATED else (True, *keys["rare"](t))}
    if priority == "mix":  # one from each list in turn. Where to begin is drawn too, so that not everyone starts from the same list
        lanes = {"hard": [t for t in torrent if t["hash"] in CURATED], "cited": [t for t in torrent if t["hash"] in CITATIONS], "rare": torrent}
        turns = zip_longest(*(rank(lanes[k], k, chance) for k in sorted(lanes, key=lambda k: chance("list:" + k))))
        return list({t["hash"]: t for turn in turns for t in turn if t}.values())
    return sorted(torrent, key=keys[priority])


class Sources:
    def __init__(self, store):
        self.store = store
        if store.note("first_priority") is None:  # installations born before 0.8.0 keep the order they had
            store.set_note("first_priority", "rare" if store.last_reading() else DEFAULTS["priority"])

    # ---------- modes ----------
    def preferences(self):
        return {**DEFAULTS, "priority": self.store.note("first_priority"), **json.loads(self.store.note("preferences") or "{}")}

    def save_preferences(self, d):
        """d comes from the page, all text. Only the entries present are changed."""
        new_entries = {}
        for k, allowed_values in (("priority", PRIORITIES), ("seed", SEED), ("language", LANGUAGES)):
            if k in d:
                if d[k] not in allowed_values:
                    raise ConfigError("unknown mode")
                new_entries[k] = d[k]
        for k in ("keep_rare", "automatic", "alerts", "check_port"):
            if k in d:
                if d[k] not in ("yes", "no"):
                    raise ConfigError("unknown value")
                new_entries[k] = d[k] == "yes"
        if "goal" in d:
            text = d["goal"].strip().replace(",", ".")
            if not re.fullmatch(r"\d{1,3}(\.\d{1,2})?", text) or not 0 < float(text) <= MAX_GOAL:
                raise ConfigError(f"the target must be a number between 0.1 and {MAX_GOAL}")
            new_entries["goal"] = float(text)
        for k, (_, minimum, maximum) in NUMBERS.items():
            if k in d:
                text = d[k].strip()
                if not (text.isascii() and text.isdigit() and len(text) <= 6 and minimum <= int(text) <= maximum):
                    raise ConfigError(f"enter a whole number between {minimum} and {maximum}")
                new_entries[k] = int(text)
        if new_entries.get("reading_hours", 6) not in (3, 6, 12):
            raise ConfigError("checks can run every 3, 6 or 12 hours")
        before = self.preferences()
        self.store.set_note("preferences", json.dumps({**before, **new_entries}))
        self._recount_if_needed(before)

    def _recount_if_needed(self, before):
        """If the meaning of rare changes, the catalog is counted again a little at a time."""
        if before["rare_up_to"] != self.preferences()["rare_up_to"]:
            self.store.write("UPDATE catalog SET read_at=0")

    def reset_preferences(self):
        before = self.preferences()
        self.store.set_note("preferences", json.dumps({"language": before["language"]}))
        self._recount_if_needed(before)

    # ---------- sources turned on ----------
    def _yours(self):
        return {f["slug"]: f for f in self.store.rows("SELECT * FROM sources")}

    def approved(self, defaults, blocked):
        yours = self._yours()
        if self.topics():
            defaults = frozenset()  # whoever chose the topics wants only those
        turned_on = {s for s, f in yours.items() if f["enabled"]}
        turned_off = {s for s, f in yours.items() if f["enabled"] == 0}
        return frozenset((defaults | turned_on) - turned_off - blocked)

    def curated(self, blocked):
        """The lists to read only for the archives chosen by hand, if the mode asks for them. A source turned off stays off."""
        if self.preferences()["priority"] not in WITH_CURATED:
            return frozenset()
        off = {s for s, f in self._yours().items() if f["enabled"] == 0}
        return frozenset(c["from"] for h, c in CURATED.items() if self.is_curated(h)) - off - blocked

    def is_curated(self, hash_):
        """Whether it was chosen by hand, and is about the topics of the user."""
        chosen = set(self.topics())
        return hash_ in CURATED and (not chosen or bool(chosen & set(CURATED[hash_]["topics"])))

    def topics(self):
        """The topics chosen on the page. Empty: Lastcopy starts with the sources in lastcopy.conf."""
        return (self.store.note("topics") or "").split()

    def choose_topics(self, chosen, conf):
        if chosen != [BY_HAND] and not set(chosen) <= set(topics.RULES):
            raise ConfigError("unknown topic")
        # Only what the previous topics turned on goes off: what was turned on or off by hand stays.
        # Before 0.8.0 there was no such list: if there were topics, everything is taken as theirs.
        by_topics = json.loads(self.store.note("by_topics") or "null")
        if by_topics is None and self.topics():
            self.store.write("UPDATE sources SET enabled=NULL")
        self.store.write_each("UPDATE sources SET enabled=NULL WHERE slug=? AND enabled=1", [(s,) for s in by_topics or []])
        self.store.set_note("by_topics", "[]")
        self.store.set_note("topics", " ".join(chosen))
        for f in self.listing(conf):  # those never counted go first in the queue of update_catalog
            if set(chosen) & set(f["topics"]):
                self.store.write("UPDATE catalog SET read_at=-1 WHERE slug=? AND read_at=0", f["id"])
        self.follow_topics(conf)

    def follow_topics(self, conf):
        """Turns on the sources of the chosen topics, also those that arrive later. What you turned on or off by hand stays."""
        chosen = set(self.topics())
        if not chosen:
            return
        decided = {s: f["enabled"] for s, f in self._yours().items() if f["enabled"] is not None}
        room = {site.prefix: self._room(site) for site in sites.SITES if site.max_by_topic}
        for f in sorted(self.listing(conf), key=lambda f: -(f["rare"] or 0)):
            if f["id"] in decided or f["blocked"] or f["sensitive"] or not chosen & set(f["topics"]):
                continue
            site = sites.of(f["id"])
            if site and site.max_by_topic:
                if room[site.prefix] <= 0 or not f["rare"] or f["torrent"] > site.max_torrents_by_topic:
                    continue
                room[site.prefix] -= 1
            self._change(f["id"], "enabled", 1)
            if (by_topics := json.loads(self.store.note("by_topics") or "null")) is not None:
                self.store.set_note("by_topics", json.dumps([*by_topics, f["id"]]))

    def _room(self, site):
        """How many more sources of this site a topic can turn on."""
        return site.max_by_topic - sum(bool(f["enabled"]) and s.startswith(site.prefix) for s, f in self._yours().items())

    def priority_by_source(self):
        return {s: f["priority"] for s, f in self._yours().items() if f["priority"]}

    def names(self):
        return {s: f["name"] for s, f in self._yours().items() if f["name"]}

    def rename(self, slug, name):
        name = re.sub(r"\s+", " ", name).strip()
        if not self.exists(slug) or len(name) > 80:
            raise ConfigError("the name can have at most 80 characters")
        self._change(slug, "name", name or None)  # empty: the previous one comes back

    def _change(self, slug, field, value):
        self.store.write("INSERT OR IGNORE INTO sources(slug) VALUES(?)", slug)
        self.store.write(f"UPDATE sources SET {field}=? WHERE slug=?", value, slug)

    def exists(self, slug):
        table = "catalog" if slug.startswith(PREFIX) or sites.of(slug) else "collections"
        # SciOp can list a torrent without describing its dataset: the page shows it, so it counts.
        return bool(self.store.one(f"SELECT slug FROM {table} WHERE slug=?", slug)
                    or self.store.one("SELECT hash FROM torrent WHERE collection=? LIMIT 1", slug))

    def enable(self, slug, enabled, blocked):
        if not self.exists(slug):
            raise ConfigError("unknown source")
        if enabled and sites.never(slug, self._title(slug)):
            raise ConfigError("Common Voice is always left out")
        if enabled and slug in blocked:
            raise ConfigError("this source is forbidden in lastcopy.conf")
        self._change(slug, "enabled", int(enabled))

    def _title(self, slug):
        r = self.store.one("SELECT title FROM catalog WHERE slug=? UNION ALL SELECT title FROM collections WHERE slug=?", slug, slug)
        return r["title"] if r else ""

    def set_priority(self, slug, priority):
        if not self.exists(slug) or priority not in ("", *PRIORITIES):
            raise ConfigError("unknown source or mode")
        self._change(slug, "priority", priority or None)

    @staticmethod
    def _site(slug):
        site = sites.of(slug)
        return site.name if site else "Academic Torrents" if slug.startswith(PREFIX) else "SciOp"

    @staticmethod
    def _address(slug):
        site = sites.of(slug)
        if site:
            return site.address(slug.removeprefix(site.prefix))
        name = urllib.parse.quote(slug.removeprefix(PREFIX), safe="")
        return f"https://academictorrents.com/collection/{name}" if slug.startswith(PREFIX) else f"https://sciop.net/datasets/{name}"

    def recognize(self, link):
        """A pasted link -> slug. Accepts only the two sites that can be read this way."""
        m = LINK.fullmatch(link.strip())
        if not m:
            raise ConfigError("paste the link of an Academic Torrents collection or a SciOp dataset")
        return (PREFIX if m[1].startswith("academic") else "") + m[2]

    def discover(self, slug, now):
        """Reads from the site a collection that is not in the catalog yet. Call it without holding the lock."""
        if self.exists(slug):
            return
        if not slug.startswith(PREFIX):
            raise ConfigError("SciOp does not have this dataset, or it is new: try again after the next check")
        try:
            entries = academic.fetch_collection(slug)
        except academic.AcademicError as e:
            raise ConfigError("Academic Torrents does not have this collection or is not responding") from e
        self._record(slug, academic.title(slug), "", entries, now)

    # ---------- catalog ----------
    def _record(self, slug, title, description, entries, now):
        up_to = self.preferences()["rare_up_to"]
        rare = [v["size"] for v in entries if v["seeders"] and v["seeders"] <= up_to]
        self.store.write("INSERT INTO catalog VALUES(?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET "
                         "torrent=excluded.torrent, rare=excluded.rare, rare_size=excluded.rare_size, read_at=excluded.read_at",
                         slug, title, description, len(entries), len(rare), sum(rare), now)

    def _needed(self, conf):
        """A function: whether a row of the catalog has to be counted. Sites read only if used: what is on, and while
        a topic still has room, those never counted."""
        looking = {site.prefix for site in sites.SITES if site.only_if_used and self._followed(site) and self._room(site) > 0}

        def needed(row):
            site = sites.of(row["slug"])
            return (not site or not site.only_if_used or row["slug"] in conf.approved
                    or site.prefix in looking and row["torrent"] is None and row["slug"] not in conf.blocked)
        return needed

    def _followed(self, site):
        """Whether a chosen topic is about this site."""
        return bool(set(self.topics()) & set(topics.of(site.name)))

    def _names_needed(self, site, conf):
        """The names of a site read only if used are read once, or there would be nothing to turn on."""
        return (not site.only_if_used or self._followed(site) or any(s.startswith(site.prefix) for s in conf.approved)
                or not self.store.one("SELECT slug FROM catalog WHERE slug LIKE ? LIMIT 1", site.prefix + "%"))

    def update_catalog(self, now, conf):
        """One request per tick: the list every week, then the numbers of one collection at a time."""
        try:
            if now - float(self.store.note("catalog_read_at", 0)) > CATALOG_EVERY:
                for c in academic.catalog():
                    self.store.write("INSERT INTO catalog(slug,title,description,torrent,read_at) VALUES(?,?,?,?,0) "
                                     "ON CONFLICT(slug) DO UPDATE SET title=excluded.title, description=excluded.description",
                                     c["slug"], c["title"], c["description"], c["torrent"])
                self.store.set_note("catalog_read_at", now)
                return
            for site in sites.SITES:
                key = "catalog_read_at:" + site.prefix
                if now - float(self.store.note(key, 0)) > CATALOG_EVERY and self._names_needed(site, conf):
                    self.store.set_note(key, now - CATALOG_EVERY + 3600)  # if it does not answer, try again in an hour
                    for group, title, description in site.groups(self.store, now):
                        self.store.write("INSERT INTO catalog(slug,title,description,read_at) VALUES(?,?,?,0) "
                                         "ON CONFLICT(slug) DO UPDATE SET title=excluded.title, description=excluded.description",
                                         site.prefix + group, title, description)
                    self.store.set_note(key, now)
                    return
            oldest = next(filter(self._needed(conf), self.store.rows("SELECT * FROM catalog WHERE read_at<? ORDER BY read_at", now - CATALOG_EVERY)), None)
            if oldest:
                # Marked before trying: if one cannot be read, it does not block the others until the following week.
                self.store.write("UPDATE catalog SET read_at=? WHERE slug=?", now, oldest["slug"])
                self._record(oldest["slug"], oldest["title"], oldest["description"],
                             self.fetch_collection(oldest["slug"], now), now)
        except academic.AcademicError as e:
            log.warning("catalog: %s", e)
            if str(e).startswith("catalog"):
                self.store.set_note("catalog_read_at", max(float(self.store.note("catalog_read_at", 0)), now - CATALOG_EVERY + 3600))

    def fetch_collection(self, slug, now):
        site = sites.of(slug)
        return site.fetch_collection(self.store, slug, now) if site else academic.fetch_collection(slug)

    def listing(self, conf):
        """Everything that can be turned on, all sites together."""
        by_source, sciop, up_to = self.priority_by_source(), {}, self.preferences()["rare_up_to"]
        for t in self.store.current():
            if not t["collection"].startswith(PREFIX) and not sites.of(t["collection"]):
                f = sciop.setdefault(t["collection"], {"torrent": 0, "rare": 0, "rare_size": 0, "title": t["title"]})
                is_rare = bool(t["seeders"]) and t["seeders"] <= up_to
                f["torrent"] += 1
                f["rare"] += is_rare
                f["rare_size"] += t["size"] if is_rare else 0
        notes = {r["slug"]: r for r in self.store.rows("SELECT slug, description, tags FROM collections")}
        rows = [{"slug": s, **notes.get(s, {"description": "", "tags": ""}), **f} for s, f in sciop.items()] + self.store.rows("SELECT * FROM catalog")
        def topics_of(f):
            title = f["title"] or f["slug"]
            return topics.of(f"{title} {self._site(f['slug'])} {f.get('tags') or ''}", f["description"] or "")
        return [{"id": f["slug"], "topics": topics_of(f), "link": self._address(f["slug"]),
                 "sensitive": "sensitive-material" in (f.get("tags") or "").split(), "name": conf.names.get(f["slug"]) or f["title"] or f["slug"],
                 "title": f["title"] or f["slug"], "description": f["description"] or "",
                 "site": self._site(f["slug"]), "torrent": f["torrent"],
                 "rare": f["rare"], "rare_gb": None if f["rare_size"] is None else round(f["rare_size"] / GB, 1),
                 "enabled": f["slug"] in conf.approved, "blocked": f["slug"] in conf.blocked,
                 "priority": by_source.get(f["slug"], "")} for f in rows if not sites.never(f["slug"], f["title"])]
