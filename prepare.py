"""The parts of install.sh that depend on [home] in lastcopy.conf.

prepare.py complete CONF               fills in address and network if missing, and writes what compose-vpn.yaml says
prepare.py values CONF                 prints the values for the script
prepare.py docker_side CONF            prints where the page listens, when the network is the one of a VPN container
prepare.py generate CONF FOLDER        writes services and transmission.json
prepare.py is_blocked CONF [ADDRESS]   succeeds only if nothing can reach the network from here, or from that address
prepare.py secrets                     prints a new secrets.conf
prepare.py transmission CONF FILE      exits with 3 if Transmission's settings must be changed
prepare.py transmission CONF FILE yes  changes them (with Transmission stopped: it rewrites the file when it quits)"""
import contextlib
import errno
import ipaddress
import json
import os
import pwd
import re
import secrets
import socket
import subprocess
import sys

from config import ConfigError, read_home, rewrite
from languages import error

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = ("lastcopy.service", "lastcopy-download.service", "lastcopy-padding.service", "lastcopy-backup.service", "transmission.json")
NEEDS_CHANGE = 3
VPN_DNS = "127.0.0.1"  # in a VPN container: Gluetun answers here, and asks through the VPN


def ip(*a):
    return json.loads(subprocess.run(["ip", "-j", "-4", *a], check=True, capture_output=True, text=True).stdout)


def find_network():
    """The address this computer goes out with, and its network. It sends nothing: it only reads the routes."""
    try:
        route = ip("route", "get", "1.1.1.1")[0]
        for a in ip("addr", "show", "dev", route["dev"])[0]["addr_info"]:
            if a["local"] == route["prefsrc"]:
                return {"address": a["local"], "network": str(ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network)}
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError):
        pass
    raise ConfigError("cannot find this computer's address: write address and network under [home], in lastcopy.conf")


def docker_side(vpn):
    """In the network of a VPN container: (card, address/bits) of the side towards Docker. The page answers there, never on the VPN's side."""
    try:
        card = next(r["dev"] for r in ip("route", "show", "default") if r["dev"] != vpn)
        a = next(a for a in ip("addr", "show", "dev", card)[0]["addr_info"])
        return card, f"{a['local']}/{a['prefixlen']}"
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError, StopIteration) as e:
        raise ConfigError("the network of the VPN container is not there: start it first") from e


def given(environment):
    """What compose-vpn.yaml decides: {name under [home]: value}. From inside the VPN's network the one at home cannot be seen."""
    found = {k: environment[name].strip() for name, k in (("VPN_INTERFACE", "vpn"), ("TORRENT_PORT", "torrent_port")) if environment.get(name, "").strip()}
    if "vpn" in found:
        found["vpn_dns"] = VPN_DNS
    home = environment.get("HOME_ADDRESS", "").strip()
    if home:
        try:
            a = ipaddress.IPv4Interface(home)
        except ValueError:
            a = None
        if not a or "/" not in home:
            raise ConfigError("HOME_ADDRESS must be the address of this computer at home with the size of the network, for example 10.0.0.7/24")
        found.update(address=str(a.ip), network=str(a.network))
    return found


def _nowhere():
    raise ConfigError("write HOME_ADDRESS in the compose file: the address of this computer at home")


def _section(text):
    """[home] up to the next section, or None."""
    return re.search(r"(?ms)^\[home\][^\n]*\n.*?(?=^\[|\Z)", text)


def _write(section, values):
    """The section with those values, in their place or at the end."""
    for k, v in values.items():
        line = f"{k} = {v}"
        section, n = re.subn(rf"(?m)^{k}[ \t]*=.*$", lambda _: line, section, count=1)
        if not n:
            body = section.rstrip("\n")
            section = f"{body}\n{line}{section[len(body):] or chr(10)}"
    return section


def complete(path, find=find_network, values=()):
    """values: what is already known. It takes the place of what is written there."""
    with open(path, encoding="utf-8") as f:
        before = text = f.read()
    if not _section(text):  # written without [home]
        with open(f"{HERE}/lastcopy.conf", encoding="utf-8") as f:
            text = _section(f.read())[0].rstrip() + "\n\n" + text
    s = _section(text)
    text = text[:s.start()] + _write(s[0], dict(values)) + text[s.end():]
    s = _section(text)
    empty = re.findall(r"(?m)^(address|network)[ \t]*=[ \t]*$", s[0])
    if empty:
        new_section, found = s[0], find()
        for k in empty:
            new_section = re.sub(rf"(?m)^{k}[ \t]*=[ \t]*$", f"{k} = {found[k]}", new_section)
        text = text[:s.start()] + new_section + text[s.end():]
    if text != before:
        rewrite(path, lambda f: f.write(text))


