"""The torrent program of the user: Lastcopy touches only its own torrents, and never the settings."""
import base64
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import apps
import state
from config import ConfigError
from connection import Connection, read_address
from engine import EngineError
from sites import fingerprint
from test_lastcopy import HERE, Base, FakeEngine

FILE = b"d8:announce10:udp://a:1/4:infod6:lengthi5e4:name1:x12:piece lengthi16384e6:pieces20:" + b"p" * 20 + b"ee"
OURS, THEIRS = fingerprint(FILE)[0], "f" * 40


class WithFolder(unittest.TestCase):
    def folder_of_its_own(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name


class FakeApp(WithFolder):
    """Both programs behind one web address, with a torrent of the user already inside."""
    def setUp(self):
        self.asked, self.version, self.sees, self.logins = [], {"t": "4.1.0", "q": "v5.0.4"}, True, 0
        self.folder = self.folder_of_its_own()
        self.inside = {THEIRS: {"dir": "/home/me/films", "state": "stalledUP"}}
        probe = self

        class G(BaseHTTPRequestHandler):
            def answer(self, code, body=b"", **headers):
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/api/v2/"):
                    return probe.qbittorrent(self, urllib.parse.urlsplit(self.path), body)
                return probe.transmission(self, body)

            do_GET = do_POST

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.address = f"127.0.0.1:{s.server_port}"

    def transmission(self, h, body):
        if h.headers["Authorization"] != "Basic " + base64.b64encode(b"me:key").decode():
            return h.answer(401)
        if h.headers["X-Transmission-Session-Id"] != "s":
            return h.answer(409, X_Transmission_Session_Id="s")
        q = json.loads(body)
        what, a = q["method"], q["arguments"]
        self.asked.append((what, a.get("ids")))
        r, result = {}, "success"
        if what == "torrent-get":
            r = {"torrents": [{"hashString": k, "downloadDir": v["dir"], "leftUntilDone": v.get("left", 5), "error": v.get("error", 0), "sizeWhenDone": 5, "uploadedEver": 1,
                               "rateDownload": 2, "status": 4, "peersConnected": 3} for k, v in self.inside.items() if k in a.get("ids", [k])]}
        elif what == "session-get":
            r = {"version": self.version["t"] + " (abc)"}
        elif what == "free-space":
            r, result = {"size-bytes": 9}, "success" if self.sees else "No such file or directory"
        elif what == "torrent-add":
            self.inside[OURS] = {"dir": a["download-dir"], "state": "downloading"}
            r = {"torrent-added": {"hashString": OURS}}
        elif what == "torrent-remove":
            self.files_too = a["delete-local-data"]
            for k in a["ids"]:
                del self.inside[k]
        h.answer(200, json.dumps({"result": result, "arguments": r}).encode())

    def qbittorrent(self, h, url, body):
        what = url.path.removeprefix("/api/v2/")
        if what == "auth/login":
            self.logins += 1
            good = dict(urllib.parse.parse_qsl(body.decode())) == {"username": "me", "password": "key"}
            return h.answer(200, b"Ok." if good else b"Fails.", **({"Set_Cookie": "SID=1; HttpOnly"} if good else {}))
        if h.headers["Cookie"] != "SID=1":
            return h.answer(403)
        if what == "torrents/add":
            self.fields = {k.decode(): v for k, v in
                           re.findall(rb'name="(\w+)"(?:; filename="[^"]+"\r\n[^\r]+)?\r\n\r\n(.*?)\r\n--', body, re.S)}
            self.asked.append((what, None))
            self.inside[OURS] = {"dir": self.fields["savepath"].decode(), "state": "downloading"}
            return h.answer(200, b"Ok.")
        d = dict(urllib.parse.parse_qsl(body.decode()))
        self.asked.append((what, d.get("hashes", d.get("hash"))))
        if what == "torrents/delete":
            self.files_too = d["deleteFiles"] == "true"
            for k in d["hashes"].split("|"):
                del self.inside[k[1:]]
        if what == "app/getDirectoryContent":
            return h.answer(200 if self.sees else 404, b"[]")
        r = {"app/version": self.version["q"],
             "torrents/info": json.dumps([{"hash": "2" + k, "infohash_v1": k, "save_path": v["dir"], "state": v["state"], "amount_left": v.get("left", 5), "size": 5,
                                           "uploaded": 1, "dlspeed": 2, "num_seeds": 1, "num_leechs": 2} for k, v in self.inside.items()]),
             "torrents/trackers": json.dumps([{"url": "** [DHT] **", "num_seeds": 90}, {"url": "udp://a:1/x", "num_seeds": 4},
                                              {"url": "udp://a:2/x", "num_seeds": 7}, {"url": "https://b/announce.php", "num_seeds": 2},
                                              {"url": "udp://c:1", "num_seeds": -1}]),
             "torrents/files": json.dumps([{"name": "n/a/x.pdf", "size": 5}, {"name": "alone.iso", "size": 9}])}.get(what, "")
        h.answer(200, r.encode())

    def app(self, program, password="key"):
        kind, port = apps.PROGRAMS[program]
        return kind(read_address(self.address, port), "me", password, self.folder, self.folder, fetch=lambda s: FILE)


class UserApps(FakeApp):
    def each(self):
        for program in apps.PROGRAMS:
            self.asked.clear()
            self.inside = {THEIRS: self.inside[THEIRS]}
            yield program, self.app(program)

    def test_the_torrents_of_the_user_do_not_exist(self):
        for program, m in self.each():
            with self.subTest(program):
                m.probe()
                self.assertTrue(m.ready())
                self.assertEqual(m.state(), {})
                m.add({"hash": OURS})
                self.assertEqual(m.state(), {OURS: {"missing": 5, "lost": False, "uploaded": 1, "speed": 2, "total": 5, "verifying": False, "peer": 3}})
                m.limits(1, 1, 1)
                m.stop(download=False, everything=True)
                m.stop(download=True, everything=True, stopped=[THEIRS])
                self.assertRaises(EngineError, m.remove, THEIRS)
                m.remove(OURS)
                self.assertEqual(list(self.inside), [THEIRS])
                changes = [w for w in self.asked if not re.search("get|info|version|free-space|Content|add", w[0])]
                self.assertTrue(changes)
                self.assertFalse([w for w in changes if THEIRS in str(w[1])], changes)
                self.assertFalse([w for w in changes if "session" in w[0] or "references" in w[0]])

    def test_a_torrent_the_user_already_has_is_not_taken(self):
        for program, m in self.each():
            with self.subTest(program):
                self.inside[OURS] = {"dir": "/home/me", "state": "stalledUP"}
                self.assertRaises(EngineError, m.add, {"hash": OURS})
                self.assertEqual(self.inside[OURS]["dir"], "/home/me")

    def test_the_app_can_write_in_a_folder_already_there(self):
        for program, m in self.each():  # left empty by another program, it belongs to Lastcopy
            with self.subTest(program):
                place = os.path.join(self.folder, OURS)
                os.makedirs(place, 0o755, exist_ok=True)
                m.add({"hash": OURS})
                self.assertEqual(os.stat(place).st_mode & 0o7777, 0o1777)
                m.remove(OURS)

    def test_the_app_can_repair_a_copy_but_not_the_users_files(self):
        for program, m in self.each():
            with self.subTest(program):
                place, film = os.path.join(self.folder, OURS), os.path.join(self.folder, "film")
                os.makedirs(place + "/n", 0o755)
                for path in (film, place + "/n/copy"):
                    with open(path, "w"):
                        os.chmod(path, 0o644)
                os.symlink(film, place + "/n/link")
                os.symlink(self.folder_of_its_own(), place + "/outside")
                m.add({"hash": OURS})
                mode = lambda path: oct(os.stat(path).st_mode & 0o7777)
                self.assertEqual([mode(p) for p in (place + "/n", place + "/n/copy", film, place + "/outside")], ["0o1777", "0o666", "0o644", "0o700"])
                m.remove(OURS)

    def test_the_app_never_deletes_what_lastcopy_put_there(self):
        """Links to the user's files, or copies: the app could not delete them, and would keep the torrent with an error."""
        for program, m in self.each():
            for made_by_us in (True, False):
                with self.subTest(program, made_by_us=made_by_us):
                    m.add({"hash": OURS})
                    place, film = os.path.join(self.folder, OURS), os.path.join(self.folder, "film")
                    os.makedirs(place + "/n")
                    with open(film, "w"):
                        os.symlink(film, place + "/n/film")
                    with unittest.mock.patch("os.getuid", lambda: os.stat(self.folder).st_uid + (not made_by_us)):
                        m.remove(OURS)
                    self.assertEqual((self.files_too, os.path.exists(place), os.path.exists(film)), (not made_by_us, False, True))

    def test_finished_with_an_error_on_the_files_is_not_complete(self):
        for program, m in self.each():  # Transmission says 0 bytes are missing even if it could not write any
            for problem in ({"error": 3, "state": "error"}, {"error": 3, "state": "missingFiles"}):
                with self.subTest(program, **problem):
                    self.inside[OURS] = {"dir": f"{self.folder}/{OURS}", "left": 0, **problem}
                    self.assertEqual(m.state()[OURS]["missing"], 5)
            self.inside[OURS] = {"dir": f"{self.folder}/{OURS}", "left": 0, "error": 2, "state": "stalledUP"}  # only the tracker
            self.assertEqual(m.state()[OURS]["missing"], 0)

    def test_reasons_it_cannot_be_used(self):
        for program, m in self.each():
            with self.subTest(program):
                self.sees = False
                self.assertRaisesRegex(EngineError, "folder", m.probe)
                self.sees, self.version = True, {"t": "3.00", "q": "v4.6.7"}
                self.assertRaisesRegex(EngineError, "or later", m.probe)
                self.version = {"t": "4.0.6", "q": "v5.1.0"}

    def test_a_wrong_password_is_tried_once(self):
        m = self.app("qbittorrent", "wrong")
        for _ in range(8):  # after 5 qBittorrent locks the address out, for the user's browser too
            self.assertRaisesRegex(EngineError, "password", m.ready)
        self.assertEqual(self.logins, 1)
        self.assertRaisesRegex(EngineError, "password", self.app("transmission", "wrong").probe)

    def test_an_app_that_is_off_is_not_asked_every_time(self):
        for program, (kind, _) in apps.PROGRAMS.items():
            with self.subTest(program):
                m = kind((False, "127.0.0.1", 9, ""), "", "", "/x", "/x")
                self.assertRaises(EngineError, m.ready)
                m._open = lambda: self.fail("asked again at once")
                self.assertRaises(EngineError, m.ready)

    def test_qbittorrent_never_stops_a_rare_archive_by_itself(self):
        m = self.app("qbittorrent")
        m.add({"hash": OURS}, paused=True)
        self.assertEqual({k: self.fields[k] for k in ("ratioLimit", "seedingTimeLimit", "inactiveSeedingTimeLimit", "minSeedCountLimit", "stopped")},
                         {"ratioLimit": b"-1", "seedingTimeLimit": b"-1", "inactiveSeedingTimeLimit": b"-1", "minSeedCountLimit": b"-1", "stopped": b"true"})
        self.assertEqual(self.fields["torrents"], FILE)
        self.assertRaisesRegex(EngineError, "not the chosen", m.add, {"hash": "a" * 40})

    def test_qbittorrent_copies_files_and_account(self):
        m = self.app("qbittorrent")
        m.add({"hash": OURS})
        self.assertEqual(m.copies(OURS), [2, 7])  # the highest for each tracker, without DHT and those that do not know
        self.assertEqual(m.files(OURS), [("a/x.pdf", 5), ("alone.iso", 9)])
        m.verify(OURS)
        self.assertEqual(self.asked[-1], ("torrents/recheck", "2" + OURS))
        m.hold(OURS)
        self.assertEqual(self.asked[-1], ("torrents/stop", "2" + OURS))
        m.announce = lambda h: "https://b/announce.php?passkey=1"
        self.assertTrue(m.sign(OURS))
        self.assertEqual([w for w, _ in self.asked[-2:]], ["torrents/addTrackers", "torrents/removeTrackers"])


class Choosing(FakeApp):
    def setUp(self):
        super().setUp()
        self.conf, self.data = self.folder_of_its_own(), self.folder_of_its_own()
        self.own = FakeEngine()
        self.c = Connection(self.conf, self.data, self.folder, self.own)

    def choose(self, text):
        with open(self.conf + "/transmission-choice", "w", encoding="utf-8") as f:
            f.write(text)

    def do(self, action, busy=False, **d):
        written = {"program": "qbittorrent", "address": self.address, "user": "me", "password": "key", **d}
        return self.c.command(action, self.c.try_app(written) if action == "engine_connect" else None, busy)

    def test_an_installation_from_before_keeps_its_transmission(self):
        self.assertIs(self.c.engine(), self.own)
        self.assertEqual(self.c.state()["kind"], "own")

    def test_connects_and_the_password_never_leaves(self):
        self.choose("no\n")
        self.assertFalse(self.c.engine().configured)
        self.do("engine_connect")
        self.assertEqual(self.c.engine().name, "qBittorrent")
        self.assertEqual(os.stat(self.data + "/app.json").st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.folder).st_mode & 0o7777, 0o1777)
        self.assertNotIn("key", self.c.state().values())
        self.assertNotIn("password", self.c.state())
        self.do("engine_connect", password="")  # as before
        self.assertRaises(ConfigError, self.do, "engine_connect", password="", address="127.0.0.1:9")  # another address does not receive it
        self.assertRaises(ConfigError, self.do, "engine_connect", busy=True, folder="/elsewhere")
        self.assertRaises(ConfigError, self.do, "engine_disconnect", busy=True)
        self.do("engine_disconnect")
        self.assertEqual((self.c.state()["kind"], os.stat(self.folder).st_mode & 0o7777), ("none", 0o755))

    def test_removal_is_only_a_request_and_never_with_archives(self):
        self.choose("package\n")
        self.assertRaisesRegex(ConfigError, "keeping", self.do, "engine_remove", busy=True)
        self.assertEqual(os.listdir(self.data), [])
        self.do("engine_remove")
        self.assertEqual((os.listdir(self.data), os.path.getsize(self.data + "/transmission-remove")), (["transmission-remove"], 0))
        self.assertFalse(self.c.engine().configured)  # meanwhile nothing can start
        self.assertRaises(ConfigError, self.do, "engine_remove")
        self.assertRaises(ConfigError, self.do, "engine_connect")

    def test_addresses(self):
        self.assertEqual(read_address("10.0.0.5", 8080), (False, "10.0.0.5", 8080, ""))
        self.assertEqual(read_address("https://nas.local/qb/", 8080), (True, "nas.local", 443, "/qb/"))
        for wrong in ("", "ftp://a", "http://u:p@a", "a:99999", "a b", "a?x=1", "http://"):
            with self.subTest(wrong), self.assertRaises(ConfigError):
                read_address(wrong, 1)


