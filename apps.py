"""The torrent program the user already has: Transmission or qBittorrent, through its web address.

Everything in it that is not in Lastcopy's folder does not exist for Lastcopy: it is never stopped, changed or removed.
The user's own speed limits and VPN apply, not Lastcopy's."""
import base64
import http.client
import json
import os
import secrets
import shutil
import time
import urllib.parse
from contextlib import suppress

import sites
from engine import STEP, TRIES, EngineError, Transmission, check_chosen, fetch_torrent, to_change

TIMEOUT = 10
REST = 30          # after no answer it is not asked again for a while: the page must not wait for it every time
WRONG_KEY = 3600   # qBittorrent locks an address out after 5 wrong passwords
APPEARS = 5        # a torrent just added to qBittorrent takes a moment to be in the list


class App:
    """What the two have in common."""
    configured, vpn = True, ""

    def __init__(self, address, user, password, folder, own_folder, fetch=None, announce=None):
        """folder: Lastcopy's folder as the app sees it. own_folder: the same one as Lastcopy sees it."""
        self.secure, self.host, self.port, self.base = address
        self.user, self.password, self.folder, self.own_folder = user, password, folder, own_folder
        self.fetch, self.announce = fetch or fetch_torrent, announce
        self._rest_until, self._why = 0, ""

    def _open(self):
        return (http.client.HTTPSConnection if self.secure else http.client.HTTPConnection)(self.host, self.port, timeout=TIMEOUT)

    def _rest(self, seconds, why):
        self._rest_until, self._why = time.monotonic() + seconds, why
        return EngineError(why)

    def _http(self, method, path, body=None, headers=None):
        """(status, bytes, headers). EngineError if the app is not there."""
        if time.monotonic() < self._rest_until:
            raise EngineError(self._why)
        c = self._open()
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read(), r.headers
        except (OSError, http.client.HTTPException) as e:
            raise self._rest(REST, f"the app does not answer: {type(e).__name__}") from e
        finally:
            c.close()

    def _open_folder(self, hash_):
        """What is already there belongs to Lastcopy: without this the app could not write in it, or repair a damaged copy.
        Links are never followed: the user's files keep their permissions."""
        with suppress(FileNotFoundError):  # usually the app makes it
            for _, _, files, folder in os.fwalk(os.path.join(self.own_folder, hash_)):
                for name in (".", *files):
                    with suppress(OSError):  # a link, or made by the app itself
                        f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                        try:
                            os.fchmod(f, 0o1777 if name == "." else 0o666)
                        finally:
                            os.close(f)

    def _its_files(self, hash_):
        """Not if Lastcopy made the folder (copies, and links to the user's files): the app may not be able to, and would keep
        the torrent with an error. _clean does it."""
        try:
            return os.stat(os.path.join(self.own_folder, hash_)).st_uid != os.getuid()
        except OSError:
            return True

    def _clean(self, hash_):
        """The files made by Lastcopy (copies and links): the app may not have the permission to delete them. Links are not followed."""
        place = os.path.join(self.own_folder, hash_)
        for _ in range(TRIES):  # the app answers first and deletes later
            shutil.rmtree(place, ignore_errors=True)
            if not os.path.exists(place):
                return
            time.sleep(STEP)

    def limits(self, upload_kbs, peer, download_kbs=0):
        """They would apply to all the user's torrents: theirs count."""