def mount_unit(disk):
    """/mnt/usb-1 -> mnt-usb\\x2d1.mount, like systemd-escape."""
    return disk[1:].replace("-", r"\x2d").replace("/", "-") + ".mount"


def generate(home, where):
    for name in TEMPLATES:
        with open(f"{HERE}/{name}", encoding="utf-8") as f:
            text = f.read().replace("@DISK@", home.disk).replace("@MOUNT@", mount_unit(home.disk))
        if name == "transmission.json":
            text = json.dumps(update_transmission(json.loads(text), home), indent=2) + "\n"
        with open(f"{where}/{name}", "w", encoding="utf-8") as f:
            f.write(text)


def generate_vpn(home, where, uid):
    def template(name):
        with open(f"{HERE}/{name}", encoding="utf-8") as f:
            return f.read().replace("@VPN@", home.vpn).replace("@UID@", str(uid))
    file = {"vpn.conf": template("lastcopy-vpn.conf"), "resolv.conf": f"nameserver {home.vpn_dns}\n"}
    if home.readings_vpn_only:
        file["readings.conf"] = template("lastcopy-readings.conf")
    for name, content in file.items():
        with open(f"{where}/{name}", "w", encoding="utf-8") as f:
            f.write(content)


def is_blocked(address=""):
    """True if nothing gets out from here. The packet is for an address reserved for examples: it reaches nobody.
    address: the one it leaves from, when the way to close is only one of several."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        if address:
            s.bind((address, 0))
        try:
            s.sendto(b"x", ("192.0.2.1", 9))
        except PermissionError:
            return True
    return False


def is_blocked_6(vpn, table="/proc/net/if_inet6"):
    """The same for IPv6, from each public address that is not the VPN's. Without one there is no way out to close."""
    with contextlib.suppress(FileNotFoundError), open(table, encoding="ascii") as f:
        for number, _, _, scope, _, card in map(str.split, f):
            if scope != "00" or card in ("lo", vpn):
                continue
            with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
                try:
                    s.bind((str(ipaddress.IPv6Address(bytes.fromhex(number))), 0))
                    s.sendto(b"x", ("2001:db8::1", 9))
                except PermissionError:
                    continue
                except OSError as e:
                    if e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH):
                        continue  # no road at all
                    raise
            return False
    return True


def update_transmission(settings, home):
    """The new settings, None if they are already right. Names use - or _ depending on the version."""
    new_entries = dict(settings)
    for name, value in (("peer-port", home.torrent_port), ("download-dir", home.folder)):
        other = name.replace("-", "_")
        new_entries[other if other in new_entries else name] = value
    return None if new_entries == settings else new_entries


def new_secrets():
    return f"[secrets]\nntfy_channel = lastcopy-{secrets.token_hex(24)}\npassword = {secrets.token_urlsafe(12)}"


def main(what, conf=None, *rest):
    if what == "secrets":
        return print(new_secrets())
    if what == "complete":
        values = given(os.environ)
        return complete(conf, _nowhere if "vpn" in values else find_network, values)
    home = read_home(conf)
    if what == "values":  # read_home lets through only characters that are harmless in a shell
        print(f"ADDRESS={home.address} PORT={home.port} NETWORK={home.network} DISK={home.disk} VPN={home.vpn}")
    elif what == "generate":
        generate(home, *rest)
        if home.vpn:
            generate_vpn(home, *rest, pwd.getpwnam("lastcopy").pw_uid)
    elif what == "docker_side":
        card, address = docker_side(home.vpn)
        print(f"CARD={card} LISTEN={address}")
    elif what == "is_blocked":
        sys.exit(0 if is_blocked(*rest) and (not rest or is_blocked_6(home.vpn)) else 1)
    elif what == "transmission":
        with open(rest[0], encoding="utf-8") as f:
            new_entries = update_transmission(json.load(f), home)
        if new_entries and rest[1:] == ("yes",):
            rewrite(rest[0], lambda f: f.write(json.dumps(new_entries, indent=4) + "\n"))
        elif new_entries:
            sys.exit(NEEDS_CHANGE)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ConfigError, OSError, ValueError) as e:
        sys.exit(f"Lastcopy: {error(str(e))}")
