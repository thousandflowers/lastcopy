"""Reads lastcopy.conf and secrets.conf. If something is wrong, a clear error."""
import configparser
import ipaddress
import os
import re
from dataclasses import dataclass

VERSION = "0.9.2"  # the same as the tag and CHANGELOG.md
GB = 10**9
MIN_FREE_GB = 10  # GB: below this, the disk risks filling up


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Home:
    """Where Lastcopy runs: read at start, and install.sh derives firewall and services from it."""
    address: str
    port: int
    network: str
    disk: str
    torrent_port: int
    vpn: str = ""
    vpn_dns: str = ""
    readings_vpn_only: bool = False

    @property
    def folder(self):
        return self.disk + "/lastcopy"

    @property
    def copies(self):
        return self.disk + "/lastcopy-backups"


@dataclass(frozen=True)
class Conf:
    approved: frozenset
    blocked: frozenset
    max_total: int
    max_per_torrent: int
    min_free: int
    upload_day: int
    upload_night: int
    night_from: int
    night_to: int
    max_peers: int
    automatic: bool
    paused: bool
    names: dict
    updates: bool = True  # the lists are renewed from GitHub

    def night(self, hour):
        start, end = self.night_from, self.night_to  # the night can cross midnight, for example from 23 to 6
        return start <= hour < end if start <= end else hour >= start or hour < end

    def upload_kbs(self, hour):
        return self.upload_night if self.night(hour) else self.upload_day


def parse(path):
    c = configparser.ConfigParser(interpolation=None)
    with open(path, encoding="utf-8") as f:
        c.read_file(f)
    return c


def rewrite(path, write):
    """All or nothing, with the same owner and permissions. write(f) puts the new content in the file.
    Root also uses it in a folder where the torrent program can write: a link left there must not lead it to another file."""
    old, new = os.stat(path), path + ".new"
    if os.path.lexists(new):
        os.unlink(new)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w", encoding="utf-8") as f:
        write(f)
        os.fchown(f.fileno(), old.st_uid, old.st_gid)
        os.fchmod(f.fileno(), old.st_mode & 0o777)
    os.replace(new, path)


def check_space(texts, capacity):
    """The three values written on the page -> bytes. ConfigError if they are impossible."""
    names = {"max_total": "Lastcopy's space", "min_free": "the space to leave free",
             "max_per_torrent": "the maximum per torrent"}
    v = {}
    for k, name in names.items():
        t = str(texts.get(k, "")).strip()
        if not (t.isascii() and t.isdigit() and len(t) <= 6 and int(t) > 0):
            raise ConfigError(f"{name} must be a whole number of GB, greater than zero")
        v[k] = int(t) * GB
    if v["min_free"] < MIN_FREE_GB * GB:
        raise ConfigError(f"leave at least {MIN_FREE_GB} GB free")
    if v["max_per_torrent"] > v["max_total"]:
        raise ConfigError("a torrent cannot be bigger than all of Lastcopy's space")
    if v["max_total"] + v["min_free"] > capacity:
        raise ConfigError(f"Lastcopy's space plus the free space exceed the disk, which is {capacity // GB} GB")
    return v


def read_conf(path):
    try:
        c = parse(path)
        blocked = set(c["collections"].get("blocked", "").split())
        mode = c["mode"]["mode"].strip().lower()
        if mode not in ("propose", "automatic"):
            raise ValueError("mode must be propose or automatic")
        paused = c["mode"]["paused"].strip().lower()
        if paused not in ("yes", "no"):
            raise ValueError("paused must be yes or no")
        updates = c["collections"].get("updates", "yes").strip().lower()
        if updates not in ("yes", "no"):
            raise ValueError("updates must be yes or no")
        numbers = {k: c["space"].getfloat(k) for k in ("max_total", "max_per_torrent", "min_free")}
        schedule = {k: c["schedule"].getint(k) for k in
                    ("upload_day", "upload_night", "night_from", "night_to", "max_peers")}
        if schedule["max_peers"] == 100:  # the starting value before 0.9.2, still written in the older files: it was too low
            schedule["max_peers"] = 400
        for k, v in {**numbers, **schedule}.items():
            if v is None or not 0 <= v < 1e6:
                raise ValueError(f"{k} is missing or not valid")
        return Conf(approved=frozenset(set(c["collections"]["approved"].split()) - blocked),
                    blocked=frozenset(blocked), updates=updates == "yes",
                    automatic=mode == "automatic", paused=paused != "no",
                    names=dict(c["names"]) if c.has_section("names") else {},
                    **{k: int(v * GB) for k, v in numbers.items()}, **schedule)
    except (OSError, KeyError, ValueError, configparser.Error) as e:
        raise ConfigError(f"lastcopy.conf: {e}") from e


def _port(text):
    # Below 1024 root would be needed, and the services are not root.
    if not re.fullmatch(r"[0-9]{4,5}", text) or not 1024 <= int(text) <= 65535:
        raise ValueError("ports go from 1024 to 65535")
    return int(text)


def _disk(text):
    # It ends up in scripts and services: only characters with no special meaning there.
    if not re.fullmatch(r"(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+", text):
        raise ValueError("disk must be a full path without spaces, for example /srv/storage")
    if text.split("/")[1] in ("home", "root", "tmp", "run", "dev", "proc", "sys"):
        raise ValueError("Lastcopy's services cannot see that folder: mount the disk under /srv, /mnt or /media")
    return text


def _vpn(name, dns, readings):
    if readings.lower() not in ("", "no", "yes"):
        raise ValueError("readings_vpn_only must be yes or no")
    only = readings.lower() == "yes"
    if not name:
        if only:
            raise ValueError("readings_vpn_only = yes needs vpn")
        return {}
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", name) or name == "lo":
        raise ValueError("vpn must be the name of an interface, for example wg-vpn")
    if not dns:
        raise ValueError("with vpn you also need vpn_dns, the address of the VPN's DNS")
    return {"vpn": name, "vpn_dns": str(ipaddress.IPv4Address(dns)), "readings_vpn_only": only}


def read_home(path):
    try:
        c = parse(path)
        v = {k: c["home"][k].strip() for k in ("address", "port", "network", "disk", "torrent_port")}
        address, network = ipaddress.IPv4Address(v["address"]), ipaddress.IPv4Network(v["network"])
        if address not in network:
            raise ValueError("address is not part of network")
        return Home(address=str(address), port=_port(v["port"]), network=str(network),
                    disk=_disk(v["disk"]), torrent_port=_port(v["torrent_port"]),
                    **_vpn(*(c["home"].get(k, "").strip() for k in ("vpn", "vpn_dns", "readings_vpn_only"))))
    except (OSError, KeyError, ValueError, configparser.Error) as e:
        raise ConfigError(f"lastcopy.conf, [home]: {e}. Correct it, then run install.sh again or restart the container") from e


def read_secrets(path):
    try:
        c = parse(path)
        s = {k: c["secrets"][k].strip() for k in ("ntfy_channel", "password")}
    except (OSError, KeyError, configparser.Error) as e:
        raise ConfigError("secrets.conf is missing or incomplete") from e
    if not all(s.values()):
        raise ConfigError("secrets.conf has an empty value")
    return {**s, "academic": c["secrets"].get("academic", "").strip()}  # optional: lastcopy-key writes it
