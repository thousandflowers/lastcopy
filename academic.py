"""Legge le collezioni di Academic Torrents: un CSV per collezione, con copie complete e persone in attesa."""
import csv
import http.client
import io
import re
import time
import urllib.parse
import urllib.request

PREFISSO = "academic/"  # distingue le sue collezioni dalle raccolte di SciOp
BYTE_MASSIMI = 5_000_000
COLONNE = {"NAME", "INFOHASH", "SIZEBYTES", "MIRRORS", "DOWNLOADERS"}


class AcademicErrore(Exception):
    pass


def _numero(testo):
    return int(testo) if testo and testo.isascii() and testo.isdigit() else None


def normalizza(riga, raccolta):
    """Una riga del CSV -> lo stesso dizionario di sciop.normalizza, oppure None se inservibile."""
    h, byte, nome = (riga["INFOHASH"] or "").lower(), _numero(riga["SIZEBYTES"]), (riga["NAME"] or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", h) or not byte or not nome:
        return None
    return {"hash": h, "corto": h, "raccolta": raccolta, "nome": nome, "leggibile": nome, "byte": byte,
            "seeder": _numero(riga["MIRRORS"]), "attesa": _numero(riga["DOWNLOADERS"]) or 0, "valido": True}


def leggi(approvate, base="https://academictorrents.com", pausa=2):
    """Solo le collezioni approvate. O tutte, o un errore: mai dati a metà."""
    voci, raccolte = [], []
    try:
        for raccolta in sorted(r for r in approvate if r.startswith(PREFISSO)):
            slug = raccolta.removeprefix(PREFISSO)
            r = urllib.request.Request(f"{base}/collection/{urllib.parse.quote(slug, safe='')}.csv",
                                       headers={"User-Agent": "custode/1.0"})
            with urllib.request.urlopen(r, timeout=60) as risposta:
                righe = csv.DictReader(io.StringIO(risposta.read(BYTE_MASSIMI).decode("utf-8", "replace")))
                if not COLONNE <= set(righe.fieldnames or ()):
                    raise AcademicErrore(f"{slug}: elenco in un formato che non conosco")
                voci += [v for v in (normalizza(x, raccolta) for x in righe) if v]
            raccolte.append({"slug": raccolta, "titolo": slug.replace("-", " ").capitalize(), "minaccia": "",
                             "fonte_online": None})
            time.sleep(pausa)
    except (OSError, http.client.HTTPException, csv.Error, ValueError, TypeError) as e:
        raise AcademicErrore(f"{type(e).__name__}: {e}") from e
    return voci, raccolte
