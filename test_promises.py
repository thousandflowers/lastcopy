"""Approving thousands together, one collection missing, how many archives leave in a day, and what is seen without the password."""
import base64
import http.client
import json
import os
import re
import shutil
import subprocess
import threading
import unittest
import urllib.parse
from dataclasses import replace
from types import SimpleNamespace

import lastcopy
import state
from academic import AcademicError, Gone
from brain import DAY, HOUR
from test_lastcopy import CONF, HERE, T0, Base, up
from test_network import refusal
from web import MAX_BODY, create_server

NASA, NOAA, FMRI = "academic/nasa-datasets", "academic/noaa-datasets", "academic/fmri"


class WithPage(Base):
    def setUp(self):
        super().setUp()
        s = create_server(("127.0.0.1", 0), self.brain, "right", ["127.0.0.0/8"])
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.port = s.server_port

    def ask(self, path, password=None, **command):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Authorization": "Basic " + base64.b64encode(b"x:" + password.encode()).decode()} if password else {}
        if command:
            c.request("POST", path, urllib.parse.urlencode(command), {**headers, "Origin": f"http://127.0.0.1:{self.port}"})
        else:
            c.request("GET", path, headers=headers)
        r = c.getresponse()
        text = r.read().decode()
        c.close()
        return SimpleNamespace(code=r.status, text=text, json=json.loads(text) if text[:1] in "{[" else None, asks=r.headers["WWW-Authenticate"])


@unittest.skipUnless(shutil.which("node"), "needs node")
class ApproveAll(WithPage):
    IDS = [f"{i:040x}" for i in range(2000)]

    def page(self, action="approve", answer="({status:200,json:async()=>({ok:true,message:'Approved',state:{n}})})"):
        """What page.js sends for 2000 archives, and what it says. answer: a JS expression, n is the number of the request."""
        with open(os.path.join(HERE, "page.js"), encoding="utf-8") as f:
            code = f.read()
        found = re.search(r"^let queue = .*?;$", code, re.M)[0] + re.search(r"^/\* One command at a time\..*?^function decide\(.*?\}$", code, re.S | re.M)[0]
        js = ("const T=(p,...v)=>p.reduce((a,x,i)=>a+v[i-1]+x),said=[],bodies=[],taken=[];let S={suggested:[],waiting:[],rejected:[]},refreshed=0;"
              "const say=x=>said.push(x),translateServer=x=>x,draw=()=>0,loadSources=()=>0,accept=s=>taken.push(s.n),refresh=async()=>{refreshed++};"
              f"globalThis.fetch=async(u,o)=>{{const n=bodies.push(String(o.body))-1;return {answer}}};{found}"
              f"decide('{action}',{json.dumps(self.IDS)});queue.then(()=>console.log(JSON.stringify({{said,bodies,taken,refreshed}})));")
        out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=True).stdout
        return SimpleNamespace(**json.loads(out))

    def test_two_thousand_at_once(self):
        p = self.page()
        self.assertLessEqual(max(map(len, p.bodies)), MAX_BODY)
        self.assertEqual([i for b in p.bodies for i in dict(urllib.parse.parse_qsl(b))["id"].split()], self.IDS)
        self.assertEqual((p.said, len(p.taken)), ([], 1))
        self.readings(*[[up(i, 1, 0.05) for i in self.IDS]] * 5)
        self.assertEqual(len(self.chosen()), 2000)
        for b in p.bodies:
            self.assertEqual(self.ask("/command", "right", **dict(urllib.parse.parse_qsl(b))).code, 200)
        self.assertEqual(len(self.chosen("approved")), 2000)

    def test_a_group_that_fails_is_said_and_the_others_go_on(self):
        p = self.page(answer="n===1?Promise.reject(Error()):({status:200,json:async()=>({ok:true,message:'Approved',state:{n}})})")
        self.assertGreater(len(p.bodies), 2)
        missed = len(dict(urllib.parse.parse_qsl(p.bodies[1]))["id"].split())
        self.assertEqual(len(p.said), 1)
        self.assertIn(f"{missed} of 2000", p.said[0])
        self.assertEqual(p.refreshed, 1)  # the rows of that group come back

    def test_without_the_password_it_asks_once(self):
        p = self.page(answer="({status:401})")
        self.assertEqual(len(p.bodies), 1)
        self.assertIn("2000 of 2000", p.said[0])


