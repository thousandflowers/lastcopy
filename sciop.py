"""Legge l'API pubblica di SciOp. O una lettura completa, o un errore: mai dati a metà."""
import http.client
import json
import time
import urllib.request

PER_PAGINA = 100
PAGINE_MASSIME = 200
BYTE_MASSIMI = 30_000_000


class SciopErrore(Exception):
    pass


def _pagina(base, cosa, n):
    r = urllib.request.Request(f"{base}/api/v1/{cosa}/?page={n}&size={PER_PAGINA}",
                               headers={"User-Agent": "custode/1.0", "Accept": "application/json"})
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


def _intero(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def normalizza(u):
    """Un upload dell'API -> dizionario pulito, oppure None se inservibile."""
    t = u.get("torrent") or {}
    h = t.get("v1_infohash") or t.get("v2_infohash")
    if not isinstance(h, str) or not _intero(t.get("total_size")) or not isinstance(u.get("dataset"), str):
        return None
    return {"hash": h, "corto": str(t.get("short_hash") or ""), "raccolta": u["dataset"],
            "nome": str(t.get("file_name") or h).removesuffix(".torrent"), "byte": t["total_size"],
            "seeder": _intero(t.get("seeders")), "attesa": _intero(t.get("leechers")) or 0,
            "valido": bool(u.get("is_approved")) and not u.get("is_removed")}


def leggi(base="https://sciop.net", pausa=2):
    try:
        uploads = [v for v in map(normalizza, _tutte(base, "uploads", pausa)) if v]
        raccolte = [{"slug": d["slug"], "titolo": str(d.get("title") or d["slug"]),
                     "minaccia": str(d.get("threat") or ""), "fonte_online": d.get("source_available")}
                    for d in _tutte(base, "datasets", pausa)]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SciopErrore(f"{type(e).__name__}: {e}") from e
    if not uploads:
        raise SciopErrore("nessun upload utilizzabile")
    return uploads, raccolte
