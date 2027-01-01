"""The part that downloads and shares. The VPN, if any, is enforced by the service (lastcopy-vpn.conf): here we only check that it is on."""
import base64
import http.client
import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import sites
from academic import PREFIX
from config import VERSION

SOCKET = "/run/lastcopy-download/rpc.sock"
MAX_TORRENT = 50_000_000  # bytes of the .torrent file
STEP, TRIES = 0.25, 8  # the program answers first and deletes later


log = logging.getLogger("lastcopy")


class EngineError(Exception):
    """The engine did not carry out the command."""


class NoVPN:
    """Downloads and shares nothing: it only watches."""
    configured = False
    vpn = False

    def ready(self):
        return False

    def add(self, choice, paused=False, data=None):
        raise EngineError("waiting for the VPN")

    def remove(self, hash_):
        raise EngineError("waiting for the VPN")

    def state(self):
        return {}

    def stop(self, download, everything, stopped=(), leave=()):
        pass

    def wake(self):
        pass

    def limits(self, upload_kbs, peer, download_kbs=0):
        pass

    def sign(self, hash_):
        return None

    def copies(self, hash_):
        return []

    def reachable(self):
        return None

    def files(self, hash_):
        return []

    def verify(self, hash_):
        raise EngineError("waiting for the VPN")


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=60)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def _fetch(url, cookie=""):
    r = urllib.request.Request(url, headers={"User-Agent": f"lastcopy/{VERSION}"})
    if cookie:  # if the site redirects elsewhere, the key does not follow
        r.add_unredirected_header("Cookie", cookie)
    with urllib.request.urlopen(r, timeout=60) as response:
        return response.read(MAX_TORRENT + 1)


def fetch_torrent(s, base="https://sciop.net", academic="https://academictorrents.com", cookie=""):
    """The bytes of the .torrent file, or a magnet link. cookie: the Academic Torrents API key, so that the torrent counts as hosted by the user's account."""
    if s.get("collection", "").startswith(PREFIX):
        # Without ".torrent" at the end: with it the site returns a cached copy, the same for everyone and without the account.
        return _check(_fetch(f"{academic}/download/{urllib.parse.quote(s['hash'])}", cookie))
    site = sites.of(s.get("collection", ""))
    if site:
        address = site.file(s)
        return address if address.startswith("magnet:") else _check(_fetch(address))
    try:
        t = json.loads(_fetch(f"{base}/api/v1/uploads/{urllib.parse.quote(s['short'])}"))["torrent"]
        # The address uses the v2 code when there is one, even if the swarm is identified by v1.
        code, name = t.get("v2_infohash") or t["v1_infohash"], t["file_name"]
        data = _fetch(f"{base}/torrents/{urllib.parse.quote(code)}/{urllib.parse.quote(name)}")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise EngineError(f"SciOp: unexpected answer, {type(e).__name__}") from e
    return _check(data)


def personal_announce(hash_, cookie, academic="https://academictorrents.com"):
    """The tracker address with the user's account, None if Academic Torrents does not have this torrent."""
    try:
        data = fetch_torrent({"hash": hash_, "collection": PREFIX}, academic=academic, cookie=cookie)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    m = re.search(rb"\d+:(https?://[\w./:-]+/announce\.php\?passkey=[0-9A-Za-z]{32})", data)
    return m[1].decode() if m else None


def _check(data):
    if len(data) > MAX_TORRENT or not data.startswith(b"d"):
        raise EngineError("invalid .torrent file")
    return data


def check_chosen(data, hash_):
    """Before adding: another torrent in the same folder could write over the good files.
    A magnet with the hash in another form passes, and the program's answer is checked later."""
    if isinstance(data, str):
        m = re.search(r"btih:([0-9a-fA-F]{40})(?![0-9a-zA-Z])", data)
        received = m[1].lower() if m else hash_
    else:
        try:
            received = sites.fingerprint(data)[0]
        except (ValueError, IndexError) as e:
            raise EngineError("invalid .torrent file") from e
    if received != hash_:
        raise EngineError("the torrent received is not the chosen one")