class UserTransmission(App, Transmission):
    name = "Transmission"

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.session, self.path = "", self.base or "/transmission/rpc"
        if self.user or self.password:
            self.headers = {"Authorization": "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()}

    def _exchange(self, body, headers):
        status, text, answer = self._http("POST", self.path, body, headers)
        if status in (401, 403):
            raise self._rest(WRONG_KEY, "the app refuses the user name or the password")
        return status, text, answer

    def _is_ours(self, t):
        return t["downloadDir"].rstrip("/") == f"{self.folder}/{t['hashString']}"

    def _torrents(self):
        return [t for t in super()._torrents() if self._is_ours(t)]

    def _theirs(self, hash_):
        """True if the user has this torrent on their own account: it must not be touched."""
        return any(not self._is_ours(t) for t in self._ask("torrent-get", ids=[hash_], fields=["hashString", "downloadDir"])["torrents"])

    def probe(self):
        """EngineError with the reason, if it cannot be used."""
        version = str(self._ask("session-get", fields=["version"]).get("version", "")).partition(".")[0]
        if not version.isdigit() or int(version) < 4:
            raise EngineError("Transmission 4 or later is needed")
        try:
            room = self._ask("free-space", path=self.folder).get("size-bytes", -1)
        except EngineError:
            room = -1
        if room < 0:
            raise EngineError("the app does not see Lastcopy's folder")

    def add(self, choice, paused=False, data=None):
        if self._theirs(choice["hash"]):
            raise EngineError("the app already has this torrent, in another folder")
        self._open_folder(choice["hash"])
        super().add(choice, paused, data)

    def remove(self, hash_):
        if self._theirs(hash_):
            raise EngineError("this torrent belongs to the user, it stays")
        super().remove(hash_)


class QBittorrent(App):
    """qBittorrent 5 or later, web API v2."""
    name = "qBittorrent"

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.base, self._cookie = self.base.rstrip("/"), ""

    def _login(self):
        body = urllib.parse.urlencode({"username": self.user, "password": self.password})
        status, text, headers = self._http("POST", f"{self.base}/api/v2/auth/login", body, {"Content-Type": "application/x-www-form-urlencoded"})
        if status not in (200, 204) or text.strip() == b"Fails.":
            raise self._rest(WRONG_KEY, "the app refuses the user name or the password")
        self._cookie = (headers.get("Set-Cookie") or "").partition(";")[0]

    def _call(self, method, what, data=None, kind="application/x-www-form-urlencoded"):
        """The bytes of the answer. Logs in when needed, once."""
        if isinstance(data, dict):
            data = urllib.parse.urlencode(data)
        for again in (True, False):
            headers = {"Cookie": self._cookie} if self._cookie else {}
            status, text, _ = self._http(method, f"{self.base}/api/v2/{what}", data, {**headers, "Content-Type": kind} if data is not None else headers)
            if status not in (401, 403) or not again:
                break
            self._login()
        if status >= 300:
            raise EngineError(f"qBittorrent: answer {status}")
        return text

    def _json(self, what):
        try:
            return json.loads(self._call("GET", what))
        except ValueError as e:
            raise EngineError("qBittorrent: unexpected answer") from e

    def _all(self):
        """{v1 hash: torrent}. The code qBittorrent uses for itself is another one when the torrent is also v2."""
        return {t.get("infohash_v1") or t["hash"]: t for t in self._json("torrents/info")}

    def _is_ours(self, h, t):
        return t["save_path"].replace("\\", "/").rstrip("/") == f"{self.folder}/{h}"

    def _ours(self):
        return {h: t for h, t in self._all().items() if self._is_ours(h, t)}

    def _one(self, hash_):
        t = self._ours().get(hash_)
        if not t:
            raise EngineError("torrent gone")
        return t

    def _do(self, what, hashes, **other):
        self._call("POST", "torrents/" + what, {"hashes": "|".join(hashes), **other})

    def probe(self):
        self._rest_until = 0
        version = self._call("GET", "app/version").decode("utf-8", "replace").strip().lstrip("v").partition(".")[0]
        if not version.isdigit() or int(version) < 5:
            raise EngineError("qBittorrent 5 or later is needed")
        try:
            self._call("GET", "app/getDirectoryContent?" + urllib.parse.urlencode({"dirPath": self.folder, "mode": "dirs"}))
        except EngineError as e:
            raise EngineError("the app does not see Lastcopy's folder") from e

    def ready(self):
        self._call("GET", "app/version")
        return True

    def add(self, choice, paused=False, data=None):
        h = choice["hash"]
        data = data or self.fetch(choice)
        check_chosen(data, h)
        already = self._all().get(h)
        if already and not self._is_ours(h, already):
            raise EngineError("the app already has this torrent, in another folder")
        if already:
            return
        # -1 = no limit: with the user's own ones it could stop, or even delete, an archive that is still rare.
        fields = {"savepath": f"{self.folder}/{h}", "stopped": str(paused).lower(), "useDownloadPath": "false", "autoTMM": "false",
                  "contentLayout": "Original", "ratioLimit": "-1", "seedingTimeLimit": "-1", "inactiveSeedingTimeLimit": "-1",
                  "minSeedCountLimit": "-1"}  # from 5.4: the versions before ignore the names they do not know
        if isinstance(data, str):
            fields["urls"] = data
        self._open_folder(h)
        edge = secrets.token_hex(16)
        body = b"".join(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        if not isinstance(data, str):
            body += (f'--{edge}\r\nContent-Disposition: form-data; name="torrents"; filename="{h}.torrent"\r\n'
                     "Content-Type: application/x-bittorrent\r\n\r\n").encode() + data + b"\r\n"
        if self._call("POST", "torrents/add", body + f"--{edge}--\r\n".encode(), f"multipart/form-data; boundary={edge}").strip() == b"Fails.":
            raise EngineError("qBittorrent did not take the torrent")
        end = time.monotonic() + APPEARS
        while h not in self._ours():
            if time.monotonic() > end:
                raise EngineError("qBittorrent did not take the torrent")
            time.sleep(STEP)

    def remove(self, hash_):
        t = self._all().get(hash_)
        if t and not self._is_ours(hash_, t):
            raise EngineError("this torrent belongs to the user, it stays")
        if t:
            self._do("delete", [t["hash"]], deleteFiles=str(self._its_files(hash_)).lower())
        self._clean(hash_)

    @staticmethod
    def _no_listing(t):
        return t["state"] in ("metaDL", "forcedMetaDL")

    def state(self):
        lost = lambda t: t["state"] in ("error", "missingFiles")
        return {h: {"missing": None if self._no_listing(t) else t["size"] if lost(t) else t["amount_left"], "lost": lost(t), "uploaded": t["uploaded"], "speed": t["dlspeed"],
                    "total": t["size"], "verifying": t["state"].startswith("checking"), "peer": t["num_seeds"] + t["num_leechs"]}
                for h, t in self._ours().items()}

    def files(self, hash_):
        listing = self._json("torrents/files?hash=" + self._one(hash_)["hash"])
        return [(f["name"].partition("/")[2] or f["name"], f["size"]) for f in listing]

    def verify(self, hash_):
        self._do("recheck", [self._one(hash_)["hash"]])

    def wake(self):
        """qBittorrent announces by itself."""

    def hold(self, hash_):
        self._do("stop", [self._one(hash_)["hash"]])

    def stop(self, download, everything, stopped=(), leave=()):
        ours = self._ours()
        to_stop, to_start = to_change([(h, t["amount_left"] > 0 or self._no_listing(t), t["state"].startswith("stopped")) for h, t in ours.items()],
                                      download, everything, stopped, leave)
        for what, hashes in (("stop", to_stop), ("start", to_start)):
            if hashes:
                self._do(what, [ours[h]["hash"] for h in hashes])

    def _trackers(self, id_):
        return [t for t in self._json("torrents/trackers?hash=" + id_) if "://" in t["url"]]  # the others are DHT, PeX and LSD

    def copies(self, hash_):
        seen = {}
        for t in self._trackers(self._one(hash_)["hash"]):
            if t["num_seeds"] >= 0:
                name = urllib.parse.urlsplit(t["url"]).hostname  # the same tracker can have several ports
                seen[name] = max(seen.get(name, 0), t["num_seeds"])
        return sorted(seen.values())

    def sign(self, hash_):
        if not self.announce:
            return None
        url = self.announce(hash_)
        if not url:
            return False
        id_ = self._one(hash_)["hash"]
        old = [t["url"] for t in self._trackers(id_) if t["url"].split("?")[0] == url.split("?")[0] and t["url"] != url]
        self._call("POST", "torrents/addTrackers", {"hash": id_, "urls": url})
        if old:
            self._call("POST", "torrents/removeTrackers", {"hash": id_, "urls": "|".join(urllib.parse.quote(u, safe="") for u in old)})
        return True

    def reachable(self):
        """qBittorrent only says whether somebody managed to connect. None = unknown."""
        status = self._json("transfer/info").get("connection_status")
        return {"port": self._json("app/preferences").get("listen_port"), "ipv4": {"connected": True, "firewalled": False}.get(status), "ipv6": None}


PROGRAMS = {"transmission": (UserTransmission, 9091), "qbittorrent": (QBittorrent, 8080)}
