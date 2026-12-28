"""Le fonti accese dalla pagina, il catalogo in cui cercarle e le modalità di scelta e condivisione."""
import json
import logging
import math
import re
import urllib.parse

import academic
import argomenti
import siti
from academic import PREFISSO
from config import GB, ConfigErrata
from lingue import LINGUE

SCELTE = ("rari", "richiesti", "numerosi", "convenienti")
SEED = ("servono", "sempre", "obiettivo")
# Numeri interi: valore di partenza (None = quello di custode.conf), minimo, massimo.
NUMERI = {"upload_giorno": (None, 10, 100_000), "upload_notte": (None, 10, 100_000), "notte_da": (None, 0, 23),
          "notte_a": (None, 0, 24), "download": (0, 0, 100_000), "peer_massimi": (None, 5, 500),
          "raro_fino_a": (3, 1, 10), "altre_copie": (5, 3, 50), "giorni_sicuro": (7, 1, 30),
          "custodia_minima": (14, 0, 365), "fermo_massimo": (7, 1, 90), "ore_lettura": (6, 3, 12),
          "ricontrollo": (30, 0, 365)}
DI_CONF = ("upload_giorno", "upload_notte", "notte_da", "notte_a", "peer_massimi")
PARTENZA = {"scelta": "rari", "seed": "servono", "obiettivo": 2.0, "tieni_rari": True, "automatico": None, "controlla_porta": None,
            "avvisi": True, "lingua": "it", **{k: v[0] for k, v in NUMERI.items()}}
OBIETTIVO_MASSIMO = 100
CATALOGO_OGNI = 7 * 86400
LINK = re.compile(r"(?:https?://)?(?:www\.)?(academictorrents\.com/collection|sciop\.net/datasets)/([\w.&-]{1,150}?)"
                  r"(?:\.(?:csv|xml))?/?(?:[?#].*)?", re.ASCII)
log = logging.getLogger("custode")


def _costo(t):
    """Quanto spazio costa salvarlo, rispetto a quanto serve: meno copie e più persone in attesa lo fanno scendere.
    Sotto 1 GB il peso non conta: altrimenti file minuscoli passerebbero sempre davanti."""
    return max(t["byte"], GB) * t["seeder"] / (1 + t["attesa"])


def ordina(torrent, scelta, sorte=lambda hash_: 0):
    """Ordina i candidati di una modalità. Sono già solo quelli rari.
    È un sorteggio pesato: chi conviene di più esce prima più spesso, ma ogni Custode ha la sua sorte (da 0 a 1),
    così tanti Custode non prendono tutti lo stesso archivio. A sorte 0 resta l'ordine esatto."""
    def caso(t, costo):
        return -math.log(1 - sorte(t["hash"])) * costo
    chiavi = {"rari": lambda t: (t["seeder"] != 1, caso(t, 1 / (1 + t["attesa"])), -t["attesa"], t["seeder"], t["byte"], t["hash"]),
              "richiesti": lambda t: (caso(t, 1 / (1 + t["attesa"])), -t["attesa"], t["seeder"], t["byte"], t["hash"]),
              "numerosi": lambda t: (caso(t, t["byte"]), t["byte"], t["seeder"], t["hash"]),
              "convenienti": lambda t: (caso(t, _costo(t)), _costo(t), t["seeder"], t["hash"])}
    return sorted(torrent, key=chiavi[scelta])


