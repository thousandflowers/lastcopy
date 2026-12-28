"""SQLite: history of the readings, torrents, choices."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS entries(hash TEXT, reading INTEGER, seeders INTEGER, waiting INTEGER,
  PRIMARY KEY(hash, reading)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS torrent(hash TEXT PRIMARY KEY, short TEXT, collection TEXT, name TEXT,
  size INTEGER, valid INTEGER, reading INTEGER, label TEXT);
CREATE TABLE IF NOT EXISTS collections(slug TEXT PRIMARY KEY, title TEXT, threat TEXT, source_online INTEGER);
CREATE TABLE IF NOT EXISTS choices(hash TEXT PRIMARY KEY, state TEXT NOT NULL, position INTEGER, reason TEXT,
  proposed_at REAL, since REAL, completed REAL, ended REAL, missing INTEGER, uploaded INTEGER DEFAULT 0,
  stalled REAL DEFAULT 0, asks_release INTEGER DEFAULT 0, notified INTEGER DEFAULT 0,
  release_ok INTEGER DEFAULT 0, paused INTEGER DEFAULT 0);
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
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Columns added later: an old store receives them here, without losing anything.
        for table, column, kind in (("choices", "release_ok", "INTEGER DEFAULT 0"), ("choices", "paused", "INTEGER DEFAULT 0"),
                                    ("choices", "verified_at", "REAL"), ("choices", "verifying", "REAL"), ("choices", "damaged", "REAL"),
                                    ("torrent", "label", "TEXT"), ("sources", "name", "TEXT"),
                                    ("collections", "description", "TEXT"), ("collections", "tags", "TEXT")):
            if column not in [c["name"] for c in self.rows(f"PRAGMA table_info({table})")]:
                self.write(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    def rows(self, sql, *a):
        return [dict(r) for r in self.db.execute(sql, a)]

    def one(self, sql, *a):
        r = self.db.execute(sql, a).fetchone()
        return dict(r) if r else None

    def write(self, sql, *a):
        with self.db:
            return self.db.execute(sql, a).rowcount

    def note(self, key, default=None):
        r = self.one("SELECT value FROM notes WHERE key=?", key)
        return r["value"] if r else default

    def set_note(self, key, value):
        self.write("INSERT OR REPLACE INTO notes VALUES(?,?)", key, str(value))

    def last_reading(self):
        return self.one("SELECT id, ts FROM readings ORDER BY id DESC LIMIT 1")

    def save_reading(self, ts, uploads, collections):
        with self.db:  # all or nothing
            n = self.db.execute("INSERT INTO readings(ts) VALUES(?)", (ts,)).lastrowid
            self.db.executemany("INSERT OR IGNORE INTO entries VALUES(?,?,?,?)",
                                [(u["hash"], n, u["seeders"], u["waiting"]) for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO torrent VALUES(?,?,?,?,?,?,?,?)",
                                [(u["hash"], u["short"], u["collection"], u["name"], u["size"], u["valid"], n,
                                  u.get("label"))
                                 for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO collections(slug,title,threat,source_online,description,tags) "
                                "VALUES(?,?,?,?,?,?)",
                                [(r["slug"], r["title"], r["threat"], r["source_online"],
                                  r.get("description", ""), r.get("tags", "")) for r in collections])

    def save_listing(self, collection, entries):
        """Replaces the listing of a collection, all or nothing."""
        with self.db:
            self.db.execute("DELETE FROM listings WHERE collection=?", (collection,))
            self.db.executemany("INSERT OR IGNORE INTO listings(collection,hash,short,name,size) VALUES(?,?,?,?,?)",
                                [(collection, *v) for v in entries if v[3]])

    def history(self, hash_, since):
        return self.rows("SELECT l.ts, v.seeders, v.waiting FROM entries v JOIN readings l ON l.id=v.reading "
                         "WHERE v.hash=? AND l.ts>=? ORDER BY l.ts", hash_, since)

    def record_peers(self, ts, peer, keep_from):
        """How many people were connected to each torrent at this moment."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO connections VALUES(?,?,?)",
                                [(h, int(ts), n) for h, n in peer.items()])
            self.db.execute("DELETE FROM connections WHERE ts<?", (keep_from,))

    def peers_by_hour(self, hash_, since):
        """The highest number seen in each hour: whoever drops by briefly is not lost in an average."""
        return self.rows("SELECT ts/3600*3600 ts, MAX(peer) peer FROM connections WHERE hash=? AND ts>=? "
                         "GROUP BY ts/3600 ORDER BY ts/3600", hash_, since)

    def last_seeders(self, hash_):
        """The last known number, even if old."""
        v = self.one("SELECT seeders FROM entries WHERE hash=? AND seeders IS NOT NULL ORDER BY reading DESC LIMIT 1", hash_)
        return v["seeders"] if v else 0

    def current(self):
        """The valid torrents of the last reading, with the current numbers."""
        return self.rows("SELECT t.*, v.seeders, v.waiting, r.title, r.threat, r.source_online FROM torrent t "
                         "JOIN entries v ON v.hash=t.hash AND v.reading=t.reading "
                         "LEFT JOIN collections r ON r.slug=t.collection "
                         "WHERE t.valid AND t.reading=(SELECT MAX(id) FROM readings)")

    def choices(self, *states):
        q = ",".join("?" * len(states))
        return self.rows("SELECT s.*, t.name, t.label, t.short, t.collection, t.size, r.title FROM choices s "
                         "JOIN torrent t ON t.hash=s.hash LEFT JOIN collections r ON r.slug=t.collection "
                         f"WHERE s.state IN ({q}) ORDER BY s.position, s.proposed_at", *states)