def to_change(torrents, download, everything, stopped, leave):
    """torrents: (hash, still incomplete, stopped now). Returns those to stop and those to start."""
    lists = {True: [], False: []}
    for h, incomplete, is_stopped in torrents:
        should_stop = everything or h in stopped or (download and incomplete)
        if h not in leave and should_stop != is_stopped:
            lists[should_stop].append(h)
    return lists[True], lists[False]


class Transmission:
    """Lastcopy's own Transmission (lastcopy-download.service), not one the user may already have."""
    configured = True
    headers = {}

    def _exchange(self, body, headers):
        c = _UnixConnection(self.socket_path)
        try:
            c.request("POST", "/transmission/rpc", body, headers)
            r = c.getresponse()
            return r.status, r.read(), r.headers
        except (OSError, http.client.HTTPException) as e:
            raise EngineError(f"Transmission does not answer: {type(e).__name__}") from e
        finally:
            c.close()

    def __init__(self, socket_path, folder, fetch=fetch_torrent, announce=None, vpn=""):
        self.vpn = vpn
        self.announce = announce
        self.socket_path, self.folder, self.fetch, self.session = socket_path, folder, fetch, ""

    def _ask(self, method, each=None, **arguments):
        """each: what to keep of every object of the answer, so that a very long one takes little memory."""
        body = json.dumps({"method": method, "arguments": arguments})
        for _ in range(2):  # the first time it answers 409 with the session code to use
            status, text, answer = self._exchange(body, {"X-Transmission-Session-Id": self.session, **self.headers})
            if status != 409:
                break
            self.session = answer.get("X-Transmission-Session-Id", "")
        try:
            d = json.loads(text, object_hook=each)
        except ValueError as e:
            raise EngineError(f"Transmission: answer {status}") from e
        if d.get("result") != "success":
            raise EngineError(f"Transmission: {d.get('result')}")
        return d.get("arguments", {})

    def _torrents(self):
        return self._ask("torrent-get", fields=["hashString", "leftUntilDone", "sizeWhenDone", "uploadedEver",
                                                "rateDownload", "status", "peersConnected", "metadataPercentComplete", "downloadDir", "error"])["torrents"]

    def ready(self):
        if self.vpn and not os.path.exists(f"/sys/class/net/{self.vpn}"):
            raise EngineError("the VPN is off")
        self._ask("session-get", fields=["version"])
        return True

    def add(self, choice, paused=False, data=None):
        data = data or self.fetch(choice)
        check_chosen(data, choice["hash"])
        what = {"filename": data} if isinstance(data, str) else {"metainfo": base64.b64encode(data).decode()}
        d = self._ask("torrent-add", **what, paused=paused, **{"download-dir": f"{self.folder}/{choice['hash']}"})
        new = d.get("torrent-added")
        t = new or d.get("torrent-duplicate") or {}
        if t.get("hashString") != choice["hash"]:
            if new:
                self._ask("torrent-remove", ids=[new["hashString"]], **{"delete-local-data": False})  # the folder may hold good files
            raise EngineError("the torrent received is not the chosen one")

    def remove(self, hash_):
        """Removes the torrent and ONLY its files, which are in a folder of their own."""
        self._ask("torrent-remove", ids=[hash_], **{"delete-local-data": self._its_files(hash_)})
        self._clean(hash_)

    def _its_files(self, hash_):
        """Whether the program is the one that deletes the files."""
        return True

    def _clean(self, hash_):
        """Transmission leaves the folder there. rmdir removes it only if it is empty."""
        for _ in range(TRIES):
            try:
                return os.rmdir(os.path.join(self.folder, hash_))
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(STEP)

    @staticmethod
    def _no_listing(t):
        """A magnet just added: until the file list arrives, Transmission says 0 bytes are missing."""
        return t.get("metadataPercentComplete", 1) < 1

    def state(self):
        """missing is None if it is not known yet. lost: the program cannot find or write the files (error 3).
        Transmission then still says that 0 bytes are missing, even if there is nothing left."""
        lost = lambda t: t.get("error") == 3
        return {t["hashString"]: {"missing": None if self._no_listing(t) else t["sizeWhenDone"] if lost(t) else t["leftUntilDone"],
                                  "lost": lost(t), "uploaded": t["uploadedEver"],
                                  "speed": t["rateDownload"], "total": t["sizeWhenDone"],
                                  "verifying": t["status"] in (1, 2),
                                  "peer": t["peersConnected"]} for t in self._torrents()}

    def files(self, hash_):
        """[(path, bytes)], empty if the listing has not arrived yet."""
        def each(x):  # without the torrent's own folder
            return (x["name"].partition("/")[2] or x["name"], x["length"]) if "length" in x else x
        return [f for t in self._ask("torrent-get", each, ids=[hash_], fields=["files"])["torrents"] for f in t["files"]]

    def verify(self, hash_):
        """Reads all the files again and compares them with the torrent. Transmission downloads damaged pieces again by itself."""
        self._ask("torrent-verify", ids=[hash_])

    def reachable(self):
        """Whether the port can be reached from the internet. The Transmission project's service tests it. None = unknown."""
        def is_open(protocol):
            try:
                return bool(self._ask("port-test", ip_protocol=protocol).get("port-is-open"))
            except EngineError:
                return None
        return {"port": self._ask("session-get", fields=["peer-port"]).get("peer-port"),
                "ipv4": is_open("ipv4"), "ipv6": is_open("ipv6")}

    def copies(self, hash_):
        """How many complete copies each tracker reports, lowest first. Those that do not answer are left out."""
        seen = {}
        for t in self._ask("torrent-get", ids=[hash_], fields=["trackerStats"])["torrents"]:
            for r in t["trackerStats"]:
                if r["seederCount"] >= 0:
                    name = r["host"].split("//")[-1].rsplit(":", 1)[0]  # the same tracker can have several ports
                    seen[name] = max(seen.get(name, 0), r["seederCount"])
        return sorted(seen.values())

    def hold(self, hash_):
        self._ask("torrent-stop", ids=[hash_])

    def stop(self, download, everything, stopped=(), leave=()):
        """download=True stops only downloads, everything=True sharing too, stopped = those stopped by hand,
        leave = those being checked: stopping them would interrupt the check."""
        stopped, to_start = to_change([(t["hashString"], t["leftUntilDone"] > 0 or self._no_listing(t), t["status"] == 0) for t in self._torrents()],
                                      download, everything, stopped, leave)
        if stopped:
            self._ask("torrent-stop", ids=stopped)
        if to_start:
            self._ask("torrent-start", ids=to_start)

    def wake(self):
        """Announces again the active torrents that no tracker was ever told about, and that are not waiting to.
        Before 0.8.0 adding the account left them like that: they look fine, but nobody can find them."""
        def each(x):  # a tracker becomes True if it was told, or is about to be
            return bool(x["hasAnnounced"] or x["announceState"] or x["nextAnnounceTime"]) if "hasAnnounced" in x else x
        active = {t["hashString"] for t in self._torrents() if t["status"] in (4, 6)}
        silent = [t["hashString"] for t in self._ask("torrent-get", each, fields=["hashString", "trackerStats"])["torrents"]
                  if t["hashString"] in active and t["trackerStats"] and not any(t["trackerStats"])]
        if silent:
            log.warning("%d torrents were never announced: announcing them now", len(silent))
            self._ask("torrent-reannounce", ids=silent)

    def sign(self, hash_):
        """Adds the tracker with the user's account. True done, False it is not there, None no account connected."""
        if not self.announce:
            return None
        url = self.announce(hash_)
        if not url:
            return False
        t = self._ask("torrent-get", ids=[hash_], fields=["trackerList"])["torrents"]
        if not t:
            raise EngineError("torrent gone")
        # The same tracker without the account is removed, to avoid announcing twice.
        others = [r for r in t[0]["trackerList"].splitlines() if r.split("?")[0] != url.split("?")[0]]
        self._ask("torrent-set", ids=[hash_], trackerList="\n".join([*others, "", url]).strip())
        self._ask("torrent-reannounce", ids=[hash_])  # after a change of trackers Transmission stays silent
        return True

    def limits(self, upload_kbs, peer, download_kbs=0):
        """download_kbs=0 means no limit.
        Without pex-enabled=False Transmission keeps calling those who already have everything: with many archives
        they take all the places, and whoever wants to download is turned away."""
        self._ask("session-set", **{"pex-enabled": False, "speed-limit-up": upload_kbs, "speed-limit-up-enabled": True,
                                    "peer-limit-global": peer, "speed-limit-down": download_kbs,
                                    "speed-limit-down-enabled": download_kbs > 0})
