"""SQLite: history of the readings, torrents, choices."""
import sqlite3
import threading

import sites

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lists(source TEXT PRIMARY KEY, reading INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS entries(hash TEXT, reading INTEGER, seeders INTEGER, waiting INTEGER,
  PRIMARY KEY(hash, reading)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS torrent(hash TEXT PRIMARY KEY, short TEXT, collection TEXT, name TEXT,
  size INTEGER, valid INTEGER, reading INTEGER, label TEXT);
CREATE TABLE IF NOT EXISTS collections(slug TEXT PRIMARY KEY, title TEXT, description TEXT, tags TEXT);
CREATE TABLE IF NOT EXISTS choices(hash TEXT PRIMARY KEY, state TEXT NOT NULL, position INTEGER, reason TEXT,
  proposed_at REAL, since REAL, completed REAL, ended REAL, missing INTEGER, uploaded INTEGER DEFAULT 0,
  stalled REAL DEFAULT 0, asks_release INTEGER DEFAULT 0, notified INTEGER DEFAULT 0,
  release_ok INTEGER DEFAULT 0, paused INTEGER DEFAULT 0, verified_at REAL, verifying REAL, damaged REAL);
CREATE TABLE IF NOT EXISTS connections(hash TEXT, ts INTEGER, peer INTEGER,
  PRIMARY KEY(hash, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sources(slug TEXT PRIMARY KEY, enabled INTEGER, priority TEXT, name TEXT);
CREATE TABLE IF NOT EXISTS catalog(slug TEXT PRIMARY KEY, title TEXT, description TEXT, torrent INTEGER,
  rare INTEGER, rare_size INTEGER, read_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS listings(collection TEXT, hash TEXT, short TEXT, name TEXT, size INTEGER,
  PRIMARY KEY(collection, hash)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS notes(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path):
        # One at a time: a query that calls source() holds SQLite and waits for Python, while another
        # thread holds Python and waits for SQLite. Neither would ever finish.
        self.lock = threading.RLock()
        self._peers = {}  # what peers_by_hour answered, until the next record_peers
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.create_function("source", 1, sites.source, deterministic=True)
        with self.lock, self.db:  # a history from before each list had its own age: they were all read together
            self.db.execute("INSERT INTO lists SELECT DISTINCT source(collection), id, ts FROM torrent JOIN readings ON id=reading "
                            "WHERE id=(SELECT MAX(id) FROM readings) AND NOT EXISTS (SELECT 1 FROM lists)")

    def rows(self, sql, *a):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, a)]

    def one(self, sql, *a):
        with self.lock:
            r = self.db.execute(sql, a).fetchone()
        return dict(r) if r else None

    def write(self, sql, *a):
        with self.lock, self.db:
            return self.db.execute(sql, a).rowcount

    def write_each(self, sql, rows):
        """The same change for many, in one go: with 2000 archives one write each would keep the page waiting."""
        with self.lock, self.db:
            return self.db.executemany(sql, rows).rowcount

    def note(self, key, default=None):
        r = self.one("SELECT value FROM notes WHERE key=?", key)
        return r["value"] if r else default

    def set_note(self, key, value):
        self.write("INSERT OR REPLACE INTO notes VALUES(?,?)", key, str(value))

    def last_reading(self):
        return self.one("SELECT id, ts FROM readings ORDER BY id DESC LIMIT 1")

    def read_at(self):
        """{source: when it answered the last time}."""
        return {r["source"]: r["ts"] for r in self.rows("SELECT source, ts FROM lists")}

    def forget_future(self, limit):
        """What was written while the clock was ahead: it would count as recent until that day comes."""
        with self.lock, self.db:  # the numbers go too: SQLite gives the same id to the next reading
            self.db.execute("DELETE FROM entries WHERE reading IN (SELECT id FROM readings WHERE ts>?)", (limit,))
            self.db.execute("DELETE FROM readings WHERE ts>?", (limit,))
            self.db.execute("DELETE FROM lists WHERE ts>?", (limit,))
            self.db.execute("DELETE FROM notes WHERE (key LIKE 'retry:%' OR key LIKE 'quiet:%') AND CAST(value AS REAL)>?", (limit + 86400,))

    def save_reading(self, ts, uploads, collections, sources=()):
        """sources: the lists that answered. The others keep their numbers and their age."""
        with self.lock, self.db:  # all or nothing
            n = self.db.execute("INSERT INTO readings(ts) VALUES(?)", (ts,)).lastrowid
            self.db.executemany("INSERT OR REPLACE INTO lists VALUES(?,?,?)",
                                [(s, n, ts) for s in {*sources, *(sites.source(u["collection"]) for u in uploads)}])
            self.db.executemany("INSERT OR IGNORE INTO entries VALUES(?,?,?,?)",
                                [(u["hash"], n, u["seeders"], u["waiting"]) for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO torrent VALUES(?,?,?,?,?,?,?,?)",
                                [(u["hash"], u["short"], u["collection"], u["name"], u["size"], u["valid"], n,
                                  u.get("label"))
                                 for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO collections(slug,title,description,tags) VALUES(?,?,?,?)",
                                [(r["slug"], r["title"], r.get("description", ""), r.get("tags", "")) for r in collections])

    def save_listing(self, collection, entries):
        """Replaces the listing of a collection, all or nothing."""
        with self.lock, self.db:
            self.db.execute("DELETE FROM listings WHERE collection=?", (collection,))
            self.db.executemany("INSERT OR IGNORE INTO listings(collection,hash,short,name,size) VALUES(?,?,?,?,?)",
                                [(collection, *v) for v in entries if v[3]])

    def history(self, hash_, since):
        return self.rows("SELECT l.ts, v.seeders, v.waiting FROM entries v JOIN readings l ON l.id=v.reading "
                         "WHERE v.hash=? AND l.ts>=? ORDER BY l.ts", hash_, since)

    def record_peers(self, ts, peer, keep_from):
        """How many people were connected to each torrent at this moment."""
        with self.lock, self.db:
            self._peers.clear()
            self.db.executemany("INSERT OR REPLACE INTO connections VALUES(?,?,?)",
                                [(h, int(ts), n) for h, n in peer.items()])
            self.db.execute("DELETE FROM connections WHERE ts<?", (keep_from,))

    def peers_by_hour(self, hash_, since):
        """[[hour, people]], the highest number seen in each hour: whoever drops by briefly is not lost in an average."""
        hour = since // 3600
        with self.lock:  # remembered: the page asks every few seconds, for every archive
            if self._peers.get(hash_, (None,))[0] != hour:
                self._peers[hash_] = hour, [[r["ts"], r["peer"]] for r in self._peers_by_hour(hash_, since)]
            return self._peers[hash_][1]

    def _peers_by_hour(self, hash_, since):
        return self.rows("SELECT ts/3600*3600 ts, MAX(peer) peer FROM connections WHERE hash=? AND ts>=? "
                         "GROUP BY ts/3600 ORDER BY ts/3600", hash_, since)

    def last_seeders(self, hash_):
        """The last known number, even if old."""
        v = self.one("SELECT seeders FROM entries WHERE hash=? AND seeders IS NOT NULL ORDER BY reading DESC LIMIT 1", hash_)
        return v["seeders"] if v else 0

    def current(self, hash_=None):
        """The valid torrents of the last reading of each list, with their numbers and the time they were read."""
        return self.rows("SELECT t.*, v.seeders, v.waiting, r.title, l.ts read_at FROM torrent t "
                         "JOIN lists l ON l.source=source(t.collection) AND l.reading=t.reading "
                         "JOIN entries v ON v.hash=t.hash AND v.reading=t.reading "
                         "LEFT JOIN collections r ON r.slug=t.collection "
                         "WHERE t.valid AND (? IS NULL OR t.hash=?)", hash_, hash_)

    def choices(self, *states):
        q = ",".join("?" * len(states))
        return self.rows("SELECT s.*, t.name, t.label, t.short, t.collection, t.size, r.title FROM choices s "
                         "JOIN torrent t ON t.hash=s.hash LEFT JOIN collections r ON r.slug=t.collection "
                         f"WHERE s.state IN ({q}) ORDER BY s.position, s.proposed_at", *states)