class InTheBrain(Base):
    def test_archives_in_care_lock_the_program(self):
        with tempfile.TemporaryDirectory() as d:
            self.brain.connection = Connection(d, d, d, self.m)
            now = self.keep()
            self.assertRaisesRegex(ConfigError, "keeping", self.brain.change_engine, "engine_remove", {})
            s = state.build(self.brain, now)
            self.assertEqual((s["engine"]["kind"], s["engine_locked"], s["vpn"]), ("own", True, "active"))


class Service(WithFolder):
    """transmission.sh with every system command replaced by one that writes down what it was asked."""
    def setUp(self):
        self.d = self.folder_of_its_own()
        for x in ("data", "own/torrents", "own/resume", "source", "bin"):
            os.makedirs(f"{self.d}/{x}")
        with open(f"{HERE}/transmission.sh", encoding="utf-8") as f:
            text = f.read()
        for a, b in (("/var/lib/lastcopy-download", "own"), ("/var/lib/lastcopy", "data"), ("/etc/lastcopy/", ""), ("/opt/lastcopy/source", "source")):
            self.assertIn(a, text)
            text = text.replace(a, f"{self.d}/{b}")
        self.write("run.sh", text)
        extra = {"systemctl": f'[ "$1" != is-enabled ] || cat {self.d}/enabled\n', "pgrep": "exit 1\n"}
        for name in ("systemctl", "apt-get", "dpkg", "pgrep"):
            self.write(f"bin/{name}", f'#!/bin/sh\necho "{name} $*" >> {self.d}/log\n' + extra.get(name, ""))
            os.chmod(f"{self.d}/bin/{name}", 0o755)
        self.write("enabled", "masked\n")
        self.write("source/install.sh", f'echo "install $(cat {self.d}/transmission-choice)" >> {self.d}/log\n')

    def write(self, name, text):
        with open(f"{self.d}/{name}", "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(f"{self.d}/{name}", encoding="utf-8") as f:
            return f.read()

    def run_it(self, choice, *requests):
        self.write("transmission-choice", choice + "\n")
        self.write("log", "")
        for r in requests:
            self.write(f"data/transmission-{r}", "what is written here is never read")
        subprocess.run(["sh", f"{self.d}/run.sh"], env={"PATH": f"{self.d}/bin:/usr/bin:/bin"}, check=True, capture_output=True)
        self.assertEqual(os.listdir(self.d + "/data"), [])  # or systemd would start it again forever
        return self.read("transmission-choice").strip(), self.read("log")

    def test_adds_only_when_it_is_missing(self):
        choice, log = self.run_it("no", "add")
        self.assertEqual((choice, "install yes" in log), ("yes", True))
        self.assertEqual(self.run_it("yes", "add"), ("yes", ""))

    def test_removes_the_package_only_if_lastcopy_installed_it(self):
        choice, log = self.run_it("package", "remove")
        self.assertEqual((choice, "dpkg --remove transmission-daemon" in log), ("no", True))
        choice, log = self.run_it("yes", "remove")
        self.assertEqual((choice, "install no" in log, "dpkg" in log), ("no", True, False))
        self.write("enabled", "enabled\n")  # the user started to use it
        self.assertNotIn("dpkg", self.run_it("package", "remove")[1])

    def test_archives_block_the_removal_whatever_the_page_says(self):
        self.write("own/torrents/a.torrent", "x")
        choice, log = self.run_it("package", "remove")
        self.assertEqual((choice, "install" in log, "dpkg" in log), ("package busy", False, False))
        self.assertNotIn("stop", log)  # the downloads are not interrupted

    def test_a_failure_leaves_what_there_was(self):
        self.write("source/install.sh", "exit 1\n")
        self.assertEqual(self.run_it("no", "add")[0], "no failed")
        choice, log = self.run_it("package", "remove")
        self.assertEqual((choice, "dpkg" in log), ("package failed", False))


if __name__ == "__main__":
    unittest.main()
