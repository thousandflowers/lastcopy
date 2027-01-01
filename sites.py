"""The other sites that can be read: LinuxTracker, Lichess, OpenFace, Arch Linux and the old copies of Wikipedia.

Each site has groups (a distribution, a chess variant...) that are turned on as sources on the page.
Lists change little and are kept for a week; copies are asked for every time."""
import base64
import hashlib
import html
import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import tracker
from academic import PREFIX, AcademicError as SiteError
from config import VERSION
from contents import pairs, skip

SCIOP = "sciop"
LISTING_EVERY = 7 * 86400
DELAY = 1.5
UNITS = {"KB": 2**10, "MB": 2**20, "GB": 2**30, "TB": 2**40}
log = logging.getLogger("lastcopy")
# Never offered and never downloaded, from every site. Found by name, by the names of the files inside, or by hash if the name says nothing.
# All but the first were withdrawn by who made them, or are pictures of people who never agreed.
NEVER = re.compile("|".join((
    r"(?<![a-z])(?:common[\W_]*voice|cv[\W_]*corpus)",  # Mozilla Common Voice, every version. cv-corpus is the name of its files
    r"(?<![a-z])ms[\W_]*celeb(?![a-z])|(?<![a-z0-9])ms1m(?:v\d)?(?![a-z0-9])|faces[\W_]*emore",  # MS-Celeb-1M, and its cleaned copies
    "9e67eb7cc23c9417f39778a8e06cca5e26196a97",
    r"vgg[\W_]*face[\W_]*2(?!\d|\.\d)",  # VGGFace2. Not the first VGGFace, of 2015 and with 2.6 million pictures
    "535113b8395832f09121bc53ac85d7bc8ef6fa5b",
    r"(?<![a-z])duke[\W_]*(?:mtmc|multi[\W_]*t(?:arget|rack))",  # Duke MTMC, also the one for re-identification
    "00099d85f6d8e8134b47b301b64349f469303990",
    # 80 Million Tiny Images. Not Tiny ImageNet, nor CIFAR, nor a folder of small pictures
    r"80[\W_]*m(?:illion)?[\W_]*tiny|^tiny[\W_]*images(?![\w/\\.])|(?<![a-z])tiny[\W_]*images(?:[\W_]*data[\W_]*set|\.(?:bin|zip))|tinygist80m",
    "bb3e9011d5839145c63757bf3188cd782162b1b5", "325fc900c2c7bb7a0cfcfd45851a65c2f5b5391d", "03b779ffefa8efc30c2153f3330bb495bdc3e034",
    # the faces of the prisoners of Illinois. Not the other data of that department
    r"illinois[\W_]*(?:doc|dep\w*[\W_]*of[\W_]*corrections)[\W_]*(?:labell?ed|face|mug|inmate|prisoner|photo|data[\W_]*set)",
    "4b9b7e449aa732842aea1a7d4e6413f4507aea99")), re.I)


def never(*texts):
    return any(NEVER.search(t or "") for t in texts)


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"lastcopy/{VERSION}"}), timeout=60)


def _read(url, maximum=10_000_000):
    try:
        with _open(url) as r:
            return r.read(maximum)
    except (OSError, http.client.HTTPException) as e:
        raise SiteError(f"{url.split('/')[2]}: {type(e).__name__}") from e


def parse_size(text):
    """'7.7 GB' -> bytes."""
    m = re.fullmatch(r"([\d.,]+)\s*([KMGT]B)", text.strip())
    return int(float(m[1].replace(",", "")) * UNITS[m[2]]) if m else None


