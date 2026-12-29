"""The requests to the sites: pauses, refusals, one site down, and the page that must keep answering."""
import email.message
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
from dataclasses import replace

import lastcopy
import pauses
import sciop
import sites
import state
from academic import AcademicError
from brain import DAY, HOUR
from store import Store
from test_lastcopy import CONF, GB, HERE, T0, Base, up

NASA, ARCH = "academic/nasa", "arch/versions"


def refusal(code=429, wait=None):
    h = email.message.Message()
    if wait is not None:
        h["Retry-After"] = str(wait)
    return urllib.error.HTTPError("https://example.org", code, "no", h, None)


class Downloads(Base):
    """330 archives approved together must not become 330 requests in a row."""
    def setUp(self):
        super().setUp()
        self.asked, self.answer = [], lambda s: b"d"
        self.m.fetch = self.fetch
        self.now = T0
        self.brain.defaults = replace(CONF, approved=CONF.approved | {NASA})

    def fetch(self, s):
        self.asked.append((self.now, s["hash"]))
        r = self.answer(s)
        if isinstance(r, Exception):
            raise r
        return r

    def approve(self, *uploads):
        self.now = self.readings(*[list(uploads)] * 5)
        self.brain.command("approve", " ".join(u["hash"] for u in uploads), self.now)

    def go(self, seconds):
        """The download thread and the 5-minute round, on a fake clock."""
        end = self.now + seconds
        while self.now < end:
            self.brain.round(self.now)
            stop = min(self.now + 300, end)
            while self.now < stop:
                wait = self.brain.download_one(self.now)
                self.now = stop if wait is None else min(self.now + wait, stop)

    def test_two_seconds_between_requests_to_the_same_site(self):
        self.approve(*[up(f"n{i}", 1, 0.1, collection=NASA) for i in range(20)])
        self.go(120)
        times = [t for t, _ in self.asked]
        self.assertEqual(len(times), 20)
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 2)

    def test_a_refusal_stops_only_that_site_and_the_wait_grows(self):
        self.answer = lambda s: refusal() if s["collection"] == NASA else b"d"
        self.approve(*[up(f"n{i}", 1, 0.1, collection=NASA) for i in range(20)], up("s", 1, 0.1))
        start = self.now
        self.go(4 * HOUR)
        times = [round(t - start) for t, h in self.asked if h.startswith("n")]
        self.assertEqual(self.chosen("kept"), ["s"])
        self.assertLess(len(times), 8)
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertGreaterEqual(gaps[0], 300)
        self.assertTrue(all(b > a for a, b in zip(gaps, gaps[1:])), gaps)
        self.answer = lambda s: b"d"
        self.go(6 * HOUR)
        self.assertEqual(len(self.chosen("kept")), 21)

    def test_waits_as_long_as_the_site_asks_also_after_a_restart(self):
        self.answer = lambda s: refusal(wait=5000)
        self.approve(up("a", 1, 0.1, collection=NASA))
        self.go(4900)
        self.assertEqual(len(self.asked), 1)
        self.brain._asked.clear()
        self.assertGreater(float(self.brain.store.note("quiet:academic/")), self.now)
        self.go(700)
        self.assertEqual(len(self.asked), 2)

    def test_one_broken_file_does_not_block_the_others_and_waits_an_hour(self):
        self.answer = lambda s: refusal(404) if s["hash"] == "n0" else b"d"
        self.approve(*[up(f"n{i}", 1, 0.1, collection=NASA) for i in range(3)])
        self.go(50 * 60)
        self.assertEqual(sorted(self.chosen("kept")), ["n1", "n2"])
        self.assertEqual(sum(h == "n0" for _, h in self.asked), 1)

    def test_330_archives_in_the_real_thread_and_the_page_never_waits(self):
        self.addCleanup(setattr, pauses, "GAP", pauses.GAP)
        pauses.GAP = 0.001
        self.answer = lambda s: time.sleep(0.01) or b"d"
        self.approve(*[up(f"n{i}", 1, 0.1, collection=NASA) for i in range(330)])
        threading.Thread(target=self.brain.run_downloads, daemon=True).start()
        self.brain.round(self.now)
        slowest, end = 0, time.monotonic() + 40
        while len(self.chosen_safely()) < 330 and time.monotonic() < end:
            start = time.monotonic()
            state.build(self.brain, self.now)
            slowest = max(slowest, time.monotonic() - start)
            time.sleep(0.05)
        self.assertEqual(len(self.chosen_safely()), 330)
        self.assertLess(slowest, 1)

    def chosen_safely(self):
        with self.brain.lock:
            return self.chosen("kept")

    def test_undone_while_it_was_downloading(self):
        self.approve(up("a", 1, 0.1))
        self.answer = lambda s: self.brain.command("undo", "a", self.now) and b"d"
        self.go(60)
        self.assertEqual((self.m.inside, self.chosen("kept")), ({}, []))

    def test_the_page_answers_while_a_site_is_slow(self):
        self.approve(up("a", 1, 0.1))
        started, release = threading.Event(), threading.Event()
        self.answer = lambda s: started.set() or release.wait(10) and b"d"
        self.brain.round(self.now)
        t = threading.Thread(target=self.brain.download_one, args=(self.now,))
        t.start()
        self.assertTrue(started.wait(5))
        page = threading.Thread(target=state.build, args=(self.brain, self.now))
        page.start()
        page.join(1)
        stuck = page.is_alive()
        release.set()
        t.join(5)
        page.join(5)
        self.assertFalse(stuck)
        self.assertEqual(self.chosen("kept"), ["a"])

    def test_alerts_and_account_do_not_hold_the_lock(self):
        now, free = self.keep(), []

        def try_lock():
            def other():
                if self.brain.lock.acquire(timeout=0.5):
                    free.append(True)
                    self.brain.lock.release()
            t = threading.Thread(target=other)
            t.start()
            t.join()
        self.brain._alert = lambda text: try_lock() or True
        self.m.sign = lambda h: try_lock()
        self.free = 1 * GB
        self.brain.store.write("DELETE FROM notes WHERE key LIKE 'sign:%'")
        self.brain.tick(now + 300)
        self.assertGreaterEqual(len(free), 2)


