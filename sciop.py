"""Reads SciOp's public API. Either a complete reading or an error, never half the data."""
import http.client
import json
import re
import time
import urllib.request
from config import VERSION

PER_PAGE = 100
MAX_PAGES = 200
MAX_BYTES = 30_000_000


class SciopError(Exception):
    pass


def _page(base, what, n):
    r = urllib.request.Request(f"{base}/api/v1/{what}/?page={n}&size={PER_PAGE}",
                               headers={"User-Agent": f"lastcopy/{VERSION}", "Accept": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as response:
        return json.loads(response.read(MAX_BYTES))


def _all(base, what, delay):
    entries, n, pages = [], 1, 1
    while n <= pages:
        d = _page(base, what, n)
        entries += d["items"]
        pages, total = min(int(d["pages"]), MAX_PAGES), int(d["total"])
        n += 1
        time.sleep(delay)
    # An upload added during the reading shifts the pages: 2% is tolerated.
    if not total or len(entries) < total * 0.98:
        raise SciopError(f"{what}: read {len(entries)} entries of {total}")
    return entries


def plain_text(text):
    """Descriptions are written in Markdown: only the words are kept."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))
    return " ".join(re.sub(r"(?m)^\s*(?:#+|>|[-*])\s+|\*\*|`|<[^>]+>", "", text).split())


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def label(file, parts):
    """fu_jennings_ver01 -> Jennings. If SciOp has a title longer than the file name, that one wins."""
    part = parts[0] if isinstance(parts, list) and parts and isinstance(parts[0], str) else ""
    bare = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if part.count("-") >= 2 and bare(part) != bare(file):
        return part.replace("-", " ").capitalize()
    base = re.sub(r"[-_]ver\d+.*$", "", file)
    if re.match(r"ex\d+", base):
        return base.upper()
    pieces = re.split(r"[-_]", base)
    return (pieces[-1] if len(pieces) == 2 and base != file else base.replace("_", " ")).capitalize()


def normalize(u):
    """An upload from the API -> clean dictionary, or None if unusable."""
    t = u.get("torrent") or {}
    h = t.get("v1_infohash")  # Transmission cannot open a torrent that is only v2
    # It becomes the name of a folder: anything else could lead out of Lastcopy's.
    if not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{40}", h) or not _int(t.get("total_size")) or not isinstance(u.get("dataset"), str):
        return None
    name = str(t.get("file_name") or h).removesuffix(".torrent")
    return {"hash": h, "short": str(t.get("short_hash") or ""), "collection": u["dataset"],
            "name": name, "label": label(name, u.get("dataset_parts")), "size": t["total_size"],
            "seeders": _int(t.get("seeders")), "waiting": _int(t.get("leechers")) or 0,
            "valid": bool(u.get("is_approved")) and not u.get("is_removed")}


def read(base="https://sciop.net", delay=2):
    try:
        uploads = [v for v in map(normalize, _all(base, "uploads", delay)) if v]
        collections = [{"slug": d["slug"], "title": str(d.get("title") or d["slug"]),
                        "description": plain_text(d.get("description"))[:300],
                        "tags": " ".join(str(t) for t in d.get("tags") or [])}
                       for d in _all(base, "datasets", delay)]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SciopError(f"{type(e).__name__}: {e}") from e
    if not uploads:
        raise SciopError("no usable upload")
    return uploads, collections
