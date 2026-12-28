"""Legge le collezioni di Academic Torrents: un CSV per collezione, con copie complete e persone in attesa."""
import csv
import html
import http.client
import io
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from config import VERSIONE

BASE = "https://academictorrents.com"
PREFISSO = "academic/"  # distingue le sue collezioni dalle raccolte di SciOp
BYTE_MASSIMI = 5_000_000
COLONNE = {"NAME", "INFOHASH", "SIZEBYTES", "MIRRORS", "DOWNLOADERS"}


log = logging.getLogger("custode")


class AcademicErrore(Exception):
    pass


class Sparita(AcademicErrore):
    """La collezione non esiste."""


def _numero(testo):
    return int(testo) if testo and testo.isascii() and testo.isdigit() else None


def normalizza(riga, raccolta):
    """Una riga del CSV -> lo stesso dizionario di sciop.normalizza, oppure None se inservibile."""
    h, byte, nome = (riga["INFOHASH"] or "").lower(), _numero(riga["SIZEBYTES"]), (riga["NAME"] or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", h) or not byte or not nome:
        return None
    return {"hash": h, "corto": h, "raccolta": raccolta, "nome": nome, "leggibile": nome, "byte": byte,
            "seeder": _numero(riga["MIRRORS"]), "attesa": _numero(riga["DOWNLOADERS"]) or 0, "valido": True}


def titolo(raccolta):
    return raccolta.removeprefix(PREFISSO).replace("-", " ").capitalize()


def _prendi(url):
    r = urllib.request.Request(url, headers={"User-Agent": f"custode/{VERSIONE}"})
    with urllib.request.urlopen(r, timeout=60) as risposta:
        return risposta.read(BYTE_MASSIMI).decode("utf-8", "replace")


def collezione(raccolta, base=BASE):
    """Tutti i torrent di una collezione. O completa, o un errore."""
    slug = raccolta.removeprefix(PREFISSO)
    try:
        righe = csv.DictReader(io.StringIO(_prendi(f"{base}/collection/{urllib.parse.quote(slug, safe='')}.csv")))
        if not COLONNE <= set(righe.fieldnames or ()):
            raise AcademicErrore(f"{slug}: elenco in un formato che non conosco")
        return [v for v in (normalizza(x, raccolta) for x in righe) if v]
    except urllib.error.HTTPError as e:
        raise (Sparita if e.code == 404 else AcademicErrore)(f"{slug}: errore {e.code}") from e
    except (OSError, http.client.HTTPException, csv.Error, ValueError, TypeError) as e:
        raise AcademicErrore(f"{slug}: {type(e).__name__}") from e


def catalogo(base=BASE):
    """Le collezioni pubbliche, dalla pagina che le elenca."""
    try:
        pagina = _prendi(f"{base}/collections.php")
    except (OSError, http.client.HTTPException) as e:
        raise AcademicErrore(f"catalogo: {type(e).__name__}") from e
    pulito = lambda x: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()
    trovate = {}
    for riga in re.findall(r"(?s)<tr>(.*?)</tr>", pagina):
        m = re.search(r'href="/collection/([^"/?]+)"><b>(.*?)</b>', riga)
        if m:
            d = re.search(r'(?s)class="coll-descr">(.*?)</div>', riga)
            celle = [pulito(c) for c in re.findall(r"(?s)<td.*?</td>", riga)]
            slug = PREFISSO + urllib.parse.unquote(m[1])
            trovate[slug] = {"slug": slug, "titolo": pulito(m[2]), "descrizione": pulito(d[1])[:300] if d else "",
                             "torrent": next((_numero(c) for c in celle if _numero(c) is not None), None)}
    if not trovate:
        raise AcademicErrore("catalogo: pagina in un formato che non conosco")
    return list(trovate.values())


def leggi(approvate, base=BASE, pausa=2):
    """Solo le collezioni approvate. O tutte, o un errore: mai dati a metà. Una collezione cancellata si salta."""
    voci, raccolte = [], []
    for raccolta in sorted(r for r in approvate if r.startswith(PREFISSO)):
        try:
            voci += collezione(raccolta, base)
        except Sparita as e:
            log.warning("saltata, non esiste più: %s", e)
            continue
        raccolte.append({"slug": raccolta, "titolo": titolo(raccolta), "minaccia": "", "fonte_online": None})
        time.sleep(pausa)
    return voci, raccolte
