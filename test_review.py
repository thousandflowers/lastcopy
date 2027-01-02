"""The defects found by a review of brain.py and install.sh before the announcement. Each test failed before its fix."""
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import suppress

import config
import contents
import mine
import sciop
import sites
from engine import EngineError, Transmission
from sites import fingerprint
from test_lastcopy import DAY, GB, HERE, HOUR, Base, up

WIKI = next(s.prefix for s in sites.SITES if s.approximate_size) + "enwiki"
FILE = b"d4:infod6:lengthi5e4:name1:aee"


class NothingGoesByMistake(Base):
    def complete(self, now):
        for t in self.m.inside.values():
            t["missing"] = 0
        self.brain.tick(now)

    def test_a_smaller_size_on_the_page_removes_nothing_complete(self):
        ups = lambda gb: [up(h, 1, gb, collection=WIKI) for h in "ab"]
        now = self.readings(*[[up(h, 1, 4) for h in "ab"]] * 5)
        self.brain.command("approve", "a b", now)
        self.brain.tick(now)
        self.complete(now)
        for t in self.m.inside.values():
            t["total"] = 4 * GB
        now += 60 * DAY
        self.brain.store.save_reading(now, ups(3), [], [WIKI])
        self.assertEqual({s["collection"] for s in self.brain.store.choices("kept")}, {WIKI})
        self.brain.tick(now)
        self.assertEqual(self.m.removed, [])

    def agreed(self):
        """Two archives to let go for the space. The user said yes to both: one left, b waits for tomorrow."""
        now = self.readings(*[[up(h, 2, 2) for h in "ab"]] * 5)
        self.brain.command("approve", "a b", now)
        self.brain.tick(now)
        self.complete(now)
        now += HOUR
        self.brain.reading_done(now, [up(h, 10, 2) for h in "ab"], [])
        self.brain.save_settings({"max_total": "1", "min_free": "50", "max_per_torrent": "1"}, now)
        self.assertEqual(self.brain.command("release", "a", now), "It was let go")
        self.brain.command("release", "b", now)
        return now

    def test_an_old_yes_is_asked_again_if_the_copies_are_gone(self):
        now = self.agreed()
        for i in range(1, 9):
            self.brain.reading_done(now + i * 6 * HOUR, [up(h, 1, 2) for h in "ab"], [])
            self.brain.tick(now + i * 6 * HOUR)
        self.assertEqual(self.m.removed, ["a"])
        self.assertEqual([s["release_ok"] for s in self.brain.to_release(now + 2 * DAY)], [0])

    def test_an_old_yes_holds_if_the_copies_are_still_there(self):
        now = self.agreed()
        for i in range(1, 9):
            self.brain.reading_done(now + i * 6 * HOUR, [up(h, 9, 2) for h in "ab"], [])
            self.brain.tick(now + i * 6 * HOUR)
        self.assertEqual(self.m.removed, ["a", "b"])

    def test_with_the_disk_faulty_nothing_is_let_go(self):
        now = self.agreed()
        self.free = None
        for i in range(1, 9):
            self.brain.reading_done(now + i * 6 * HOUR, [up(h, 10, 2) for h in "ab"], [])
            self.brain.tick(now + i * 6 * HOUR)
        for action in ("release", "remove"):
            self.assertEqual(self.brain.command(action, "b", now + 2 * DAY), "The disk is not responding, nothing was deleted")
        self.assertEqual((self.m.removed, self.chosen("kept")), (["a"], ["b"]))

    def test_users_files_are_checked_when_their_disk_comes_back(self):
        d = tempfile.mkdtemp()
        now = self.keep()
        self.complete(now)
        self.brain.store.set_note("link:a", d)
        self.brain.store.write("UPDATE choices SET verified_at=? WHERE hash='a'", now)
        os.rename(d, d + "x")
        self.brain.tick(now + 300)
        self.assertIn("a", self.m.by_hand)
        os.rename(d + "x", d)
        self.brain.tick(now + 600)
        self.assertEqual((self.m.held, self.m.verified, self.m.left), ("a", ["a"], ["a"]))  # stopped first, and not started meanwhile
        self.m.inside["a"].update(verifying=False, missing=7)
        self.brain.tick(now + 900)
        self.brain.tick(now + 1200)
        self.assertIn("a", self.m.by_hand)
        self.assertEqual(self.m.verified, ["a"])

    def test_a_clock_that_jumped_ahead_does_not_stop_the_readings(self):
        now = self.readings(*[[up("a", 2)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.reading_done(now + 365 * DAY, [up("a", 2)], [])
        self.brain.reading_failed(now + 365 * DAY, "down")
        now += DAY
        self.brain.tick(now)
        self.assertEqual((self.chosen("kept"), self.brain.fresh_data(now)), ([], False))
        self.assertIn(sites.SCIOP, self.brain.due(now))
        self.brain.reading_done(now, [up("a", 2)], [])
        self.brain.tick(now)
        self.assertEqual(self.chosen("kept"), ["a"])


class FilesLost(Base):
    """Seen on a virtual machine with real programs: the disk unplugged just after a download, before the files were safely on it."""
    def complete(self):
        now = self.keep()
        self.m.inside["a"].update(missing=0)
        self.brain.tick(now)
        return now

    def test_are_read_again_and_downloaded_again(self):
        now = self.complete()
        self.m.inside["a"].update(missing=GB, lost=True)
        self.brain.tick(now + 300)
        self.assertEqual(self.m.verified, ["a"])
        self.m.inside["a"].update(verifying=False)
        self.brain.tick(now + 600)
        self.assertTrue(self.brain.store.choices("kept")[0]["damaged"])
        self.assertIn("Lastcopy: I found damaged files, downloading them again", self.alerts)
        self.brain.tick(now + 900)
        self.assertEqual(self.m.verified, ["a"])  # not at every tick, if it does not help
        self.brain.tick(now + 2 * HOUR)
        self.assertEqual(self.m.verified, ["a", "a"])

    def test_the_users_own_files_are_left_alone(self):
        now = self.complete()
        self.brain.store.set_note("link:a", HERE)
        self.m.inside["a"].update(missing=GB, lost=True)
        self.brain.tick(now + 300)
        self.brain.tick(now + 600)
        self.assertFalse(getattr(self.m, "verified", []))
        self.assertIn("a", self.m.by_hand)

    def test_a_check_just_asked_is_not_already_over(self):
        """The program can take a moment to say it is checking: a click on the page in that moment must not end it."""
        now = self.complete()
        self.brain.store.set_note("link:a", HERE)
        self.brain.store.set_note("away:a", "yes")
        self.brain.tick(now + 300)
        self.m.inside["a"].update(verifying=False)  # not started yet
        self.brain.tick(now + 301)
        self.assertTrue(self.brain.store.choices("kept")[0]["verifying"])
        self.assertEqual(self.m.left, ["a"])

    def test_the_users_files_do_not_start_with_something_missing(self):
        now = self.complete()
        self.brain.store.set_note("link:a", HERE)
        self.m.inside["a"].update(missing=7)  # until now the history says 0
        self.brain.tick(now + 300)
        self.assertIn("a", self.m.by_hand)

    def test_transmission_says_zero_missing_but_the_files_are_gone(self):
        t = {"hashString": "a", "leftUntilDone": 0, "sizeWhenDone": 5, "uploadedEver": 1, "rateDownload": 0, "status": 0, "peersConnected": 0,
             "metadataPercentComplete": 1, "downloadDir": "/c/a", "error": 3}

        class Fake(Transmission):
            def _ask(self, method, each=None, **a):
                return {"torrents": [t]}
        s = Fake("/x", "/c").state()["a"]
        self.assertEqual((s["missing"], s["lost"]), (5, True))

    def test_the_empty_folder_goes_too(self):
        d = tempfile.mkdtemp()
        for name in ("a", "b"):
            os.mkdir(os.path.join(d, name))
        with open(os.path.join(d, "b", "kept"), "w"):
            pass

        class Fake(Transmission):
            def _ask(self, method, each=None, **a):
                return {}
        for name in ("a", "b", "c"):
            Fake("/x", d).remove(name)
        self.assertEqual(os.listdir(d), ["b"])  # whatever is still inside stays


class TheWrongTorrent(unittest.TestCase):
    def setUp(self):
        self.calls = calls = []

        class Fake(Transmission):
            def _ask(self, method, each=None, **a):
                calls.append((method, a.get("delete-local-data")))
                return {"torrent-added": {"hashString": "f" * 40}} if method == "torrent-add" else {}
        self.engine = Fake("/x", "/c")

    def test_is_never_added_over_the_good_files(self):
        for data in (FILE, "magnet:?xt=urn:btih:" + "e" * 40, b"dgarbage"):
            with self.subTest(data):
                self.assertRaises(EngineError, self.engine.add, {"hash": "a" * 40}, data=data)
        self.assertEqual(self.calls, [])

    def test_if_the_program_says_another_one_the_files_stay(self):
        self.assertRaises(EngineError, self.engine.add, {"hash": fingerprint(FILE)[0]}, data=FILE)
        self.assertEqual(self.calls, [("torrent-add", None), ("torrent-remove", False)])


class DataFromStrangers(Base):
    """A site that is broken into, or a .torrent made on purpose: neither may reach other files or stop the others."""
    def test_a_hash_that_is_not_one_is_left_out(self):
        upload = lambda h: {"dataset": "x", "is_approved": True, "torrent": {"total_size": 5, "file_name": "x.torrent", "v1_infohash": h}}
        for h in ("../photos", "..", "/srv/storage", "", "a" * 39, "a" * 41, "a" * 40 + "\n", "g" * 40):
            with self.subTest(h):
                self.assertIsNone(sciop.normalize(upload(h)))
        self.assertEqual(sciop.normalize(upload("a" * 40))["hash"], "a" * 40)

    def test_nothing_outside_its_own_folder_is_touched(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        folder, photos = d.name + "/lastcopy", d.name + "/photos"
        m = mine.Mine(self.brain, folder, lambda: [])
        for h in ("../photos", photos, "..", ".", ""):
            with self.subTest(h):
                for path in (folder + "/other", photos):
                    os.makedirs(path, exist_ok=True)
                self.readings([up(h, 1)])
                m.start_upload(h)
                m.dismiss(h)
                self.assertTrue(os.path.isdir(photos) and os.path.isdir(folder + "/other"))
                self.assertEqual(m.jobs(), {})
                self.assertRaises(mine.MineError, m._place, h, ("f",))

    def test_lists_nested_without_end_are_a_bad_torrent(self):
        data = b"d4:infod1:x" + b"l" * 5000 + b"e" * 5000 + b"ee"
        self.assertRaises(ValueError, fingerprint, data)
        self.assertRaises(ValueError, mine.Layout, data)
        self.assertRaises(ValueError, lambda: list(contents.files(data)))
        self.assertRaises(EngineError, Transmission("/x", "/c").add, {"hash": "a" * 40}, data=data)

    def test_folders_inside_folders_are_fine(self):
        deep = b"d4:infod1:x" + b"l" * 50 + b"e" * 50 + b"ee"
        self.assertEqual(len(fingerprint(deep)[0]), 40)


class AsRoot(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = os.path.realpath(d.name)
        with open(os.path.join(HERE, "install.sh"), encoding="utf-8") as f:
            self.script = f.read()

    def run_part(self, start, end, before=""):
        """A piece of install.sh, in a folder of its own instead of /etc and /opt."""
        a = self.script.index(start)
        part = self.script[a:self.script.index(end, a)]
        text = f'set -eu\nsay() {{ echo "$1"; }}\nchgrp() {{ :; }}\n{before}\n{part}\necho done'
        text = text.replace("/etc/lastcopy", self.d + "/etc").replace("/opt/lastcopy", self.d + "/opt")
        return subprocess.run(["sh", "-c", text], capture_output=True, text=True)

    def test_a_planted_link_is_not_followed(self):
        path, victim = self.d + "/settings.json", self.d + "/passwd"
        for name, text in ((path, "old"), (victim, "root")):
            with open(name, "w") as f:
                f.write(text)
        os.symlink(victim, path + ".new")
        with suppress(OSError):
            config.rewrite(path, lambda f: f.write("new"))
        with open(victim) as f, open(path) as g:
            self.assertEqual((f.read(), g.read()), ("root", "new"))

    def test_nothing_is_created_as_root_inside_the_folder_of_the_service(self):
        for line in self.script.splitlines():
            if "/var/lib/lastcopy-download/torrents" in line:
                self.assertIn("runuser -u lastcopy -- install -d", line)

    def secrets(self, before):
        os.makedirs(self.d + "/etc", exist_ok=True)
        r = self.run_part("if [ ! -s /etc/lastcopy/secrets.conf", "# If you already use Transmission", before)
        path = self.d + "/etc/secrets.conf"
        if not os.path.exists(path):
            return r.returncode, None, None
        with open(path) as f:
            return r.returncode, f.read(), oct(os.stat(path).st_mode)[-3:]

    def test_a_first_run_cut_short_leaves_no_broken_password(self):
        self.assertEqual(self.secrets("prepare() { printf half; return 1; }")[1], None)
        self.assertEqual(self.secrets("prepare() { echo whole; }"), (0, "whole\n", "640"))
        self.assertEqual(self.secrets("prepare() { echo other; }"), (0, "whole\n", "640"))
        with open(self.d + "/etc/secrets.conf", "w"):
            pass  # left empty by a version before this one
        self.assertEqual(self.secrets("prepare() { echo again; }"), (0, "again\n", "640"))

    def test_without_the_disk_it_gets_to_the_end(self):
        fails = 'CHOICE=yes; DISK=/x\nsystemctl() { [ "$2" != lastcopy-download ]; }\nmountpoint() { return %d; }'
        start, end = '[ "$CHOICE" = no ] || systemctl start lastcopy-download', "systemctl restart lastcopy\n"
        out = self.run_part(start, end, fails % 1)
        self.assertEqual((out.returncode, out.stdout.splitlines()[-1]), (0, "done"))
        self.assertIn("Warning", out.stdout)
        self.assertNotEqual(self.run_part(start, end, fails % 0).returncode, 0)  # any other reason: lastcopy-update goes back

    def test_it_refuses_to_run_from_where_it_installs(self):
        os.makedirs(self.d + "/opt")
        with open(self.d + "/opt/install.sh", "w") as f:
            f.write(self.script.replace("/opt/lastcopy", self.d + "/opt"))
        r = subprocess.run(["sh", self.d + "/opt/install.sh"], capture_output=True, text=True, env={**os.environ, "LANG": "C", "LC_ALL": "C"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("another folder", r.stdout)
