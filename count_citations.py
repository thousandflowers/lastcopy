#!/usr/bin/env python3
"""Writes citations.json: how often the publication of each Academic Torrents dataset was cited, from OpenAlex (CC0).

Run by whoever prepares a version, never by an installation: so nobody's choices leave their computer, and the two sites get
a few requests for each version instead of a few for each user.  python3 count_citations.py [database.xml already downloaded]

Only sure matches: a DOI or arXiv code written on the page of the torrent, or a few checked by hand.
Everything else is left out, which means "unknown", not zero."""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree

from config import VERSION

LIST = "https://academictorrents.com/database.xml"
WORKS = "https://api.openalex.org/works"
DOI = re.compile(r'10\.\d{4,9}/[^\s"<>,;)\]}*|:]+', re.I)
ARXIV = re.compile(r"arxiv(?:\.org/(?:abs|pdf|html)/|[: .]+)(\d{4}\.\d{4,5})", re.I)
MAX_CODES = 2    # the preprint and the article. With more, the others are somebody else's work
TOGETHER, PAUSE = 100, 1
BY_HAND = {  # checked one by one: the page of the torrent does not write the code of its publication
    **dict.fromkeys((
        "d3f859ec025cc730a7e7a0214eaaa15e66db9a24", "e2a65577c143cea0cec9319a46dd4c85a90e9643", "c6856fe17f5f22ffd9c81a486a0df9d0a1b6050e",
        "eaf01bd491ea491f7992f840be2805d73863a95e", "205abf692da7846ec384fea4a0ab464ba7356bbd", "9daa9e3daba301ba8b17faac5c05fde0266126d0",
        "11b702cca1dc12694344f2f9140c1283331668c4", "a277728a89b5185b8dccec50f325a2c2adb45eb0", "5571fad650069e27067994e4bbd4293e97d479aa",
        "7e2b443f36fd1ec0425d29c0883c35f367f8ebd6", "0f97ce1fa054ad5269bd675e3ad9ad599cd67e66", "58b053204337ca75f7c2e699082baeb57aa08578"),
        "10.1016/j.media.2017.06.015"),  # LUNA16
    "4cfa80e6d91e8c6c79bcc2f405dbd9255b5cf4e8": "10.1109/icra48506.2021.9561251",  # RELLIS-3D
    "defa6184c98663c94de97cb7e0952a54677e4aac": "10.48550/arxiv.1810.12247",  # MAESTRO
    **dict.fromkeys(("8649f33cf8d661cbf3290bd4216c6ac637b777e0", "0a3344160f3bb1b6a82f2552cf8503d25e1b6b48"), "10.1016/j.joule.2018.11.021")}  # DeepSolar
for _name in ("checked.json", "curated.json"):  # found in OpenAlex by title and authors and then checked one by one; those the curators wrote
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), _name), encoding="utf-8") as _f:
        BY_HAND.update({h: c["paper"].lower() for h, c in json.load(_f).items() if "paper" in c})


def codes(text):
    """The publications named in a text, as DOIs."""
    text = html.unescape(html.unescape(text))
    return {d.rstrip(".").lower() for d in DOI.findall(text)} | {"10.48550/arxiv." + a for a in ARXIV.findall(text)}


def named(h, title, description):
    """The publications of one dataset, or nothing if it is not clear which one it is."""
    found = {BY_HAND[h]} if h in BY_HAND else codes(f"{title} {description}")
    return found if len(found) <= MAX_CODES else set()


def match(datasets, times):
    """{hash: [times cited, doi]}. datasets: (hash, title, description). times: {doi: times cited}."""
    known = {d[0]: [[times[c], c] for c in named(*d) if c in times] for d in datasets}
    return {h: max(found) for h, found in known.items() if found}


def ask(dois):
    query = urllib.parse.urlencode({"filter": "doi:" + "|".join(dois), "select": "doi,title,cited_by_count", "per-page": 200})
    with urllib.request.urlopen(urllib.request.Request(f"{WORKS}?{query}", headers={"User-Agent": f"lastcopy/{VERSION}"}), timeout=60) as r:
        return {w["doi"].removeprefix("https://doi.org/").lower(): w["cited_by_count"] for w in json.load(r)["results"]}


def main(path=None):
    if path:
        with open(path, "rb") as f:
            data = f.read()
    else:
        with urllib.request.urlopen(urllib.request.Request(LIST, headers={"User-Agent": f"lastcopy/{VERSION}"}), timeout=120) as r:
            data = r.read()
    rows = [{c.tag: c.text or "" for c in i} for i in ElementTree.fromstring(data).iter("item")]
    datasets = [(r["infohash"], r["title"], r["description"]) for r in rows if r["category"] == "Dataset"]
    dois, times = sorted(set().union(*(named(*d) for d in datasets))), {}
    for i in range(0, len(dois), TOGETHER):
        times.update(ask(dois[i:i + TOGETHER]))
        time.sleep(PAUSE)
    found = match(datasets, times)
    with open("citations.json", "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(f"{json.dumps(h)}: {json.dumps(v)}" for h, v in sorted(found.items())) + "\n}\n")
    print(f"{len(found)} of {len(datasets)} datasets, from {len(dois)} publications")


if __name__ == "__main__":
    main(*sys.argv[1:2])
