"""The lists renewed from GitHub between one version and the next."""
import json
import os
import tempfile
import unittest
from dataclasses import replace

import lists
import sources
import topics
from test_lastcopy import Base, HOUR, T0, up

HASH = "a" * 40
CHOSEN = {"from": "academic/x", "topics": ["health"], "by": "Ann", "paper": "10.1000/x", "why": ["Only in English"]}
GOOD = {"curated.json": {HASH: CHOSEN}, "citations.json": {HASH: [12, "10.1000/x"]}, "recommended.json": ["academic/new-list"],
        "topics.json": [{**t, "words": t["words"] + " newword"} for t in topics.TOPICS] + [{"id": "later", "name": "Later", "words": "x"}]}


class ListsUpdate(Base):
    def setUp(self):
        super().setUp()
        self.brain.defaults = replace(self.brain.defaults, updates=True)
        self.folder = tempfile.mkdtemp()
        self.online, self.asked = {k: json.dumps(v).encode() for k, v in GOOD.items()}, []
        before = {name: open(os.path.join(lists.HERE, name), "rb").read() for name in lists.NAMES}
        self.addCleanup(lambda: [lists.apply(n, lists.check(n, d)) for n, d in before.items()])

    def fetch(self, name):
        self.asked.append(name)
        if name not in self.online:
            raise OSError("offline")
        return self.online[name]

    def renew(self, now=T0):
        lists.update(self.brain, self.folder, now, self.fetch)

    def test_new_lists_apply_at_once_and_after_a_restart(self):
        self.renew()
        for _ in range(2):
            self.assertEqual(sources.CITATIONS, GOOD["citations.json"])
            self.assertEqual(topics.of("a newword here"), [t["id"] for t in topics.TOPICS])
            self.assertNotIn("later", topics.RULES)  # the page of this version could not translate it
            self.assertIn("academic/new-list", self.brain.conf.approved)
            for name in lists.NAMES:
                with open(os.path.join(lists.HERE, name), "rb") as f:
                    lists.apply(name, lists.check(name, f.read()))
            lists.load(self.folder)

    def test_once_a_day(self):
        self.renew()
        self.renew(T0 + 23 * HOUR)
        self.assertEqual(len(self.asked), 4)
        self.renew(T0 + 25 * HOUR)
        self.assertEqual(len(self.asked), 8)

    def test_offline_or_damaged_keeps_the_ones_there_are(self):
        good = dict(sources.CITATIONS)
        for bad in (b"", b"<html>", b"[]", b"{}", b'{"x": [1, "10.1/a"]}', json.dumps({HASH: [-1, "10.1/a"]}).encode(),
                    json.dumps({HASH: [True, "10.1/a"]}).encode(), json.dumps({HASH: [1, "javascript:x"]}).encode(), b"[" * 100_000):
            self.online = {"citations.json": bad}
            self.renew(T0 + 48 * HOUR * (len(self.asked) + 1))
            self.assertEqual(sources.CITATIONS, good, bad[:40])
        self.assertEqual(os.listdir(self.folder), [])
        for bad in (["https://elsewhere.example/x"], ["academic/a b"], {"a": 1}, [1], []):
            self.assertRaises(ValueError, lists.check, "recommended.json", json.dumps(bad).encode())
        for bad in ([{"id": "health"}], [{"id": "health", "words": ""}], [{"id": "health", "words": "* a"}], [3], []):
            self.assertRaises(ValueError, lists.check, "topics.json", json.dumps(bad).encode())
        for bad in ({"x": CHOSEN}, {HASH: {**CHOSEN, "why": []}}, {HASH: {**CHOSEN, "paper": "https://x"}}, {HASH: {**CHOSEN, "by": " "}}, {HASH: {**CHOSEN, "from": "../x y"}}, {HASH: {**CHOSEN, "topics": "health"}}, {HASH: 1}, {}):
            self.assertRaises(ValueError, lists.check, "curated.json", json.dumps(bad).encode())
        with open(os.path.join(lists.HERE, "curated.json"), "rb") as f:
            self.assertTrue(all(set(c["topics"]) <= set(topics.RULES) for c in lists.check("curated.json", f.read()).values()))

    def test_your_choices_win(self):
        self.renew()
        self.brain.store.write("INSERT INTO catalog(slug,title,description,read_at) VALUES('academic/new-list','New','',0)")
        self.brain.change_sources("source", {"id": "academic/new-list", "enabled": "no"}, T0)
        self.assertNotIn("academic/new-list", self.brain.conf.approved)
        self.brain.change_sources("source", {"id": "academic/new-list", "enabled": "yes"}, T0)
        self.brain.sources.store.set_note("topics", "health")
        self.brain.store.write("UPDATE sources SET enabled=NULL")
        self.assertNotIn("academic/new-list", self.brain.conf.approved)  # whoever chose the topics wants only those

    def test_can_be_turned_off(self):
        self.brain.defaults = replace(self.brain.defaults, updates=False)
        self.renew()
        self.assertEqual(self.asked, [])
        lists.apply("recommended.json", ["academic/new-list"])
        self.assertNotIn("academic/new-list", self.brain.conf.approved)

    def test_never_downloads_by_itself(self):
        self.renew()
        self.readings(*[[up("x", 1, 5) | {"collection": "academic/new-list"}]] * 5)
        self.assertEqual((self.chosen("proposed"), self.chosen("approved", "kept")), (["x"], []))


if __name__ == "__main__":
    unittest.main()
