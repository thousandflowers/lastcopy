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
from academic import AcademicError as SiteError
from config import VERSION

LISTING_EVERY = 7 * 86400
DELAY = 1.5
UNITS = {"KB": 2**10, "MB": 2**20, "GB": 2**30, "TB": 2**40}
log = logging.getLogger("lastcopy")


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
    def skip(i):
        c = data[i:i + 1]
        if c == b"i":
            return data.index(b"e", i) + 1
        if c in (b"l", b"d"):
            i += 1
            while data[i:i + 1] != b"e":
                i = skip(i)
            return i + 1
        colon = data.index(b":", i)
        return colon + 1 + int(data[i:colon])
    i = 1
    while data[i:i + 1] != b"e":
        key_end = skip(i)
        end = skip(key_end)
        if data[i:key_end] == b"4:info":
            info = data[key_end:end]
            return hashlib.sha1(info).hexdigest(), sum(int(n) for n in re.findall(rb"6:lengthi(\d+)e", info))
        i = end
    raise ValueError(".torrent file without info")


class Site:
    """A site with a stable list and copies asked from the trackers."""
    prefix = name = ""
    tracker = ()
    max_by_topic = 0  # how many sources a chosen topic can turn on by itself. 0: all
    approximate_size = False  # True if a person writes the size: the real one is checked when it arrives

    def groups(self):
        """[(group, title, description)]"""
        raise NotImplementedError

    def listing(self, group, known):
        """[(hash, short, name, size)]. known = {short: (hash, size)} already read, to avoid asking again."""
        raise NotImplementedError

    def file(self, s):
        """Address of the .torrent file, or a magnet link."""
        raise NotImplementedError

    def address(self, group):
        """The page of a group, to open in the browser."""
        return self.base

    def page(self, s):
        raise NotImplementedError

    def fetch_collection(self, store, collection, now):
        group = collection.removeprefix(self.prefix)
        key = "listing:" + collection
        if now - float(store.note(key, 0)) > LISTING_EVERY:
            known = {r["short"]: (r["hash"], r["size"]) for r in store.rows("SELECT * FROM listings WHERE collection=?", collection)}
            store.save_listing(collection, self.listing(group, known))
            store.set_note(key, now)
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

    def groups(self):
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
    LINK = re.compile(r'href="((\w+)/[\w.-]+\.torrent)"')

    def _link(self):
        found = self.LINK.findall(_read(self.base).decode("utf-8", "replace"))
        if not found:
            raise SiteError("Lichess: page in an unknown format")
        return found

    def groups(self):
        bare = lambda v: re.sub(r"([A-Z])", r" \1", v).lower()
        return [(v, f"Chess games, {bare(v)}", "Every game played on Lichess, one file per month")
                for v in dict.fromkeys(v for _, v in self._link())]

    def listing(self, group, known):
        entries = []
        for short, variant in self._link():
            if variant != group:
                continue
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
    GROUPS = {"models": "model", "dataset": "dataset"}
    FREE_LICENSES = frozenset({"apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "odc-by", "cc-by-sa-4.0"})
    # Models with their safeguards removed on purpose: excluded.
    EXCLUDED = re.compile(r"abliterat|uncensor|heretic|nsfw|jailbr", re.I)

    def groups(self):
        return [("models", "Open AI models", "Only free licences, and no files that can run code"),
                ("dataset", "Open data for AI", "Only free licences, and no files that can run code")]

    def _acceptable(self, m):
        return (m.get("license") in self.FREE_LICENSES and not (m.get("security") or {}).get("has_pickle_files")
                and not self.EXCLUDED.search(" ".join([m["repo_id"], *(m.get("tags") or [])]))
                and re.fullmatch(r"[0-9a-f]{40}", m.get("infohash_v1") or "")
                and re.fullmatch(r"[0-9a-f]{64}", m.get("infohash_v2") or ""))

    def listing(self, group, known):
        entries = []
        try:
            with _open(self.base + "snapshot/catalog.jsonl") as r:
                for row in r:  # it is 140 MB: one line at a time
                    m = json.loads(row)["manifest"]
                    if m["repo_type"] == self.GROUPS.get(group) and self._acceptable(m):
                        entries.append((m["infohash_v1"], m["infohash_v2"], m["repo_id"], int(m["total_size_bytes"])))
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
            raise SiteError(f"OpenFace: {type(e).__name__}") from e
        return entries

    def file(self, s):
        return f"{self.base}torrents/{s['short']}.torrent"

    def page(self, s):
        return "https://openface.co/"


class LinuxTracker(Site):
    """Here the copies are in the list, one distribution at a time: no cache and no UDP trackers."""
    prefix, name = "linuxtracker/", "LinuxTracker"
    base = "https://linuxtracker.org/torrents/"
    MAX_PAGES = 80
    # Hundreds of distributions, one page at a time at every reading: all of them would be too much for the site.
    max_by_topic, max_torrents_by_topic = 40, 250
    CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)

    def groups(self):
        page = _read(self.base).decode("utf-8", "replace")
        found = re.findall(r'<option value="(\d+)"[^>]*>([^<]+)', page)
        if not found:
            raise SiteError("LinuxTracker: page in an unknown format")
        return [(n, _clean(title), "Free operating system") for n, title in found]

    @staticmethod
    def _number(cell):
        """'5 +15 ext' -> 20: the copies of their tracker plus those of the others."""
        return sum(int(n) for n in re.findall(r"\d+", _clean(cell).replace(",", "")))

    def rows(self, page):
        entries = []
        for row in page.split("<tr>")[1:]:
            m = re.search(r'class="torrent-name" href="/torrents/([0-9a-f]{40})/">(.*?)</a>', row, re.S)
            cells = self.CELL.findall(row)
            if m and len(cells) >= 6 and parse_size(_clean(cells[3])):
                entries.append((m[1], _clean(m[2]), parse_size(_clean(cells[3])), self._number(cells[4]), self._number(cells[5])))
        return entries

    def fetch_collection(self, store, collection, now):
        group, entries = collection.removeprefix(self.prefix), {}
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
        return [{"hash": h, "short": h, "collection": collection, "name": name, "label": name, "size": size,
                 "seeders": copies, "waiting": waiting, "valid": True} for h, name, size, copies, waiting in entries.values()]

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

    def groups(self):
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


def read(store, approved, now):
    """The sources turned on across all sites. If one does not answer, only its torrents are skipped, until the next reading."""
    entries, collections, errors = [], [], []
    for collection in sorted(r for r in approved if of(r)):
        try:
            entries += of(collection).fetch_collection(store, collection, now)
        except SiteError as e:
            log.warning("%s not read: %s", collection, e)
            errors.append(str(e))
            continue
        t = store.one("SELECT title FROM catalog WHERE slug=?", collection)
        collections.append({"slug": collection, "title": t["title"] if t else collection, "threat": "", "source_online": None})
    return entries, collections, errors
