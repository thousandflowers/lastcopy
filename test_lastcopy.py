"""python3 -m unittest -v   (fake data, no outside network)"""
import ast
import fnmatch
import hashlib
import html.parser
import contextlib
import io
import base64
import http.client
import json
import re
import os
import shutil
import socket
import socketserver
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import threading
import unittest
import unittest.mock
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import academic
import topics
import account
import backup
import contents
import count_citations
import lastcopy
import mine
import disk
import prepare
import sciop
import sites
import sources
import state
import tracker
from topics import TOPICS
from store import Store
from sources import rank
import languages
from languages import LANGUAGES, PHRASES
from functools import partial
from brain import DAY, HOUR, Brain
from config import GB, ConfigError, read_home, read_conf, read_secrets
from padding import free_up
from engine import EngineError, NoVPN, Transmission, personal_announce, fetch_torrent
from web import FILES, create_server

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = replace(read_conf(f"{HERE}/lastcopy.conf"), updates=False)  # the lists that renew themselves are tried in test_lists
COLL = "chronicling-america"
T0 = 1_800_000_000


def up(h, seeders, gb=1, waiting=0, collection=COLL, **other):
    return {"hash": h, "short": h, "collection": collection, "name": "name-" + h, "size": int(gb * GB),
            "seeders": seeders, "waiting": waiting, "valid": True, **other}


def values(total=200, free=50, torrent=80):
    return {"max_total": str(total), "min_free": str(free), "max_per_torrent": str(torrent)}


def everything(brain, now):
    """A tick and what the service does next in other threads, one thing after the other and without pauses."""
    brain.round(now)
    brain.send_alerts()
    brain._sign(now)
    while brain.download_one(now) is not None:
        brain._asked.clear()