class Fonti:
    def __init__(self, archivio):
        self.a = archivio

    # ---------- modalità ----------
    def preferenze(self):
        return {**PARTENZA, **json.loads(self.a.nota("preferenze") or "{}")}

    def salva_preferenze(self, d):
        """d arriva dalla pagina, tutto testo. Cambia solo le voci presenti."""
        nuove = {}
        for k, ammesse in (("scelta", SCELTE), ("seed", SEED), ("lingua", LINGUE)):
            if k in d:
                if d[k] not in ammesse:
                    raise ConfigErrata("modalità sconosciuta")
                nuove[k] = d[k]
        for k in ("tieni_rari", "automatico", "avvisi", "controlla_porta"):
            if k in d:
                if d[k] not in ("si", "no"):
                    raise ConfigErrata("valore sconosciuto")
                nuove[k] = d[k] == "si"
        if "obiettivo" in d:
            testo = d["obiettivo"].strip().replace(",", ".")
            if not re.fullmatch(r"\d{1,3}(\.\d{1,2})?", testo) or not 0 < float(testo) <= OBIETTIVO_MASSIMO:
                raise ConfigErrata(f"l'obiettivo deve essere un numero tra 0,1 e {OBIETTIVO_MASSIMO}")
            nuove["obiettivo"] = float(testo)
        for k, (_, minimo, massimo) in NUMERI.items():
            if k in d:
                testo = d[k].strip()
                if not (testo.isascii() and testo.isdigit() and len(testo) <= 6 and minimo <= int(testo) <= massimo):
                    raise ConfigErrata(f"scrivi un numero intero tra {minimo} e {massimo}")
                nuove[k] = int(testo)
        if nuove.get("ore_lettura", 6) not in (3, 6, 12):
            raise ConfigErrata("si può leggere ogni 3, 6 o 12 ore")
        prima = self.preferenze()
        self.a.annota("preferenze", json.dumps({**prima, **nuove}))
        self._riconta_se_serve(prima)

    def _riconta_se_serve(self, prima):
        """Se cambia cosa vuol dire raro, il catalogo si riconta un po' alla volta."""
        if prima["raro_fino_a"] != self.preferenze()["raro_fino_a"]:
            self.a.scrivi("UPDATE catalogo SET letto=0")

    def torna_alla_partenza(self):
        prima = self.preferenze()
        self.a.annota("preferenze", json.dumps({"lingua": prima["lingua"]}))
        self._riconta_se_serve(prima)

    # ---------- fonti accese ----------
    def _tue(self):
        return {f["slug"]: f for f in self.a.righe("SELECT * FROM fonti")}

    def approvate(self, partenza, vietate):
        tue = self._tue()
        accese = {s for s, f in tue.items() if f["accesa"]}
        spente = {s for s, f in tue.items() if f["accesa"] == 0}
        return frozenset((partenza | accese) - spente - vietate)

    def scelte_per_fonte(self):
        return {s: f["scelta"] for s, f in self._tue().items() if f["scelta"]}

    def nomi(self):
        return {s: f["nome"] for s, f in self._tue().items() if f["nome"]}

    def rinomina(self, slug, nome):
        nome = re.sub(r"\s+", " ", nome).strip()
        if not self.esiste(slug) or len(nome) > 80:
            raise ConfigErrata("il nome può avere al massimo 80 lettere")
        self._cambia(slug, "nome", nome or None)  # vuoto: torna quello di prima

    def _cambia(self, slug, campo, valore):
        self.a.scrivi("INSERT OR IGNORE INTO fonti(slug) VALUES(?)", slug)
        self.a.scrivi(f"UPDATE fonti SET {campo}=? WHERE slug=?", valore, slug)

    def esiste(self, slug):
        tabella = "catalogo" if slug.startswith(PREFISSO) or siti.di(slug) else "raccolte"
        return bool(self.a.una(f"SELECT slug FROM {tabella} WHERE slug=?", slug))

    def accendi(self, slug, accesa, vietate):
        if not self.esiste(slug):
            raise ConfigErrata("fonte sconosciuta")
        if accesa and slug in vietate:
            raise ConfigErrata("questa fonte è vietata in custode.conf")
        self._cambia(slug, "accesa", int(accesa))

    def scegli(self, slug, scelta):
        if not self.esiste(slug) or scelta not in ("", *SCELTE):
            raise ConfigErrata("fonte o modalità sconosciuta")
        self._cambia(slug, "scelta", scelta or None)

    @staticmethod
    def _sito(slug):
        sito = siti.di(slug)
        return sito.nome if sito else "Academic Torrents" if slug.startswith(PREFISSO) else "SciOp"

    @staticmethod
    def _indirizzo(slug):
        sito = siti.di(slug)
        if sito:
            return sito.indirizzo(slug.removeprefix(sito.prefisso))
        nome = urllib.parse.quote(slug.removeprefix(PREFISSO), safe="")
        return f"https://academictorrents.com/collection/{nome}" if slug.startswith(PREFISSO) else f"https://sciop.net/datasets/{nome}"

    def riconosci(self, link):
        """Un link incollato -> slug. Accetta solo i due siti che custode sa leggere."""
        m = LINK.fullmatch(link.strip())
        if not m:
            raise ConfigErrata("incolla il link di una collezione di Academic Torrents o di un dataset di SciOp")
        return (PREFISSO if m[1].startswith("academic") else "") + m[2]

    def scopri(self, slug, ora):
        """Legge dal sito una collezione che non è ancora nel catalogo. Va chiamata senza tenere il blocco."""
        if self.esiste(slug):
            return
        if not slug.startswith(PREFISSO):
            raise ConfigErrata("SciOp non ha questo dataset, oppure è nuovo: riprova dopo la prossima lettura")
        try:
            voci = academic.collezione(slug)
        except academic.AcademicErrore as e:
            raise ConfigErrata("Academic Torrents non ha questa collezione o non risponde") from e
        self._segna(slug, academic.titolo(slug), "", voci, ora)

    # ---------- catalogo ----------
    def _segna(self, slug, titolo, descrizione, voci, ora):
        fino_a = self.preferenze()["raro_fino_a"]
        rari = [v["byte"] for v in voci if v["seeder"] and v["seeder"] <= fino_a]
        self.a.scrivi("INSERT INTO catalogo VALUES(?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET "
                      "torrent=excluded.torrent, rari=excluded.rari, rari_byte=excluded.rari_byte, letto=excluded.letto",
                      slug, titolo, descrizione, len(voci), len(rari), sum(rari), ora)

    def aggiorna_catalogo(self, ora):
        """Una richiesta per giro: l'elenco ogni settimana, poi i numeri di una collezione alla volta."""
        try:
            if ora - float(self.a.nota("catalogo_letto", 0)) > CATALOGO_OGNI:
                for c in academic.catalogo():
                    self.a.scrivi("INSERT INTO catalogo(slug,titolo,descrizione,torrent,letto) VALUES(?,?,?,?,0) "
                                  "ON CONFLICT(slug) DO UPDATE SET titolo=excluded.titolo, descrizione=excluded.descrizione",
                                  c["slug"], c["titolo"], c["descrizione"], c["torrent"])
                self.a.annota("catalogo_letto", ora)
                return
            for sito in siti.SITI:
                chiave = "catalogo_letto:" + sito.prefisso
                if ora - float(self.a.nota(chiave, 0)) > CATALOGO_OGNI:
                    self.a.annota(chiave, ora - CATALOGO_OGNI + 3600)  # se non risponde, riprovo tra un'ora
                    for gruppo, titolo, descrizione in sito.gruppi():
                        self.a.scrivi("INSERT INTO catalogo(slug,titolo,descrizione,letto) VALUES(?,?,?,0) "
                                      "ON CONFLICT(slug) DO UPDATE SET titolo=excluded.titolo, descrizione=excluded.descrizione",
                                      sito.prefisso + gruppo, titolo, descrizione)
                    self.a.annota(chiave, ora)
                    return
            vecchia = self.a.una("SELECT * FROM catalogo WHERE letto<? ORDER BY letto LIMIT 1", ora - CATALOGO_OGNI)
            if vecchia:
                # Segnata prima di provare: se una non si legge, non blocca le altre fino alla settimana dopo.
                self.a.scrivi("UPDATE catalogo SET letto=? WHERE slug=?", ora, vecchia["slug"])
                self._segna(vecchia["slug"], vecchia["titolo"], vecchia["descrizione"],
                            self._collezione(vecchia["slug"], ora), ora)
        except academic.AcademicErrore as e:
            log.warning("catalogo: %s", e)
            if str(e).startswith("catalogo"):
                self.a.annota("catalogo_letto", max(float(self.a.nota("catalogo_letto", 0)), ora - CATALOGO_OGNI + 3600))

    def _collezione(self, slug, ora):
        sito = siti.di(slug)
        return sito.collezione(self.a, slug, ora) if sito else academic.collezione(slug)

    def elenco(self, conf):
        """Tutto ciò che si può accendere, SciOp e Academic Torrents insieme."""
        per_fonte, sciop, fino_a = self.scelte_per_fonte(), {}, self.preferenze()["raro_fino_a"]
        for t in self.a.presenti():
            if not t["raccolta"].startswith(PREFISSO) and not siti.di(t["raccolta"]):
                f = sciop.setdefault(t["raccolta"], {"torrent": 0, "rari": 0, "rari_byte": 0, "titolo": t["titolo"]})
                raro = bool(t["seeder"]) and t["seeder"] <= fino_a
                f["torrent"] += 1
                f["rari"] += raro
                f["rari_byte"] += t["byte"] if raro else 0
        note = {r["slug"]: r for r in self.a.righe("SELECT slug, descrizione, etichette FROM raccolte")}
        righe = [{"slug": s, **note.get(s, {"descrizione": "", "etichette": ""}), **f} for s, f in sciop.items()] + self.a.righe("SELECT * FROM catalogo")
        def parla(f):
            titolo = f["titolo"] or f["slug"]
            return argomenti.di(f"{titolo} {self._sito(f['slug'])} {f.get('etichette') or ''}", f["descrizione"] or "")
        return [{"id": f["slug"], "argomenti": parla(f), "link": self._indirizzo(f["slug"]),
                 "sensibile": "sensitive-material" in (f.get("etichette") or "").split(), "nome": conf.nomi.get(f["slug"]) or f["titolo"] or f["slug"],
                 "titolo": f["titolo"] or f["slug"], "descrizione": f["descrizione"] or "",
                 "da": self._sito(f["slug"]), "torrent": f["torrent"],
                 "rari": f["rari"], "rari_gb": None if f["rari_byte"] is None else round(f["rari_byte"] / GB, 1),
                 "accesa": f["slug"] in conf.approvate, "vietata": f["slug"] in conf.vietate,
                 "scelta": per_fonte.get(f["slug"], "")} for f in righe]