def _clean(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def fingerprint(data):
    """The v1 hash and total bytes of a .torrent file."""
    start = next((i for key, i in pairs(data, 0) if key == b"info"), None)
    if start is None:
        raise ValueError(".torrent file without info")
    info = data[start:skip(data, start)]
    return hashlib.sha1(info).hexdigest(), sum(int(n) for n in re.findall(rb"6:lengthi(\d+)e", info))


class Site:
    """A site with a stable list and copies asked from the trackers. Each one has:
    groups(store, now)     [(group, title, description)]
    listing(group, known)  [(hash, short, name, size)]. known = {short: (hash, size)} already read, to avoid asking again
    file(s)                the address of the .torrent file, or a magnet link
    page(s)                the page of a torrent, to open in the browser"""
    prefix = name = ""
    tracker = ()
    only_if_used = False  # True: nothing is read while its sources are off
    max_by_topic = 0  # how many sources a chosen topic can turn on by itself. 0: all
    approximate_size = False  # True if a person writes the size: the real one is checked when it arrives

    def address(self, group):
        """The page of a group, to open in the browser."""
        return self.base

    def fetch_collection(self, store, collection, now):
        group = collection.removeprefix(self.prefix)
        key = "listing:" + collection
        if now - float(store.note(key, 0)) > LISTING_EVERY:
            known = {r["short"]: (r["hash"], r["size"]) for r in store.rows("SELECT * FROM listings WHERE collection=?", collection)}
            for other, entries in self.listings(group, known).items():
                store.save_listing(self.prefix + other, entries)
                store.set_note(f"listing:{self.prefix}{other}", now)
        return self._with_copies(store, collection)

    def listings(self, group, known):
        """{group: listing}. More than one if the site gives them all in one go."""
        return {group: self.listing(group, known)}

    def _with_copies(self, store, collection):
        rows = store.rows("SELECT * FROM listings WHERE collection=?", collection)
        numbers = self._copies([r["hash"] for r in rows])
        return [{"hash": r["hash"], "short": r["short"], "collection": collection, "name": r["name"], "label": r["name"],
                 "size": r["size"], "seeders": numbers[r["hash"]][0], "waiting": numbers[r["hash"]][1], "valid": True}
                for r in rows]

    def _copies(self, hashes):
        """The highest number among the trackers that answer: better to miss a rare torrent than to see one that is not."""
        answers = []
        for host, port in self.tracker:
            try:
                answers.append(tracker.copies(host, port, hashes))
            except OSError as e:
                log.warning("tracker %s: %s", host, type(e).__name__)
        if not answers:
            raise SiteError(f"{self.name}: no tracker answers")
        return {h: tuple(max(r[h][i] for r in answers) for i in (0, 1)) for h in hashes}


class Arch(Site):
    prefix, name = "arch/", "Arch Linux"
    tracker = (("tracker.opentrackr.org", 1337),)
    base = "https://archlinux.org/releng/releases/"
    ROW = re.compile(r'btih:([0-9a-f]{40})&amp;dn=([\w.-]+)".*?<td>[\d-]+</td>.*?/releng/releases/([\d.]+)/"'
                     r'.*?<td>([\d.]+\s[KMGT]B)</td>', re.S)

    def groups(self, store, now):
        return [("versions", "Arch Linux, every version", "The monthly images from 2010 to today")]

    def listing(self, group, known):
        page = _read(self.base).decode("utf-8", "replace")
        entries = [(m[1], m[3], m[2], parse_size(m[4])) for row in page.split("<tr>") if (m := self.ROW.search(row))]
        if not entries:
            raise SiteError("Arch Linux: page in an unknown format")
        return entries

    def file(self, s):
        return f"{self.base}{s['short']}/torrent/"

    def page(self, s):
        return f"{self.base}{s['short']}/"


class Lichess(Site):
    prefix, name = "lichess/", "Lichess"
    tracker = (("tracker.torrent.eu.org", 451), ("tracker.opentrackr.org", 1337))
    base = "https://database.lichess.org/"
    only_if_used = True  # counting a variant the first time means opening more than a hundred files
    LINK = re.compile(r'href="(\w+/[\w.-]+\.torrent)"')

    def _links(self, store, now):
        """The only page lists the files of every variant: once a week is enough for all of them."""
        kept = json.loads(store.note("lichess_page") or "null")
        if kept and now - kept["at"] <= LISTING_EVERY:
            return kept["files"]
        found = self.LINK.findall(_read(self.base).decode("utf-8", "replace"))
        if not found:
            raise SiteError("Lichess: page in an unknown format")
        store.set_note("lichess_page", json.dumps({"at": now, "files": found}))
        return found

    def groups(self, store, now):
        bare = lambda v: re.sub(r"([A-Z])", r" \1", v).lower()
        return [(v, f"Chess games, {bare(v)}", "Every game played on Lichess, one file per month")
                for v in dict.fromkeys(short.split("/")[0] for short in self._links(store, now))]

    def fetch_collection(self, store, collection, now):
        group = collection.removeprefix(self.prefix)
        files = [short for short in self._links(store, now) if short.split("/")[0] == group]
        known = {r["short"]: (r["hash"], r["size"]) for r in store.rows("SELECT * FROM listings WHERE collection=?", collection)}
        if set(files) != set(known):
            store.save_listing(collection, self._opened(files, known))
        return self._with_copies(store, collection)

    def _opened(self, files, known):
        """The listing of a variant. Only the files not known yet are opened."""
        entries = []
        for short in files:
            if short not in known:
                try:
                    known = {**known, short: fingerprint(_read(self.base + short))}
                except (ValueError, IndexError) as e:
                    raise SiteError("Lichess: invalid .torrent file") from e
                time.sleep(DELAY)
            entries.append((known[short][0], short, short.split("/")[1].removesuffix(".pgn.zst.torrent"), known[short][1]))
        return entries

    def file(self, s):
        return self.base + s["short"]

    def page(self, s):
        return self.base


class OpenFace(Site):
    prefix, name = "openface/", "OpenFace"
    tracker = (("tracker.openface.co", 6969), ("tracker.opentrackr.org", 1337))
    base = "https://openface.co/api/v1/"
    only_if_used = True
    GROUPS = {"models": "model", "dataset": "dataset"}
    FREE_LICENSES = frozenset({"apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "odc-by", "cc-by-sa-4.0"})
    # Models with their safeguards removed on purpose: excluded.
    EXCLUDED = re.compile(r"abliterat|uncensor|heretic|nsfw|jailbr", re.I)

    def groups(self, store, now):
        return [("models", "Open AI models", "Only free licences, and no files that can run code"),
                ("dataset", "Open data for AI", "Only free licences, and no files that can run code")]

    def _acceptable(self, m):
        return (m.get("license") in self.FREE_LICENSES and not (m.get("security") or {}).get("has_pickle_files")
                and not self.EXCLUDED.search(" ".join([m["repo_id"], *(m.get("tags") or [])]))
                and re.fullmatch(r"[0-9a-f]{40}", m.get("infohash_v1") or "")
                and re.fullmatch(r"[0-9a-f]{64}", m.get("infohash_v2") or ""))

    def listings(self, group, known):
        """The catalog holds both groups: one download is enough."""
        found, groups = {g: [] for g in self.GROUPS}, {kind: g for g, kind in self.GROUPS.items()}
        try:
            with _open(self.base + "snapshot/catalog.jsonl?slim=1") as r:
                for row in r:  # 13 MB, and 140 MB without slim: one line at a time
                    m = json.loads(row)["manifest"]
                    if m["repo_type"] in groups and self._acceptable(m):
                        found[groups[m["repo_type"]]].append((m["infohash_v1"], m["infohash_v2"], m["repo_id"], int(m["total_size_bytes"])))
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
            raise SiteError(f"OpenFace: {type(e).__name__}") from e
        return found

    def file(self, s):
        return f"{self.base}torrents/{s['short']}.torrent"

    def page(self, s):
        return "https://openface.co/"


class LinuxTracker(Site):
    """One distribution at a time, 25 torrents per page. The copies on the page are left out: they add up the numbers of
    many trackers, so the same people are counted more than once."""
    prefix, name = "linuxtracker/", "LinuxTracker"
    tracker = (("tracker.linuxtracker.org", 2710), ("tracker.opentrackr.org", 1337), ("tracker.torrent.eu.org", 451))
    base = "https://linuxtracker.org/torrents/"
    MAX_PAGES = 80
    # Hundreds of distributions, one page at a time: all of them would be too much for the site.
    only_if_used = True
    max_by_topic, max_torrents_by_topic = 40, 250
    CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)

    def groups(self, store, now):
        page = _read(self.base).decode("utf-8", "replace")
        found = re.findall(r'<option value="(\d+)"[^>]*>([^<]+)', page)
        if not found:
            raise SiteError("LinuxTracker: page in an unknown format")
        return [(n, _clean(title), "Free operating system") for n, title in found]

    def rows(self, page):
        entries = []
        for row in page.split("<tr>")[1:]:
            m = re.search(r'class="torrent-name" href="/torrents/([0-9a-f]{40})/">(.*?)</a>', row, re.S)
            cells = self.CELL.findall(row)
            if m and len(cells) >= 4 and parse_size(_clean(cells[3])):
                entries.append((m[1], m[1], _clean(m[2]), parse_size(_clean(cells[3]))))
        return entries

    def listing(self, group, known):
        entries = {}
        if not group.isdigit():
            raise SiteError("LinuxTracker: unknown group")
        for n in range(1, self.MAX_PAGES + 1):
            page = _read(f"{self.base}?q=&category={group}&page={n}").decode("utf-8", "replace")
            if n == 1 and "<table" not in page and "torrent" not in page:
                raise SiteError("LinuxTracker: page in an unknown format")
            new_entries = [v for v in self.rows(page) if v[0] not in entries]
            entries.update({v[0]: v for v in new_entries})
            time.sleep(DELAY)
            if not new_entries or f"page={n + 1}" not in page:
                break
        return list(entries.values())

    def address(self, group):
        return f"{self.base}?q=&category={group}"

    def file(self, s):
        return f"https://rss.linuxtracker.org/download/{s['hash']}.torrent"

    def page(self, s):
        return f"{self.base}{s['hash']}/"


class Wikimedia(Site):
    """Old copies of Wikipedia shared by people: only magnet links, with the size written by hand on the page."""
    prefix, name = "wikimedia/", "Wikimedia"
    tracker = (("tracker.opentrackr.org", 1337), ("tracker.torrent.eu.org", 451))
    base = "https://meta.wikimedia.org/wiki/Data_dump_torrents"
    approximate_size = True
    SIZE = re.compile(r"\(\s*([\d.,]+)\s*([KMGT])(?:i?B|o)\b")

    def groups(self, store, now):
        return [("copies", "Wikipedia, old copies", "The encyclopedias as they were years ago. Many are no longer on the official site")]

    @staticmethod
    def _hash(magnet):
        m = re.search(r"urn:btih:(?:([0-9a-fA-F]{40})|([A-Za-z2-7]{32}))(?:&|$)", magnet)
        return m and (m[1].lower() if m[1] else base64.b32decode(m[2].upper()).hex())

    def listing(self, group, known):
        page, entries, end = _read(self.base).decode("utf-8", "replace"), {}, 0
        for m in re.finditer(r'href="(magnet:[^"]+)"', page):
            magnet, before = html.unescape(m[1]), _clean(page[end:m.start()])
            end = m.end()
            h, sizes = self._hash(magnet), self.SIZE.findall(before)
            if not h or not sizes:  # without a size there is no telling whether it fits
                continue
            name = urllib.parse.parse_qs(magnet.partition("?")[2]).get("dn", [""])[0]
            name = name if name and name != h else (re.findall(r"[a-z_]+wik\w*-\d{8}[\w.-]*", before) or [h])[-1]
            entries[h] = (h, h, name[:200], parse_size(f"{sizes[-1][0]} {sizes[-1][1]}B"))
        if not entries:
            raise SiteError("Wikimedia: page in an unknown format")
        return list(entries.values())

    def file(self, s):
        # Anyone can edit the page: only the hash is kept from its links, the trackers are ours.
        tr = "".join("&tr=" + urllib.parse.quote(f"udp://{host}:{port}/announce", safe="") for host, port in self.tracker)
        return f"magnet:?xt=urn:btih:{s['hash']}{tr}"

    def page(self, s):
        return self.base


SITES = (LinuxTracker(), Lichess(), OpenFace(), Arch(), Wikimedia())


def of(collection):
    """The site of a collection, None if it belongs to SciOp or Academic Torrents."""
    return next((s for s in SITES if collection.startswith(s.prefix)), None)


def host(collection):
    """The site a collection comes from: pauses and refusals are counted for each one."""
    site = of(collection)
    return site.prefix if site else PREFIX if collection.startswith(PREFIX) else SCIOP


def source(collection):
    """What is read in one go, and so has an age of its own: all of SciOp, or one collection of the other sites."""
    return SCIOP if host(collection) == SCIOP else collection
