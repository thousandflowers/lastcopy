"""The parts of install.sh that depend on [home] in lastcopy.conf.

prepare.py complete CONF               fills in address and network if missing
prepare.py values CONF                 prints the values for the script
prepare.py generate CONF FOLDER        writes services and transmission.json
prepare.py is_blocked CONF             succeeds only if nothing can reach the network from here
prepare.py secrets                     prints a new secrets.conf
prepare.py transmission CONF FILE      exits with 3 if Transmission's settings must be changed
prepare.py transmission CONF FILE yes  changes them (with Transmission stopped: it rewrites the file when it quits)"""
import ipaddress
import json
import os
import pwd
import re
import secrets
import socket
import subprocess
import sys

from config import ConfigError, read_home
from languages import error

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = ("lastcopy.service", "lastcopy-download.service", "lastcopy-padding.service", "lastcopy-backup.service", "transmission.json")
NEEDS_CHANGE = 3


def find_network():
    """The address this computer goes out with, and its network. It sends nothing: it only reads the routes."""
    def ip(*a):
        return json.loads(subprocess.run(["ip", "-j", "-4", *a], check=True, capture_output=True, text=True).stdout)
    try:
        route = ip("route", "get", "1.1.1.1")[0]
        for a in ip("addr", "show", "dev", route["dev"])[0]["addr_info"]:
            if a["local"] == route["prefsrc"]:
                return {"address": a["local"], "network": str(ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network)}
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError):
        pass
    raise ConfigError("cannot find this computer's address: write address and network under [home], in lastcopy.conf")


def _section(text):
    """[home] up to the next section, or None."""
    return re.search(r"(?ms)^\[home\][^\n]*\n.*?(?=^\[|\Z)", text)


def complete(path, find=find_network):
    with open(path, encoding="utf-8") as f:
        before = text = f.read()
    if not _section(text):  # written without [home]
        with open(f"{HERE}/lastcopy.conf", encoding="utf-8") as f:
            text = _section(f.read())[0].rstrip() + "\n\n" + text
    s = _section(text)
    empty = re.findall(r"(?m)^(address|network)[ \t]*=[ \t]*$", s[0])
    if empty:
        new_section, found = s[0], find()
        for k in empty:
            new_section = re.sub(rf"(?m)^{k}[ \t]*=[ \t]*$", f"{k} = {found[k]}", new_section)
        text = text[:s.start()] + new_section + text[s.end():]
    if text != before:
        _rewrite(path, text)


def _rewrite(path, text):
    """All or nothing, with the same owner and permissions."""
    old, new = os.stat(path), path + ".new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.chown(new, old.st_uid, old.st_gid)
    os.chmod(new, old.st_mode & 0o777)
    os.replace(new, path)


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


def is_blocked():
    """True if nothing gets out from here. The packet is for an address reserved for examples: it reaches nobody."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.sendto(b"x", ("192.0.2.1", 9))
        except PermissionError:
            return True
    return False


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
        return complete(conf)
    home = read_home(conf)
    if what == "values":  # read_home lets through only characters that are harmless in a shell
        print(f"ADDRESS={home.address} PORT={home.port} NETWORK={home.network} DISK={home.disk} VPN={home.vpn}")
    elif what == "generate":
        generate(home, *rest)
        if home.vpn:
            generate_vpn(home, *rest, pwd.getpwnam("lastcopy").pw_uid)
    elif what == "is_blocked":
        sys.exit(0 if is_blocked() else 1)
    elif what == "transmission":
        with open(rest[0], encoding="utf-8") as f:
            new_entries = update_transmission(json.load(f), home)
        if new_entries and rest[1:] == ("yes",):
            _rewrite(rest[0], json.dumps(new_entries, indent=4) + "\n")
        elif new_entries:
            sys.exit(NEEDS_CHANGE)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ConfigError, OSError, ValueError) as e:
        sys.exit(f"Lastcopy: {error(str(e))}")
