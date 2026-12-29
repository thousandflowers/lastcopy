"""Page files and JSON for the home network. Looking is free. Commands, and the paths of the user's files, need the password."""
import base64
import binascii
import hmac
import ipaddress
import json
import logging
import os
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import state
from topics import TOPICS
from brain import NOT_FOUND
from config import ConfigError
from languages import PHRASES
from mine import MineError

log = logging.getLogger("lastcopy")
MAX_BODY = 16384  # "Approve all" sends the ids in groups of 300, see page.js
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = ("page.html", "text/html; charset=utf-8")
FILES = {"/": PAGE, "/command": PAGE, "/page.js": ("page.js", "text/javascript; charset=utf-8"),
         "/adopt": ("adopt.html", "text/html; charset=utf-8"), "/adopt.js": ("adopt.js", "text/javascript; charset=utf-8"),
         "/mine.js": ("mine.js", "text/javascript; charset=utf-8"), "/language.js": ("language.js", "text/javascript; charset=utf-8"),
         "/dodo.js": ("dodo.js", "text/javascript; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml"),
         "/font.woff2": ("font.woff2", "font/woff2")}
JSON = "application/json; charset=utf-8"


def create_server(address, brain, password, networks, host=None):
    """host: the address:port written in the browser, if it is not the one the server listens on."""
    networks = [ipaddress.ip_network(r) for r in networks]

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def _reply(self, code, body, kind="text/plain; charset=utf-8", **headers):
            data = body if isinstance(body, bytes) else body.encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": len(data), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self'; "
                         "form-action 'self'; frame-ancestors 'none'",
                         **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
                self.send_header(k, str(v))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _from_home(self):
            ip = ipaddress.ip_address(self.client_address[0])
            name = host or "{}:{}".format(*self.server.server_address)
            # Checking Host stops sites that pretend to be this address.
            if any(ip in r for r in networks) and self.headers.get("Host") == name:
                return True
            self._reply(403, "Only from the home network")
            return False

        def _password_ok(self):
            try:
                kind, encoded = self.headers.get("Authorization", "").split(" ", 1)
                data = base64.b64decode(encoded, validate=True).split(b":", 1)[1] if kind == "Basic" else b""
            except (ValueError, IndexError, binascii.Error):
                return False
            if hmac.compare_digest(data, password.encode()):
                return True
            time.sleep(1)
            return False

        def _locked(self):
            """True without the right password. Nobody is asked for it here: the page opens for everyone."""
            return "Authorization" not in self.headers or not self._password_ok()

        def do_GET(self):
            if not self._from_home():
                return
            path = self.path.partition("?")[0]
            if path == "/state.json":
                s = state.build(brain, time.time(), locked=self._locked())
                return self._reply(200, json.dumps(s, ensure_ascii=False, indent=1), JSON)
            if path == "/progress.json":
                return self._reply(200, json.dumps(state.progress(brain)), JSON)
            if path == "/contents.json":
                asked = urllib.parse.parse_qs(self.path.partition("?")[2]).get("id", [""])[0]
                return self._reply(200, json.dumps(brain.contents(asked) or {}, ensure_ascii=False), JSON)
            if path == "/mine.json" and self._locked():
                m = brain.mine.state()
                names = [t["name"] for t in [*m["jobs"], *(m["search"] or {"found": []})["found"]]]
                return self._reply(401, json.dumps({"locked": True, "names": names}, ensure_ascii=False), JSON)
            if path in ("/mine.json", "/rare.json", "/expect.json"):
                asked = urllib.parse.parse_qs(self.path.partition("?")[2]).get("id", [""])[0]
                try:
                    answer = {"/mine.json": brain.mine.state, "/rare.json": brain.mine.rare,
                              "/expect.json": lambda: brain.mine.expect(asked)}[path]()
                except MineError as e:
                    return self._reply(404, str(e))
                return self._reply(200, json.dumps(answer, ensure_ascii=False), JSON)
            if path == "/sources.json":
                with brain.lock:
                    listing = brain.sources.listing(brain.conf)
                return self._reply(200, json.dumps(listing, ensure_ascii=False), JSON)
            if path == "/topics.json":
                entries = [{"id": a["id"], "name": a["name"]} for a in TOPICS]
                return self._reply(200, json.dumps(entries, ensure_ascii=False), JSON)
            if path not in FILES:
                return self._reply(404, "Not found")
            name, kind = FILES[path]
            with open(os.path.join(HERE, name), "rb") as f:
                data = f.read()
            if name == "language.js":
                data = f"const PHRASES = {json.dumps(PHRASES, ensure_ascii=False)};\n".encode() + data
            # The font never changes: the browser keeps it.
            keep = {"Cache_Control": "max-age=31536000"} if kind == "font/woff2" else {}
            self._reply(200, data, kind, **keep)

        do_HEAD = do_GET

        def do_PUT(self):
            """One file of an archive the user already has. Which one is a number: the path is decided here."""
            if not self._from_home():
                return
            path, _, query = self.path.partition("?")
            if self.headers.get("Origin") != "http://" + self.headers["Host"] or path != "/upload":
                return self._reply(403, "Command refused")
            if not self._password_ok():
                return self._reply(401, "Password needed", WWW_Authenticate='Basic realm="Lastcopy"')
            q = dict(urllib.parse.parse_qsl(query))
            try:
                brain.mine.receive(q.get("id", ""), int(q.get("n", "")), int(self.headers.get("Content-Length", "")), self.rfile.read)
            except (MineError, ValueError) as e:
                return self._reply(400, str(e))
            except OSError as e:
                log.warning("file not received: %s", e)
                return self._reply(500, "Not received")
            self._reply(200, "ok")

        def do_POST(self):
            if not self._from_home():
                return
            if self.headers.get("Origin") != "http://" + self.headers["Host"] or self.path != "/command":
                return self._reply(403, "Command refused")
            if not self._password_ok():
                return self._reply(401, "Password needed", WWW_Authenticate='Basic realm="Lastcopy"')
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY:
                return self._reply(400, "Invalid request")
            d = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode("utf-8", "replace")))
            now = time.time()
            code, action, hash_ = 200, d.get("action", ""), d.get("id", "")
            try:
                if action in ("save", "reset"):
                    message = brain.save_settings(d if action == "save" else None, now)
                elif action in ("preferences", "reset_preferences", "source", "source_priority", "source_name", "add_source", "topics"):
                    message = brain.change_sources(action, d, now)
                elif action in ("engine_connect", "engine_disconnect", "engine_add", "engine_remove"):
                    message = brain.change_engine(action, d)
                elif action in ("mine_look", "mine_stop", "mine_use", "mine_start", "mine_sent", "mine_dismiss"):
                    {"mine_look": lambda: brain.mine.look(d.get("path", "")), "mine_stop": brain.mine.stop,
                     "mine_use": lambda: brain.mine.use(hash_, d.get("way", "")), "mine_start": lambda: brain.mine.start_upload(hash_),
                     "mine_sent": lambda: brain.mine.sent(hash_), "mine_dismiss": lambda: brain.mine.dismiss(hash_)}[action]()
                    message = ""
                elif action == "login":  # the browser has just asked for the password: from now on it sends it
                    message = ""
                else:
                    message = brain.command(action, hash_, now)
            except MineError as e:
                code, message = 400, str(e)
            except ConfigError as e:
                code, message = 400, str(e) if action.startswith("engine_") else f"Not saved: {e}"
            ok = code == 200 and message not in (NOT_FOUND, "Unknown command")
            self._reply(code, json.dumps({"ok": ok, "message": message,
                                          "state": state.build(brain, now)}, ensure_ascii=False), JSON)

        def log_message(self, template, *args):
            log.debug(template, *args)

    return ThreadingHTTPServer(address, Handler)
