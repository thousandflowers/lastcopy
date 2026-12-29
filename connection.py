"""Which program downloads and shares: Lastcopy's own Transmission, the user's one, or none yet.

The page cannot install anything: it leaves an empty file, and a system service that takes no parameters does the rest
(lastcopy-transmission.service, or docker/start.sh in a container)."""
import json
import os
import urllib.parse

from apps import PROGRAMS
from config import ConfigError
from engine import EngineError, NoVPN

CHOICE = "transmission-choice"  # written by install.sh: "yes", "package" (installed by Lastcopy) or "no", then the last error
REQUESTS = {"add": "transmission-add", "remove": "transmission-remove"}
MAX_TEXT = 300
BUSY = "Lastcopy is keeping archives: let them go first"


def read_address(text, usual_port):
    """What the user writes -> (https, host, port, path). ConfigError if it is not an address."""
    u = urllib.parse.urlsplit(text if "://" in text else "http://" + text)
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in ("http", "https") or not u.hostname or port == -1 or u.username or u.query or u.fragment or not text.isprintable() or " " in text:
        raise ConfigError("the address must look like 127.0.0.1:9091")
    secure = u.scheme == "https"
    return secure, u.hostname, port or (443 if secure else usual_port), u.path if u.path.strip("/") else ""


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
        kind, port = PROGRAMS[a["program"]]
        return kind(read_address(a["address"], port), a["user"], a["password"], a["folder"], self.folder, fetch=self.fetch, announce=self.announce)

    def _asked(self):
        return next((k for k, name in REQUESTS.items() if os.path.exists(self._path(name))), "")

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
        # While it is being added or removed nothing may start.
        return self.none if self._asked() or self._choice()[0] == "no" else self.own

    def state(self):
        """For the page. The password never leaves."""
        saved, (choice, error), asked = self._saved(), self._choice(), self._asked()
        return {"kind": "app" if saved else "own" if choice != "no" else "none", "doing": asked, "error": "" if asked else error,
                **{k: saved[k] if saved else "" for k in ("program", "address", "user")}, "folder": saved["folder"] if saved else self.folder}

    # ---------- commands of the page ----------
    def try_app(self, d):
        """Checks what the user wrote by asking the app. ConfigError with the reason, if it cannot be used. It changes nothing."""
        a = {k: d.get(k, "").strip() for k in ("program", "address", "user", "folder")} | {"password": d.get("password", "")}
        if a["program"] not in PROGRAMS or any(len(x) > MAX_TEXT or not x.isprintable() for x in a.values()):
            raise ConfigError("one of the values is not valid")
        before = self._saved()
        # The page never shows the password: empty means as before, but only for the same address.
        if before and not a["password"] and all(a[k] == before[k] for k in ("program", "address", "user")):
            a["password"] = before["password"]
        a["folder"] = a["folder"].rstrip("/") or self.folder
        if not a["folder"].startswith("/"):
            raise ConfigError("the folder must be a full path")
        try:
            self._make(a).probe()
        except EngineError as e:
            raise ConfigError(str(e)) from e
        return a

    def command(self, action, app, busy):
        """app: what try_app returned. busy: there are archives kept or approved. ConfigError with the reason, if it cannot be done."""
        kind, before = self.state()["kind"], self._saved()
        if self._asked():
            raise ConfigError("one moment, the last change is not finished yet")
        if action == "engine_connect" and kind != "own":
            if busy and before and app["folder"] != before["folder"]:
                raise ConfigError(BUSY)
            return self._connect(app)
        if busy:
            raise ConfigError(BUSY)
        if action == "engine_disconnect" and kind == "app":
            os.remove(self._path("app.json"))
            self._share_folder(False)
            return "App disconnected"
        if (action, kind) in (("engine_add", "none"), ("engine_remove", "own")):
            with open(self._path(REQUESTS[action.removeprefix("engine_")]), "w", encoding="utf-8"):
                return "Request sent, it takes a few minutes"
        raise ConfigError("this does not apply now, reload the page")

    def _connect(self, app):
        self._share_folder(True)
        path = self._path("app.json")
        with open(os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(app, f)
        os.replace(path + ".new", path)
        return "App connected"

    def _share_folder(self, on):
        """The user's app runs as somebody else and must write here. Like /tmp: everyone adds, nobody removes what is not theirs."""
        try:
            os.chmod(self.folder, 0o1777 if on else 0o755)
        except OSError as e:
            if on:
                raise ConfigError("the disk is not responding, nothing was changed") from e
