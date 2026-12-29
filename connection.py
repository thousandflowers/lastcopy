"""Which program downloads and shares: Lastcopy's own Transmission, the user's one, or none yet.

The page cannot install anything: it leaves an empty file, and a system service that takes no parameters does the rest
(lastcopy-transmission.service, or docker/start.sh in a container)."""
import json
import os
import urllib.parse

from config import ConfigError
from engine import EngineError, NoVPN, UserTransmission

CHOICE = "transmission-choice"  # written by install.sh: "yes", "package" (installed by Lastcopy) or "no", then the last error
REQUESTS = {"add": "transmission-add", "remove": "transmission-remove"}
MAX_TEXT = 300
BUSY = "Lastcopy is keeping archives: let them go first"


def read_address(text):
    """What the user writes -> (https, host, port, path). ConfigError if it is not an address."""
    u = urllib.parse.urlsplit(text if "://" in text else "http://" + text)
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in ("http", "https") or not u.hostname or port == -1 or u.username or u.query or u.fragment or not text.isprintable() or " " in text:
        raise ConfigError("the address must look like 127.0.0.1:9091")
    secure = u.scheme == "https"
    return secure, u.hostname, port or (443 if secure else 9091), u.path if u.path.strip("/") else "/transmission/rpc"


class Connection:
    def __init__(self, conf, data, folder, own, fetch=None, announce=None):
        """own: Lastcopy's Transmission, used unless the user chose something else."""
        self.conf, self.data, self.folder, self.own, self.fetch, self.announce = conf, data, folder, own, fetch, announce
        self.none, self._app, self._seen = NoVPN(), None, None

    def _path(self, name):
        return os.path.join(self.data, name)

    def _choice(self):
        """("yes", "package" or "no", last error). Without the file it is an installation from before the choice existed."""
        try:
            with open(os.path.join(self.conf, CHOICE), encoding="utf-8") as f:
                words = f.read().split()
        except FileNotFoundError:
            words = []
        return words[0] if words else "yes", words[1] if len(words) > 1 else ""

    def _saved(self):
        try:
            with open(self._path("app.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def _make(self, a):
        return UserTransmission(read_address(a["address"]), a["user"], a["password"], a["folder"], fetch=self.fetch, announce=self.announce)

    def engine(self):
        """The one to use now."""
        saved = self._saved()
        if saved:
            if saved != self._seen:
                self._app, self._seen = self._make(saved), saved
                try:
                    self._share_folder(True)  # an update puts the usual permissions back
                except ConfigError:
                    self._seen = None  # the disk is not there yet: try again at the next round
            return self._app
        return self.own if self._choice()[0] != "no" else self.none

    def state(self):
        """For the page. The password never leaves."""
        saved, (choice, error) = self._saved(), self._choice()
        waiting = next((k for k, name in REQUESTS.items() if os.path.exists(self._path(name))), "")
        return {"kind": "app" if saved else "own" if choice != "no" else "none", "doing": waiting, "error": "" if waiting else error,
                "address": saved["address"] if saved else "", "user": saved["user"] if saved else "",
                "folder": saved["folder"] if saved else self.folder}

    # ---------- commands of the page ----------
    def command(self, action, d, busy):
        """busy: there are archives kept or approved. Raises ConfigError with the reason, if it cannot be done."""
        now = self.state()
        if now["doing"]:
            raise ConfigError("one moment, the last change is not finished yet")
        if action == "engine_connect":
            return self._connect(d, now, busy)
        if busy:
            raise ConfigError(BUSY)
        if action == "engine_disconnect" and now["kind"] == "app":
            os.remove(self._path("app.json"))
            self._share_folder(False)
            return "App disconnected"
        if action == "engine_add" and now["kind"] == "none":
            return self._ask("add")
        if action == "engine_remove" and now["kind"] == "own":
            return self._ask("remove")
        raise ConfigError("this does not apply now, reload the page")

    def _ask(self, what):
        with open(self._path(REQUESTS[what]), "w", encoding="utf-8"):
            return "Request sent, it takes a few minutes"

    def _connect(self, d, now, busy):
        if now["kind"] == "own":
            raise ConfigError("remove Lastcopy's Transmission first")
        a = {k: d.get(k, "").strip() for k in ("address", "user", "folder")} | {"password": d.get("password", "")}
        if any(len(x) > MAX_TEXT for x in a.values()):
            raise ConfigError("one of the values is too long")
        before = self._saved()
        if before and not a["password"] and a["address"] == before["address"]:  # the page never shows it: empty = as before, but only for the same address
            a["password"] = before["password"]
        a["folder"] = a["folder"].rstrip("/") or self.folder
        if not a["folder"].startswith("/"):
            raise ConfigError("the folder must be a full path")
        if busy and before and a["folder"] != before["folder"]:
            raise ConfigError(BUSY)
        read_address(a["address"])
        app = self._make(a)
        try:
            app.probe()
        except EngineError as e:
            raise ConfigError(str(e)) from e
        self._share_folder(True)
        path = self._path("app.json")
        with open(os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(a, f)
        os.replace(path + ".new", path)
        return "App connected"

    def _share_folder(self, on):
        """The user's app runs as somebody else and must write here. Like /tmp: everyone adds, nobody removes what is not theirs."""
        try:
            os.chmod(self.folder, 0o1777 if on else 0o755)
        except OSError as e:
            if on:
                raise ConfigError("the disk is not responding, nothing was changed") from e
