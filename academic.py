"""Reads Academic Torrents collections: one CSV per collection, with complete copies and people waiting."""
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
from config import VERSION

BASE = "https://academictorrents.com"
PREFIX = "academic/"  # tells its collections apart from SciOp ones
MAX_BYTES = 5_000_000
COLUMNS = {"NAME", "INFOHASH", "SIZEBYTES", "MIRRORS", "DOWNLOADERS"}


log = logging.getLogger("lastcopy")


class AcademicError(Exception):
    pass


class Gone(AcademicError):
    """The collection does not exist."""


def _number(text):
    return int(text) if text and text.isascii() and text.isdigit() else None


def normalize(row, collection):
    """One CSV row -> the same dictionary as sciop.normalize, or None if unusable."""
    h, size, name = (row["INFOHASH"] or "").lower(), _number(row["SIZEBYTES"]), (row["NAME"] or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", h) or not size or not name:
        return None
    return {"hash": h, "short": h, "collection": collection, "name": name, "label": name, "size": size,
            "seeders": _number(row["MIRRORS"]), "waiting": _number(row["DOWNLOADERS"]) or 0, "valid": True}


def title(collection):
    return collection.removeprefix(PREFIX).replace("-", " ").capitalize()


def _fetch(url):
    r = urllib.request.Request(url, headers={"User-Agent": f"lastcopy/{VERSION}"})
    with urllib.request.urlopen(r, timeout=60) as response:
        return response.read(MAX_BYTES).decode("utf-8", "replace")


def fetch_collection(collection, base=BASE):
    """Every torrent of a collection. Either complete or an error."""
    slug = collection.removeprefix(PREFIX)
    try:
        rows = csv.DictReader(io.StringIO(_fetch(f"{base}/collection/{urllib.parse.quote(slug, safe='')}.csv")))
        if not COLUMNS <= set(rows.fieldnames or ()):
            raise AcademicError(f"{slug}: list in an unknown format")
        return [v for v in (normalize(x, collection) for x in rows) if v]
    except urllib.error.HTTPError as e:
        raise (Gone if e.code == 404 else AcademicError)(f"{slug}: error {e.code}") from e
    except (OSError, http.client.HTTPException, csv.Error, ValueError, TypeError) as e:
        raise AcademicError(f"{slug}: {type(e).__name__}") from e


def catalog(base=BASE):
    """The public collections, from the page that lists them."""
    try:
        page = _fetch(f"{base}/collections.php")
    except (OSError, http.client.HTTPException) as e:
        raise AcademicError(f"catalog: {type(e).__name__}") from e
    clean = lambda x: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()
    found = {}
    for row in re.findall(r"(?s)<tr>(.*?)</tr>", page):
        m = re.search(r'href="/collection/([^"/?]+)"><b>(.*?)</b>', row)
        if m:
            d = re.search(r'(?s)class="coll-descr">(.*?)</div>', row)
            cells = [clean(c) for c in re.findall(r"(?s)<td.*?</td>", row)]
            slug = PREFIX + urllib.parse.unquote(m[1])
            found[slug] = {"slug": slug, "title": clean(m[2]), "description": clean(d[1])[:300] if d else "",
                           "torrent": next((_number(c) for c in cells if _number(c) is not None), None)}
    if not found:
        raise AcademicError("catalog: page in an unknown format")
    return list(found.values())


def read(approved, base=BASE, delay=2):
    """Only the approved collections. All of them or an error, never half the data. A deleted collection is skipped."""
    entries, collections = [], []
    for collection in sorted(r for r in approved if r.startswith(PREFIX)):
        try:
            entries += fetch_collection(collection, base)
        except Gone as e:
            log.warning("skipped, it no longer exists: %s", e)
            continue
        collections.append({"slug": collection, "title": title(collection), "threat": "", "source_online": None})
        time.sleep(delay)
    return entries, collections