class OneSiteDown(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, sciop, "read", sciop.read)
        self.addCleanup(setattr, lastcopy, "DELAY", lastcopy.DELAY)
        lastcopy.DELAY = 0
        self.down, self.read = set(), []
        sciop.read = self.sciop
        self.brain.sources.fetch_collection = self.collection
        self.brain.defaults = replace(CONF, approved=CONF.approved | {NASA, ARCH})
        self.copies = {"s": 1, "n": 1, "x": 1}

    def sciop(self):
        self.read.append("sciop")
        if "sciop" in self.down:
            raise sciop.SciopError("down")
        return [up("s", self.copies["s"])], []

    def collection(self, slug, now):
        self.read.append(slug)
        if slug in self.down:
            raise AcademicError(f"{slug}: down")
        return [up("n", self.copies["n"], collection=slug)] if slug == NASA else [up("x", self.copies["x"], collection=slug)] if slug == ARCH else []

    def go(self, start, hours):
        for i in range(hours * 2):
            now = start + i * HOUR / 2
            lastcopy.read_sites(self.brain, now)
            self.brain.tick(now)
        return now

    def test_without_sciop_the_others_go_on(self):
        self.down = {"sciop"}
        now = self.go(T0, 60)
        self.assertEqual(sorted(self.chosen()), ["n", "x"])
        self.assertIn("down", state.build(self.brain, now)["error"])
        self.assertLess(self.read.count("sciop"), 30)  # it waits longer and longer

    def test_sciop_back_is_read_again_and_the_others_keep_their_times(self):
        self.down = {"sciop"}
        now = self.go(T0, 30)
        self.down = set()
        self.go(now, 8)
        self.assertIsNone(state.build(self.brain, now + 8 * HOUR)["error"])
        self.assertLess(self.read.count(NASA), 9)

    def test_old_data_never_lets_an_archive_go(self):
        for mode in ({"seed": "needed"}, {"seed": "goal", "goal": "0.1", "keep_rare": "no"}):
            with self.subTest(mode):
                self.setUp()
                now = self.go(T0, 30)
                self.brain.command("approve", "n x", now)
                self.brain.tick(now)
                for t in self.m.inside.values():
                    t["missing"], t["uploaded"] = 0, 99 * GB
                self.copies = dict.fromkeys(self.copies, 60)
                self.brain.sources.save_preferences({**mode, "automatic": "yes"})
                self.down = {NASA}
                self.go(now + HOUR, 24 * 30)
                self.assertIn("n", self.chosen("kept"))
                self.assertNotIn("x", self.chosen("kept"))  # its own site answers: this one can go

    def test_what_a_site_said_before_does_not_download_when_old(self):
        now = self.go(T0, 30)
        self.down = {NASA}
        self.brain.command("approve", "n", now)
        self.brain.tick(now + 20 * HOUR)
        self.assertEqual(self.chosen("kept"), [])


@unittest.skipUnless(shutil.which("node"), "needs node")
class MoreCopies(unittest.TestCase):
    def test_only_the_copies_of_other_people_count(self):
        with open(f"{HERE}/page.js", encoding="utf-8") as f:
            page = f.read()
        code = page[page.index("function copiesBefore"):page.index("const beforeAndNow")]
        t = "{since:'2027-01-01T00:00:00Z',network_history:[[1700000000,1]],seeders:%d,completed:%s}"
        for seeders, completed, better in ((2, "true", "false"), (3, "true", "true"), (2, "false", "true"), (1, "false", "false")):
            with self.subTest(seeders=seeders, completed=completed):
                r = subprocess.run(["node", "-e", code + f";console.log(grew({t % (seeders, completed)}))"], capture_output=True, text=True, check=True)
                self.assertEqual(r.stdout.strip(), better)


class OldHistory(unittest.TestCase):
    def test_a_history_from_before_keeps_its_last_reading(self):
        with tempfile.NamedTemporaryFile(suffix=".db") as f:
            a = Store(f.name)
            a.save_reading(T0, [up("a", 1), up("n", 2, collection=NASA)], [])
            a.write("DROP TABLE lists")
            a.db.close()
            b = Store(f.name)
            self.assertEqual({t["hash"]: t["read_at"] for t in b.current()}, {"a": T0, "n": T0})
            b.db.close()


if __name__ == "__main__":
    unittest.main()
