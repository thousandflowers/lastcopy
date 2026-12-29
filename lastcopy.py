#!/usr/bin/env python3
"""Lastcopy: keeps public torrents with few complete copies safe.

lastcopy.py          starts the service
lastcopy.py report   prints what it would choose now and why"""
import logging
import os
import sys
import threading
import time
import urllib.request
from functools import partial

import academic
import backup
import disk as health
import sciop
import sites
import state
from store import Store
from brain import Brain, gb
from config import VERSION, ConfigError, read_home, read_conf, read_secrets
from languages import say
from engine import SOCKET, NoVPN, Transmission, personal_announce, fetch_torrent
from connection import Connection
from mine import Mine
from web import create_server

CONF = os.environ.get("LASTCOPY_CONF", "/etc/lastcopy")
DATA = os.environ.get("STATE_DIRECTORY", "/var/lib/lastcopy")
EVERY = 300
log = logging.getLogger("lastcopy")


def space(disk):
    fault = health.fault(disk)
    if fault:
        raise OSError(f"the disk {fault}")
    s = os.statvfs(disk)
    return s.f_bavail * s.f_frsize, s.f_blocks * s.f_frsize


def ntfy(channel):
    def alert(text):
        try:
            r = urllib.request.Request("https://ntfy.sh/" + channel, data=text.encode(), method="POST")
            with urllib.request.urlopen(r, timeout=20):
                return True
        except OSError as e:  # without the channel in the log
            log.warning("alert not sent: %s", type(e).__name__)
            return False
    return alert


def merge(uploads, others):
    """The same torrent can be in both: the first one wins. SciOp comes first because it checks more trackers."""
    already = {u["hash"] for u in uploads}
    return uploads + [u for u in others if u["hash"] not in already]


def with_academic(brain, uploads, collections):
    """Adds Academic Torrents. If it does not answer, SciOp goes on alone: its proposals come back at the next reading."""
    try:
        others, their_collections = academic.read(brain.conf.approved)
        brain.store.set_note("academic_error", "")
    except academic.AcademicError as e:
        log.warning("Academic Torrents not read: %s", e)
        brain.store.set_note("academic_error", f"Academic Torrents not read, {e}")
        return uploads, collections
    return merge(uploads, others), collections + their_collections


def with_sites(brain, uploads, collections, now):
    """Adds LinuxTracker, Lichess, OpenFace, Arch Linux and Wikimedia, only for the groups turned on."""
    others, groups, errors = sites.read(brain.store, brain.conf.approved, now)
    brain.store.set_note("sites_error", "; ".join(sorted(set(errors))))
    return merge(uploads, others), collections + groups


def run_once(brain):
    now = time.time()
    brain.engine = brain.connection.engine()  # the service, or start.sh, may have added or removed Transmission
    try:
        brain.defaults = read_conf(f"{CONF}/lastcopy.conf")
        brain.store.set_note("config_error", "")
    except ConfigError as e:  # keep the last good configuration
        log.error("%s", e)
        brain.store.set_note("config_error", e)
    if brain.reading_due(now):
        try:
            uploads, collections = with_sites(brain, *with_academic(brain, *sciop.read()), now)
            brain.reading_done(now, uploads, collections)
            log.info("reading saved: %d torrents", len(uploads))
        except sciop.SciopError as e:
            brain.reading_failed(now, str(e))
    brain.tick(time.time())
    brain.check_port(time.time())
    brain.sources.update_catalog(time.time())
    with brain.lock:
        brain.sources.follow_topics(brain.conf)


def serve():
    home = read_home(f"{CONF}/lastcopy.conf")
    secrets = read_secrets(f"{CONF}/secrets.conf")
    key = secrets["academic"]
    fetch, announce = partial(fetch_torrent, cookie=key), partial(personal_announce, cookie=key) if key else None
    connection = Connection(CONF, DATA, home.folder, Transmission(SOCKET, home.folder, fetch=fetch, announce=announce, vpn=home.vpn), fetch, announce)
    brain = Brain(Store(f"{DATA}/lastcopy.db"), connection.engine(), ntfy(secrets["ntfy_channel"]), partial(space, home.disk),
                  read_conf(f"{CONF}/lastcopy.conf"), disk_errors=partial(health.errors, home.disk),
                  last_backup=partial(backup.latest, home.copies))
    brain.connection = connection
    brain.mine = Mine(brain, home.folder)
    threading.Thread(target=brain.mine.run, daemon=True).start()
    server = create_server((home.address, home.port), brain, secrets["password"], [home.network])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Lastcopy %s, page at http://%s:%d", VERSION, home.address, home.port)
    while True:
        try:
            run_once(brain)
        except Exception:  # one bad run must not stop the service
            log.exception("run failed")
        time.sleep(EVERY)


def report():
    brain = Brain(Store(f"{DATA}/lastcopy.db"), NoVPN(), lambda _: False,
                  partial(space, read_home(f"{CONF}/lastcopy.conf").disk),
                  read_conf(f"{CONF}/lastcopy.conf"))
    s = state.build(brain, time.time())
    if not s["readings"]:
        return print(say("No checks yet: the first one runs a few minutes after startup, the first choices come after about a day."))
    print(say("Checks: {0}, the last one {1}", s["readings"], s["last_reading"]))
    for title, key in ((say("Chosen"), "suggested"), (say("A single copy, but too big"), "too_large"),
                       (say("No complete copies"), "without_seeders")):
        print(f"\n{title}: {len(s[key])}, {gb(sum(v['size'] for v in s[key]))}")
        for v in s[key]:
            print(f"- {v['name']} [{v['collection']}] {v.get('why') or gb(v['size'])}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    report() if sys.argv[1:] == ["report"] else serve()
