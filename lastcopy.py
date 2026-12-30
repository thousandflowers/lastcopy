#!/usr/bin/env python3
"""Lastcopy: keeps public torrents with few complete copies safe.

lastcopy.py          starts the service
lastcopy.py report   prints what it would choose now and why"""
import ipaddress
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
import lists
import sciop
import sites
import state
from store import Store
from brain import Brain, gb
from config import VERSION, ConfigError, read_home, read_conf, read_secrets
from languages import say
from engine import SOCKET, NoVPN, Transmission, personal_announce, fetch_torrent
from connection import Connection
from pauses import refusal
from mine import Mine
from web import create_server

CONF = os.environ.get("LASTCOPY_CONF", "/etc/lastcopy")
DATA = os.environ.get("STATE_DIRECTORY", "/var/lib/lastcopy")
EVERY = 300
DELAY = 2  # between two lists of the same site
log = logging.getLogger("lastcopy")


def space(disk):
    fault = health.fault(disk)
    if fault:
        raise OSError(f"the disk {fault}")
    if health.replaced(disk):
        raise OSError("the disk was plugged in again, a restart is needed to see it")
    s = os.statvfs(disk)
    # the part Linux keeps for itself is neither free nor taken by files: left out, as df does
    return s.f_bavail * s.f_frsize, (s.f_blocks - s.f_bfree + s.f_bavail) * s.f_frsize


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


def read_site(brain, host, wanted, now):
    """(torrents, collections, what answered, errors, lists missing). A list that does not answer does not stop the others of the same site."""
    if host == sites.SCIOP:
        return *sciop.read(), {host}, [], []
    entries, collections, read, errors, missing = [], [], set(), [], []
    for n, slug in enumerate(wanted):
        if n:
            time.sleep(DELAY)
        try:
            entries += brain.sources.fetch_collection(slug, now)
        except academic.Gone as e:  # nothing to read there any more: it is not asked again until the next reading
            log.warning("skipped, it no longer exists: %s", e)
            missing.append(slug)
        except academic.AcademicError as e:
            log.warning("%s not read: %s", slug, e)
            errors.append(e)
            missing.append(slug)
            if refusal(e) is not None:  # 0 = refused without saying for how long
                missing += wanted[n + 1:]
                break
            continue
        read.add(slug)
        t = brain.store.one("SELECT title FROM catalog WHERE slug=?", slug)
        collections.append({"slug": slug, "title": t["title"] if t else academic.title(slug) if host == academic.PREFIX else slug})
    return entries, collections, read, errors, missing


def read_sites(brain, now):
    """Each site on its own: when one is down the others go on, and its archives keep the age of their last reading."""
    uploads, collections, read = [], [], set()
    for host, wanted in brain.due(now).items():
        try:
            entries, groups, answered, errors, missing = read_site(brain, host, wanted, now)
        except sciop.SciopError as e:
            entries, groups, answered, errors, missing = [], [], set(), [e], []
        if errors:
            brain.reading_failed(now, "; ".join(sorted({str(e) for e in errors})), host, next(filter(None, map(refusal, errors)), None))
        else:
            brain.site_answered(host)
        brain.lists_missing(answered, missing)
        # The same torrent can be on several sites: the first one wins. SciOp comes first because it checks more trackers.
        already = {u["hash"] for u in uploads}
        uploads += [u for u in entries if u["hash"] not in already]
        collections += groups
        read |= answered
    if read:
        brain.reading_done(now, uploads, collections, read)
        log.info("reading saved: %d torrents", len(uploads))


def run_once(brain):
    now = time.time()
    brain.engine = brain.connection.engine()  # the service, or start.sh, may have added or removed Transmission
    try:
        brain.defaults = read_conf(f"{CONF}/lastcopy.conf")
        brain.store.set_note("config_error", "")
    except ConfigError as e:  # keep the last good configuration
        log.error("%s", e)
        brain.store.set_note("config_error", e)
    read_sites(brain, now)
    brain.tick(time.time())
    brain.send_alerts()
    brain.check_port(time.time())
    brain.sources.update_catalog(time.time(), brain.conf)
    lists.update(brain, DATA, time.time())
    with brain.lock:
        brain.sources.follow_topics(brain.conf)


def serve():
    home = read_home(f"{CONF}/lastcopy.conf")
    secrets = read_secrets(f"{CONF}/secrets.conf")
    key = secrets["academic"]
    fetch, announce = partial(fetch_torrent, cookie=key), partial(personal_announce, cookie=key) if key else None
    lists.load(DATA)
    connection = Connection(CONF, DATA, home.folder, Transmission(SOCKET, home.folder, fetch=fetch, announce=announce, vpn=home.vpn), fetch, announce)
    brain = Brain(Store(f"{DATA}/lastcopy.db"), connection.engine(), ntfy(secrets["ntfy_channel"]), partial(space, home.disk),
                  read_conf(f"{CONF}/lastcopy.conf"), disk_errors=partial(health.errors, home.disk),
                  last_backup=partial(backup.latest, home.copies))
    brain.connection = connection
    brain.mine = Mine(brain, home.folder)
    threading.Thread(target=brain.mine.run, daemon=True).start()
    threading.Thread(target=brain.run_downloads, daemon=True).start()
    # In the network of a VPN container the page is asked for through Docker, which has a network of its own: see docker/start.sh.
    docker = os.environ.get("LISTEN")
    listen = ipaddress.ip_interface(docker or home.address)
    server = create_server((str(listen.ip), home.port), brain, secrets["password"], [home.network, *([listen.network] if docker else [])],
                           f"{home.address}:{home.port}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Lastcopy %s, page at http://%s:%d", VERSION, home.address, home.port)
    while True:
        try:
            run_once(brain)
        except Exception:  # one bad run must not stop the service
            log.exception("run failed")
        if not health.fault(home.disk) and health.replaced(home.disk):
            sys.exit("the disk was plugged in again: restarting to see it")  # systemd starts it again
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
