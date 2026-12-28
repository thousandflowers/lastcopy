"""SQLite: storico delle letture, torrent, scelte."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS letture(id INTEGER PRIMARY KEY, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS voci(hash TEXT, lettura INTEGER, seeder INTEGER, attesa INTEGER,
  PRIMARY KEY(hash, lettura)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS torrent(hash TEXT PRIMARY KEY, corto TEXT, raccolta TEXT, nome TEXT,
  byte INTEGER, valido INTEGER, lettura INTEGER, leggibile TEXT);
CREATE TABLE IF NOT EXISTS raccolte(slug TEXT PRIMARY KEY, titolo TEXT, minaccia TEXT, fonte_online INTEGER);
CREATE TABLE IF NOT EXISTS scelte(hash TEXT PRIMARY KEY, stato TEXT NOT NULL, posto INTEGER, motivo TEXT,
  proposta REAL, dal REAL, completo REAL, fine REAL, mancano INTEGER, caricati INTEGER DEFAULT 0,
  fermo REAL DEFAULT 0, chiede_lascio INTEGER DEFAULT 0, avvisato INTEGER DEFAULT 0,
  si_lascio INTEGER DEFAULT 0, pausa INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS collegati(hash TEXT, ts INTEGER, peer INTEGER,
  PRIMARY KEY(hash, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fonti(slug TEXT PRIMARY KEY, accesa INTEGER, scelta TEXT, nome TEXT);
CREATE TABLE IF NOT EXISTS catalogo(slug TEXT PRIMARY KEY, titolo TEXT, descrizione TEXT, torrent INTEGER,
  rari INTEGER, rari_byte INTEGER, letto REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS elenchi(raccolta TEXT, hash TEXT, corto TEXT, nome TEXT, byte INTEGER,
  PRIMARY KEY(raccolta, hash)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS note(chiave TEXT PRIMARY KEY, valore TEXT);
"""


class Archivio:
    def __init__(self, percorso):
        self.db = sqlite3.connect(percorso, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Colonne arrivate dopo: un archivio vecchio le riceve qui, senza perdere niente.
        for tabella, colonna, tipo in (("scelte", "si_lascio", "INTEGER DEFAULT 0"), ("scelte", "pausa", "INTEGER DEFAULT 0"),
                                       ("scelte", "controllato", "REAL"), ("scelte", "in_controllo", "REAL"), ("scelte", "danni", "REAL"),
                                       ("torrent", "leggibile", "TEXT"), ("fonti", "nome", "TEXT"),
                                       ("raccolte", "descrizione", "TEXT"), ("raccolte", "etichette", "TEXT")):
            if colonna not in [c["name"] for c in self.righe(f"PRAGMA table_info({tabella})")]:
                self.scrivi(f"ALTER TABLE {tabella} ADD COLUMN {colonna} {tipo}")

    def righe(self, sql, *a):
        return [dict(r) for r in self.db.execute(sql, a)]

    def una(self, sql, *a):
        r = self.db.execute(sql, a).fetchone()
        return dict(r) if r else None

    def scrivi(self, sql, *a):
        with self.db:
            return self.db.execute(sql, a).rowcount

    def nota(self, chiave, default=None):
        r = self.una("SELECT valore FROM note WHERE chiave=?", chiave)
        return r["valore"] if r else default

    def annota(self, chiave, valore):
        self.scrivi("INSERT OR REPLACE INTO note VALUES(?,?)", chiave, str(valore))

    def ultima_lettura(self):
        return self.una("SELECT id, ts FROM letture ORDER BY id DESC LIMIT 1")

    def salva_lettura(self, ts, uploads, raccolte):
        with self.db:  # tutto o niente
            n = self.db.execute("INSERT INTO letture(ts) VALUES(?)", (ts,)).lastrowid
            self.db.executemany("INSERT OR IGNORE INTO voci VALUES(?,?,?,?)",
                                [(u["hash"], n, u["seeder"], u["attesa"]) for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO torrent VALUES(?,?,?,?,?,?,?,?)",
                                [(u["hash"], u["corto"], u["raccolta"], u["nome"], u["byte"], u["valido"], n,
                                  u.get("leggibile"))
                                 for u in uploads])
            self.db.executemany("INSERT OR REPLACE INTO raccolte(slug,titolo,minaccia,fonte_online,descrizione,etichette) "
                                "VALUES(?,?,?,?,?,?)",
                                [(r["slug"], r["titolo"], r["minaccia"], r["fonte_online"],
                                  r.get("descrizione", ""), r.get("etichette", "")) for r in raccolte])

    def salva_elenco(self, raccolta, voci):
        """Sostituisce l'elenco di una raccolta, tutto o niente."""
        with self.db:
            self.db.execute("DELETE FROM elenchi WHERE raccolta=?", (raccolta,))
            self.db.executemany("INSERT OR IGNORE INTO elenchi(raccolta,hash,corto,nome,byte) VALUES(?,?,?,?,?)",
                                [(raccolta, *v) for v in voci if v[3]])

    def storia(self, hash_, da):
        return self.righe("SELECT l.ts, v.seeder, v.attesa FROM voci v JOIN letture l ON l.id=v.lettura "
                          "WHERE v.hash=? AND l.ts>=? ORDER BY l.ts", hash_, da)

    def segna_collegati(self, ts, peer, tieni_da):
        """Quante persone erano collegate a ogni torrent in questo momento."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO collegati VALUES(?,?,?)",
                                [(h, int(ts), n) for h, n in peer.items()])
            self.db.execute("DELETE FROM collegati WHERE ts<?", (tieni_da,))

    def collegati_per_ora(self, hash_, da):
        """Il massimo visto in ogni ora: chi passa per poco non si perde nella media."""
        return self.righe("SELECT ts/3600*3600 ts, MAX(peer) peer FROM collegati WHERE hash=? AND ts>=? "
                          "GROUP BY ts/3600 ORDER BY ts/3600", hash_, da)

    def ultimo_seeder(self, hash_):
        """L'ultimo numero conosciuto, anche se vecchio."""
        v = self.una("SELECT seeder FROM voci WHERE hash=? AND seeder IS NOT NULL ORDER BY lettura DESC LIMIT 1", hash_)
        return v["seeder"] if v else 0

    def presenti(self):
        """I torrent validi nell'ultima lettura, con i numeri di adesso."""
        return self.righe("SELECT t.*, v.seeder, v.attesa, r.titolo, r.minaccia, r.fonte_online FROM torrent t "
                          "JOIN voci v ON v.hash=t.hash AND v.lettura=t.lettura "
                          "LEFT JOIN raccolte r ON r.slug=t.raccolta "
                          "WHERE t.valido AND t.lettura=(SELECT MAX(id) FROM letture)")

    def scelte(self, *stati):
        q = ",".join("?" * len(stati))
        return self.righe("SELECT s.*, t.nome, t.leggibile, t.corto, t.raccolta, t.byte, r.titolo FROM scelte s "
                          "JOIN torrent t ON t.hash=s.hash LEFT JOIN raccolte r ON r.slug=t.raccolta "
                          f"WHERE s.stato IN ({q}) ORDER BY s.posto, s.proposta", *stati)
