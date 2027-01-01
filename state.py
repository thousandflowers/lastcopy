"""A single dictionary for the page, the JSON and the report."""
import datetime
import json

from dataclasses import replace

from brain import DAY, HOUR
import sites
from academic import PREFIX
import sources
from sources import FROM_CONF
from engine import EngineError


PEER_DAYS = 7
NETWORK_DAYS = 30


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes") if ts else None


def _source(t):
    """Where the archive is described. "link" is something else: the path of your own files."""
    if t["collection"].startswith(PREFIX):
        return {"source": "Academic Torrents", "page": f"https://academictorrents.com/details/{t['hash']}"}
    site = sites.of(t["collection"])
    if site:
        return {"source": site.name, "page": site.page(t)}
    return {"source": "SciOp", "page": f"https://sciop.net/uploads/{t['short']}"}


def _space(c):
    return {k: getattr(c, k) for k in ("max_total", "min_free", "max_per_torrent")}


def progress(brain):
    """Only the numbers that keep changing: the page asks for them every few seconds."""
    try:
        return {"free": brain.free(), "torrent": {h: {"missing": t["missing"], "speed": t.get("speed", 0),
                                                      "peer": t.get("peer", 0)}
                                                  for h, t in brain.live().items()}}
    except (EngineError, OSError):
        return {"free": brain.free(), "torrent": {}}


def build(brain, now, locked=False):
    """locked: whoever asks did not give the password. The paths of the files and the address of the torrent program are left out."""
    with brain.lock:
        a, ready, conf = brain.store, brain.engine_ready(), brain.conf  # only once: conf is recomputed at every use
        live = progress(brain)["torrent"]
        latest = {t["hash"]: t for t in a.current()}

        def _entry(t, **other):
            return {"id": t["hash"], "name": t["label"] or t["name"], "file": t["name"], "size": t["size"],
                    "collection": conf.names.get(t["collection"]) or t["title"] or t["collection"],
                    **_source(t), "seeders": a.last_seeders(t["hash"]), "cited": sources.CITATIONS.get(t["hash"]), "curated": {k: v for k, v in sources.CURATED[t["hash"]].items() if k in ("by", "paper", "why")} if t["hash"] in sources.CURATED else None,
                    "waiting": latest.get(t["hash"], {}).get("waiting", 0), **other}
        program = brain.connection.state() if brain.connection else None
        if program and locked:
            program = {**program, "address": "", "user": "", "folder": ""}
        vpn = ("your app" if program and program["kind"] == "app" else "active" if brain.engine.vpn else "no VPN") if ready else ("inactive" if brain.engine.configured else "not chosen yet")
        before = a.one("SELECT MIN(ts) ts, COUNT(*) n FROM readings")
        last = a.last_reading()
        links, absent = brain.links(), brain.absent()
        committed = [s for s in a.choices("approved", "kept") if s["hash"] not in links]
        kept = [_entry(s, since=_iso(s["since"]), days=int((now - s["since"]) / 86400),
                       link=s["hash"] in links or None if locked else links.get(s["hash"]), lost=s["hash"] in absent,
                       completed=bool(s["completed"]), other_keepers=brain.other_keepers(s, now),
                       missing=live.get(s["hash"], {}).get(
                               "missing", s["size"] if s["missing"] is None else s["missing"]),
                       speed=live.get(s["hash"], {}).get("speed", 0),
                       peer=live.get(s["hash"], {}).get("peer"),
                       peer_history=a.peers_by_hour(s["hash"], now - PEER_DAYS * DAY),
                       network_history=[[int(r["ts"]), r["seeders"], r["waiting"]] for r in
                                        a.history(s["hash"], now - NETWORK_DAYS * DAY)],
                       stopped=bool(s["paused"]), verifying=bool(s["verifying"]),
                       verified_at=_iso(s["verified_at"]), damaged=_iso(s["damaged"]),
                       said_yes=bool(s["release_ok"]), uploaded=s["uploaded"], asks_to_release=bool(s["asks_release"]))
                for s in a.choices("kept")]
        simple = lambda *states: [_entry(s, why=s["reason"], when=_iso(s["ended"] or s["since"] or s["proposed_at"]))
                                  for s in a.choices(*states)]
        # All the possible ones, in the right order: the page fills the space with them while new values are tried.
        unlimited = replace(conf, max_per_torrent=float("inf"))
        allowed = brain.allowed()  # only once: it goes through every torrent of the lists
        candidates = brain.candidates(now, unlimited, provisional=brain.short_history(), allowed=allowed) if brain.fresh_data(now) else []
        return {
            "updated": _iso(now),
            "locked": locked,
            "vpn": vpn,
            "is_on": ready,
            "engine": program,
            "engine_locked": brain.is_busy(),
            "from_outside": json.loads(a.note("from_outside", "null")) if brain.wants_port() else None,
            "mode": "automatic" if conf.automatic else "propose",
            "topics": brain.sources.topics(),
            "begun": a.note("begun") == "yes",
            "paused": brain.is_paused(),
            "error": a.note("config_error") or brain.errors() or None,
            "last_backup": _iso(brain.last_backup()),
            "disk_errors": brain.disk_errors(),
            "readings": min(before["n"], 5) if brain.short_history() else before["n"],  # each site has its own times: they can be more than 5
            "last_reading": _iso(last and last["ts"]),
            "next_reading": _iso(brain.next_reading()),
            "first_choices_from": _iso(before["ts"] + 24 * HOUR) if before["ts"] and brain.short_history() else None,
            "space": {**dict(zip(("free_on_disk", "total"), brain.disk())), "used_or_promised": sum(s["size"] for s in committed), "maximum": conf.max_total},
            "uploaded_total": a.one("SELECT COALESCE(SUM(uploaded),0) n FROM choices")["n"],
            "preferences": {**brain.sources.preferences(), "automatic": conf.automatic, "check_port": brain.wants_port(), **{k: getattr(conf, k) for k in FROM_CONF}},
            "settings": {"values": _space(conf), "defaults": _space(brain.defaults),
                         "changed": bool(brain.user_settings)},
            "to_release_for_space": [_entry(s, other_keepers=brain.other_keepers(s, now), said_yes=bool(s["release_ok"]))
                                     for s in brain.to_release(now)],
            "kept": kept,
            "waiting": [{**v, "state": "queued, starts when there is room" if ready else "starts when downloading is on"}
                        for v in simple("approved")],
            "candidates": [_entry(t) for t in candidates],
            "provisional": brain.short_history(),
            "watched": len(allowed),
            "suggested": simple("proposed"),
            "released": simple("released"),
            "given_up": simple("given_up"),
            "rejected": simple("rejected"),
            "without_seeders": [_entry(t) for t in brain.without_seeders(allowed)],
            "people": [_entry(t, people=brain.notice(which)) for t, which in brain.people()],
            "too_large": [_entry(t) for t in brain.too_large(allowed)],
        }