class FakeEngine:
    configured = True
    vpn = True

    def __init__(self):
        self.up, self.inside, self.removed, self.stopped = True, {}, [], None

    def ready(self):
        return self.up

    def fetch(self, s):
        return b"d"

    def add(self, s, paused=False, data=None):
        if not self.up:
            raise EngineError("down")
        self.inside[s["hash"]] = {"missing": s["size"], "uploaded": 0, "paused": paused}

    def remove(self, h):
        if not self.up:
            raise EngineError("down")
        del self.inside[h]
        self.removed.append(h)

    def state(self):
        return self.inside

    def stop(self, download, everything, stopped=(), leave=()):
        self.stopped, self.by_hand, self.left = (download, everything), list(stopped), list(leave)

    def wake(self):
        self.woken = getattr(self, "woken", 0) + 1

    def hold(self, h):
        self.held = h

    def limits(self, kbs, peer, download=0):
        self.limits_set, self.down = (kbs, peer), download

    def sign(self, h):
        self.signed = getattr(self, "signed", []) + [h]
        return self.sign_response

    sign_response = None
    seen = [50, 50]  # complete copies reported by the trackers

    def copies(self, h):
        return self.seen

    def verify(self, h):
        self.verified = getattr(self, "verified", []) + [h]
        self.inside[h]["verifying"] = True

    def files(self, h):
        return []

    def reachable(self):
        self.checks = getattr(self, "checks", 0) + 1
        return self.from_outside

    from_outside = {"port": 51414, "ipv4": False, "ipv6": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.free = 500 * GB
        self.alerts = []
        self.m = FakeEngine()
        self.brain = self.new(self.m)

    def new(self, engine, conf=CONF):
        a = Store(":memory:")
        a.set_note("first_priority", "rare")  # the exact order is easier to check than a mix
        brain = Brain(a, engine, lambda t: self.alerts.append(t) or True, lambda: (self.free, 1000 * GB), conf)

        def close():
            with brain.lock:  # a download thread may still be reading: closing under its feet crashes Python
                a.db.close()
        self.addCleanup(close)
        brain.round = partial(Brain.tick, brain)
        brain.tick = partial(everything, brain)
        brain.chance = lambda what: 0  # no chance: order and times are the exact ones. Chance is tested in ByChance
        return brain

    def readings(self, *rounds, start=T0, brain=None):
        """One reading every 6 hours. Returns the time of the last one."""
        for i, uploads in enumerate(rounds):
            now = start + i * 6 * HOUR
            (brain or self.brain).reading_done(now, uploads, [])
        return now

    def chosen(self, *states):
        return [s["hash"] for s in self.brain.store.choices(*(states or ("proposed",)))]

    def keep(self, h="a", seeders=2):
        now = self.readings(*[[up(h, seeders)]] * 5)
        self.brain.command("approve", h, now)
        self.brain.tick(now)
        self.assertEqual(self.chosen("kept"), [h])
        return now


class NoSpaceLeft(Base):
    def test_respects_total_and_single_limits(self):
        tick = [up("large", 1, 81)] + [up(f"t{i}", 1, 70) for i in range(4)]
        self.readings(*[tick] * 5)
        self.assertEqual(self.chosen(), ["t0", "t1"])  # 140 GB, the third would exceed 200
        self.assertEqual([t["hash"] for t in self.brain.too_large()], ["large"])

    def test_fills_leftover_space_with_small_ones(self):
        self.readings(*[[up("a", 1, 80, 9), up("b", 1, 80, 8), up("c", 1, 70, 7), up("d", 3, 30, 1)]] * 5)
        self.assertEqual(self.chosen(), ["a", "b", "d"])

    def test_counts_what_is_still_to_arrive(self):
        self.free = 60 * GB
        now = self.readings(*[[up("a", 1, 6), up("b", 2, 6)]] * 5)
        self.assertEqual(self.chosen(), ["a"])
        self.brain.command("approve", "a", now)
        self.brain.tick(now)
        self.brain.propose(now)
        self.assertEqual((self.chosen("kept"), self.chosen()), (["a"], []))

    def test_below_the_minimum_stops_only_downloads_and_alerts_once(self):
        now = self.keep()
        self.free = 49 * GB
        self.brain.tick(now + 300)
        self.brain.tick(now + 600)
        self.assertEqual(self.m.stopped, (True, False))
        self.assertEqual(sum("low disk space" in t for t in self.alerts), 1)
        self.assertEqual(self.m.removed, [])
        self.free = 52 * GB
        self.brain.tick(now + 900)
        self.assertEqual(self.m.stopped, (False, False))

    def test_no_space_after_approval_adds_nothing(self):
        now = self.readings(*[[up("a", 1, 5)]] * 5)
        self.brain.command("approve", "a", now)
        self.free = 54 * GB
        self.brain.tick(now)
        self.assertEqual(self.m.inside, {})

    def test_of_too_many_approved_those_that_fit_go_in(self):
        now = self.readings(*[[up("a", 1, 80), up("b", 1, 80)]] * 5)
        for h in "ab":
            self.brain.command("approve", h, now)
        self.brain.save_settings(values(100), now)
        self.assertEqual((self.chosen("kept"), self.chosen("approved")), (["a"], ["b"]))

    def test_disk_unplugged(self):
        def gone():
            raise OSError
        self.brain._space = gone
        self.readings(*[[up("a", 1)]] * 5)
        self.assertEqual(self.chosen(), [])


class DiskHealth(Base):
    def fake(self, options="rw", number="8:1", present=True, errors=None, where="/srv/storage"):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        def write(name, text):
            os.makedirs(os.path.dirname(d.name + name), exist_ok=True)
            with open(d.name + name, "w", encoding="utf-8") as f:
                f.write(text)
        write("/proc/self/mountinfo", "20 1 179:2 / / rw - ext4 /dev/mmcblk0p2 rw\n"
              f"564 530 {number} / {where} ro,nosuid shared:370 master:212 - ext4 /dev/sda1 {options}\n")
        if present:
            write("/sys/dev/block/8:1", "")
        if errors is not None:
            write("/sys/fs/ext4/sda1/errors_count", f"{errors}\n")
        return d.name

    def test_fault(self):
        q = "/srv/storage"
        self.assertIsNone(disk.fault(q, self.fake()))  # the service sees it read-only: that is normal
        self.assertIsNone(disk.fault(q, self.fake(number="0:44", present=False)))
        self.assertIsNone(disk.fault("/srv/a b", self.fake(where="/srv/a\\040b")))
        self.assertEqual(disk.fault(q, self.fake(where="/srv/other")), "is not mounted")
        self.assertEqual(disk.fault(q, self.fake(present=False)), "was unplugged")
        for options in ("ro,errors=remount-ro", "rw,errors=remount-ro,emergency_ro"):
            self.assertIn("read-only", disk.fault(q, self.fake(options=options)))

    def test_a_disk_plugged_in_again_is_not_the_one_the_service_sees(self):
        """Seen on a virtual machine: the new mount is listed, but the running service still opens the old, dead one."""
        q, mounted = "/srv/storage", self.fake()
        for number, same in ((os.makedev(8, 1), False), (os.makedev(8, 0), True)):
            self.assertEqual(disk.replaced(q, mounted, lambda p: number), same)
        self.assertFalse(disk.replaced(q, self.fake(number="0:44"), lambda p: os.makedev(8, 0)))  # btrfs: the two never match
        self.assertFalse(disk.replaced(q, self.fake(where="/srv/other"), lambda p: os.makedev(8, 0)))
        with unittest.mock.patch("disk.fault", lambda d: None), unittest.mock.patch("disk.replaced", lambda d: True):
            self.assertRaisesRegex(OSError, "again", lastcopy.space, "/")  # until the restart nothing is touched

    def test_errors(self):
        self.assertEqual([disk.errors("/srv/storage", self.fake(errors=n)) for n in (None, 0, 3)], [0, 0, 3])
        self.assertEqual(disk.errors("/srv/other", self.fake(errors=3)), 0)

    def test_stops_everything_and_alerts_with_the_right_sentence(self):
        now = self.keep()
        self.brain._space = lambda: (_ for _ in ()).throw(OSError("the disk was unplugged"))
        self.alerts.clear()
        for i in (1, 2):
            self.brain.tick(now + i * 300)
        self.assertEqual((self.m.stopped, self.alerts), ((True, True), ["Lastcopy: the disk is not responding, everything is stopped"]))
        self.brain._space = lambda: (500 * GB, 1000 * GB)
        self.brain.disk_errors = lambda: 2
        self.brain.tick(now + 900)
        self.assertEqual((self.m.stopped, self.alerts[1:]), ((False, False), ["Lastcopy: the disk has recorded errors, please check it"]))
        self.assertEqual(state.build(self.brain, now + 900)["disk_errors"], 2)


class ApiDown(Base):
    def test_the_disk_total_leaves_out_what_linux_keeps_for_itself(self):
        import lastcopy
        from types import SimpleNamespace
        disk = SimpleNamespace(f_frsize=GB, f_blocks=1000, f_bfree=450, f_bavail=400)
        with unittest.mock.patch("lastcopy.os.statvfs", lambda p: disk), \
                unittest.mock.patch("lastcopy.health.fault", lambda p: None), unittest.mock.patch("lastcopy.health.replaced", lambda p: False):
            self.assertEqual(lastcopy.space("/disk"), (400 * GB, 950 * GB))  # 550 of files, not 600
        self.assertEqual(state.build(self.brain, time.time())["space"]["total"], 1000 * GB)

    def test_clear_error_if_it_does_not_answer(self):
        with self.assertRaises(sciop.SciopError):
            sciop.read("http://127.0.0.1:9", delay=0)

    def test_partial_or_broken_reading_is_discarded(self):
        answers = {"partial": {"items": [], "pages": 1, "total": 50}, "broken": {"whatever": 1}}

        class Api(BaseHTTPRequestHandler):
            def do_GET(self):
                data = json.dumps(answers[self.path.split("/")[1]]).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for case in answers:
            with self.subTest(case), self.assertRaises(sciop.SciopError):
                sciop.read(f"http://127.0.0.1:{s.server_port}/{case}", delay=0)

    def test_old_data_takes_and_releases_nothing(self):
        now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.reading_failed(now + 6 * HOUR, "down")
        self.assertNotIn("sciop", self.brain.due(now + 6 * HOUR + 60))
        self.assertIn("sciop", self.brain.due(now + 7 * HOUR))
        self.brain.tick(now + 25 * HOUR)
        self.assertEqual(self.m.inside, {})
        self.assertIn("Lastcopy: SciOp has not responded for a day", self.alerts)


class VpnDown(Base):
    def test_without_vpn_approving_starts_nothing(self):
        self.brain = self.new(NoVPN(), replace(CONF, automatic=True))
        now = self.readings(*[[up("a", 1)]] * 5)
        self.assertEqual(self.brain.command("approve", "a", now), "Approved: it starts when downloads are on")
        for i in range(10):
            self.brain.tick(now + i * 300)
        s = state.build(self.brain, now)
        self.assertEqual((s["kept"], s["waiting"][0]["state"]), ([], "starts when downloading is on"))
        self.assertEqual(s["waiting"][0]["state"], "starts when downloading is on")
        with self.assertRaises(EngineError):
            NoVPN().add({})

    def test_drops_while_keeping(self):
        now = self.keep()
        self.m.up = False
        for i in range(1, 9 * 24 * 12):  # down for 9 days
            self.brain.tick(now + i * 300)
        self.assertEqual(self.alerts.count("Lastcopy: the download service is not responding, everything is stopped"), 1)
        self.assertEqual((self.m.removed, self.chosen("kept")), ([], ["a"]))
        self.m.up = True
        self.brain.tick(now + 9 * DAY)  # time without the VPN does not count as a stalled download
        self.assertEqual(self.chosen("kept"), ["a"])


class SwingingSeeders(Base):
    def probe(self, *seeders):
        self.readings(*[[up("a", s)] for s in seeders])
        return self.chosen() == ["a"]

    def test_all_twenty_four_hours_are_needed(self):
        self.assertFalse(self.probe(1, 1, 1, 1))

    def test_stable(self):
        self.assertTrue(self.probe(2, 2, 2, 2, 2))

    def test_swings_but_low_three_times_in_24_hours(self):
        self.assertTrue(self.probe(2, 5, 3, 4, 2))

    def test_low_only_twice(self):
        self.assertFalse(self.probe(2, 5, 6, 4, 2))

    def test_has_gone_up_again(self):
        self.assertFalse(self.probe(2, 2, 2, 2, 2, 6))

    def test_zero_and_missing_number(self):
        self.assertFalse(self.probe(1, 1, 1, 1, 0))
        self.assertEqual([t["hash"] for t in self.brain.without_seeders()], ["a"])

    def test_missing_number(self):
        self.assertFalse(self.probe(1, 1, 1, 1, None))

    def test_order(self):
        tick = [up("e", 2, 1, 1), up("d", 3, 1, 9), up("c", 1, 3, 1), up("b", 1, 2, 1), up("a", 1, 9, 5)]
        self.readings(*[tick] * 5)
        self.assertEqual(self.chosen(), ["a", "b", "c", "d", "e"])

    def keep_for(self, seeders_by_reading, conf=CONF):
        self.brain.defaults = conf
        now = self.keep()
        self.m.inside["a"]["missing"] = 0
        self.brain.tick(now + 300)
        for i, s in enumerate(seeders_by_reading, 1):
            self.brain.reading_done(now + i * 6 * HOUR, [up("a", s)], [])
            self.brain.tick(now + i * 6 * HOUR + 300)
        return now

    def test_asks_when_safe(self):
        self.keep_for([6] * 57)
        self.assertEqual(self.brain.store.choices("kept")[0]["asks_release"], 1)
        self.assertEqual(self.m.removed, [])

    def test_automatic_releases_but_not_before_14_days(self):
        auto = replace(CONF, automatic=True)
        self.keep_for([6] * 55, auto)
        self.assertEqual(self.m.removed, [])
        self.brain = self.new(self.m)
        self.m.inside.clear()
        self.keep_for([6] * 57, auto)
        self.assertEqual(self.m.removed, ["a"])

    def test_five_with_mine_are_not_enough_and_a_drop_starts_over(self):
        auto = replace(CONF, automatic=True)
        self.keep_for([5] * 60, auto)
        self.assertEqual(self.m.removed, [])
        self.brain = self.new(self.m)
        self.m.inside.clear()
        self.keep_for([8] * 50 + [4] + [8] * 10, auto)
        self.assertEqual(self.m.removed, [])

    def test_copies_inflated_by_one_tracker_are_not_enough(self):
        for automatic in (True, False):
            for seen, goes in (([0, 1, 90], False), ([], False), ([4], False), ([0, 4, 4, 5, 6, 9], True), ([6], True)):
                with self.subTest(automatic=automatic, seen=seen):
                    self.m = FakeEngine()
                    self.m.seen = seen
                    self.brain = self.new(self.m)
                    self.keep_for([8] * 57, replace(CONF, automatic=automatic))
                    asks = [s["asks_release"] for s in self.brain.store.choices("kept")]
                    self.assertEqual((self.m.removed, asks), (["a"], []) if goes and automatic else ([], [int(goes)]))

    def test_a_question_already_asked_does_not_come_and_go(self):
        now = self.keep_for([8] * 57) + 57 * 6 * HOUR
        self.m.seen = [4, 4]  # the trackers change their mind
        self.brain.tick(now + 600)
        self.assertEqual(self.brain.store.choices("kept")[0]["asks_release"], 1)
        self.brain.defaults = replace(CONF, automatic=True)  # but it does not delete on its own
        self.brain.tick(now + 900)
        self.assertEqual(self.m.removed, [])

    def test_live_progress(self):
        now = self.keep()
        self.m.inside["a"].update(missing=GB // 4, speed=5)
        self.assertEqual(state.progress(self.brain)["torrent"], {"a": {"missing": GB // 4, "speed": 5, "peer": 0}})
        self.assertEqual(state.build(self.brain, now)["kept"][0]["missing"], GB // 4)
        self.m.state = lambda: (_ for _ in ()).throw(EngineError("down"))
        self.assertEqual(state.progress(self.brain)["torrent"], {})
        self.assertEqual(state.build(self.brain, now)["kept"][0]["missing"], GB)

    def test_padding_does_not_distort_the_percentage(self):
        self.keep()
        self.m.inside["a"].update(total=2 * GB, missing=GB)
        self.assertEqual(self.brain.live()["a"]["missing"], GB // 2)
        self.m.inside["a"].update(missing=1)
        self.assertEqual(self.brain.live()["a"]["missing"], 1)  # never zero before the end

    def test_last_three_copies_never_on_its_own(self):
        now = self.keep_for([3])
        s = self.brain.store.choices("kept")[0]
        self.assertFalse(self.brain._release(s, now + 6 * HOUR + 300, "released"))


class BackWhenRareAgain(Base):
    """Let go because it was safe: if it becomes rare again it is a candidate like the others. Removed by the user: it stays out."""
    def read(self, now, *seeders, **other):
        for s in seeders:
            now += 6 * HOUR
            self.brain.reading_done(now, [up("a", s, **other)], [])
            self.brain.tick(now + 300)
        return now

    def let_go(self, automatic=True, seeders=6, **preferences):
        """Kept until it can go, then let go. Returns when."""
        self.brain.defaults = replace(CONF, automatic=automatic)
        self.brain.store.set_note("preferences", json.dumps({**json.loads(self.brain.store.note("preferences") or "{}"), **preferences}))
        now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.tick(now)
        self.m.inside["a"]["missing"] = 0
        now = self.read(now, *[seeders] * 60)
        if not automatic:
            self.brain.command("release", "a", now)
        self.assertEqual((self.m.removed, self.chosen("released")), (["a"], ["a"]))
        self.brain.defaults = CONF
        return now

    def test_it_is_proposed_again_by_the_normal_rules(self):
        for automatic in (True, False):  # also if the user had said yes to letting it go
            with self.subTest(automatic=automatic):
                self.m = FakeEngine()
                self.brain = self.new(self.m)
                now = self.read(self.let_go(automatic), 5, 4, 3, 3, 3, 3)
                self.assertEqual((self.chosen(), self.chosen("released")), ([], ["a"]))  # not rare for a day yet
                now = self.read(now, 3)
                self.assertEqual((self.chosen(), self.chosen("released")), (["a"], []))
                self.brain.command("approve", "a", now)
                self.brain.tick(now)
                self.assertEqual(self.chosen("kept"), ["a"])

    def test_a_brief_drop_or_no_copies_are_not_enough(self):
        now = self.read(self.let_go(), 2, 5, 5, 5, 5, 5, 5, 2, 5)
        self.assertEqual(self.chosen(), [])
        self.read(now, *[0] * 8)
        self.assertEqual(self.chosen(), [])

    def test_removed_by_the_user_it_stays_out(self):
        now = self.let_go()
        now = self.read(now, *[2] * 6)
        self.brain.command("approve", "a", now)
        self.brain.tick(now)
        self.brain.store.write("UPDATE choices SET release_ok=7")  # a yes still waiting for its turn
        self.brain.command("remove", "a", now)
        now = self.read(now, *[1] * 12)
        self.assertEqual((self.chosen(), self.chosen("released")), ([], ["a"]))
        self.brain.command("reconsider", "a", now)
        self.assertEqual(self.chosen(), ["a"])

    def test_refused_when_it_comes_back_it_stays_out(self):
        now = self.read(self.let_go(), *[2] * 6)
        self.brain.command("reject", "a", now)
        self.read(now, *[1] * 12)
        self.assertEqual((self.chosen(), self.chosen("rejected")), ([], ["a"]))

    def test_it_does_not_come_and_go(self):
        """With a sharing target it can go with three other copies, which is already rare: it comes back only with fewer than it left."""
        now = self.let_go(seeders=4, seed="goal", goal=0)
        now = self.read(now, *[3] * 12)
        self.assertEqual((self.chosen(), self.chosen("released")), ([], ["a"]))
        now = self.read(now, *[2] * 6)
        self.assertEqual(self.chosen(), ["a"])
        self.read(now, *[3] * 6)  # the copies go back to those there were when it left: no longer proposed
        self.assertEqual(self.chosen(), [])

    def test_once_back_it_stays_at_least_as_long_as_the_first_time(self):
        now = self.read(self.let_go(), *[2] * 6)
        self.brain.defaults = replace(CONF, automatic=True)
        self.m.removed.clear()
        self.brain.tick(now)
        self.m.inside["a"]["missing"] = 0
        self.read(now, *[6] * 55)
        self.assertEqual((self.m.removed, self.chosen("kept")), ([], ["a"]))

    def test_recognizable_people_are_not_proposed_when_rare_again(self):
        face = {"name": "VGGFace2"}
        now = self.readings(*[[up("a", 1, **face)]] * 5)
        self.brain.command("told", "vggface2", now)
        self.brain.command("take", "a", now)
        self.brain.tick(now)
        self.m.inside["a"]["missing"] = 0
        self.brain.defaults = replace(CONF, automatic=True)
        now = self.read(now, *[6] * 60, **face)
        self.assertEqual(self.m.removed, ["a"])
        now = self.read(now, *[1] * 12, **face)
        self.assertEqual((self.chosen(), self.chosen("kept"), self.chosen("released")), ([], [], ["a"]))
        self.brain.command("reconsider", "a", now)  # put back: it goes to its own list, for the user to choose
        self.assertEqual((self.chosen(), [t["hash"] for t, _ in self.brain.people()]), ([], ["a"]))

    def test_what_earlier_versions_let_go(self):
        """They did not write whether it was the user: only a yes to letting it go is certain."""
        for release_ok, back in ((7, ["a"]), (0, [])):
            with self.subTest(release_ok=release_ok):
                self.brain = self.new(self.m)
                self.readings([up("a", 6)])
                self.brain.store.write("INSERT INTO choices(hash,state,ended,release_ok) VALUES('a','released',?,?)", T0, release_ok)
                self.read(T0, *[2] * 6)
                self.assertEqual(self.chosen(), back)


class GoneFromSciop(Base):
    def test_proposal_withdrawn(self):
        now = self.readings(*[[up("a", 1), up("b", 5)]] * 5)
        self.assertEqual(self.chosen(), ["a"])
        self.brain.reading_done(now + 6 * HOUR, [up("b", 5)], [])
        self.assertEqual(self.chosen(), [])

    def test_removed_by_moderators(self):
        self.readings(*[[up("a", 1)]] * 4, [up("a", 1, valid=False)])
        self.assertEqual(self.chosen(), [])

    def test_approved_but_gone_does_not_start(self):
        now = self.readings(*[[up("a", 1), up("b", 5)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.reading_done(now + 6 * HOUR, [up("b", 5)], [])
        self.brain.tick(now + 6 * HOUR)
        self.assertEqual(self.m.inside, {})

    def test_kept_one_stays(self):
        self.brain.defaults = replace(CONF, automatic=True)
        now = self.keep()
        self.m.inside["a"]["missing"] = 0
        self.brain.tick(now + 300)
        for i in range(1, 80):
            self.brain.reading_done(now + i * 6 * HOUR, [up("b", 9)], [])
            self.brain.tick(now + i * 6 * HOUR + 1)
        self.assertEqual((self.m.removed, self.chosen("kept")), ([], ["a"]))
        self.assertIsNone(self.brain.other_keepers(self.brain.store.choices("kept")[0], now + 79 * 6 * HOUR))


class Rules(Base):
    def test_only_approved_collections(self):
        self.readings(*[[up("x", 1, collection="other"), up("a", 1)]] * 5)
        self.assertEqual(self.chosen(), ["a"])

    def test_blocked_wins_and_wrong_config(self):
        with open(f"{HERE}/lastcopy.conf", encoding="utf-8") as f:
            text = f.read()
        with tempfile.TemporaryDirectory() as d:
            for new in (text.replace("blocked =", "blocked = usfs-treesearch"),
                        text.replace("= propose", "= maybe"), text.replace("= 80", "= lots"), "hello"):
                with open(d + "/c", "w", encoding="utf-8") as f:
                    f.write(new)
                if "blocked = usfs" in new:
                    self.assertNotIn("usfs-treesearch", read_conf(d + "/c").approved)
                else:
                    self.assertRaises(ConfigError, read_conf, d + "/c")

    def test_reject_undo_pause(self):
        now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("reject", "a", now)
        self.assertEqual(self.chosen(), [])
        self.brain.command("undo", "a", now)
        self.assertEqual(self.chosen(), ["a"])
        self.brain.command("approve", "a", now)
        self.brain.command("pause", "", now)
        self.brain.tick(now)
        self.assertEqual((self.m.inside, self.m.stopped), ({}, (False, True)))

    def test_alerts_without_names_and_only_once(self):
        now = self.readings(*[[up("secret", 1)]] * 5)
        self.brain.tick(now)
        self.brain.reading_done(now + 6 * HOUR, [up("secret", 1)], [])
        self.brain.tick(now + 6 * HOUR)
        self.assertEqual(self.alerts, ["Lastcopy: there is a choice to look at"])


class CommonVoice(Base):
    """Always left out: every version, from every site."""
    NAMES = ("Mozilla Common Voice 17.0", "common_voice_11_0", "mozilla-foundation/common_voice_1_0", "CommonVoice-it", "COMMON-VOICE",
             "cv-corpus-21.0-delta-2025-03-14-en.tar.gz", "en_cv-corpus-5.1-2020-06-22", "cv_corpus_v1")
    OTHERS = ("Uncommon voices of the sea", "Common Crawl 2019", "voices.nmfs.noaa.gov", "Hindawi XML Corpus", "LibriVox", "cv-2020", "MS-Celeb-1M")

    def test_the_names(self):
        self.assertEqual([n for n in (*self.NAMES, *self.OTHERS) if sites.never(n)], list(self.NAMES))

    def test_no_source_can_offer_it(self):
        for collection in (COLL, "academic/speech", *(s.prefix + "x" for s in sites.SITES)):
            with self.subTest(collection):
                self.brain = self.new(self.m, replace(CONF, approved=frozenset({collection})))
                bad = [up(f"bad{i}", 1, collection=collection, name=n) for i, n in enumerate(self.NAMES)]
                labelled = up("label", 1, collection=collection, label="Common Voice 9")
                self.readings(*[[*bad, labelled, up("big", 1, 900, collection=collection, name="cv-corpus-1"), up("good", 1, collection=collection)]] * 5)
                self.assertEqual((self.chosen(), self.brain.too_large()), (["good"], []))

    def test_a_collection_with_that_name(self):
        self.brain = self.new(self.m, replace(CONF, approved=frozenset({"academic/common-voice"})))
        self.readings(*[[up("a", 1, collection="academic/common-voice")]] * 5)
        self.assertEqual(self.chosen(), [])

    def test_what_was_proposed_or_approved_before_does_not_start(self):
        now = self.readings(*[[up("a", 1), up("b", 1)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.store.write("UPDATE torrent SET name='cv-corpus-7.0'")  # as if the version before had chosen them
        self.brain.propose(now + 2 * DAY)  # the site is silent: old proposals would stay
        self.brain.tick(now)
        self.assertEqual((self.chosen(), self.chosen("kept"), self.m.inside), ([], [], {}))

    def test_inside_an_archive_with_another_name(self):
        plain = {b"length": 5, b"path": [b"a.txt"]}
        for name, files in ((b"speech", [plain, {b"length": 5, b"path": [b"cv-corpus-6.1", b"it", b"clips.tar"]}]), (b"cv-corpus-6.1", [plain])):
            with self.subTest(name):
                self.m = FakeEngine()
                self.brain = self.new(self.m)
                self.m.fetch = lambda s: bencode({b"info": {b"files": files, b"name": name}})
                now = self.readings(*[[up("a", 1)]] * 5)
                self.brain.command("approve", "a", now)
                with self.assertLogs("lastcopy", "WARNING"):
                    self.brain.tick(now)
                self.assertEqual((self.m.inside, self.chosen("rejected")), ({}, ["a"]))

    def test_it_is_not_on_the_page_and_cannot_be_turned_on(self):
        for slug, title in (("academic/common-voice", "Speech"), ("academic/speech", "Mozilla Common Voice"), ("academic/birds", "Birds")):
            self.brain.store.write("INSERT INTO catalog(slug,title,description) VALUES(?,?,'')", slug, title)
        self.assertEqual([f["id"] for f in self.brain.sources.listing(self.brain.conf)], ["academic/birds"])
        for slug in ("academic/common-voice", "academic/speech"):
            self.assertRaisesRegex(ConfigError, "always left out", self.brain.sources.enable, slug, True, frozenset())
        self.brain.sources.enable("academic/speech", False, frozenset())  # turning it off is always possible


class People(Base):
    """Faces and videos of real people: never proposed nor downloaded by itself, but the user can choose them after reading the notice."""
    H = "535113b8395832f09121bc53ac85d7bc8ef6fa5b"
    CASES = {
        "ms-celeb-1m": (["MS-Celeb-1M: {A} Dataset and Benchmark", "msceleb1m", "MS1M-ArcFace", "ms1mv2", "faces_emore", "MS-Celeb-1M/data/aligned.tsv", "faces_emore/train.rec"],
                        ["Celebrity Together", "CelebV-HQ", "Ms. Celebration", "films celeb", "latency 10ms 1M"]),
        "vggface2": (["Vggface2: A dataset for recognising faces", "VGG-Face2", "vgg_face_2", "VGGFace2-HQ", "data/vggface2_train.tar.gz"],
                     ["VGG Face", "VGGFace 2.6M images", "vgg-face 2015", "VGG16"]),
        "illinois-doc": (["Illinois DOC labeled faces dataset", "illinois_doc_dataset", "Illinois Dept. of Corrections mugshots", "illinois_doc_dataset/front.7z"],
                         ["Illinois Department of Corrections annual reports", "University of Illinois documents", "Labeled Faces in the Wild"]),
        "duke-mtmc": (["Duke MTMC Dataset", "DukeMTMC-reID", "Duke Multi-Target Multi-Camera", "duke_mtmc4reid", "DukeMTMC-reID.zip"],
                      ["Duke University lectures", "MTMC overview", "Duke Breast Cancer MRI"]),
        "tiny-images": (["80 Million Tiny Images", "Tiny Images Dataset", "tiny-images", "80M_tiny", "data/tiny_images.bin", "TinyImages.zip", "data/tinygist80million.bin"],
                        ["Tiny ImageNet", "tiny-imagenet-200.zip", "CIFAR-10", "Learning Multiple Layers of Features from Tiny Images", "site/tiny_images/logo.png", "tiny_images/a.png"])}

    def ready(self, **other):
        return self.readings(*[[up(self.H, 1, **other), up("good", 1)]] * 5)

    def listed(self, now):
        return [t["id"] for t in state.build(self.brain, now)["people"]]

    def test_every_case_has_a_public_source(self):
        self.assertEqual(set(sites.PEOPLE), set(self.CASES))
        for k, w in sites.PEOPLE.items():
            with self.subTest(k):
                self.assertRegex(w["source"], r"^https://[^\s\"<>]+$")
                self.assertRegex(w["when"], r"^(\d{4})?$")
                self.assertTrue(w["name"] and (w["by"] or not w["when"]))
                self.assertEqual((len(w["why"]), all(w["why"])), (len(LANGUAGES), True))

    def test_recognized_by_name_and_by_hash(self):
        for k, (names, others) in self.CASES.items():
            self.assertEqual({sites.people(x) for x in [*names, *sites.PEOPLE[k]["hashes"]]}, {k})
            self.assertEqual({sites.people(x) for x in others}, {None})
        self.assertFalse(any(sites.never(x) for names, _ in self.CASES.values() for x in names))

    def test_never_proposed_from_any_source(self):
        for collection in (COLL, "academic/faces", *(s.prefix + "x" for s in sites.SITES)):
            with self.subTest(collection):
                self.brain = self.new(self.m, replace(CONF, approved=frozenset({collection}), automatic=True))
                now = self.readings(*[[up(self.H, 1, collection=collection), up("b", 1, collection=collection, name="Duke MTMC"), up("good", 1, collection=collection)]] * 5)
                self.assertEqual(self.chosen(), ["good"])
                self.brain.tick(now)
                self.assertEqual((list(self.m.inside), sorted(self.listed(now))), (["good"], [self.H, "b"]))
                self.m.inside.clear()

    def test_the_notice_comes_first_and_only_once(self):
        now = self.readings(*[[up(self.H, 1), up("again", 9, name="vgg_face2"), up("duke", 1, name="Duke MTMC")]] * 5)
        self.assertIn("read", self.brain.command("take", self.H, now))
        self.assertEqual(self.chosen("approved"), [])
        self.assertEqual(self.brain.command("told", "vggface2", now), "Saved")
        for h in (self.H, "again"):  # the same dataset: it is not said twice
            self.assertEqual(self.brain.command("take", h, now), "Approved")
        self.assertIn("read", self.brain.command("take", "duke", now))
        self.brain.tick(now)
        self.assertEqual(sorted(self.chosen("kept")), sorted([self.H, "again"]))
        self.assertEqual(self.listed(now), ["duke"])
        self.assertEqual(self.brain.command("told", "never-heard", now), "choice not found or already changed")

    def test_choosing_respects_space_and_copies(self):
        now = self.readings(*[[up(self.H, 1, 81), up("b", 0, name="vgg_face2")]] * 5)
        self.brain.command("told", "vggface2", now)
        self.assertIn("does not fit", self.brain.command("take", self.H, now))
        self.assertEqual(self.brain.command("take", "b", now), "choice not found or already changed")
        self.assertEqual(self.brain.command("take", "unknown", now), "choice not found or already changed")
        self.assertEqual(self.chosen("approved"), [])

    def test_who_changes_their_mind_is_not_offered_it_again(self):
        now = self.ready()
        self.brain.command("told", "vggface2", now)
        self.brain.command("take", self.H, now)
        self.brain.command("undo", self.H, now)
        self.assertEqual((self.chosen(), self.chosen("approved"), self.listed(now)), (["good"], [], [self.H]))
        self.brain.command("take", self.H, now)
        self.brain.tick(now)
        self.brain.command("remove", self.H, now)
        self.brain.command("reconsider", self.H, now)
        self.assertEqual((self.chosen(), self.listed(now)), (["good"], [self.H]))

    def test_what_the_version_before_had_chosen_does_not_start(self):
        now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("approve", "a", now)
        self.brain.store.write("UPDATE torrent SET name='VGGFace2'")
        self.brain.propose(now)
        self.brain.tick(now)
        self.assertEqual((self.m.inside, self.chosen("approved"), self.listed(now)), ({}, [], ["a"]))

    def test_found_inside_an_archive_with_another_name(self):
        files = [{b"length": 5, b"path": [b"data", b"vggface2_train.tar.gz"]}]
        self.m.fetch = lambda s: bencode({b"info": {b"files": files, b"name": b"pictures"}})
        now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("approve", "a", now)
        with self.assertLogs("lastcopy", "WARNING"):
            self.brain.tick(now)
        self.brain.propose(now)
        self.assertEqual((self.m.inside, self.chosen(), self.chosen("approved"), self.listed(now)), ({}, [], [], ["a"]))
        self.brain.command("told", "vggface2", now)
        self.brain.command("take", "a", now)
        self.brain.tick(now)
        self.assertEqual(self.chosen("kept"), ["a"])

    def test_sharing_your_own_copy_asks_first_too(self):
        now = self.ready()
        m = mine.Mine(self.brain, tempfile.mkdtemp())
        self.assertEqual({t["id"]: (t["people"] or {}).get("id") for t in m.rare()}, {self.H: "vggface2", "good": None})
        self.assertRaisesRegex(mine.MineError, "read the notice", m.start_upload, self.H)
        self.brain.command("told", "vggface2", now)
        m.start_upload(self.H)
        self.assertIn(self.H, m.jobs())

    def test_every_copy_on_academic_torrents_is_covered(self):
        """The codes alone are enough, whatever the name: three torrents hold Tiny Images."""
        for k, hashes in {"tiny-images": ["bb3e9011d5839145c63757bf3188cd782162b1b5", "325fc900c2c7bb7a0cfcfd45851a65c2f5b5391d", "03b779ffefa8efc30c2153f3330bb495bdc3e034"],
                          "ms-celeb-1m": ["9e67eb7cc23c9417f39778a8e06cca5e26196a97"], "vggface2": [self.H], "duke-mtmc": ["00099d85f6d8e8134b47b301b64349f469303990"], "illinois-doc": ["4b9b7e449aa732842aea1a7d4e6413f4507aea99"]}.items():
            self.assertEqual(sites.PEOPLE[k]["hashes"], hashes)
            now = self.readings(*[[up(h, 1, name="pictures") for h in hashes]] * 5)
            self.assertEqual((self.chosen(), sorted(self.listed(now))), ([], sorted(hashes)))


class ManyArchives(Base):
    def test_the_page_does_not_examine_every_name_again(self):
        now = self.readings(*[[up(f"t{i}", 9, name=f"archive {i}") for i in range(300)]] * 5)
        sites.listed.cache_clear()
        state.build(self.brain, now)
        examined = sites.listed.cache_info().misses
        with unittest.mock.patch.object(self.brain, "allowed", wraps=self.brain.allowed) as allowed:
            state.build(self.brain, now)
        self.assertEqual((examined, sites.listed.cache_info().misses, allowed.call_count), (300, 300, 1))


class Places(unittest.TestCase):
    """Who already has everything, and the calls nobody answers, must not take the places of whoever wants to download."""
    def test_the_old_starting_value_is_raised(self):
        with open(f"{HERE}/lastcopy.conf", encoding="utf-8") as f:
            text = f.read()
        for written, used in ((100, 400), (400, 400), (250, 250), (50, 50)):
            with self.subTest(written), tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
                f.write(text.replace("max_peers = 400", f"max_peers = {written}"))
                f.flush()
                self.assertEqual(read_conf(f.name).max_peers, used)

    def test_a_new_installation_starts_the_same_way(self):
        with open(f"{HERE}/transmission.json", encoding="utf-8") as f:
            s = json.load(f)
        self.assertEqual((s["peer-limit-global"], s["pex-enabled"]), (read_conf(f"{HERE}/lastcopy.conf").max_peers, False))


@unittest.skipUnless(shutil.which("fallocate"), "Linux only")
class Padding(unittest.TestCase):
    def test_frees_only_zeros_inside_pad(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as d:
            os.makedirs(d + "/x/.pad")
            for name, data in (("x/.pad/1", bytes(1 << 20)), ("x/.pad/2", b"a" * (1 << 20)), ("x/original", bytes(1 << 20))):
                with open(f"{d}/{name}", "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
            self.assertGreater(free_up(d), 1_000_000)
            for name, data, full in (("x/.pad/1", bytes(1 << 20), False), ("x/.pad/2", b"a" * (1 << 20), True),
                                     ("x/original", bytes(1 << 20), True)):
                with open(f"{d}/{name}", "rb") as f:
                    self.assertEqual(f.read(), data)
                self.assertEqual(os.stat(f"{d}/{name}").st_blocks * 512 >= 1 << 20, full)


class TorrentFile(unittest.TestCase):
    def test_v2_address_if_present(self):
        asked = []

        class G(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.end_headers()
                t = {"v1_infohash": "one", "v2_infohash": "two" if "hybrid" in self.path else None, "file_name": "x y.torrent"}
                self.wfile.write(json.dumps({"torrent": t}).encode() if "/api/" in self.path else b"d8:announce")

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for short, code in (("hybrid", "two"), ("old", "one")):
            self.assertEqual(fetch_torrent({"short": short}, f"http://127.0.0.1:{s.server_port}"), b"d8:announce")
            self.assertEqual(asked[-1], f"/torrents/{code}/x%20y.torrent")


def bencode(x):
    if isinstance(x, int):
        return b"i%de" % x
    if isinstance(x, (str, bytes)):
        x = x.encode() if isinstance(x, str) else x
        return b"%d:%s" % (len(x), x)
    if isinstance(x, list):
        return b"l" + b"".join(map(bencode, x)) + b"e"
    return b"d" + b"".join(bencode(k) + bencode(v) for k, v in sorted(x.items())) + b"e"


class FilesYouHave(Base):
    """The user's files: found, shared from where they are or copied, and never touched."""
    PIECE = 16

    def setUp(self):
        super().setUp()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.disk, self.folder = d.name + "/usb", d.name + "/own/lastcopy"
        os.makedirs(self.folder)
        self.files = {"a.txt": b"first file, forty bytes long, more or less", "sub/b.txt": b"second file"}
        self.write(self.disk + "/old/archive", self.files)
        self.data = self.torrent(self.files)
        self.h = "a" * 40
        size = sum(map(len, self.files.values()))
        self.readings([{**up(self.h, 1), "size": size}, up("b" * 40, 1)])
        self.brain.fetch = lambda t: self.data
        self.mine = self.brain.mine = mine.Mine(self.brain, self.folder, lambda: [(self.disk, 10 * GB)])
        unittest.mock.patch.object(mine, "DELAY", 0).start()
        self.addCleanup(unittest.mock.patch.stopall)
        self.before = self.snapshot()
        self.addCleanup(lambda: self.assertEqual(self.snapshot(), self.before, "the user's files have changed"))

    def write(self, where, files):
        for name, content in files.items():
            os.makedirs(os.path.dirname(f"{where}/{name}"), exist_ok=True)
            with open(f"{where}/{name}", "wb") as f:
                f.write(content)

    def snapshot(self):
        r = {}
        for where, _, names in os.walk(self.disk):
            for n in names:
                with open(os.path.join(where, n), "rb") as f:
                    r[os.path.join(where, n)] = f.read(), os.stat(f.name).st_mtime_ns
        return r

    def torrent(self, files, single=False):
        whole = b"".join(files.values())
        pieces = b"".join(hashlib.sha1(whole[i:i + self.PIECE]).digest() for i in range(0, len(whole), self.PIECE))
        info = {"name": "T", "piece length": self.PIECE, "pieces": pieces}
        info |= {"length": len(whole)} if single else {"files": [{"path": n.split("/"), "length": len(c)} for n, c in files.items()]}
        return bencode({"info": info})

    def look(self):
        self.mine.look(self.disk)
        for _ in range(200):
            if self.mine.search["done"]:
                return self.mine.search["found"]
            time.sleep(0.01)
        self.fail("the search does not end")

    def work(self, missing=0):
        verify = self.m.verify
        self.m.verify = lambda h: (verify(h), self.m.inside[h].update(verifying=False, missing=missing))
        (h, job), = self.brain.jobs().items()
        done = self.mine.work(h, job, pause=0)
        self.m.verify = verify
        return done

    def kept(self):
        return self.brain.store.choices("kept")

    def test_finds_by_weight_and_compares_the_content(self):
        self.write(self.disk + "/other", {"same weight": b"x" * sum(map(len, self.files.values()))})
        self.write(self.disk + "/old/archive", {".DS_Store": b"added by the system"})
        self.before = self.snapshot()
        found = self.look()
        self.assertEqual([(f["id"], f["path"]) for f in found], [(self.h, self.disk + "/old/archive")])
        self.assertEqual(self.mine.search["files"], 3)

    def test_same_names_and_weight_but_other_content(self):
        self.write(self.disk + "/old/archive", {"sub/b.txt": b"SECOND FILE"})
        self.before = self.snapshot()
        self.assertEqual(self.look(), [])

    def test_finds_renamed_files_and_the_last_copy_of_all(self):
        os.rename(self.disk + "/old/archive/a.txt", self.disk + "/old/archive/renamed")
        self.before = self.snapshot()
        self.readings([{**up(self.h, 0), "size": sum(map(len, self.files.values()))}], start=T0 + DAY)
        self.assertEqual(self.look()[0]["seeders"], 0)

    def test_single_file(self):
        self.data = self.torrent({"x": b"".join(self.files.values())}, single=True)
        self.write(self.disk, {"other name.bin": b"".join(self.files.values())})
        self.before = self.snapshot()
        self.assertEqual(self.look()[0]["path"], self.disk + "/other name.bin")

    def test_shared_from_where_they_are(self):
        self.look()
        self.mine.use(self.h, "link")
        self.assertTrue(self.work())
        self.assertEqual(os.readlink(f"{self.folder}/{self.h}/T/sub/b.txt"), self.disk + "/old/archive/sub/b.txt")
        self.assertEqual(self.kept()[0]["missing"], 0)
        self.assertTrue(self.m.inside[self.h]["paused"])
        self.assertEqual(self.brain._commitments("kept"), (0, 0))  # they take no space
        s = state.build(self.brain, T0 + DAY)
        self.assertEqual((s["kept"][0]["link"], s["space"]["used_or_promised"]), (self.disk + "/old/archive", 0))
        self.assertTrue(s["kept"][0]["page"].startswith("https://"))  # the path does not replace the address
        self.assertEqual(self.mine.state()["jobs"][0]["step"], "ok")
        self.assertEqual(self.mine.state()["search"]["found"], [])

    def test_changed_files_are_stopped_not_downloaded_again(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        self.brain.tick(T0 + DAY)
        self.assertEqual((self.m.by_hand, self.m.left), ([], []))
        self.m.inside[self.h]["missing"] = 5
        self.brain.tick(T0 + DAY + 300)
        self.brain.tick(T0 + DAY + 600)
        self.assertEqual(self.m.by_hand, [self.h])
        self.assertFalse([a for a in self.alerts if "damaged" in a])

    def test_unplugged_disk(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        self.brain.store.write("UPDATE choices SET completed=?, verified_at=?", T0, T0)
        night = next(t for t in range(T0 + 40 * DAY, T0 + 42 * DAY, HOUR) if CONF.night(time.localtime(t).tm_hour))
        os.rename(self.disk, self.disk + "-away")
        checks = len(self.m.verified)
        self.brain.tick(night)
        self.assertEqual((self.m.by_hand, len(self.m.verified)), ([self.h], checks))  # a check now would call it changed
        self.assertTrue(state.build(self.brain, night)["kept"][0]["lost"])
        self.m.inside.clear()
        self.brain.tick(night + 300)
        self.assertEqual(self.m.inside, {})  # not added again without its files
        os.rename(self.disk + "-away", self.disk)
        self.brain._restore_after = 0
        self.brain.tick(night + 600)
        self.assertIn(self.h, self.m.inside)
        self.assertFalse(state.build(self.brain, night)["kept"][0]["lost"])

    def test_a_file_put_back_is_noticed_the_next_night(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        night = next(t for t in range(T0 + 3 * DAY, T0 + 5 * DAY, HOUR) if CONF.night(time.localtime(t).tm_hour))
        self.brain.store.write("UPDATE choices SET completed=?, verified_at=?, missing=5", T0, night - DAY)
        self.m.inside[self.h]["missing"] = 5
        self.brain.tick(night)
        self.assertEqual(self.m.verified[-1], self.h)
        self.assertTrue(self.kept()[0]["verifying"])

    def test_the_night_check_stops_it_first(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        night = next(t for t in range(T0 + 40 * DAY, T0 + 42 * DAY, HOUR) if CONF.night(time.localtime(t).tm_hour))
        self.brain.store.write("UPDATE choices SET completed=?, verified_at=?", T0, T0)
        self.brain.tick(night)
        self.assertEqual((self.m.held, self.m.verified[-1]), (self.h, self.h))
        self.brain.tick(night + 300)
        self.assertEqual(self.m.left, [self.h])

    def test_lost_by_transmission_is_checked_before_sharing(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        self.m.inside.clear()
        self.brain.tick(T0 + DAY)
        self.assertTrue(self.m.inside[self.h]["paused"])
        self.assertTrue(self.kept()[0]["verifying"])

    def test_removing_leaves_the_originals(self):
        self.look()
        self.mine.use(self.h, "link")
        self.work()
        self.assertIn("untouched", self.brain.command("remove", self.h, T0 + DAY))
        self.assertEqual(self.brain.links(), {})

    def test_copy_then_the_original_can_go(self):
        self.look()
        self.mine.use(self.h, "copy")
        self.assertTrue(self.work())
        with open(f"{self.folder}/{self.h}/T/a.txt", "rb") as f:
            self.assertEqual(f.read(), self.files["a.txt"])
        self.assertFalse(os.path.islink(f"{self.folder}/{self.h}/T/a.txt"))
        self.assertEqual(self.brain._commitments("kept")[0], self.kept()[0]["size"])
        self.assertEqual(self.brain.links(), {})

    def test_not_identical_is_not_used(self):
        self.look()
        for way in ("link", "copy"):
            self.mine.use(self.h, way)
            self.assertTrue(self.work(missing=7))
            self.assertEqual((self.kept(), self.mine.state()["jobs"][0]["step"]), ([], "bad"))
            self.assertFalse(os.path.exists(f"{self.folder}/{self.h}"))
            self.mine.dismiss(self.h)

    def test_no_room_for_a_copy_but_room_to_share(self):
        self.look()
        self.free = 1
        self.assertRaises(mine.MineError, self.mine.use, self.h, "copy")
        self.mine.use(self.h, "link")

    def test_waits_if_transmission_is_off(self):
        self.look()
        self.mine.use(self.h, "link")
        self.m.up = False
        self.assertFalse(self.work())
        self.m.up = True
        self.assertTrue(self.work())
        self.assertRaises(mine.MineError, self.mine.use, self.h, "link")

    def test_files_that_go_away_after_the_search(self):
        self.look()
        self.mine.use(self.h, "link")
        os.rename(self.disk + "/old", self.disk + "/moved")
        self.before = self.snapshot()
        self.assertTrue(self.work())
        self.assertEqual(self.mine.state()["jobs"][0]["step"], "bad")

    def test_names_that_try_to_leave_the_folder(self):
        for bad in ("..", ".", "", "a/b", "a\0b"):
            info = {"name": "T", "piece length": 16, "pieces": b"x" * 20, "files": [{"path": [bad], "length": 1}]}
            self.assertRaises(ValueError, mine.Layout, bencode({"info": info}))
            self.assertRaises(ValueError, mine.Layout, bencode({"info": {"name": bad, "piece length": 16, "pieces": b"x" * 20, "length": 1}}))
        for broken in (b"", b"d", b"de", bencode({"info": {"name": "T", "piece length": 16, "pieces": b""}}), bencode({"info": {"file tree": {}}}),
                       bencode({"info": {"name": "T", "piece length": 0, "pieces": b"x" * 20, "length": 1}})):
            self.assertRaises(ValueError, mine.Layout, broken)

    def test_padding_is_made_again(self):
        data = {"a.txt": b"0123456789", ".pad/6": bytes(6), "b.txt": b"end"}
        self.data = self.torrent(data)
        self.write(self.disk + "/hybrid", {k: v for k, v in data.items() if k != ".pad/6"})
        self.before = self.snapshot()
        self.readings([{**up(self.h, 1), "size": 13}], start=T0 + DAY)
        self.look()
        self.mine.use(self.h, "link")
        self.assertTrue(self.work())
        self.assertEqual(os.path.getsize(f"{self.folder}/{self.h}/T/.pad/6"), 6)

    def test_sent_by_the_browser(self):
        listing = self.mine.expect(self.h)
        self.assertEqual([(x["n"], x["path"], x["here"]) for x in listing], [(0, "a.txt", False), (1, "sub/b.txt", False)])
        give = lambda n, c: self.mine.receive(self.h, n, len(c), io.BytesIO(c).read)
        self.assertRaises(mine.MineError, give, 0, self.files["a.txt"])  # not started yet
        self.mine.start_upload(self.h)
        give(0, self.files["a.txt"])
        for n, content in ((0, b"short"), (7, b"x"), (-1, self.files["sub/b.txt"])):
            self.assertRaises(mine.MineError, give, n, content)
        self.assertRaises(OSError, self.mine.receive, self.h, 1, len(self.files["sub/b.txt"]), io.BytesIO(b"cut").read)
        self.mine._layouts = {}  # Lastcopy restarted: it goes on from there
        self.mine.start_upload(self.h)
        self.assertEqual([x["here"] for x in self.mine.expect(self.h)], [True, False])
        self.assertIn(self.h, [t["id"] for t in self.mine.rare()])
        give(1, self.files["sub/b.txt"])
        self.mine.sent(self.h)
        self.assertTrue(self.work())
        self.assertEqual(self.kept()[0]["completed"] and self.brain.links(), {})
        self.assertRaises(mine.MineError, self.mine.sent, self.h)
        self.mine.dismiss(self.h)
        self.assertNotIn(self.h, [t["id"] for t in self.mine.rare()])

    def test_cancelled_upload_leaves_nothing(self):
        self.mine.start_upload(self.h)
        self.mine.receive(self.h, 0, len(self.files["a.txt"]), io.BytesIO(self.files["a.txt"]).read)
        self.mine.dismiss(self.h)
        self.assertEqual((os.listdir(self.folder), self.brain.jobs()), ([], {}))

    def test_from_the_page(self):
        server = create_server(("127.0.0.1", 0), self.brain, "pw", ["127.0.0.0/8"])
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        host = "127.0.0.1:%d" % server.server_port

        def ask(method, path, body=None, password="pw", origin="http://" + host):
            c = http.client.HTTPConnection(host, timeout=5)
            self.addCleanup(c.close)
            c.request(method, path, body, {"Origin": origin, "Authorization": "Basic " + base64.b64encode(b"x:" + password.encode()).decode()})
            r = c.getresponse()
            return r.status, r.read().decode()
        self.assertEqual(json.loads(ask("GET", "/mine.json")[1])["disks"], [{"path": self.disk, "size": 10 * GB}])
        self.assertEqual(ask("GET", "/expect.json?id=gone")[0], 404)
        self.assertEqual(ask("POST", "/command", "action=mine_look&path=/etc")[0], 400)
        self.assertEqual(ask("POST", "/command", "action=mine_start&id=" + self.h)[0], 200)
        there, a = f"/upload?id={self.h}&n=0", self.files["a.txt"]
        self.assertEqual(ask("PUT", there, a, origin="http://evil")[0], 403)
        self.assertEqual(ask("PUT", "/other", a)[0], 403)
        with unittest.mock.patch("web.time.sleep"):
            self.assertEqual(ask("PUT", there, a, password="no")[0], 401)
        self.assertEqual(ask("PUT", there + "x", a)[0], 400)
        self.assertEqual(ask("PUT", there, a), (200, "ok"))
        with unittest.mock.patch.object(self.mine, "_write", side_effect=OSError):
            self.assertEqual(ask("PUT", there, a)[0], 500)

    def test_what_cannot_be_read_is_counted(self):
        with unittest.mock.patch("mine.os.scandir", side_effect=PermissionError):
            self.assertEqual(self.look(), [])
        self.assertEqual(self.mine.search["unreadable"], 1)
        entry = unittest.mock.Mock(path="/x/y", is_symlink=unittest.mock.Mock(side_effect=OSError))
        entry.name = "y"
        with unittest.mock.patch("mine.os.scandir", return_value=[entry]):
            self.look()
        self.assertEqual(self.mine.search["unreadable"], 1)
        with unittest.mock.patch.object(mine.Layout, "same_content", side_effect=OSError):
            self.assertEqual(self.look(), [])
        self.assertEqual(self.mine.search["unreadable"], 3)  # the folder and the two above it, which weigh the same
        with unittest.mock.patch("mine.os.lstat", side_effect=OSError):
            self.assertEqual(mine._size(self.disk + "/old/archive/a.txt"), -1)

    def test_the_search_always_ends(self):
        with unittest.mock.patch.object(self.mine, "_weigh", side_effect=RuntimeError), self.assertLogs("lastcopy", "ERROR"):
            self.assertEqual(self.look(), [])
        self.mine.search["done"] = False
        self.assertRaises(mine.MineError, self.mine.look, self.disk)

    def test_stopped_search(self):
        s = {"files": 0, "unreadable": 0, "found": [], "done": False}
        self.mine.stop()
        self.mine._look(self.disk, s)
        self.assertEqual((s["found"], s["files"], s["done"]), ([], 0, True))
        weigh = self.mine._weigh

        def then_stop(*a):
            total = weigh(*a)
            if a[0] == self.disk:
                self.mine.stop()
            return total
        with unittest.mock.patch.object(self.mine, "_weigh", then_stop):
            self.assertEqual(self.look(), [])

    def test_only_a_magnet_link(self):
        self.data = "magnet:?xt=urn:btih:" + self.h
        self.assertEqual(self.look(), [])
        self.assertRaises(mine.MineError, self.mine.expect, self.h)

    def test_what_is_refused(self):
        self.assertRaises(mine.MineError, self.mine.use, self.h, "link")  # never found
        self.look()
        self.assertRaises(mine.MineError, self.mine.use, self.h, "move")
        self.mine.use(self.h, "link")
        self.assertRaises(mine.MineError, self.mine.dismiss, self.h)  # at work

    def test_the_worker_survives_a_bad_archive(self):
        class End(Exception):
            pass
        self.look()
        self.mine.use(self.h, "link")
        with unittest.mock.patch.object(self.mine, "work", side_effect=[RuntimeError, True]) as work, \
                unittest.mock.patch.object(self.mine._wake, "wait", side_effect=[None, End]) as wait, self.assertLogs("lastcopy", "ERROR"):
            self.assertRaises(End, self.mine.run)
        self.assertEqual((work.call_count, [c.args[0] for c in wait.call_args_list]), (2, [mine.RETRY, None]))

    def test_transmission_loses_it_during_the_check(self):
        self.look()
        self.mine.use(self.h, "link")
        with unittest.mock.patch.object(self.m, "state", return_value={}):
            self.assertFalse(self.work())

    def test_transmission_off_while_cleaning(self):
        self.mine.start_upload(self.h)
        with unittest.mock.patch.object(self.m, "state", side_effect=EngineError("down")), self.assertLogs("lastcopy", "WARNING"):
            self.mine.dismiss(self.h)
        self.assertEqual(self.brain.jobs(), {})

    def test_which_disks(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/proc/self")
            with open(d + "/proc/self/mountinfo", "w") as f:
                f.write("".join(f"1 2 8:1 / {p} rw - ext4 /dev/x rw\n" for p in ("/", "/srv/own", "/srv/own/lastcopy", "/media/my\\040disk", "/home", "/mnt/gone")))
            sizes = unittest.mock.Mock(f_blocks=10, f_frsize=1)

            def statvfs(p):
                if p == "/mnt/gone":
                    raise OSError
                return sizes
            with unittest.mock.patch("mine.os.statvfs", statvfs):
                self.assertEqual(mine.disks("/srv/own", d), [("/media/my disk", 10), ("/srv/own", 10)])


class RealTransmission(unittest.TestCase):
    """A fake Transmission behind the socket: it records what it is asked."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(d.cleanup)
        self.asked, self.torrent, self.ports, probe = [], [], {}, self

        class G(BaseHTTPRequestHandler):
            def do_POST(self):
                q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                good = self.headers["X-Transmission-Session-Id"] == "s1"
                self.send_response(200 if good else 409)
                self.send_header("X-Transmission-Session-Id", "s1")
                self.end_headers()
                if good:
                    probe.asked.append((q["method"], q["arguments"]))
                    outcome = probe.ports.get(q["arguments"].get("ip_protocol"), "success")
                    r = {"torrent-get": {"torrents": probe.torrent}, "session-get": {"peer-port": 50000},
                         "port-test": {"port-is-open": outcome is True},
                         "torrent-add": {"torrent-added": {"hashString": probe.hash}}}.get(q["method"], {})
                    self.wfile.write(json.dumps({"result": outcome if isinstance(outcome, str) else "success", "arguments": r}).encode())

            def address_string(self):
                return ""

            def log_message(self, *a):
                pass

        class FakeSocket(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True
        s = FakeSocket(d.name + "/x", G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.m = Transmission(d.name + "/x", "/c", lambda s: b"d4:infod6:lengthi5e4:name1:aee")
        self.hash = sites.fingerprint(self.m.fetch(None))[0]

    def test_those_who_have_everything_are_not_called(self):
        self.m.limits(500, 400)
        what, sent = self.asked[-1]
        self.assertEqual((what, sent["pex-enabled"], sent["peer-limit-global"]), ("session-set", False, 400))

    def test_files_without_the_folder_of_the_torrent(self):
        self.torrent.append({"files": [{"name": "n/a/x.pdf", "length": 5, "bytesCompleted": 5}, {"name": "alone.iso", "length": 9}]})
        self.assertEqual(self.m.files("a"), [("a/x.pdf", 5), ("alone.iso", 9)])
        self.torrent.clear()
        self.assertEqual(self.m.files("gone"), [])

    def test_adds_in_its_own_folder_and_checks_the_torrent(self):
        self.assertTrue(self.m.ready())
        self.m.add({"hash": self.hash, "name": "x"})
        self.assertEqual(self.asked[-1][1]["download-dir"], "/c/" + self.hash)
        self.m.remove("a")
        self.assertEqual(self.asked[-1], ("torrent-remove", {"ids": ["a"], "delete-local-data": True}))

    def test_stops_only_what_is_needed(self):
        t = lambda h, missing, state: {"hashString": h, "leftUntilDone": missing, "uploadedEver": 0, "rateDownload": 7, "status": state,
                                       "sizeWhenDone": 10, "peersConnected": 3}
        self.torrent = [t("fetch", 5, 4), t("shares", 0, 6)]
        self.m.stop(download=True, everything=False)
        self.assertEqual(self.asked[-1], ("torrent-stop", {"ids": ["fetch"]}))
        self.m.stop(download=False, everything=True)
        self.assertEqual(self.asked[-1], ("torrent-stop", {"ids": ["fetch", "shares"]}))
        self.torrent = [t("fetch", 5, 0), t("shares", 0, 6)]
        self.m.stop(download=False, everything=False)
        self.assertEqual(self.asked[-1], ("torrent-start", {"ids": ["fetch"]}))

    def test_announces_what_no_tracker_was_told_about(self):
        def t(h, status, *told):
            return {"hashString": h, "status": status, "trackerStats": [{"hasAnnounced": a, "announceState": s, "nextAnnounceTime": n} for a, s, n in told]}
        never = (False, 0, 0)
        self.torrent = [t("silent", 6, never, never), t("told", 6, never, (True, 1, 9)), t("queued", 6, (False, 2, 0)),
                        t("stopped", 0, never), t("no trackers", 6)]
        self.m.wake()
        self.assertEqual(self.asked[-1], ("torrent-reannounce", {"ids": ["silent"]}))
        self.torrent = self.torrent[1:]
        self.m.wake()
        self.assertEqual(self.asked[-1][0], "torrent-get")

    def test_signs(self):
        self.assertIsNone(self.m.sign("a"))
        base, url = "https://at.example/announce.php", "https://at.example/announce.php?passkey=" + "k" * 32
        self.torrent = [{"trackerList": f"udp://one/announce\n\n{base}\nudp://two/announce\n"}]
        self.m.announce = lambda h: url
        self.assertTrue(self.m.sign("a"))
        self.assertEqual(self.asked[-1], ("torrent-reannounce", {"ids": ["a"]}))  # without it, nobody finds the archive any more
        method, data = self.asked[-2]
        self.assertEqual((method, data["ids"]), ("torrent-set", ["a"]))
        self.assertEqual(data["trackerList"].split(), ["udp://one/announce", "udp://two/announce", url])
        self.m.announce = lambda h: None
        self.assertIs(self.m.sign("a"), False)

    def test_says_how_many_are_connected(self):
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 1, "rateDownload": 0, "status": 6,
                         "sizeWhenDone": 10, "peersConnected": 4}]
        self.assertEqual(self.m.state()["a"]["peer"], 4)
        self.assertIn("peersConnected", self.asked[-1][1]["fields"])

    def test_reachable(self):
        self.ports = {"ipv4": False, "ipv6": True}
        self.assertEqual(self.m.reachable(), {"port": 50000, "ipv4": False, "ipv6": True})
        self.ports = {"ipv4": True, "ipv6": "Couldn't test port: No Response (0)"}  # for example, no IPv6 at home
        self.assertEqual(self.m.reachable(), {"port": 50000, "ipv4": True, "ipv6": None})

    def test_verify(self):
        self.m.verify("a")
        self.assertEqual(self.asked[-1], ("torrent-verify", {"ids": ["a"]}))
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 1, "rateDownload": 0, "status": 2,
                         "sizeWhenDone": 10, "peersConnected": 4}]
        self.assertTrue(self.m.state()["a"]["verifying"])

    def test_copies_from_trackers(self):
        t = lambda host, n: {"host": host, "seederCount": n}
        self.torrent = [{"trackerStats": [t("one.org:80", 9), t("one.org:443", 8), t("https://two.org:443", 4), t("silent.org:1", -1)]}]
        self.assertEqual(self.m.copies("a"), [4, 9])  # one.org counts only once
        self.assertEqual(self.asked[-1][1]["ids"], ["a"])
        self.torrent = []
        self.assertEqual(self.m.copies("a"), [])

    def test_magnet(self):
        self.m.fetch = lambda s: "magnet:?xt=urn:btih:a"
        self.hash = "a"
        self.m.add({"hash": "a", "name": "x"})
        self.assertEqual(self.asked[-1][1], {"filename": "magnet:?xt=urn:btih:a", "paused": False, "download-dir": "/c/a"})
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 0, "rateDownload": 0, "status": 4,
                         "sizeWhenDone": 0, "peersConnected": 0, "metadataPercentComplete": 0}]
        self.assertIsNone(self.m.state()["a"]["missing"])
        self.m.stop(download=True, everything=False)  # disk
        self.assertEqual(self.asked[-1], ("torrent-stop", {"ids": ["a"]}))

    def test_vpn_off(self):
        self.assertTrue(self.m.ready())
        self.m.vpn = "wg-missing"
        self.assertRaises(EngineError, self.m.ready)

    def test_off(self):
        self.assertRaises(EngineError, Transmission("/tmp/missing", "/c").ready)


class AcademicTest(Base):
    """A fake site that answers like academictorrents.com."""
    H = "8b89d5825ca251ea355277d1f6e014891aa24875"
    CSV = ("TYPE,NAME,INFOHASH,SIZEBYTES,MIRRORS,DOWNLOADERS,TIMESCOMPLETED,DATEADDED,DATEMODIFIED\n"
           f'Dataset,"Mars, mosaic",{H.upper()},45537078919,3,2,304,1,2\n'
           "Dataset,broken,zzz,10,1,0,0,1,2\nDataset,no number,8b202f57d4bf3304c10fcd11bdee224c3a9ff16f,5,?,0,0,1,2\n")

    def setUp(self):
        super().setUp()
        self.pages, probe = {"/collection/nasa.csv": self.CSV, f"/download/{self.H}": "d4:infoe"}, self

        class G(BaseHTTPRequestHandler):
            def do_GET(self):
                probe.cookie = self.headers["Cookie"]
                body = probe.pages.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                self.wfile.write((body or "").encode())

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.base = f"http://127.0.0.1:{s.server_port}"

    def read(self, *approved):
        """(torrents, collections, what answered, errors) from the fake site."""
        self.addCleanup(setattr, lastcopy, "DELAY", lastcopy.DELAY)
        lastcopy.DELAY = 0
        self.brain.sources.fetch_collection = lambda slug, now: academic.fetch_collection(slug, self.base)
        return lastcopy.read_site(self.brain, "academic/", approved, T0)

    def test_names_are_written_as_people_read_them(self):
        row = {"INFOHASH": self.H, "SIZEBYTES": "5", "MIRRORS": "1", "DOWNLOADERS": "0", "NAME": "NASA&#039;s &amp; others"}
        self.assertEqual(academic.normalize(row, "academic/x")["name"], "NASA's & others")

    def test_reads_only_its_own_and_discards_broken_rows(self):
        entries, collections, answered, errors, _ = self.read("academic/nasa")
        self.assertEqual((answered, errors), ({"academic/nasa"}, []))
        self.assertEqual([(v["hash"], v["seeders"], v["waiting"], v["name"]) for v in entries],
                         [(self.H, 3, 2, "Mars, mosaic"), ("8b202f57d4bf3304c10fcd11bdee224c3a9ff16f", None, 0, "no number")])
        self.assertEqual([r["slug"] for r in collections], ["academic/nasa"])

    def test_error_if_missing_or_format_changes(self):
        entries, _, answered, errors, missing = self.read("academic/absent", "academic/nasa")  # deleted: it is skipped, and not asked again at once
        self.assertEqual((len(entries), answered, errors), (2, {"academic/absent", "academic/nasa"}, []))
        self.assertEqual(missing, ["academic/absent"])
        self.pages["/collection/nasa.csv"] = "<html>maintenance</html>"
        entries, _, answered, errors, _ = self.read("academic/nasa")
        self.assertEqual((entries, answered, len(errors)), ([], set(), 1))

    def test_together_with_sciop(self):
        self.addCleanup(setattr, sciop, "read", sciop.read)
        sciop.read = lambda: ([up("a", 1)], [])
        self.brain.defaults = replace(CONF, approved=frozenset({COLL, "academic/nasa"}))
        both = [up("a", 9, collection="academic/nasa"), up("b", 1, collection="academic/nasa")]
        self.brain.sources.fetch_collection = lambda slug, now: both
        lastcopy.read_sites(self.brain, T0)
        self.assertEqual({t["hash"]: t["seeders"] for t in self.brain.store.current()}, {"a": 1, "b": 1})
        self.brain.store.write("DELETE FROM lists WHERE source!='sciop'")  # Academic Torrents is read alone: "a" stays where it was
        lastcopy.read_sites(self.brain, T0 + 60)
        self.assertEqual({t["hash"]: (t["seeders"], t["collection"]) for t in self.brain.store.current()}, {"a": (1, COLL), "b": (1, "academic/nasa")})

        def down(*_):
            raise academic.AcademicError("down")
        self.brain.sources.fetch_collection = down
        lastcopy.read_sites(self.brain, T0 + 7 * HOUR)
        self.assertIn("down", state.build(self.brain, T0 + 7 * HOUR)["error"])
        self.assertIn("a", {t["hash"] for t in self.brain.store.current()})

    def test_account(self):
        good = "uid=7;pass=" + "a1" * 16
        for written in (good, good.replace(";", "&"), f'"{good}"', f"uid: 7, pass: {'a1' * 16}"):
            self.assertEqual(account.clean_key(written), good)
        for written in ("", "a1" * 16, "uid=7;pass=short", "uid=x;pass=" + "a1" * 16):
            self.assertIsNone(account.clean_key(written))
        self.pages["/probe"] = "API Key Received\nYour username is probe\n"
        self.assertEqual(account.username(good, self.base + "/probe"), "probe")
        self.assertEqual(self.cookie, good)
        self.pages["/probe"] = "Invalid"
        self.assertIsNone(account.username(good, self.base + "/probe"))
        with tempfile.TemporaryDirectory() as d:
            p = d + "/secrets.conf"
            with open(p, "w") as f:
                f.write("[secrets]\nntfy_channel = c\npassword = p%x\n")
            os.chmod(p, 0o640)
            self.assertEqual(read_secrets(p)["academic"], "")
            account.save(good, p)
            self.assertEqual(read_secrets(p), {"ntfy_channel": "c", "password": "p%x", "academic": good})
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o640)
        fetch_torrent({"hash": self.H, "collection": "academic/nasa"}, academic=self.base, cookie=good)
        self.assertEqual(self.cookie, good)

    def test_personal_announce(self):
        url = "https://academictorrents.com/announce.php?passkey=" + "0e" * 16
        self.pages[f"/download/{self.H}"] = f"d8:announce{len(url)}:{url}4:infoe"
        self.assertEqual(personal_announce(self.H, "uid=1", self.base), url)
        self.assertIsNone(personal_announce("0" * 40, "uid=1", self.base))

    def test_signs_only_once(self):
        now = self.keep()
        self.brain.tick(now + 300)
        before = len(self.m.signed)
        self.m.sign_response = True
        for i in (2, 3, 4):
            self.brain.tick(now + 300 * i)
        self.assertEqual(len(self.m.signed), before + 1)
        self.assertEqual(self.brain.store.note("sign:a"), "yes")

    def test_fetches_the_file_and_shows_the_right_link(self):
        s = {"hash": self.H, "short": self.H, "collection": "academic/nasa"}
        self.assertEqual(fetch_torrent(s, academic=self.base), b"d4:infoe")
        self.brain.defaults = replace(CONF, approved=frozenset({"academic/nasa", COLL}))
        self.readings(*[[up("a", 1, collection="academic/nasa"), up("b", 1)]] * 5)
        entries = {v["id"]: (v["source"], v["page"]) for v in state.build(self.brain, T0 + 24 * HOUR)["suggested"]}
        self.assertEqual(entries, {"a": ("Academic Torrents", "https://academictorrents.com/details/a"),
                                   "b": ("SciOp", "https://sciop.net/uploads/b")})


class SourcesAndModes(Base):
    OTHER = "noaa-another"

    def ready_with(self, *uploads, conf=CONF):
        self.brain.defaults = conf
        for i in range(5):
            self.brain.reading_done(T0 + i * 6 * HOUR, list(uploads), [{"slug": s, "title": s}
                                                                       for s in (COLL, self.OTHER)])
        return T0 + 24 * HOUR

    def change(self, action, now=T0 + 24 * HOUR, **d):
        return self.brain.change_sources(action, d, now)

    def test_choice_modes(self):
        self.ready_with(up("is_rare", 1, 9), up("sought", 3, 8, 50), up("small", 2, 1))
        self.assertEqual(self.chosen(), ["is_rare", "sought", "small"][:1] + ["sought", "small"])
        self.change("preferences", priority="wanted")
        self.assertEqual(self.chosen()[0], "sought")
        self.change("preferences", priority="many")
        self.assertEqual(self.chosen(), ["small", "sought", "is_rare"])
        self.change("preferences", priority="efficient")
        self.assertEqual(self.chosen(), ["sought", "small", "is_rare"])  # 0.5 - 2 - 9 GB for each missing copy
        for wrong in ({"priority": "x"}, {"seed": ""}, {"goal": "0"}, {"goal": "nan"}, {"goal": "101"}, {"automatic": "1"}):
            self.assertRaises(ConfigError, self.change, "preferences", **wrong)

    def test_most_cited_first_then_the_rarest(self):
        known = {"some": [40, "10.1/a"], "many": [900, "10.1/b"]}
        with unittest.mock.patch.dict("sources.CITATIONS", known, clear=True):
            self.change("preferences", priority="cited")
            now = self.ready_with(up("one copy", 1, 9), up("some", 3, 8), up("many", 3, 9), up("two copies", 2, 1))
            self.assertEqual(self.chosen(), ["many", "some", "one copy", "two copies"])  # not known is not zero: the usual order
            shown = {t["id"]: t["cited"] for t in state.build(self.brain, now)["suggested"]}
        self.assertEqual(shown, {"many": known["many"], "some": known["some"], "one copy": None, "two copies": None})

    def test_chosen_by_hand_only_when_asked_and_only_those(self):
        why = ["Rare", "Raro", "x", "y"]
        hand = {"heart": {"from": "academic/med", "topics": ["health"], "by": "Ann", "paper": "10.1/a", "why": why}, "fish": {"from": "academic/sea", "topics": ["climate"], "by": "Bo", "why": why}}
        lists = ("sciop", "academic/med", "academic/sea")
        uploads = [up("one copy", 1), up("heart", 3, collection="academic/med"), up("other", 1, collection="academic/med"), up("fish", 2, collection="academic/sea")]
        with unittest.mock.patch.dict("sources.CURATED", hand, clear=True):
            for i in range(5):
                self.brain.reading_done(now := T0 + i * 6 * HOUR, uploads, [], lists)
            self.assertEqual(self.chosen(), ["one copy"])
            self.assertNotIn("academic/med", [c for x in self.brain._wanted().values() for c in x])
            self.change("preferences", priority="hard")
            self.assertEqual(set(self.chosen()[:2]), {"heart", "fish"})
            self.assertEqual(self.chosen()[2:], ["one copy"])  # "other" is in the same list, but nobody chose it
            self.assertIn("academic/med", [c for x in self.brain._wanted().values() for c in x])
            shown = {t["id"]: t["curated"] for t in state.build(self.brain, now)["suggested"]}
            self.assertEqual(shown, {"heart": {"by": "Ann", "paper": "10.1/a", "why": why}, "fish": {"by": "Bo", "why": why}, "one copy": None})
            self.change("topics", id="health")
            self.assertEqual(self.chosen(), ["heart"])
            self.brain.defaults = replace(self.brain.defaults, blocked=frozenset({"academic/med"}))
            self.brain.propose(now)
            self.assertEqual(self.chosen(), [])

    def test_a_new_installation_starts_with_a_mix_and_an_old_one_stays_as_it_was(self):
        new, old = Store(":memory:"), Store(":memory:")
        old.save_reading(T0, [up("a", 1)], [], ("sciop",))
        for a in (new, old):
            self.addCleanup(a.db.close)
        self.assertEqual(sources.Sources(new).preferences()["priority"], "mix")
        self.assertEqual(sources.Sources(old).preferences()["priority"], "rare")
        new.save_reading(T0, [up("a", 1)], [], ("sciop",))
        self.assertEqual(sources.Sources(new).preferences()["priority"], "mix")  # after a restart

    def test_changing_topics_keeps_what_was_chosen_by_hand(self):
        self.catalog("academic/climate-data", "Climate data")
        self.catalog("academic/chess", "Chess games")
        self.catalog("academic/mine", "Something else")
        self.change("source", id="academic/mine", enabled="yes")
        self.change("topics", id="climate")
        self.assertEqual(self.brain.conf.approved, {"academic/climate-data", "academic/mine"})
        self.change("topics", id="games")
        self.assertEqual(self.brain.conf.approved, {"academic/chess", "academic/mine"})
        self.change("topics", id="")
        self.assertIn("academic/mine", self.brain.conf.approved)
        self.assertNotIn("academic/chess", self.brain.conf.approved)

    def test_only_sure_publications_are_counted(self):
        h, luna = "0" * 40, "e2a65577c143cea0cec9319a46dd4c85a90e9643"
        datasets = [(h, "Data", "See https://doi.org/10.1000/ABC.1. Preprint arXiv:1234.56789"),
                    ("1" * 40, "Review", "10.1000/a 10.1000/b 10.1000/c"),  # a list of other people's work
                    ("2" * 40, "No code", "nothing"), (luna, "LUNA16-subset1", "")]
        times = {"10.1000/abc.1": 7, "10.48550/arxiv.1234.56789": 9, "10.1000/a": 50, "10.1016/j.media.2017.06.015": 3}
        self.assertEqual(count_citations.match(datasets, times), {h: [9, "10.48550/arxiv.1234.56789"], luna: [3, "10.1016/j.media.2017.06.015"]})

    def test_publications_checked_by_hand_survive_a_new_count(self):
        """count_citations.py writes citations.json again from nothing, and the pages of these torrents do not name a code."""
        with open(f"{HERE}/checked.json", encoding="utf-8") as f:
            checked = {h: c["paper"] for h, c in json.load(f).items()}
        with open(f"{HERE}/citations.json", encoding="utf-8") as f:
            self.assertLessEqual(checked.items(), {h: doi for h, (_, doi) in json.load(f).items()}.items())
        item = "<item><title>Data</title><description/><category>Dataset</category><infohash>%s</infohash></item>"
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/database.xml", "w", encoding="utf-8") as f:
                f.write(f"<channel>{''.join(item % h for h in checked)}</channel>")
            os.chdir(d)
            self.addCleanup(os.chdir, old)
            with unittest.mock.patch("count_citations.ask", lambda dois: dict.fromkeys(dois, 7)), unittest.mock.patch("count_citations.PAUSE", 0), contextlib.redirect_stdout(io.StringIO()):
                count_citations.main("database.xml")
            with open("citations.json", encoding="utf-8") as f:
                self.assertEqual(json.load(f), {h: [7, doi] for h, doi in checked.items()})
            os.chdir(old)

    def test_efficient_weighs_the_space(self):
        self.change("preferences", priority="efficient")
        # Same copies: the size decides. A single copy is worth twice as much as two. Below 1 GB the size no longer counts.
        self.ready_with(up("heavy", 2, 60), up("light", 2, 5), up("unique", 1, 9), up("crumb", 3, 0.001), up("grain", 2, 0.5))
        self.assertEqual(self.chosen(), ["grain", "crumb", "unique", "light", "heavy"])

    def test_modes_by_source_take_turns(self):
        self.ready_with(up("a1", 1, 9), up("a2", 1, 10), up("b1", 3, 1, collection=self.OTHER), up("b2", 1, 5, collection=self.OTHER))
        self.assertEqual(self.chosen(), ["a1", "a2"])
        self.assertEqual(self.change("source", id=self.OTHER, enabled="yes"), "Source on")
        self.change("source_priority", id=self.OTHER, priority="many")
        self.assertEqual(self.chosen(), ["a1", "b1", "a2", "b2"])
        self.change("source", id=COLL, enabled="no")
        self.assertEqual(self.chosen(), ["b1", "b2"])
        self.assertRaises(ConfigError, self.change, "source", id="invented", enabled="yes")
        self.assertRaises(ConfigError, self.change, "source_priority", id=COLL, priority="whatever")

    def test_source_listed_without_a_description(self):
        self.ready_with(up("a", 1), up("c", 1, collection="undescribed"))
        self.change("source", id="undescribed", enabled="yes")
        self.assertIn("undescribed", self.brain.conf.approved)

    def catalog(self, slug, title, torrent=5, rare=1):
        self.brain.store.write("INSERT INTO catalog(slug,title,description,torrent,rare,read_at) VALUES(?,?,'',?,?,?)",
                               slug, title, torrent, rare, 0 if rare is None else T0)

    def test_chosen_topics_replace_the_starting_sources(self):
        self.ready_with(up("a", 1))
        self.catalog("academic/climate-data", "Climate data")
        self.catalog("academic/chess", "Chess games")
        self.assertIn(COLL, self.brain.conf.approved)
        self.change("topics", id="climate")
        self.assertEqual(self.brain.conf.approved, {"academic/climate-data"})
        self.change("topics", id="")
        self.assertIn(COLL, self.brain.conf.approved)
        self.assertNotIn("academic/climate-data", self.brain.conf.approved)
        self.assertRaises(ConfigError, self.change, "topics", id="invented")

    def test_sources_one_by_one_start_all_off(self):
        self.change("topics", id="hand")
        self.assertEqual(self.brain.conf.approved, frozenset())
        self.assertEqual(self.brain.sources.curated(frozenset()), frozenset())  # not even those of the archives chosen by hand
        self.brain.sources._change(COLL, "enabled", 1)
        self.assertEqual(self.brain.conf.approved, {COLL})
        self.assertRaises(ConfigError, self.change, "topics", id="hand climate")
        self.change("topics", id="")
        self.assertGreater(len(self.brain.conf.approved), 0)

    def test_topics_chosen_before_the_catalog_and_changes_by_hand(self):
        self.change("topics", id="climate")
        self.assertEqual(self.brain.conf.approved, frozenset())
        self.catalog("academic/climate-data", "Climate data")
        self.catalog("academic/climate-more", "More climate data")
        self.brain.sources.follow_topics(self.brain.conf)
        self.assertEqual(len(self.brain.conf.approved), 2)
        self.change("source", id="academic/climate-more", enabled="no")
        self.brain.sources.follow_topics(self.brain.conf)
        self.assertEqual(self.brain.conf.approved, {"academic/climate-data"})

    def test_a_topic_does_not_flood_a_small_site(self):
        for n in range(60):
            self.catalog(f"linuxtracker/{n}", "Linux distribution", rare=n)
        self.catalog("linuxtracker/900", "Linux distribution", torrent=2000, rare=999)
        self.catalog("linuxtracker/901", "Linux distribution", torrent=None, rare=None)
        self.change("topics", id="systems")
        self.brain.sources.follow_topics(self.brain.conf)
        self.assertEqual(self.brain.conf.approved, {f"linuxtracker/{n}" for n in range(20, 60)})
        first = self.brain.store.one("SELECT slug FROM catalog ORDER BY read_at LIMIT 1")["slug"]
        self.assertEqual(first, "linuxtracker/901")  # not counted yet: it goes to the front of the queue

    def test_sensitive_sources_are_never_turned_on_by_a_topic(self):
        self.brain.reading_done(T0, [up("a", 1, collection="climate-x")],
                                [{"slug": "climate-x", "title": "Climate", "tags": "sensitive-material"}])
        self.change("topics", id="climate")
        self.assertEqual(self.brain.conf.approved, frozenset())

    def test_blocked_cannot_be_turned_on(self):
        self.ready_with(up("b", 1, collection=self.OTHER), conf=replace(CONF, blocked=frozenset({self.OTHER})))
        self.assertRaises(ConfigError, self.change, "source", id=self.OTHER, enabled="yes")

    def test_sharing(self):
        now = self.keep(seeders=3)
        self.m.inside["a"].update(missing=0, uploaded=3 * GB)
        self.readings(*[[up("a", 3)]] * 1, start=now + 300)
        self.brain.tick(now + 600)
        can = lambda: self.brain.can_go(self.brain.store.choices("kept")[0], now + 600)
        self.assertFalse(can())
        self.change("preferences", seed="goal", goal="2,5")
        self.assertFalse(can())  # gave back three times as much, but only 2 other copies are left
        self.change("preferences", keep_rare="no")
        self.assertTrue(can())
        self.change("preferences", goal="4")
        self.assertFalse(can())
        self.change("preferences", seed="always", goal="1")
        self.assertFalse(can())

    def test_on_its_own(self):
        now = self.ready_with(up("a", 1))
        self.brain.tick(now)
        self.assertEqual(self.chosen("kept"), [])
        self.change("preferences", automatic="yes")
        self.brain.tick(now + 1)
        self.assertEqual(self.chosen("kept"), ["a"])

    def test_numbers_from_the_page(self):
        now = self.ready_with(up("a", 4), up("b", 1))
        self.assertEqual(self.chosen(), ["b"])
        self.change("preferences", rare_up_to="4", upload_day="700", upload_night="700", download="2000", max_peers="50")
        self.assertEqual(self.chosen(), ["b", "a"])
        self.assertEqual((self.m.limits_set, self.m.down), ((700, 50), 2000))
        self.change("preferences", reading_hours="3")
        self.assertIn("sciop", self.brain.due(now + 3 * HOUR))
        self.assertEqual(state.build(self.brain, now)["preferences"]["upload_day"], 700)
        for wrong in ({"rare_up_to": "0"}, {"reading_hours": "5"}, {"night_from": "24"}, {"upload_day": "-1"}, {"download": "1e3"}, {"safe_copies": ""}):
            self.assertRaises(ConfigError, self.change, "preferences", **wrong)
        self.change("reset_preferences")
        self.assertEqual(self.chosen(), ["b"])
        self.assertEqual(self.m.limits_set[1], CONF.max_peers)

    def test_night_across_midnight(self):
        c = replace(CONF, night_from=23, night_to=6, upload_day=1, upload_night=2)
        self.assertEqual([c.upload_kbs(h) for h in (22, 23, 0, 5, 6)], [1, 2, 2, 2, 1])

    def test_name_of_a_source(self):
        self.ready_with(up("a", 1))
        self.change("source_name", id=COLL, name="  Old   newspapers ")
        self.assertEqual(state.build(self.brain, T0 + 24 * HOUR)["suggested"][0]["collection"], "Old newspapers")
        self.change("source_name", id=COLL, name="")
        self.assertEqual(self.brain.conf.names[COLL], CONF.names[COLL])
        self.assertRaises(ConfigError, self.change, "source_name", id=COLL, name="x" * 81)

    def test_alerts_off(self):
        now = self.ready_with(up("a", 1))
        self.change("preferences", alerts="no")
        self.alerts.clear()
        self.brain.tick(now)
        self.assertEqual(self.alerts, [])

    def test_stop_remove_and_restore_just_one(self):
        now = self.keep()
        self.assertEqual(self.brain.command("stop", "a", now), "Stopped")
        self.assertEqual(self.m.by_hand, ["a"])
        self.brain.tick(now + 600)
        self.assertEqual(self.brain.store.choices("kept")[0]["stalled"], 0)
        self.assertEqual(self.brain.command("start", "a", now), "Resumed")
        self.assertEqual(self.m.by_hand, [])
        self.m.up = False
        self.assertIn("nothing was deleted", self.brain.command("remove", "a", now))
        self.assertEqual(self.chosen("kept"), ["a"])
        self.m.up = True
        self.brain.command("remove", "a", now)
        self.assertEqual((self.m.removed, self.chosen("released")), (["a"], ["a"]))
        self.brain.command("reconsider", "a", now)
        self.assertEqual(self.chosen(), ["a"])
        for action in ("stop", "remove", "reconsider"):
            self.assertIn("not found", self.brain.command(action, "a", now))

    def test_link(self):
        r = self.brain.sources.recognize
        self.assertEqual(r("https://academictorrents.com/collection/nasa-datasets"), "academic/nasa-datasets")
        self.assertEqual(r(" academictorrents.com/collection/space-data--image-archives.csv?x=1 "), "academic/space-data--image-archives")
        self.assertEqual(r("https://sciop.net/datasets/noaa-another/"), "noaa-another")
        for wrong in ("", "nasa", "https://other.com/collection/x", "https://academictorrents.com.other.com/collection/x",
                      "https://academictorrents.com/collection/../login.php", "file:///etc/passwd"):
            self.assertRaises(ConfigError, r, wrong)

    def test_catalog_and_add(self):
        self.addCleanup(setattr, sites, "SITES", sites.SITES)
        sites.SITES = ()
        originals = academic.catalog, academic.fetch_collection
        self.addCleanup(lambda: (setattr(academic, "catalog", originals[0]), setattr(academic, "fetch_collection", originals[1])))
        academic.catalog = lambda: [{"slug": "academic/x", "title": "X", "description": "probe", "torrent": 2}]
        requested = []

        def fetch_collection(slug):
            requested.append(slug)
            if slug == "academic/absent":
                raise academic.Gone("x")
            return [up("a", 1, 2), up("b", 9, 3)]
        academic.fetch_collection = fetch_collection
        self.ready_with(up("c", 2, 4))
        for i in range(4):
            self.brain.sources.update_catalog(T0 + i, self.brain.conf)
        self.assertEqual(requested, ["academic/x"])
        self.change("add_source", link="https://academictorrents.com/collection/new_section")
        self.assertRaises(ConfigError, self.change, "add_source", link="https://academictorrents.com/collection/absent")
        entries = {f["id"]: (f["rare"], f["rare_gb"], f["enabled"]) for f in self.brain.sources.listing(self.brain.conf)}
        self.assertEqual(entries, {COLL: (1, 4.0, True), "academic/x": (1, 2.0, False), "academic/new_section": (1, 2.0, True)})

    def test_reads_the_catalog_page(self):
        row = ('<tr><td><a href="/collection/nasa"><b>Data &amp; NASA</b></a><div class="coll-descr">Mars <b>and</b> Moon</div></td>'
               "<td>2020-09-04</td><td>13</td><td>215.82GB</td></tr>")
        original = academic._fetch
        self.addCleanup(setattr, academic, "_fetch", original)
        academic._fetch = lambda url: row
        self.assertEqual(academic.catalog(), [{"slug": "academic/nasa", "title": "Data & NASA", "description": "Mars and Moon", "torrent": 13}])
        academic._fetch = lambda url: "<html>"
        self.assertRaises(academic.AcademicError, academic.catalog)


class FakeTracker:
    """A UDP tracker that answers with the copies written in numbers."""
    def __init__(self, probe, numbers, partial=False):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 0))
        self.port, self.numbers, self.partial = self.s.getsockname()[1], numbers, partial
        threading.Thread(target=self.run, daemon=True).start()
        probe.addCleanup(self.s.close)

    def run(self):
        while True:
            try:
                d, sender = self.s.recvfrom(4096)
            except OSError:
                return
            _, action, code = struct.unpack(">QII", d[:16])
            r = struct.pack(">II", action, code)
            if action == 0:
                r += struct.pack(">Q", 99)
            else:
                hh = [d[i:i + 20].hex() for i in range(16, len(d), 20)]
                r += b"".join(struct.pack(">III", *self.numbers.get(h, (0, 0, 0))) for h in hh[:1 if self.partial else None])
            self.s.sendto(r, sender)


class FourSites(Base):
    H = ["%040x" % n for n in range(1, 101)]

    def test_tracker(self):
        t = FakeTracker(self, {self.H[0]: (2, 9, 5), self.H[99]: (7, 0, 1)})
        r = tracker.copies("127.0.0.1", t.port, self.H, 2)  # more than 70: two requests
        self.assertEqual((len(r), r[self.H[0]], r[self.H[99]], r[self.H[1]]), (100, (2, 5), (7, 1), (0, 0)))
        broken = FakeTracker(self, {}, partial=True)
        self.assertRaises(OSError, tracker.copies, "127.0.0.1", broken.port, self.H[:3], 2)

    def respond(self, pages):
        """In place of the network. The keys are pieces of an address."""
        asked = []

        def read(url, maximum=0):
            asked.append(url)
            for k, v in pages.items():
                if url.endswith(k):
                    return v if isinstance(v, bytes) else v.encode()
            raise sites.SiteError("not there")
        for module, name, new in ((sites, "_read", read), (sites, "DELAY", 0)):
            self.addCleanup(setattr, module, name, getattr(module, name))
            setattr(module, name, new)
        return asked

    def copies(self, numbers):
        self.addCleanup(setattr, tracker, "copies", tracker.copies)
        tracker.copies = lambda host, port, hh: {h: numbers.get(h, (0, 0)) for h in hh}

    def test_arch(self):
        row = (f'<tr><td><a href="magnet:?xt=urn:btih:{self.H[0]}&amp;dn=archlinux-2016.06.01-x86_64.iso"></a></td><td>2016-06-01</td>'
               '<td><a href="/releng/releases/2016.06.01/">2016.06.01</a></td><td>4.5</td><td>No</td><td>1.5\xa0GB</td></tr>')
        self.respond({"/releases/": "<table>" + row})
        self.copies({self.H[0]: (2, 1)})
        v = sites.of("arch/versions").fetch_collection(self.brain.store, "arch/versions", T0)
        self.assertEqual([(x["hash"], x["name"], x["size"], x["seeders"], x["waiting"]) for x in v],
                         [(self.H[0], "archlinux-2016.06.01-x86_64.iso", int(1.5 * 2**30), 2, 1)])
        self.assertEqual(sites.of("arch/versions").file(v[0]), "https://archlinux.org/releng/releases/2016.06.01/torrent/")

    def test_lichess_opens_each_file_only_once(self):
        import hashlib
        info = b"d6:lengthi42e4:name1:xe"
        asked = self.respond({"lichess.org/": '<a href="atomic/a_1.pgn.zst.torrent"><a href="horde/b.pgn.zst.torrent">',
                              "a_1.pgn.zst.torrent": b"d8:announce3:udp4:info" + info + b"8:url-list1:ue"})
        self.copies({})
        s, r = sites.of("lichess/atomic"), "lichess/atomic"
        v = s.fetch_collection(self.brain.store, r, T0)
        self.assertEqual([(x["hash"], x["size"], x["name"]) for x in v], [(hashlib.sha1(info).hexdigest(), 42, "a_1")])
        self.assertEqual(len(asked), 2)
        s.fetch_collection(self.brain.store, r, T0 + DAY)
        self.assertEqual(len(asked), 2)  # list already stored
        s.fetch_collection(self.brain.store, r, T0 + 8 * DAY)
        self.assertEqual(len(asked), 3)  # the list was read again, not the file

    def test_lichess_reads_its_page_once_a_week_for_all_the_variants(self):
        file = b"d4:infod6:lengthi42e4:name1:%bee"
        asked = self.respond({"lichess.org/": '<a href="atomic/a.pgn.zst.torrent"><a href="horde/b.pgn.zst.torrent">',
                              "a.pgn.zst.torrent": file % b"a", "b.pgn.zst.torrent": file % b"b"})
        self.copies({})
        s, store = sites.of("lichess/atomic"), self.brain.store
        pages = lambda: asked.count(s.base)
        self.assertEqual([g for g, _, _ in s.groups(store, T0)], ["atomic", "horde"])
        for n, group in enumerate(("atomic", "horde", "atomic", "horde")):
            v = s.fetch_collection(store, "lichess/" + group, T0 + n * DAY)
            self.assertEqual([x["name"] for x in v], ["a" if group == "atomic" else "b"])
        self.assertEqual((pages(), len(asked)), (1, 3))
        s.fetch_collection(store, "lichess/horde", T0 + 8 * DAY)
        s.fetch_collection(store, "lichess/atomic", T0 + 9 * DAY)
        self.assertEqual((pages(), len(asked)), (2, 4))

    def test_openface_filters(self):
        good = {"repo_id": "x/y", "repo_type": "model", "license": "mit", "infohash_v1": self.H[0], "infohash_v2": "a" * 64,
                "total_size_bytes": 5, "tags": [], "security": {"has_pickle_files": False}}
        bad = [{"license": "other"}, {"repo_id": "x/y-Uncensored"}, {"security": {"has_pickle_files": True}},
               {"repo_type": "dataset"}, {"infohash_v1": None}, {"infohash_v2": "../x"}]
        rows = [json.dumps({"manifest": {**good, **c}}).encode() for c in [{}, *bad]]

        class R(list):
            __enter__, __exit__ = lambda s: s, lambda s, *a: None
        self.addCleanup(setattr, sites, "_open", sites._open)
        asked = []
        sites._open = lambda url: asked.append(url) or R(rows)
        self.assertEqual(sites.OpenFace().listings("models", {})["models"], [(self.H[0], "a" * 64, "x/y", 5)])
        self.assertTrue(asked[0].endswith("?slim=1"), "the full catalog is 140 MB, the slim one 13")
        # One download a week is enough for the models and for the data.
        rows.append(json.dumps({"manifest": {**good, "repo_id": "x/data", "repo_type": "dataset", "infohash_v1": self.H[1]}}).encode())
        self.copies({})
        asked.clear()
        names = lambda group, now: [v["name"] for v in sites.of(group).fetch_collection(self.brain.store, group, now)]
        self.assertEqual((names("openface/models", T0), names("openface/dataset", T0 + 6 * DAY)), (["x/y"], ["x/y", "x/data"]))
        self.assertEqual(len(asked), 1)
        self.assertEqual((names("openface/dataset", T0 + 8 * DAY), names("openface/models", T0 + 9 * DAY)), (["x/y", "x/data"], ["x/y"]))
        self.assertEqual(len(asked), 2)

    def linuxtracker(self, *more):
        """Three distributions, one page each."""
        row = lambda h: (f'<tr>\n<td><a class="torrent-name" href="/torrents/{h}/">One &amp; two</a></td><td>X</td><td>today</td>'
                         "<td>7.5 GB</td><td><strong>9</strong></td><td><strong>1</strong><small>+2 ext</small></td></tr>")
        self.copies({h: (2, 3) for h in self.H})
        return self.respond({**{f"category={n}&page=1": "<table>" + row(self.H[n]) for n in (5, 6, 7)}, **dict(more),
                             "/torrents/": "".join(f'<option value="{n}">Linux {n}</option>' for n in (5, 6, 7))})

    def test_linuxtracker_reads_its_pages_once_a_week_and_asks_the_trackers_for_the_copies(self):
        row = (f'<tr>\n<td><a class="torrent-name" href="/torrents/{self.H[0]}/">Last</a></td><td>X</td><td>today</td>'
               "<td>1 GB</td><td><strong>0</strong></td><td><strong>0</strong></td></tr>")
        asked = self.linuxtracker(("category=9&page=1", "<table>" + row.replace(self.H[0], self.H[1]) + "?category=9&page=2"),
                                  ("category=9&page=2", "<table>" + row))
        read = lambda now: sites.of("linuxtracker/9").fetch_collection(self.brain.store, "linuxtracker/9", now)
        self.assertEqual({(x["hash"], x["seeders"], x["waiting"], x["size"]) for x in read(T0)},
                         {(self.H[0], 2, 3, 2**30), (self.H[1], 2, 3, 2**30)})
        self.assertEqual(len(asked), 2)
        self.assertEqual(len(read(T0 + 6 * DAY)), 2)
        self.assertEqual(len(asked), 2)
        read(T0 + 8 * DAY)
        self.assertEqual(len(asked), 4)
        self.assertRaises(sites.SiteError, sites.of("linuxtracker/x").fetch_collection, self.brain.store, "linuxtracker/../x", T0)

    def only(self, prefix):
        for module, name, new in ((sites, "SITES", tuple(s for s in sites.SITES if s.prefix == prefix)), (academic, "catalog", lambda: [])):
            self.addCleanup(setattr, module, name, getattr(module, name))
            setattr(module, name, new)

    def weeks(self, start, n=30, every=6 * HOUR):
        for i in range(n):
            self.brain.sources.update_catalog(T0 + start + i * every, self.brain.conf)
            self.brain.sources.follow_topics(self.brain.conf)

    def test_linuxtracker_is_left_alone_when_its_sources_are_off(self):
        self.only("linuxtracker/")
        asked = self.linuxtracker()
        self.weeks(0, 100)  # 25 days
        self.assertEqual(len(asked), 1, "only the names, once: without them there is nothing to turn on")
        self.brain.change_sources("source", {"id": "linuxtracker/6", "enabled": "yes"}, T0)
        self.weeks(26 * DAY)  # 7 days and a half: the names and the only one that is on
        self.assertEqual([u.partition("category=")[2] for u in asked[1:] if "category=" in u], ["6&page=1"])
        self.brain.change_sources("source", {"id": "linuxtracker/6", "enabled": "no"}, T0)
        before = len(asked)
        self.weeks(60 * DAY, 100)
        self.assertEqual(len(asked), before)

    def lichess(self):
        """Three variants with two files each."""
        files = [f"{v}/{v}_{n}.pgn.zst.torrent" for v in ("atomic", "horde", "standard") for n in (1, 2)]
        self.only("lichess/")
        self.copies({})
        return self.respond({"lichess.org/": "".join(f'<a href="{f}">' for f in files),
                             **{f: b"d4:infod6:lengthi42e4:name%d:%see" % (len(f), f.encode()) for f in files}})

    def test_lichess_opens_no_file_while_its_sources_are_off(self):
        asked = self.lichess()
        opened = lambda: [u.rpartition("/")[2].partition(".")[0] for u in asked if u.endswith(".torrent")]
        counted = lambda: {f["id"]: f["torrent"] for f in self.brain.sources.listing(self.brain.conf)}
        self.weeks(0, 100)  # 25 days
        self.assertEqual((len(asked), opened()), (1, []), "only the names of the variants, once")
        self.assertEqual(counted(), {"lichess/atomic": None, "lichess/horde": None, "lichess/standard": None})
        self.brain.change_sources("source", {"id": "lichess/horde", "enabled": "yes"}, T0)
        self.weeks(26 * DAY, 60)  # 15 days
        self.assertEqual(opened(), ["horde_1", "horde_2"], "only the variant that is on, and each file once")
        self.assertEqual(counted(), {"lichess/atomic": None, "lichess/horde": 2, "lichess/standard": None})
        self.brain.change_sources("source", {"id": "lichess/horde", "enabled": "no"}, T0)
        before = len(asked)
        self.weeks(60 * DAY, 100)
        self.assertEqual(len(asked), before)

    def test_openface_is_not_downloaded_while_its_sources_are_off(self):
        self.only("openface/")
        self.copies({})
        good = {"repo_id": "x/y", "repo_type": "model", "license": "mit", "infohash_v1": self.H[0], "infohash_v2": "a" * 64, "total_size_bytes": 5}

        class R(list):
            __enter__, __exit__ = lambda s: s, lambda s, *a: None
        self.addCleanup(setattr, sites, "_open", sites._open)
        asked = []
        sites._open = lambda url: asked.append(url) or R([json.dumps({"manifest": good}).encode()])
        counted = lambda: {f["id"]: f["torrent"] for f in self.brain.sources.listing(self.brain.conf)}
        self.weeks(0, 100)  # 25 days
        self.assertEqual((asked, counted()), ([], {"openface/models": None, "openface/dataset": None}))
        self.brain.change_sources("source", {"id": "openface/models", "enabled": "yes"}, T0)
        self.weeks(26 * DAY, 20)  # 5 days
        self.assertEqual((len(asked), counted()), (1, {"openface/models": 1, "openface/dataset": None}))
        self.brain.change_sources("source", {"id": "openface/models", "enabled": "no"}, T0)
        self.weeks(60 * DAY, 100)
        self.assertEqual(len(asked), 1)

    def test_linuxtracker_counts_only_until_the_topic_has_enough(self):
        self.only("linuxtracker/")
        self.addCleanup(setattr, sites.LinuxTracker, "max_by_topic", sites.LinuxTracker.max_by_topic)
        sites.LinuxTracker.max_by_topic = 2
        asked = self.linuxtracker()
        self.brain.sources.choose_topics(["systems"], self.brain.conf)
        self.weeks(0, 10, 300)
        self.assertEqual(self.brain.conf.approved, {"linuxtracker/5", "linuxtracker/6"})
        self.assertEqual([u.partition("category=")[2] for u in asked if "category=" in u], ["5&page=1", "6&page=1"])
        self.assertEqual({f["id"]: f["torrent"] for f in self.brain.sources.listing(self.brain.conf)},
                         {"linuxtracker/5": 1, "linuxtracker/6": 1, "linuxtracker/7": None})

    def test_wikimedia_only_hash_and_size(self):
        import base64
        b32 = base64.b32encode(bytes.fromhex(self.H[1])).decode()
        entry = lambda text, link: f'<li>{text} (<a href="{link}">magnet</a>)</li>'
        self.respond({"Data_dump_torrents":
                      entry("enwiki-20200401-pages.xml.bz2 (16.72 GiB)", f"magnet:?xt=urn:btih:{self.H[0]}&amp;dn=enwiki-20200401&amp;tr=udp%3a%2f%2f192.168.1.1%3a80")
                      + entry("frwiki-20250601-pages.xml.bz2 (6.40 Go --&gt; 30 Go)", f"magnet:?xt=urn:btih:{b32}")
                      + entry("no size", f"magnet:?xt=urn:btih:{self.H[2]}&amp;dn=x")})
        self.copies({self.H[0]: (1, 0)})
        s = sites.of("wikimedia/copies")
        v = s.fetch_collection(self.brain.store, "wikimedia/copies", T0)
        self.assertEqual({x["hash"]: (x["name"], x["size"], x["seeders"]) for x in v},
                         {self.H[0]: ("enwiki-20200401", int(16.72 * 2**30), 1),
                          self.H[1]: ("frwiki-20250601-pages.xml.bz2", int(6.4 * 2**30), 0)})
        # The trackers written on the page do not get through: anyone can edit it.
        magnet = fetch_torrent({"hash": self.H[0], "short": self.H[0], "collection": "wikimedia/copies"})
        self.assertTrue(magnet.startswith("magnet:?xt=urn:btih:" + self.H[0]))
        self.assertNotIn("192.168", magnet)
        self.respond({"Data_dump_torrents": "<p>empty</p>"})
        self.assertRaises(sites.SiteError, s.listing, "copies", {})

    def test_magnet_larger_than_expected(self):
        self.brain.store.save_reading(T0, [up(h, 1, gb=10, collection=r) for h, r in
                                           (("a", "wikimedia/copies"), ("b", "wikimedia/copies"), ("c", COLL))], [])
        for h in "abc":
            self.brain.store.write("INSERT INTO choices(hash,state,since) VALUES(?,'kept',?)", h, T0)
        self.m.inside = {"a": {"missing": None, "uploaded": 0, "total": 0},
                         "b": {"missing": 11 * GB, "uploaded": 0, "total": int(10.7 * GB)},
                         "c": {"missing": 5 * GB, "uploaded": 0, "total": 20 * GB}}
        self.brain.tick(T0 + 60)
        a = next(s for s in self.brain.store.choices("kept") if s["hash"] == "a")
        self.assertEqual((a["missing"], a["completed"]), (10 * GB, None))  # not known yet: it is not complete
        self.m.inside["a"] = {"missing": 90 * GB, "uploaded": 0, "total": 90 * GB}
        self.brain.tick(T0 + 120)
        self.assertEqual(self.m.removed, ["a"])
        self.assertEqual([s["hash"] for s in self.brain.store.choices("given_up")], ["a"])

    def test_one_site_down_does_not_stop_the_others(self):
        self.respond({"category=5&page=1": "<table>"})
        self.brain.defaults = replace(CONF, approved=frozenset({"arch/versions", "linuxtracker/5"}))
        self.brain.store.set_note("quiet:sciop", T0 + 60)
        lastcopy.read_sites(self.brain, T0)
        self.assertEqual(set(self.brain.store.read_at()), {"linuxtracker/5"})
        self.assertIn("not there", self.brain.errors())

    def test_from_catalog_to_proposal(self):
        self.brain.store.write("INSERT INTO catalog(slug,title,description,read_at) VALUES('arch/versions','Arch','',1)")
        self.assertIn("a day", self.brain.change_sources("source", {"id": "arch/versions", "enabled": "yes"}, T0))
        for i in range(5):
            self.brain.reading_done(T0 + i * 6 * HOUR, [up("a", 1), up(self.H[0], 1, collection="arch/versions")], [])
        self.brain.reading_failed(T0 + 24 * HOUR, "Arch: probe", "arch/")
        s = state.build(self.brain, T0 + 24 * HOUR)
        self.assertEqual({v["id"]: v["source"] for v in s["suggested"]}, {"a": "SciOp", self.H[0]: "Arch Linux"})
        self.assertIn("Arch: probe", s["error"])
        entry = next(f for f in self.brain.sources.listing(self.brain.conf) if f["id"] == "arch/versions")
        self.assertEqual((entry["site"], entry["enabled"]), ("Arch Linux", True))


class TopicsTest(Base):
    def test_description_as_plain_text(self):
        self.assertEqual(sciop.plain_text("## Source\n\n**All** the [data](https://x.y/z) of `a_b`\n- one"), "Source All the data of a_b one")
        self.assertEqual(sciop.plain_text(None), "")

    def test_words(self):
        self.assertEqual(topics.of("NOAA Weather Data SciOp"), ["climate"])
        self.assertEqual(topics.of("Natural Language Processing Datasets"), ["ai"])
        self.assertEqual(topics.of("Presidio Trust", "national-parks"), ["climate"])  # the description only if needed
        self.assertEqual(topics.of("Misc"), [])
        ids = [a["id"] for a in topics.TOPICS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_in_the_list(self):
        self.brain.store.write("INSERT INTO catalog(slug,title,description,read_at) VALUES('linuxtracker/7','Debian','',1),"
                               "('academic/a b','Misc','',1)")
        self.brain.reading_done(T0, [up("a", 1), up("b", 1, collection="x")], [
            {"slug": COLL, "title": "Chronicling America", "description": "Newspapers", "tags": "history gov"},
            {"slug": "x", "title": "X", "tags": "video sensitive-material"}])
        f = {x["id"]: x for x in self.brain.sources.listing(self.brain.conf)}
        self.assertEqual((f[COLL]["topics"], f[COLL]["description"], f[COLL]["link"], f[COLL]["sensitive"]),
                         (["history"], "Newspapers", "https://sciop.net/datasets/" + COLL, False))
        self.assertEqual((f["x"]["topics"], f["x"]["sensitive"]), (["media"], True))
        self.assertEqual((f["linuxtracker/7"]["topics"], f["linuxtracker/7"]["link"]),
                         (["systems"], "https://linuxtracker.org/torrents/?q=&category=7"))
        self.assertEqual((f["academic/a b"]["topics"], f["academic/a b"]["link"]),
                         ([], "https://academictorrents.com/collection/a%20b"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_adoption(self):
        f = lambda id, topic, rare, gb, torrent=10, **k: {"id": id, "name": id, "topics": [topic] if topic else [], "rare": rare, "rare_gb": gb,
                                                          "torrent": torrent, "enabled": False, "blocked": False, "sensitive": False, **k}
        sources = [f("little", "climate", 1, 5), f("lots", "climate", 9, 90), f("huge", "climate", 1, 5000, 1), f("art", "history", 5, 20),
                   f("sad", "history", 10, 1, sensitive=True), f("no", "history", 10, 1, blocked=True), f("whatever", None, 10, 1),
                   f("unknown", "climate", None, None), f("mine", "climate", 10, 1, enabled=True)]
        def probe(**r):
            js = f"console.log(JSON.stringify(require('{HERE}/adopt.js').choose({json.dumps(sources)},{json.dumps(r)}).map(f=>[f.id,f.fit])))"
            return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # One per topic, then the others; the one already on comes last.
        self.assertEqual(probe(themes=[], space=50, mode="risk"), [["lots", 5], ["art", 5], ["little", 1]])
        self.assertEqual(probe(themes=["climate"], space=50, mode="whole"), [["little", 1], ["mine", 10]])
        self.assertEqual(probe(themes=["history"], space=1, mode="whole"), [])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_title_counts_what_is_safe_and_the_queue_says_why_it_waits(self):
        with open(os.path.join(HERE, "page.js"), encoding="utf-8") as f:
            code = f.read()
        parts = [re.search(p, code, re.S | re.M)[0] for p in (r"^function arrivalSpeed\(.*?^}$", r"^function title\(.*?^}$", r"^function arrivalText\(.*?^}$", r"^function queueText\(.*?^}$")]
        def probe(what, *states, move=None, **more):
            rows = [{"state": s, "name": "A", "size": 100, "missing": 100 if s == "arriving" else 0, "percent": 0, "speed": 0, **more} for s in states]
            js = ("const T=(p,...v)=>p.reduce((a,x,i)=>a+v[i-1]+x),pl=(n,a,b)=>n+' '+(n===1?a:b),G=b=>b+' B',speedText=v=>v+'/s',"
                  "sum=(v,f=t=>t.size)=>v.reduce((s,t)=>s+f(t),0),S={paused:false,vpn:'no VPN',kept:%s},isChanged=()=>false,begun=()=>false,"
                  "isFirst=()=>false,isOn=()=>true,halted=()=>S.paused,nextMove=()=>(%s);") % (json.dumps([r for r in rows if r["state"] != "approved"]), json.dumps(move))
            js += "".join(parts) + f"console.log(JSON.stringify({what}({json.dumps(rows)})))"
            return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        seeking = "looking for people who have the files"
        h, note, move = probe("title", "mine", "mine", "arriving", move={"why": "The disk is full."})
        self.assertEqual((h, note), ("Looking after 2 archives", f"The disk is full. Still to arrive: A at 0%, {seeking}."))
        self.assertEqual(move, {"why": "The disk is full."})                    # the button that makes room is there too
        self.assertIn("Still to arrive: 2 archives, ", probe("title", "mine", "arriving", "arriving")[1])
        self.assertEqual(probe("title", "arriving")[0], "A at 0%")              # nothing complete yet
        self.assertEqual(probe("title", "mine")[1], "All complete and shared.")
        self.assertIn(seeking, probe("queueText", "arriving").lower())
        self.assertIn("5/s", probe("queueText", "arriving", speed=5))
        self.assertIn("5 minutes", probe("queueText", "approved"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_lists_are_short_and_never_hide_what_needs_an_answer(self):
        with open(os.path.join(HERE, "page.js"), encoding="utf-8") as f:
            code = f.read()
        parts = [re.search(p, code, re.S | re.M)[0] for p in (r"^const ROWS = .*?;$", r"^function shorten\(.*?^}$")]
        rows = [{"id": str(i), "state": s} for i, s in enumerate(["mine"] * 4 + ["arriving", "safe", "mine"])]
        def probe(n, chosen):
            js = "".join(parts) + f"console.log(JSON.stringify(shorten({json.dumps(rows)},{n},{json.dumps(chosen)}).map(t=>t.id)))"
            return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(probe(3, None), ["5", "4", "0"])       # the answer, the download, then the others
        self.assertEqual(probe(3, "6"), ["5", "4", "0", "6"])   # the open one stays in view
        self.assertEqual(len(probe(50, None)), 7)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_your_archives_are_found_by_name_and_by_state(self):
        with open(os.path.join(HERE, "page.js"), encoding="utf-8") as f:
            code = f.read()
        parts = [re.search(p, code, re.S | re.M)[0] for p in (r"^const fold = .*?;$", r"^const inQueue = .*?;$", r"^const KINDS = .*?\]\];$", r"^function findable\(.*?^}$", r"^const chosen = .*?;$")]
        base = {"file": "f_ver01", "collection": "Books", "source": "SciOp", "state": "mine", "missing": 0, "link": None, "lost": False, "damaged": None}
        rows = [{**base, "id": i, "name": n, **more} for i, n, more in (
            ("a", "Città perdute", {}), ("b", "Whales", {"state": "safe"}), ("c", "Whales, part 2", {"state": "arriving", "missing": 5}),
            ("d", "Maps", {"damaged": "2026-12-29", "missing": 5}), ("e", "Old maps", {"damaged": "2026-12-01"}), ("f", "Photos", {"link": True, "missing": 1}), ("g", "Films", {"link": True, "lost": True}))]
        def probe(search="", kind=""):
            js = ("const T=p=>p[0],tr=k=>k==='Books'?'Libri':k,finder=%s;" % json.dumps({"search": search, "kind": kind}) + "".join(parts)
                  + f"console.log(chosen({json.dumps(rows)}).map(t=>t.id).join(''))")
            return subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(probe(), "abcdefg")
        self.assertEqual(probe("  CITTA "), "a")            # without accents and capitals
        self.assertEqual(probe("libri"), "abcdefg")         # the source as it is written on the page
        self.assertEqual(probe("2 whales"), "c")            # all the words, in any order
        self.assertEqual(probe(kind="release"), "b")
        self.assertEqual(probe(kind="queue"), "c")          # an unfinished download is not a problem
        self.assertEqual(probe(kind="trouble"), "dfg")      # "e" was damaged, and is whole again
        self.assertEqual(probe("maps", "trouble"), "d")


class Connections(Base):
    def test_history_keeps_the_hourly_maximum_and_expires(self):
        now = self.keep() // HOUR * HOUR + 10 * HOUR
        for minutes, n in ((0, 0), (5, 3), (10, 1), (60, 2)):
            self.m.inside["a"]["peer"] = n
            self.brain.tick(now + minutes * 60)
        s = state.build(self.brain, now + 61 * 60)["kept"][0]
        self.assertEqual(s["peer"], 2)
        self.assertEqual(s["peer_history"][-2:], [[now, 3], [now + HOUR, 2]])
        self.assertEqual(len(s["network_history"]), 5)
        self.assertEqual(s["network_history"][0][1:], [2, 0])
        self.brain.tick(now + 91 * DAY)
        self.assertEqual(self.brain.store.one("SELECT COUNT(*) n FROM connections")["n"], 1)

    def test_engine_off_does_not_record_zero(self):
        now = self.keep()
        before = self.brain.store.one("SELECT COUNT(*) n FROM connections")["n"]
        self.m.up = False
        self.brain.tick(now + 300)
        self.assertEqual(self.brain.store.one("SELECT COUNT(*) n FROM connections")["n"], before)


class HistoryBackup(Base):
    def test_backup_keeps_seven_and_can_be_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            a = Store(d + "/lastcopy.db")
            self.addCleanup(a.db.close)
            a.save_reading(T0, [up("a", 1)], [])
            self.assertIsNone(backup.latest(d))
            for g in range(1, 10):
                backup.make_backup(d + "/lastcopy.db", d, f"2026-12-{g:02}")
            self.assertEqual(backup.backups(d), [f"lastcopy-2026-12-{g:02}.db" for g in range(3, 10)])
            self.assertIsNotNone(backup.latest(d))
            b = Store(d + "/lastcopy-2026-12-09.db")
            self.addCleanup(b.db.close)
            self.assertEqual([t["hash"] for t in b.current()], ["a"])

    def test_damaged_original_does_not_touch_good_backups(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("/lastcopy.db", "/lastcopy-2026-12-01.db"):
                with open(d + name, "wb") as f:
                    f.write(b"this is not a database" * 500)
            self.assertRaises(sqlite3.DatabaseError, backup.make_backup, d + "/lastcopy.db", d, "2026-12-02")
            self.assertEqual(backup.backups(d), ["lastcopy-2026-12-01.db"])

    def test_alerts_if_missing_for_three_days(self):
        now = self.readings([up("a", 9)])
        phrase = "Lastcopy: the history has not been backed up for three days"
        self.brain.tick(now + 2 * DAY)
        self.assertNotIn(phrase, self.alerts)
        self.brain.tick(now + 4 * DAY)
        self.brain.tick(now + 5 * DAY)
        self.assertEqual(self.alerts.count(phrase), 1)
        self.brain.last_backup = lambda: now + 5 * DAY
        self.assertFalse(self.brain.lacks_backup(now + 6 * DAY))


class DamagedFiles(Base):
    def setUp(self):
        super().setUp()
        self.now = self.readings(*[[up("a", 1), up("b", 1)]] * 5)
        for h in "ab":
            self.brain.command("approve", h, self.now)
        self.brain.tick(self.now)
        for t in self.m.inside.values():
            t["missing"] = 0
        self.brain.tick(self.now + 300)
        self.m.verified = []
        self.brain.defaults = replace(self.brain.defaults, night_from=0, night_to=24)  # always night, except where needed

    def test_starts_only_at_night(self):
        self.brain.defaults = replace(self.brain.defaults, night_from=3, night_to=6)
        day = time.mktime(time.localtime(self.now + 3 * DAY)[:3] + (0, 0, 0, 0, 0, -1))
        for now in (0, 2.9, 6, 12, 23):
            self.brain.tick(day + now * HOUR)
        self.assertEqual(self.m.verified, [])
        self.brain.tick(day + DAY + 3 * HOUR)
        self.assertEqual(self.m.verified, ["a"])

    def entry(self, h, now):
        return next(t for t in state.build(self.brain, now)["kept"] if t["id"] == h)

    def test_the_first_time_is_the_day_after(self):
        """After a power cut an archive that has just finished can look complete without being so."""
        self.brain.tick(self.now + DAY)
        self.assertEqual(self.m.verified, [])
        self.brain.tick(self.now + 300 + DAY)
        self.assertEqual(self.m.verified, ["a"])

    def test_one_at_a_time_every_thirty_days(self):
        self.brain.store.write("UPDATE choices SET verified_at=completed")
        later = self.now + 300 + 30 * DAY
        self.brain.tick(later - 600)
        self.assertEqual(self.m.verified, [])
        for i in range(3):
            self.brain.tick(later + i * 300)
        self.assertEqual(self.m.verified, ["a"])
        self.assertTrue(self.entry("a", later)["verifying"])
        self.m.inside["a"]["verifying"] = False
        self.brain.tick(later + 900)
        self.assertEqual((bool(self.entry("a", later)["verified_at"]), self.entry("a", later)["damaged"]), (True, None))
        self.brain.tick(later + 1200)
        self.assertEqual(self.m.verified, ["a", "b"])
        self.m.inside["b"]["verifying"] = False
        self.brain.tick(later + 1500)
        self.brain.tick(later + 1800)
        self.assertEqual(self.m.verified, ["a", "b"])

    def test_damage_alerts_and_deletes_nothing(self):
        later = self.now + 300 + 30 * DAY
        self.alerts.clear()
        self.brain.tick(later)
        self.m.inside["a"].update(missing=GB // 2)
        self.brain.tick(later + 300)  # it is still verifying: it does not count
        self.assertEqual(self.brain.store.choices("kept")[0]["missing"], 0)
        self.m.inside["a"].update(verifying=False)
        self.brain.tick(later + 600)
        self.brain.tick(later + 900)
        phrase = "Lastcopy: I found damaged files, downloading them again"
        self.assertEqual((self.alerts.count(phrase), bool(self.entry("a", later)["damaged"])), (1, True))
        for i in range(8 * 24):  # nobody gives them back: it waits, it does not give up
            self.brain.tick(later + 1200 + i * HOUR)
        self.assertEqual((self.m.removed, self.chosen("kept")), ([], ["a", "b"]))

    def test_interrupted_by_a_pause_does_not_count(self):
        later = self.now + 300 + 30 * DAY
        for stop, start in (("pause", "resume"), ("stop", "start")):
            self.brain.tick(later)
            self.assertEqual(self.m.verified[-1], "a")
            self.brain.command(stop, "a", later + 60)
            self.m.inside["a"]["verifying"] = False  # when Transmission stops, it stops verifying
            self.brain.tick(later + 300)
            self.brain.command(start, "a", later + 400)
            self.assertIsNone(self.entry("a", later)["verified_at"])
            self.m.inside["b"]["verifying"] = False
            self.brain.store.write("UPDATE choices SET verifying=NULL")
            self.m.inside["a"]["verifying"] = False
            later += 600

    def test_never_when_paused_or_off(self):
        self.brain.sources.save_preferences({"verify_days": "0"})
        self.brain.tick(self.now + 90 * DAY)
        self.brain.sources.save_preferences({"verify_days": "30"})
        self.brain.store.set_note("paused", "yes")
        self.brain.tick(self.now + 91 * DAY)
        self.assertEqual(self.m.verified, [])


class Lost(Base):
    """After a power cut Transmission can forget a torrent added a short while ago."""
    def setUp(self):
        super().setUp()
        self.now = self.readings(*[[up("a", 1)]] * 5)
        self.brain.command("approve", "a", self.now)
        self.brain.tick(self.now)
        self.m.inside.clear()
        self.added = []
        self.m.add = lambda s, data: (self.added.append(s["hash"]), self.m.inside.update({s["hash"]: {"missing": 0, "uploaded": 0}}))

    def test_adds_it_again_once(self):
        self.brain.tick(self.now + 300)
        self.brain.tick(self.now + 600)
        self.assertEqual(self.added, ["a"])
        self.assertEqual(self.brain.store.choices("kept")[0]["hash"], "a")

    def test_stopped_is_not_added_again(self):
        self.brain.store.write("UPDATE choices SET paused=1")
        self.brain.tick(self.now + 300)
        self.assertEqual(self.added, [])

    def test_if_the_site_does_not_answer_tries_again_after_an_hour(self):
        def down(s):
            self.added.append(s["hash"])
            raise EngineError("site down")
        self.m.fetch = down
        for minutes in (5, 10, 60, 66):
            self.brain.tick(self.now + minutes * 60)
        self.assertEqual(self.added, ["a", "a"])


def js_phrases(text):
    """The keys of every T`...`, nested ones too, and of every pl(n, one, many)."""
    def read(i):  # i is right after the backtick
        k, n = "", 0
        while text[i] != "`":
            if text.startswith("${", i):
                k, n, i, depth = k + "{%d}" % n, n + 1, i + 2, 1
                while depth:
                    if text[i] == "`":
                        i = read(i + 1)[1]
                    depth += (text[i] == "{") - (text[i] == "}")
                    i += 1
            else:
                k, i = k + text[i], i + 1
        return k, i + 1 if text[i + 1:i + 2] == "`" else i
    keys = {read(m.end())[0] for m in re.finditer(r"\bT`", text)}
    return keys | {f"{a}|{b}" for a, b in re.findall(r"pl\([^;]*?, '([^']+)', '([^']+)'\)", text)}


class Dodo(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_pieces_are_the_work_done(self):
        js = ("const { dodo, pieces } = require('./dodo.js'); const n = x => dodo(x).replace(/<path class=\"eye.*?>/, '').match(/M/g).length;"
              "console.log(JSON.stringify([[0, 1e-9, .2, .5, .999999, 1].map(pieces), n(0) === n(1), dodo(NaN) === dodo(0), dodo(1, { before: pieces(.5) }).split('class=\"new').length - 1]))")
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, cwd=HERE)
        count, same, unknown, new = json.loads(r.stdout)
        whole = count[-1]
        # Only what is really over looks whole, and only what has not started looks empty.
        self.assertEqual((count[0], count[1], count[-2]), (0, 1, whole - 1))
        self.assertEqual(count, sorted(count))
        self.assertTrue(same and unknown)  # the missing pieces are drawn too, as a shadow
        self.assertEqual(new, whole - count[3])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_it_fills_from_the_eye_and_hops_three_different_times(self):
        js = ("const { PIECES, hop, HOPPING } = require('./dodo.js'); const at = Array.from({ length: 1000 }, (_, i) => hop(i / 1000 * HOPPING));"
              "const tops = at.filter((h, i) => h.air && !at[i - 1].air).map((h, i) => { let n = at.indexOf(h), top = 0; while (at[n].air) top = Math.max(top, at[n++].high); return top.toFixed(2); });"
              "console.log(JSON.stringify([PIECES[0].y < 4, PIECES.at(-1).y > 5, tops, hop(0), hop(HOPPING), hop(99)]))")
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, cwd=HERE)
        head_first, body_last, tops, *still = json.loads(r.stdout)
        self.assertTrue(head_first and body_last)
        self.assertEqual(tops, ["1.20", "1.75", "0.85"])
        self.assertEqual(still, [{"high": 0, "tall": 1, "air": False}] * 3)


class Translations(Base):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_scripts_of_each_page_load_together(self):
        """They share the same names: a repeated one leaves the page empty."""
        here = os.path.dirname(os.path.abspath(__file__))
        for scripts in (("page.js", "mine.js"), ("adopt.js",)):
            with self.subTest(scripts), tempfile.TemporaryDirectory() as d:
                with open(d + "/all.js", "w", encoding="utf-8") as out:
                    for name in ("language.js", "dodo.js", *scripts):
                        with open(f"{here}/{name}", encoding="utf-8") as f:
                            out.write(f.read() + "\n")
                r = subprocess.run(["node", "--check", d + "/all.js"], capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)

    def source_text(self, name):
        with open(f"{HERE}/{name}", encoding="utf-8") as f:
            return f.read()

    def html_phrases(self, name):
        found = set()

        class Reader(html.parser.HTMLParser):
            silent = False

            def handle_starttag(self, tag, attrs):
                self.silent = tag in ("style", "script") or (tag == "option" and dict(attrs).get("value") in LANGUAGES)
                found.update(v for k, v in attrs if k in ("aria-label", "placeholder"))

            def handle_data(self, d):
                if not self.silent:
                    found.add(d.strip())
        Reader().feed(self.source_text(name))
        return {f for f in found if re.search("[a-z]", f) and f != "Lastcopy"}

    def server_phrases(self):
        """Those that reach the page or the phone, read from the code."""
        def texts(node):
            if isinstance(node, ast.JoinedStr):
                n = iter(range(9))
                return ["".join(p.value if isinstance(p, ast.Constant) else "{%d}" % next(n) for p in node.values)]
            if isinstance(node, ast.Constant):
                return [node.value] if isinstance(node.value, str) else []
            if isinstance(node, ast.IfExp):
                return texts(node.body) + texts(node.orelse)
            return []
        found = set()
        for name, functions in (("sources.py", None), ("brain.py", None), ("config.py", None), ("prepare.py", None), ("account.py", None), ("lastcopy.py", None)):
            for f in ast.walk(ast.parse(self.source_text(name))):
                if not isinstance(f, ast.FunctionDef) or (functions and f.name not in functions):
                    continue
                for n in ast.walk(f):
                    if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("ConfigError", "ValueError", "_once", "_alert", "say"):
                        found.update(texts(n.args[0 if getattr(n.func, "id", "") == "say" else -1]))
                    elif isinstance(n, (ast.Return, ast.Assign)) and n.value and f.name in ("command", "change_sources", "save_settings"):
                        found.update(texts(n.value))
        # The groups of the sites: (name, title, description). Titles that come from the site are variables, not text.
        for n in ast.walk(ast.parse(self.source_text("sites.py"))):
            if isinstance(n, ast.Tuple) and len(n.elts) == 3 and isinstance(n.elts[2], ast.Constant) and " " in str(n.elts[2].value):
                found.update(texts(n.elts[1]) + texts(n.elts[2]))
        return {f for f in found if len(f) > 4}

    def test_no_sentence_without_translation(self):
        used_phrases = {k for f in ("page.js", "adopt.js") for k in js_phrases(self.source_text(f))}
        used_phrases |= self.html_phrases("page.html") | self.html_phrases("adopt.html") | self.server_phrases()
        used_phrases |= {a["name"] for a in TOPICS} | set(CONF.names.values())
        self.assertGreater(len(used_phrases), 300)  # if it finds none, it is the test that is broken
        self.assertEqual(sorted(used_phrases - set(PHRASES)), [])

    def test_every_translation_keeps_values_and_forms(self):
        for k, v in PHRASES.items():
            with self.subTest(k):
                self.assertEqual(len(v), len(LANGUAGES) - 1)
                self.assertTrue(all(x.strip() for x in v))
                if "|" in k:
                    self.assertEqual([x.count("|") for x in v], [1, 0, 2])
                for x in v:
                    self.assertEqual(sorted(re.findall(r"\{\d\}", x)), sorted(re.findall(r"\{\d\}", k)))

    def test_alerts_in_the_chosen_language(self):
        self.assertEqual(self.brain.sources.preferences()["language"], "en")
        self.brain.sources.save_preferences({"language": "ru"})
        self.brain._once("probe", True, "Lastcopy: there is a choice to look at")
        self.brain.send_alerts()
        self.assertEqual(self.alerts[-1], "Lastcopy: нужно ваше решение")
        self.brain.sources.reset_preferences()
        self.assertEqual(self.brain.sources.preferences()["language"], "ru")
        with self.assertRaises(ConfigError):
            self.brain.sources.save_preferences({"language": "xx"})

    def test_terminal_in_italian_or_english(self):
        fault = "lastcopy.conf, [home]: ports go from 1024 to 65535. Correct it, then run install.sh again or restart the container"
        italian = "lastcopy.conf, [home]: le porte vanno da 1024 a 65535. Correggi, poi rilancia install.sh o riavvia il contenitore"
        for environment, expected in (({"LANG": "it_IT.UTF-8"}, italian), ({"LANG": "it_IT.UTF-8", "LC_ALL": "C"}, fault), ({"LANG": "en_GB.UTF-8"}, fault), ({}, fault)):
            with self.subTest(environment), unittest.mock.patch.dict(os.environ, environment, clear=True):
                self.assertEqual(languages.error(fault), expected)
        with unittest.mock.patch.dict(os.environ, {"LANG": "it_IT.UTF-8"}, clear=True):
            self.assertEqual(languages.error("lastcopy.conf: night_from is missing or not valid"), "lastcopy.conf: night_from manca o non è valido")
            self.assertEqual(languages.error("never seen"), "never seen")
        # In the scripts every message has both languages: say "English" "Italian"
        for name in ("install.sh", "update.sh", "uninstall.sh"):
            for m in re.finditer(r'\bsay ("[^"]*")(.?)', self.source_text(name)):
                self.assertEqual(m[2], " ", f"{name}: {m[1]}")

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_plurals_and_server_sentences(self):
        def probe(language, js):
            fake = ("Object.defineProperty(globalThis,'navigator',{value:{languages:['%s-XX']},configurable:true});"
                    "globalThis.localStorage={getItem:()=>null};" % language)
            code = fake + "const PHRASES=" + json.dumps(PHRASES) + ";" + self.source_text("language.js").replace("\ntranslatePage();", "") + f";console.log({js})"
            return subprocess.run(["node", "-"], input=code, capture_output=True, text=True, check=True).stdout.strip()
        days = "[1,2,5,21].map(n=>pl(n,'day','days')).join()"
        self.assertEqual(probe("it", days), "1 giorno,2 giorni,5 giorni,21 giorni")
        self.assertEqual(probe("en", days), "1 day,2 days,5 days,21 days")
        self.assertEqual(probe("ru", days), "1 день,2 дня,5 дней,21 день")
        self.assertEqual(probe("zh", days), "1 天,2 天,5 天,21 天")
        self.assertEqual(probe("de", "language"), "en")
        self.assertEqual(probe("it", "translateServer('Not saved: enter a whole number between 3 and 50')"), "Non salvato: scrivi un numero intero tra 3 e 50")
        self.assertEqual(probe("it", "translateServer(\"Not saved: Lastcopy's space must be a whole number of GB, greater than zero\")"),
                         "Non salvato: lo spazio di Lastcopy deve essere un numero intero di GB, maggiore di zero")
        source = json.dumps({"name": "Chess games, antichess", "title": "A title from the site", "description": None})
        self.assertEqual(json.loads(probe("it", f"JSON.stringify(translated({source}))")),
                         {"name": "Partite di scacchi, antichess", "title": "A title from the site", "description": None})
        self.assertEqual(probe("it", "translateServer('sentence never seen')"), "sentence never seen")


class ByChance(Base):
    """Many identical Lastcopy installations must not all do the same thing at the same time."""

    def several(self, n, **conf):
        born = [self.new(FakeEngine(), replace(CONF, **conf)) for _ in range(n)]
        for brain in born:
            del brain.chance  # the real one comes back
        return born

    def test_chance_stays_the_same_but_differs_in_every_installation(self):
        a, b = self.several(2)
        self.assertEqual(a.chance("x"), a.chance("x"))
        self.assertNotEqual(a.chance("x"), b.chance("x"))
        reborn = Brain(a.store, a.engine, a._alert, a._space, a.defaults)  # after a restart
        self.assertEqual(a.chance("x"), reborn.chance("x"))
        self.assertTrue(all(0 <= a.chance(i) < 1 for i in range(1000)))

    def test_a_mix_differs_in_every_installation(self):
        hand = {f"h{i}": {"from": "academic/x", "topics": ["health"], "by": "Ann", "why": ["a"]} for i in range(10)}
        cited = {f"c{i}": [100, "10.1/a"] for i in range(10)}
        tick = [up(k, 3, 1, collection="academic/x") for k in hand] + [up(k, 3, 1) for k in cited] + [up(f"r{i}", 1, 1) for i in range(10)]
        with unittest.mock.patch.dict("sources.CURATED", hand, clear=True), unittest.mock.patch.dict("sources.CITATIONS", cited, clear=True):
            starts, taken = set(), set()
            for brain in self.several(20):
                brain.sources.save_preferences({"priority": "mix"})
                for i in range(5):
                    brain.reading_done(T0 + i * 6 * HOUR, tick, [], ("sciop", "academic/x"))
                first = [s["hash"] for s in sorted(brain.store.choices("proposed"), key=lambda s: s["position"])]
                self.assertEqual(len(first), len(set(first)))
                self.assertEqual({h[0] for h in first[:3]}, {"h", "c", "r"}, first)  # a little of each
                starts.add(first[0][0])
                taken.add(frozenset(first[:6]))
        self.assertEqual(len(starts), 3)
        self.assertGreater(len(taken), 15)

    def test_they_choose_different_archives_but_single_copies_first(self):
        tick = [up(f"u{i}", 1, 40, waiting=i % 5) for i in range(20)] + [up(f"d{i}", 2, 1, waiting=90) for i in range(5)]
        taken = []
        for brain in self.several(20):
            self.readings(*[tick] * 5, brain=brain)
            chosen = [s["hash"] for s in sorted(brain.store.choices("proposed"), key=lambda s: s["position"])]
            self.assertTrue(all(h[0] == "u" for h in chosen[:5]), chosen)
            taken += chosen[:5]
        self.assertGreater(len(set(taken)), 14)  # without chance they would always be the same 5

    def test_the_most_awaited_comes_first_more_often(self):
        items = [up("lots", 1, waiting=9), up("little", 1, waiting=0)]
        firsts = [rank(items, "rare", brain.chance)[0]["hash"] for brain in self.several(200)]
        self.assertTrue(150 < firsts.count("lots") < 200, firsts.count("lots"))  # 182 on average

    def test_they_do_not_all_release_together(self):
        born = self.several(20, automatic=True)
        for brain in born:
            self.readings(*[[up("a", 1)]] * 5, brain=brain)
            brain.command("approve", "a", T0 + 24 * HOUR)
            brain.tick(T0 + 24 * HOUR)
            brain.engine.inside["a"]["missing"] = 0
        minimum, before, together = 20, 20, 0
        for i in range(5, 5 + 60 * 4):
            now, remaining = T0 + i * 6 * HOUR, sum("a" in brain.engine.inside for brain in born)
            minimum, together, before = min(minimum, remaining), max(together, before - remaining), remaining
            for brain in born:
                brain.engine.seen = [remaining, remaining]
                brain.reading_done(now, [up("a", remaining)], [])
                brain.tick(now)
        self.assertLess(minimum, 20)   # some make room
        self.assertGreaterEqual(minimum, 4)
        self.assertLess(together, 8)   # without chance all 20 leave at the same tick

    def test_readings_shift_and_failures_wait_longer_and_longer(self):
        upcoming = {round(brain.next_reading() - T0) for brain in self.several(10) if self.readings([], brain=brain)}
        self.assertGreater(len(upcoming), 5)
        self.assertTrue(all(6 * HOUR <= p < 6.5 * HOUR for p in upcoming))
        expected = []
        for _ in range(5):
            self.brain.reading_failed(T0, "down")
            expected.append((float(self.brain.store.note("retry:sciop")) - T0) / HOUR)
        self.assertEqual(expected, [0.5, 1, 2, 3, 3])
        self.brain.site_answered("sciop")
        self.brain.reading_failed(T0, "down")
        self.assertEqual(float(self.brain.store.note("retry:sciop")) - T0, 0.5 * HOUR)


class FromOutside(Base):
    def setUp(self):
        super().setUp()
        self.m.vpn = ""

    def test_with_vpn_it_starts_off(self):
        is_on = lambda: state.build(self.brain, T0)["preferences"]["check_port"]
        self.assertTrue(is_on())
        self.m.vpn = "wg-vpn"
        self.assertEqual((is_on(), self.port(T0), getattr(self.m, "checks", 0)), (False, None, 0))
        self.brain.sources.save_preferences({"check_port": "yes"})
        self.assertEqual((is_on(), self.port(T0)["ipv6"], self.m.checks), (True, True, 1))
        self.brain.sources.save_preferences({"check_port": "no"})
        self.assertIsNone(self.port(T0 + DAY))

    def port(self, now):
        self.brain.check_port(now)
        return state.build(self.brain, now)["from_outside"]

    def test_twice_a_day_and_sooner_if_unknown(self):
        self.assertIsNone(state.build(self.brain, T0)["from_outside"])
        self.assertEqual({k: v for k, v in self.port(T0).items() if k != "when"}, self.m.from_outside)
        self.port(T0 + 11 * HOUR)
        self.assertEqual(self.m.checks, 1)
        self.m.from_outside = {"port": 51414, "ipv4": None, "ipv6": None}
        self.port(T0 + 12 * HOUR)
        self.port(T0 + 13 * HOUR)
        self.assertEqual(self.m.checks, 3)

    def test_engine_off_or_paused(self):
        self.m.reachable = lambda: (_ for _ in ()).throw(EngineError("down"))
        self.assertIsNone(self.port(T0))
        self.brain.engine = NoVPN()
        self.assertIsNone(self.port(T0 + DAY))


class Names(Base):
    def test_readable(self):
        for file, parts, expected in (
                ("fu_jennings_ver01", ["fu-jennings-ver01"], "Jennings"), ("az_darkruby_ver02-PROPER", [], "Darkruby"),
                ("ex1906", None, "EX1906"), ("treesearch_pdfs", [], "Treesearch pdfs"), ("x", [None], "X"),
                ("visibleproofs", ["forensic-views-of-the-body"], "Forensic views of the body")):
            with self.subTest(file):
                self.assertEqual(sciop.label(file, parts), expected)

    def test_only_v2_is_left_out(self):
        """Transmission cannot open it: proposing it would lead to a download that never starts."""
        def upload(**codes):
            return {"dataset": COLL, "is_approved": True, "torrent": {"total_size": 5, "file_name": "x.torrent", **codes}}
        self.assertIsNone(sciop.normalize(upload(v1_infohash=None, v2_infohash="b" * 64)))
        self.assertEqual(sciop.normalize(upload(v1_infohash="a" * 40, v2_infohash="b" * 64))["hash"], "a" * 40)

    def test_on_the_page(self):
        now = self.readings([up("a", 1, label="Jennings"), up("b", 1)])
        entries = {v["id"]: (v["name"], v["file"], v["collection"]) for v in state.build(self.brain, now)["candidates"]}
        self.assertEqual(entries, {"a": ("Jennings", "name-a", "Historic newspapers"),
                                   "b": ("name-b", "name-b", "Historic newspapers")})


class Settings(Base):
    def test_defaults(self):
        self.assertEqual((CONF.max_total, CONF.min_free, CONF.max_per_torrent),
                         (200 * GB, 50 * GB, 80 * GB))

    def test_impossible_values(self):
        bad = [values(0), values(-5), values("1e3"), values("nan"), values("12.5"), values(""), values("٢٠٠"),
               values("9" * 50), values(951), values(free=9), values(free=900), values(50, torrent=51), {}]
        for v in bad:
            with self.subTest(v):
                self.assertRaises(ConfigError, self.brain.save_settings, v, T0)
        self.assertEqual((self.brain.conf, self.brain.store.note("settings")), (CONF, None))

    def test_they_survive_a_restart_and_can_be_reset(self):
        with tempfile.TemporaryDirectory() as d:
            def start():
                a = Store(d + "/x.db")
                self.addCleanup(a.db.close)
                return Brain(a, self.m, lambda t: True, lambda: (self.free, 1000 * GB), CONF)
            start().save_settings(values(120, 60, 40), T0)
            brain = start()
            brain.defaults = CONF  # reading lastcopy.conf again does not delete the user's choices
            self.assertEqual((brain.conf.max_total, brain.conf.min_free, brain.conf.max_per_torrent),
                             (120 * GB, 60 * GB, 40 * GB))
            brain.save_settings(None, T0)
            self.assertEqual(start().conf, CONF)

    def test_store_of_an_earlier_version(self):
        """Until 0.5.0 the collections had two more columns."""
        with tempfile.TemporaryDirectory() as d:
            a = Store(d + "/x.db")
            a.write("DROP TABLE collections")
            a.write("CREATE TABLE collections(slug TEXT PRIMARY KEY, title TEXT, threat TEXT, source_online INTEGER, description TEXT, tags TEXT)")
            a.save_reading(T0, [up("a", 1)], [{"slug": COLL, "title": "Old"}])
            a.db.close()
            b = Store(d + "/x.db")
            b.save_reading(T0 + 1, [up("a", 1)], [{"slug": COLL, "title": "New", "tags": "x"}])
            self.assertEqual((b.last_reading()["ts"], b.current()[0]["title"]), (T0 + 1, "New"))
            b.db.close()

    def test_two_reads_at_once_do_not_wait_for_each_other_forever(self):
        """In a process of its own: when they get stuck, its threads cannot be stopped."""
        code = ("import threading\nfrom test_lastcopy import *\na = Store(':memory:')\n"
                "a.save_reading(T0, [up(f'h{i}', 1) for i in range(300)], [])\n"
                "a.write(\"INSERT INTO choices(hash,state) SELECT hash,'kept' FROM torrent\")\n"
                "work = [threading.Thread(target=lambda f=f: [f() for _ in range(150)], daemon=True)"
                " for f in (a.current, lambda: a.choices('kept')) * 3]\n"
                "[t.start() for t in work]\n[t.join() for t in work]\n")
        subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.abspath(__file__)), timeout=30, check=True)

    def test_they_apply_at_once_even_with_old_data(self):
        for later in (0, 3 * DAY):
            with self.subTest(later):
                self.brain = self.new(self.m)
                now = self.readings(*[[up("a", 1, 70), up("b", 1, 30)]] * 5)
                self.assertEqual(self.chosen(), ["b", "a"])
                self.brain.save_settings(values(torrent=40), now + later)
                self.assertEqual(self.chosen(), ["b"])

    def test_before_24_hours_the_page_has_provisional_ones(self):
        now = self.readings([up("a", 1, 70), up("b", 1, 30), up("large", 1, 300), up("several", 4), up("zero", 0)])
        s = state.build(self.brain, now)
        self.assertEqual(([c["id"] for c in s["candidates"]], s["provisional"], s["suggested"], s["watched"]),
                         (["b", "a", "large"], True, [], 5))
        self.assertEqual(self.chosen(), [])
        now = self.readings(*[[up("a", 1, 70)]] * 5)
        self.assertFalse(state.build(self.brain, now)["provisional"])

    def keep_three(self):
        tick = [up("a", 1, 50), up("b", 2, 50), up("c", 3, 50)]
        now = self.readings(*[tick] * 5)
        for h in "abc":
            self.brain.command("approve", h, now)
        self.brain.tick(now)
        self.assertEqual(sorted(self.m.inside), ["a", "b", "c"])
        return now

    def test_lowering_deletes_nothing_and_waits_for_the_ok(self):
        for auto in (False, True):
            with self.subTest(automatic=auto):
                self.m = FakeEngine()
                self.brain = self.new(self.m, replace(CONF, automatic=auto))
                now, less = self.keep_three(), values(60, torrent=50)
                for t in self.m.inside.values():
                    t["missing"] = 0
                self.brain.tick(now)
                self.assertEqual([s["hash"] for s in self.brain.to_release(now, replace(self.brain.conf, max_total=60 * GB))], ["c", "b"])
                self.assertIn("waiting for your OK", self.brain.save_settings(less, now))
                for i in range(1, 600):
                    self.brain.tick(now + i * 300)
                self.assertEqual(self.m.removed, [])
                now += 600 * 300
                self.assertEqual(self.brain.command("release", "a", now), "choice not found or already changed")
                self.assertEqual(self.brain.command("release", "c", now), "It was let go")
                self.assertIn("one a day", self.brain.command("release", "b", now))
                self.brain.tick(now + 300)
                self.assertEqual(self.m.removed, ["c"])
                self.brain.tick(now + DAY + 300)
                self.assertEqual((self.m.removed, self.chosen("kept")), (["c", "b"], ["a"]))

    def test_does_not_propose_releasing_more_than_needed(self):
        now = self.readings(*[[up("small", 3, 5), up("large", 2, 70), up("a", 1, 60)]] * 5)
        for h in ("small", "large", "a"):
            self.brain.command("approve", h, now)
        self.brain.tick(now)
        self.assertEqual([s["hash"] for s in self.brain.to_release(now, replace(self.brain.conf, max_total=80 * GB))], ["large"])

    def test_raising_withdraws_the_ok(self):
        now = self.keep_three()
        self.m.up = False
        self.brain.save_settings(values(110), now)
        self.assertIn("Noted", self.brain.command("release", "c", now))
        self.brain.save_settings(None, now)
        self.m.up = True
        self.brain.tick(now + 300)
        self.assertEqual((self.m.removed, [s["release_ok"] for s in self.brain.store.choices("kept")]), ([], [0, 0, 0]))


class Page(Base):
    def setUp(self):
        super().setUp()
        self.brain = self.new(NoVPN())
        self.readings(*[[up("a", 1, name="<script>x</script>")]] * 5)
        self.s = create_server(("127.0.0.1", 0), self.brain, "right", ["127.0.0.0/8"])
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.host = f"127.0.0.1:{self.s.server_port}"

    def request(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=5)
        c.request(method, path, body, headers)
        r = c.getresponse()
        text = r.read().decode()
        c.close()
        return r.status, text

    def command(self, password="right", origin=None, **d):
        return self.request("POST", "/command", urllib.parse.urlencode(d), Origin=origin or "http://" + self.host,
                            Authorization="Basic " + base64.b64encode(b"x:" + password.encode()).decode())

    def test_page_files(self):
        for path in ("/", "/command", "/page.js", "/dodo.js", "/icon.svg", "/state.json"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        self.assertNotIn("<script>", self.request("GET", "/")[1])  # the CSP forbids scripts written in the page
        self.assertEqual(json.loads(self.request("GET", "/state.json")[1])["vpn"], "not chosen yet")
        for path in ("/../lastcopy.db", "/web.py", "/page.html", "/lastcopy.conf", "/%2e%2e/secrets.conf"):
            self.assertEqual(self.request("GET", path)[0], 404, path)
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=5)
        c.request("GET", "/font.woff2")
        response = c.getresponse()
        self.assertEqual((response.status, response.read(4)), (200, b"wOF2"))
        c.close()

    def test_every_page_file_is_installed(self):
        """install.sh and .dockerignore repeat the list: a file missing there leaves the page half drawn."""
        with open(os.path.join(HERE, "install.sh"), encoding="utf-8") as f:
            installed = f.read().split("install -m 755 uninstall.sh")[0].split()
        with open(os.path.join(HERE, ".dockerignore"), encoding="utf-8") as f:
            kept = [r[1:] for r in f.read().split() if r.startswith("!")]
        for name, _ in FILES.values():
            self.assertIn(name, installed)
            self.assertTrue(any(fnmatch.fnmatch(name, k) for k in kept), name)

    def test_several_choices_together(self):
        self.readings(*[[up("a", 1), up("b", 1), up("c", 1)]] * 5, start=T0 + 2 * DAY)
        self.assertTrue(json.loads(self.command(action="approve", id="a b")[1])["ok"])
        self.assertEqual((sorted(self.chosen("approved")), self.chosen()), (["a", "b"], ["c"]))
        self.command(action="undo", id="a b")
        self.assertEqual((self.chosen("approved"), sorted(self.chosen())), ([], ["a", "b", "c"]))
        self.assertFalse(json.loads(self.command(action="approve", id="mai-visto")[1])["ok"])

    def test_protected_commands(self):
        self.assertEqual(self.command("wrong", action="approve", id="a")[0], 401)
        self.assertEqual(self.command(origin="http://bad", action="approve", id="a")[0], 403)
        self.assertEqual(self.request("GET", "/", Host="bad")[0], 403)
        self.assertEqual(self.chosen(), ["a"])

    def test_approve_shows_it_queued(self):
        code, text = self.command(action="approve", id="a")
        self.assertEqual(code, 200)
        r = json.loads(text)
        self.assertEqual((r["ok"], r["message"]), (True, "Approved: it starts when downloads are on"))
        self.assertEqual(r["state"]["waiting"][0]["state"], "starts when downloading is on")
        self.assertEqual(self.chosen("approved"), ["a"])

    def test_save_from_the_page(self):
        v = {**values(150, 60, 70), "action": "save"}
        self.assertEqual(self.command("wrong", **v)[0], 401)
        self.assertEqual(self.command(origin="http://bad", **v)[0], 403)
        self.assertEqual(self.brain.conf, CONF)
        code, text = self.command(**v)
        self.assertEqual((code, self.brain.conf.max_total), (200, 150 * GB))
        self.assertTrue(json.loads(text)["state"]["settings"]["changed"])
        code, text = self.command(action="save", **values(99999))
        self.assertEqual((code, self.brain.conf.max_total), (400, 150 * GB))
        self.assertIn("Not saved", text)
        self.assertEqual((self.command(action="reset")[0], self.brain.conf), (200, CONF))

    def test_the_vpn_cannot_be_changed_from_here(self):
        self.command(action="save", vpn="active", configured="1", automatic="1", mode="automatic", **values())
        s = json.loads(self.request("GET", "/state.json")[1])
        self.assertEqual((s["vpn"], s["mode"], type(self.brain.engine)), ("not chosen yet", "propose", NoVPN))
        self.command(action="approve", id="a")
        self.assertEqual((self.chosen("approved"), self.chosen("kept")), (["a"], []))

    def test_outside_home(self):
        s = create_server(("127.0.0.1", 0), self.brain, "x", ["192.168.1.0/24"])
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=5)
        c.request("GET", "/")
        self.assertEqual(c.getresponse().status, 403)
        c.close()


    # ---------- what is inside an archive ----------
    V1 = b"d4:infod5:filesld6:lengthi5e4:pathl1:a5:x.pdfeed6:lengthi9e4:pathl5:y.csveed6:lengthi70e4:pathl4:.pad2:70eee4:name1:nee"
    V2 = b"d4:infod9:file treed1:ad5:x.pdfd0:d6:lengthi5eeee5:y.csvd0:d6:lengthi9eeee4:name1:nee"

    def ask(self, h="a"):
        code, text = self.request("GET", f"/contents.json?id={h}")
        self.assertEqual(code, 200)
        return json.loads(text)

    def test_v1_and_v2_say_the_same(self):
        for data in (self.V1, self.V2):
            self.assertEqual(contents.summary(contents.files(data)),
                             {"files": 2, "kinds": [("PDF", 1), ("CSV", 1)], "others": 0, "biggest": [("y.csv", 9), ("a/x.pdf", 5)]})
        self.assertEqual(list(contents.files(b"d4:infod6:lengthi5e4:name5:x.isoee")), [("x.iso", 5)])

    def test_broken_files_are_refused(self):
        for data in (b"", b"d", b"d4:info", b"d4:infodee", b"d4:infoi1ee", b"d9:info", b"l" * 100_000, b"d4:infod5:filesli1eeee",
                     b"d4:infod4:name99:xee", b"d1:xi1ee"):
            with self.subTest(data[:20]), self.assertRaises(ValueError):
                list(contents.files(data))

    def test_asked_once_and_only_for_known_archives(self):
        asked = []
        self.brain.fetch = lambda t: asked.append(t["hash"]) or self.V1
        self.assertEqual(self.ask()["files"], 2)
        self.assertEqual(self.ask()["biggest"], [["y.csv", 9], ["a/x.pdf", 5]])
        self.assertEqual((self.ask("never-seen"), self.ask(""), asked), ({}, {}, ["a"]))

    def test_unknown_now_is_asked_again(self):
        def fails(t):
            raise OSError("site down")
        for answer in (fails, lambda t: "magnet:?xt=x", lambda t: b"d4:info"):
            self.brain.fetch = answer
            self.assertEqual(self.ask(), {})
        self.brain.fetch = lambda t: self.V2
        self.assertEqual(self.ask()["files"], 2)

    def test_what_is_kept_is_read_from_the_disk(self):
        brain = self.new(self.m)
        now = self.readings(*[[up("a", 1)]] * 5, brain=brain)
        brain.command("approve", "a", now)
        brain.tick(now)
        brain.fetch = lambda t: self.fail("the site must not be asked")
        self.m.files = lambda h: [("one.zip", 7)]
        self.assertEqual(brain.contents("a")["biggest"], [("one.zip", 7)])


class Installation(unittest.TestCase):
    """What install.sh derives from [home]."""
    NEARBY = {"address": "10.0.0.7", "network": "10.0.0.0/24"}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        self.conf = self.d + "/lastcopy.conf"
        shutil.copy(f"{HERE}/lastcopy.conf", self.conf)

    def write(self, text):
        with open(self.conf, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(f"{self.d}/{name}", encoding="utf-8") as f:
            return f.read()

    def home(self, **changes):
        v = {"port": 8100, "disk": "/srv/storage", "torrent_port": 51414, **self.NEARBY, **changes}
        self.write("[home]\n" + "".join(f"{k} = {x}\n" for k, x in v.items()))
        return read_home(self.conf)

    def test_new_secrets_are_valid_and_never_the_same(self):
        found = []
        for _ in range(2):
            self.write(prepare.new_secrets())
            found.append(read_secrets(self.conf))
        self.assertNotEqual(found[0]["password"], found[1]["password"])
        self.assertNotEqual(found[0]["ntfy_channel"], found[1]["ntfy_channel"])
        self.assertGreaterEqual(len(found[0]["password"]), 16)

    def test_compose_mounts_the_disk_where_the_settings_look_for_it(self):
        with open(f"{HERE}/compose.yaml", encoding="utf-8") as f:
            target = re.search(r"target: (\S+)", f.read())[1]
        prepare.complete(self.conf, lambda: self.NEARBY)
        self.assertEqual(target, read_home(self.conf).disk)

    def test_fills_only_the_empty_ones(self):
        self.assertRaises(ConfigError, read_home, self.conf)  # just downloaded: nobody's addresses
        prepare.complete(self.conf, lambda: self.NEARBY)
        c = read_home(self.conf)
        self.assertEqual((c.address, c.network, c.port, c.folder), ("10.0.0.7", "10.0.0.0/24", 8100, "/srv/storage/lastcopy"))
        before = self.read("lastcopy.conf")
        prepare.complete(self.conf, lambda: self.fail("it is already complete"))
        self.assertEqual(self.read("lastcopy.conf"), before)
        self.assertEqual(read_conf(self.conf), replace(CONF, updates=True))

    def test_an_old_config_receives_home_and_keeps_the_rest(self):
        oldest = "# mine\n[collections]\napprovate =\n    one\n    # note\n[space]\nmax_total = 7\n"
        self.write(oldest)
        os.chmod(self.conf, 0o640)
        prepare.complete(self.conf, lambda: self.NEARBY)
        self.assertEqual(read_home(self.conf).address, "10.0.0.7")
        self.assertTrue(self.read("lastcopy.conf").endswith(oldest))
        self.assertEqual(os.stat(self.conf).st_mode & 0o777, 0o640)

    def test_impossible_values(self):
        for wrong in ({"address": "192.168.1.5"}, {"address": "home"}, {"network": "10.0.0.7/24"}, {"port": 80}, {"port": "8100;reboot"},
                      {"disk": "/"}, {"disk": "srv"}, {"disk": "/srv/$(reboot)"}, {"disk": "/srv/../etc"}, {"disk": "/srv/mio disk"},
                      {"disk": "/home/pi/disk"}, {"torrent_port": 70000}, {"vpn": "wg-vpn"}, {"vpn": "lo", "vpn_dns": "10.1.1.1"},
                      {"vpn": "wg vpn", "vpn_dns": "10.1.1.1"}, {"vpn": "wg-vpn", "vpn_dns": "home"},
                      {"readings_vpn_only": "yes"}, {"vpn": "wg-vpn", "vpn_dns": "10.1.1.1", "readings_vpn_only": "maybe"}):
            with self.subTest(wrong):
                self.assertRaises(ConfigError, self.home, **wrong)

    def test_generates_the_services(self):
        home = self.home(disk="/mnt/usb-1", torrent_port=50000)
        prepare.generate(home, self.d)
        everything = {n: self.read(n) for n in prepare.TEMPLATES}
        for name, text in everything.items():
            self.assertNotIn("@", text, name)
            self.assertNotIn("/srv/storage", text, name)
        self.assertIn("ReadWritePaths=/mnt/usb-1/lastcopy\n", everything["lastcopy-download.service"])
        self.assertIn("mnt-usb\\x2d1.mount", everything["lastcopy.service"])
        s = json.loads(everything["transmission.json"])
        self.assertEqual((s["peer-port"], s["download-dir"]), (50000, "/mnt/usb-1/lastcopy"))

    def test_vpn(self):
        self.assertEqual(self.home().vpn, "")  # optional, even in a file that does not mention it
        prepare.generate_vpn(self.home(vpn="wg-vpn", vpn_dns="10.1.1.1"), self.d, 997)
        self.assertEqual(self.read("resolv.conf"), "nameserver 10.1.1.1\n")
        text = self.read("vpn.conf")
        self.assertIn("RestrictNetworkInterfaces=wg-vpn\n", text)
        self.assertIn("After=wg-quick@wg-vpn.service\n", text)
        self.assertEqual(text.count("uidrange 997-997 "), 4)
        self.assertNotIn("readings.conf", os.listdir(self.d))
        prepare.generate_vpn(self.home(vpn="wg-vpn", vpn_dns="10.1.1.1", readings_vpn_only="yes"), self.d, 997)
        self.assertEqual(self.read("readings.conf").count("uidrange 997-997 unreachable"), 2)

    def test_transmission_already_installed_changes_only_if_needed(self):
        home = self.home()
        for port, folder in (("peer-port", "download-dir"), ("peer_port", "download_dir")):  # 4.1 changes the names
            s = {port: 51414, folder: "/srv/storage/lastcopy", "mine": 1}
            self.assertIsNone(prepare.update_transmission(s, home))
            self.assertEqual(prepare.update_transmission({**s, port: 1}, home), s)

    def test_no_home_address_in_the_code(self):
        for name in os.listdir(HERE):
            if name.endswith((".py", ".sh", ".service", ".json", ".conf")) and name != "test_lastcopy.py":
                with open(f"{HERE}/{name}", encoding="utf-8") as f:
                    self.assertNotIn("192.168.", f.read(), name)


if __name__ == "__main__":
    unittest.main()
