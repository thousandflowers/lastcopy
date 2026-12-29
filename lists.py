"""The lists that change more often than the program: recommended sources, words of the topics, times cited, archives chosen by hand.

Each version brings its own. Once a day the ones on GitHub are read: if they are good they are kept in the data folder and used at once.
They only say where to look and in which order. What is downloaded is still decided by you and by the rules."""
import http.client
import json
import logging
import os
import re
import urllib.request

import sources
import topics
from config import VERSION
from languages import LANGUAGES

HERE = os.path.dirname(os.path.abspath(__file__))
ONLINE = "https://raw.githubusercontent.com/thousandflowers/lastcopy/main/"
NAMES = ("recommended.json", "topics.json", "citations.json", "curated.json")
EVERY = 86400
MAX_BYTES = 2_000_000
SLUG = re.compile(r"(?:academic/)?[\w.&-]{1,150}", re.ASCII)
WORD = re.compile(r"[^\s*]{1,60}\*?")  # a lone * would match everything
DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>]{1,200}")
log = logging.getLogger("lastcopy")


def _is_citation(h, v):
    return (re.fullmatch(r"[0-9a-f]{40}", h) and isinstance(v, list) and len(v) == 2 and type(v[0]) is int and v[0] >= 0
            and isinstance(v[1], str) and DOI.fullmatch(v[1]))


def _is_topic(t):
    return (isinstance(t, dict) and all(isinstance(t.get(k), str) for k in ("id", "words"))
            and t["words"].split() and all(WORD.fullmatch(w) for w in t["words"].split()))


def _is_curated(h, v):
    return (re.fullmatch(r"[0-9a-f]{40}", h) and isinstance(v, dict) and isinstance(v.get("from"), str) and SLUG.fullmatch(v["from"])
            and all(isinstance(v.get(k), list) and all(isinstance(x, str) and 0 < len(x) <= 300 for x in v[k]) for k in ("topics", "why"))
            and 0 < len(v["why"]) <= len(LANGUAGES)  # English is enough: a curator does not have to know the others
            and isinstance(v.get("by"), str) and 0 < len(v["by"].strip()) <= 80
            and ("paper" not in v or isinstance(v["paper"], str) and DOI.fullmatch(v["paper"])))


def check(name, data):
    """The content of a list, or ValueError: nothing half good is ever used."""
    try:
        d = json.loads(data)
    except RecursionError as e:
        raise ValueError("too deep") from e
    good = {"recommended.json": lambda: isinstance(d, list) and all(isinstance(s, str) and SLUG.fullmatch(s) for s in d),
            "topics.json": lambda: isinstance(d, list) and all(map(_is_topic, d)),
            "citations.json": lambda: isinstance(d, dict) and all(_is_citation(*x) for x in d.items()),
            "curated.json": lambda: isinstance(d, dict) and all(_is_curated(*x) for x in d.items())}[name]
    if not d or not good():
        raise ValueError("in an unknown format")
    return d


def apply(name, d):
    if name == "recommended.json":
        sources.RECOMMENDED = frozenset(d)
    elif name == "citations.json":
        sources.CITATIONS = d
    elif name == "curated.json":
        sources.CURATED = d
    else:
        topics.renew(d)


def load(folder):
    """At start: the last good ones that were read."""
    for name in NAMES:
        try:
            with open(os.path.join(folder, name), "rb") as f:
                apply(name, check(name, f.read()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("%s: %s", name, e)


def _fetch(name):
    with urllib.request.urlopen(urllib.request.Request(ONLINE + name, headers={"User-Agent": f"lastcopy/{VERSION}"}), timeout=30) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("too big")
    return data


def update(brain, folder, now, fetch=_fetch):
    if not brain.defaults.updates or 0 <= now - float(brain.store.note("lists_read_at", 0)) < EVERY:
        return
    brain.store.set_note("lists_read_at", now)  # marked before trying: if GitHub does not answer, it waits for tomorrow
    for name in NAMES:
        try:
            data = fetch(name)
            d = check(name, data)
            path = os.path.join(folder, name)
            with open(path + ".new", "wb") as f:
                f.write(data)
            os.replace(path + ".new", path)
        except (OSError, ValueError, http.client.HTTPException) as e:
            log.warning("%s not renewed: %s", name, e)
            continue
        with brain.lock:
            apply(name, d)
