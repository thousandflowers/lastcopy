"""Legge l'API pubblica di SciOp. O una lettura completa, o un errore: mai dati a metà."""
import http.client
import json
import re
import time
import urllib.request
from config import VERSIONE

PER_PAGINA = 100
PAGINE_MASSIME = 200
BYTE_MASSIMI = 30_000_000


class SciopErrore(Exception):
    pass


def _pagina(base, cosa, n):
    r = urllib.request.Request(f"{base}/api/v1/{cosa}/?page={n}&size={PER_PAGINA}",
                               headers={"User-Agent": f"custode/{VERSIONE}", "Accept": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as risposta:
        return json.loads(risposta.read(BYTE_MASSIMI))


def _tutte(base, cosa, pausa):
    voci, n, pagine = [], 1, 1
    while n <= pagine:
        d = _pagina(base, cosa, n)
        voci += d["items"]
        pagine, totale = min(int(d["pages"]), PAGINE_MASSIME), int(d["total"])
        n += 1
        time.sleep(pausa)
    # Un upload aggiunto durante la lettura sposta le pagine: tollero il 2%.
    if not totale or len(voci) < totale * 0.98:
        raise SciopErrore(f"{cosa}: lette {len(voci)} voci su {totale}")
    return voci


def senza_segni(testo):
    """Le descrizioni sono scritte in Markdown: tengo solo le parole."""
    testo = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", str(testo or ""))
    return " ".join(re.sub(r"(?m)^\s*(?:#+|>|[-*])\s+|\*\*|`|<[^>]+>", "", testo).split())


def _intero(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def leggibile(file, parti):
    """fu_jennings_ver01 -> Jennings. Se SciOp ha un titolo più lungo del nome del file, vince quello."""
    parte = parti[0] if isinstance(parti, list) and parti and isinstance(parti[0], str) else ""
    nudo = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if parte.count("-") >= 2 and nudo(parte) != nudo(file):
        return parte.replace("-", " ").capitalize()
    base = re.sub(r"[-_]ver\d+.*$", "", file)
    if re.match(r"ex\d+", base):
        return base.upper()
    pezzi = re.split(r"[-_]", base)
    return (pezzi[-1] if len(pezzi) == 2 and base != file else base.replace("_", " ")).capitalize()


def normalizza(u):
    """Un upload dell'API -> dizionario pulito, oppure None se inservibile."""
    t = u.get("torrent") or {}
    h = t.get("v1_infohash") or t.get("v2_infohash")
    if not isinstance(h, str) or not _intero(t.get("total_size")) or not isinstance(u.get("dataset"), str):
        return None
    nome = str(t.get("file_name") or h).removesuffix(".torrent")
    return {"hash": h, "corto": str(t.get("short_hash") or ""), "raccolta": u["dataset"],
            "nome": nome, "leggibile": leggibile(nome, u.get("dataset_parts")), "byte": t["total_size"],
            "seeder": _intero(t.get("seeders")), "attesa": _intero(t.get("leechers")) or 0,
            "valido": bool(u.get("is_approved")) and not u.get("is_removed")}


def leggi(base="https://sciop.net", pausa=2):
    try:
        uploads = [v for v in map(normalizza, _tutte(base, "uploads", pausa)) if v]
        raccolte = [{"slug": d["slug"], "titolo": str(d.get("title") or d["slug"]),
                     "minaccia": str(d.get("threat") or ""), "fonte_online": d.get("source_available"),
                     "descrizione": senza_segni(d.get("description"))[:300],
                     "etichette": " ".join(str(t) for t in d.get("tags") or [])}
                    for d in _tutte(base, "datasets", pausa)]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SciopErrore(f"{type(e).__name__}: {e}") from e
    if not uploads:
        raise SciopErrore("nessun upload utilizzabile")
    return uploads, raccolte