class OneCollectionMissing(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, lastcopy, "DELAY", lastcopy.DELAY)
        self.addCleanup(setattr, lastcopy.sciop, "read", lastcopy.sciop.read)
        lastcopy.DELAY, lastcopy.sciop.read = 0, lambda: ([], [])
        self.bad = {}
        self.brain.sources.fetch_collection = self.collection
        self.brain.defaults = replace(CONF, approved=frozenset({NASA, NOAA, FMRI}), names={})
        self.copies = 2

    def collection(self, slug, now):
        if slug in self.bad:
            raise self.bad[slug]
        return [up(slug.partition("/")[2].partition("-")[0], self.copies, collection=slug)]

    def go(self, start, hours):
        for i in range(hours * 2 + 1):
            now = start + i * HOUR / 2
            lastcopy.read_sites(self.brain, now)
            self.brain.tick(now)
        return now

    def test_the_others_stay_and_the_page_says_which_one(self):
        for error in (AcademicError("x: error 500"), Gone("x: error 404")):
            with self.subTest(type(error).__name__):
                self.setUp()
                self.bad = {NASA: error}
                now = self.go(T0, 30)
                self.assertEqual(sorted(self.chosen()), ["fmri", "noaa"])
                said = state.build(self.brain, now)["error"]
                self.assertIn("Nasa datasets", said)
                self.assertNotIn("Noaa", said)
                self.bad = {}
                self.assertIsNone(state.build(self.brain, self.go(now, 8))["error"])

    def test_those_not_asked_after_a_refusal_are_said_too(self):
        e = AcademicError("x: error 429")
        e.__cause__ = refusal()
        self.bad = {NASA: e}
        said = state.build(self.brain, self.go(T0, 0))["error"]
        self.assertIn("Nasa datasets", said)
        self.assertIn("Noaa datasets", said)
        self.assertNotIn("Fmri", said)

    def test_a_source_turned_off_is_not_said(self):
        self.bad = {NASA: Gone("x: error 404")}
        now = self.go(T0, 0)
        self.brain.defaults = replace(CONF, approved=frozenset({NOAA, FMRI}), names={})
        self.assertIsNone(state.build(self.brain, now)["error"])

    def test_its_old_numbers_let_nothing_go(self):
        for error in (AcademicError("x: error 500"), Gone("x: error 404")):
            with self.subTest(type(error).__name__):
                self.setUp()
                self.brain.sources.save_preferences({"automatic": "yes"})
                now = self.go(T0, 30)
                self.assertEqual(sorted(self.chosen("kept")), ["fmri", "nasa", "noaa"])
                for t in self.m.inside.values():
                    t["missing"] = 0
                self.copies = 9
                now = self.go(now, 24)
                self.bad = {FMRI: error}
                self.go(now, 24 * 20)
                self.assertEqual((self.chosen("kept"), sorted(self.chosen("released"))), (["fmri"], ["nasa", "noaa"]))


class HowManyLeaveInADay(Base):
    def days(self, now, n, *uploads):
        """n days of rounds, with a reading every 6 hours. Returns {hash: when it left}."""
        left = {}
        for i in range(1, n * 24 + 1):
            if i % 6 == 0:
                self.brain.reading_done(now + i * HOUR, list(uploads), [])
            for q in range(4):
                self.brain.tick(now + i * HOUR + q * 900)
            for h in self.m.removed:
                left.setdefault(h, i * HOUR)
        return left

    def test_those_never_completed_all_together(self):
        ups = [up(h, 1) for h in "abc"]
        now = self.readings(*[ups] * 5)
        self.brain.command("approve", "a b c", now)
        left = self.days(now, 8, *ups)
        self.assertEqual(sorted(left), ["a", "b", "c"])
        self.assertEqual(len(set(left.values())), 1)
        self.assertGreaterEqual(left["a"], 7 * DAY)

    def test_the_complete_ones_still_one_a_day_and_the_others_do_not_count(self):
        ups = [up(h, 2, 2) for h in "abcd"]
        now = self.readings(*[ups] * 5)
        self.brain.command("approve", "a b c d", now)
        self.brain.tick(now)
        self.m.inside["a"]["missing"] = self.m.inside["b"]["missing"] = 0
        self.brain.tick(now)
        self.brain.save_settings({"max_total": "1", "min_free": "50", "max_per_torrent": "1"}, now)
        said = [self.brain.command("release", h, now) for h in "cdab"]
        self.assertEqual(said[:3], ["It was let go"] * 3)
        self.assertIn("one a day", said[3])

    def test_without_internet_nothing_is_given_up(self):
        ups = [up(h, 1) for h in "ab"]
        now = self.readings(*[ups] * 5)
        self.brain.command("approve", "a b", now)
        for i in range(20 * 24):  # no site answers any more
            self.brain.tick(now + i * HOUR)
        self.assertEqual(self.m.removed, [])


class WithoutThePassword(WithPage):
    PLACE = "/media/private/holiday-2019"

    def setUp(self):
        super().setUp()
        self.keep()
        self.brain.store.set_note("link:a", self.PLACE)
        self.brain.mine = SimpleNamespace(rare=list, expect=lambda i: {}, state=lambda: {
            "disks": [{"path": self.PLACE, "size": 1}],
            "search": {"path": self.PLACE, "files": 1, "unreadable": 0, "done": True, "found": [{"id": "b", "name": "B", "size": 1, "seeders": 1, "path": self.PLACE}]},
            "jobs": [{"id": "c", "name": "C", "from": self.PLACE, "step": "ok", "way": "link", "size": 1, "done": 1}]})
        self.brain.connection = SimpleNamespace(state=lambda: {"kind": "app", "doing": "", "error": "", "program": "qbittorrent",
                                                               "address": "10.0.0.9:8080", "user": "myname", "folder": self.PLACE})

    def test_only_the_names_of_the_archives(self):
        for password in (None, "wrong"):
            with self.subTest(password):
                s, m = self.ask("/state.json", password), self.ask("/mine.json", password)
                self.assertEqual((s.code, m.code), (200, 401))
                self.assertIsNone(m.asks)  # or the browser would ask for the password as soon as the page opens
                for secret in ("/media", "holiday", "myname", "10.0.0.9"):
                    self.assertNotIn(secret, s.text + m.text)
                self.assertEqual([k["id"] for k in s.json["kept"]], ["a"])
                self.assertTrue(s.json["kept"][0]["link"])  # still known as one of the user's own files
                self.assertEqual((m.json["names"], s.json["locked"]), (["C", "B"], True))

    def test_everything_with_the_password(self):
        s, m = self.ask("/state.json", "right"), self.ask("/mine.json", "right")
        self.assertEqual((m.code, m.json["jobs"][0]["from"]), (200, self.PLACE))
        self.assertEqual((s.json["kept"][0]["link"], s.json["engine"]["folder"], s.json["locked"]), (self.PLACE, self.PLACE, False))
        login = self.ask("/command", "right", action="login")
        self.assertEqual((login.code, login.json["ok"], login.json["state"]["locked"]), (200, True, False))
        self.assertIsNotNone(self.ask("/command", action="login").asks)
