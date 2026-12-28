#!/usr/bin/env python3
"""Connects Lastcopy to your Academic Torrents account: asks for the API key without showing it, tests it and saves it.

Usage, on the Raspberry: sudo lastcopy-key"""
import configparser
import getpass
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/lastcopy")  # this file is installed on its own in /usr/local/sbin
from languages import say  # noqa: E402

SECRETS = "/etc/lastcopy/secrets.conf"
TEST_URL = "https://academictorrents.com/apiv2/test"


def clean_key(text):
    """Accepts uid=..;pass=.. written with ; or &, with or without quotes. None if it is not a key."""
    uid = re.search(r"\buid\W{1,4}(\d+)", text)
    key = re.search(r"\bpass\W{1,4}([0-9A-Za-z]{16,128})\b", text)
    return f"uid={uid[1]};pass={key[1]}" if uid and key else None


def username(cookie, probe=TEST_URL):
    r = urllib.request.Request(probe, headers={"User-Agent": "lastcopy"})
    r.add_unredirected_header("Cookie", cookie)
    with urllib.request.urlopen(r, timeout=30) as response:
        found = re.search(r"Your username is (\S+)", response.read(20000).decode("utf-8", "replace"))
    return found[1] if found else None


def save(cookie, path=SECRETS):
    c = configparser.ConfigParser(interpolation=None)
    with open(path, encoding="utf-8") as f:
        c.read_file(f)
    c["secrets"]["academic"] = cookie
    old, new = os.stat(path), path + ".new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        c.write(f)
    os.chown(new, old.st_uid, old.st_gid)
    os.chmod(new, old.st_mode & 0o777)
    os.replace(new, path)


def main():
    if os.geteuid() != 0:
        sys.exit(say("This needs sudo: sudo lastcopy-key"))
    print(say("Paste the Academic Torrents API key and press Enter. Nothing shows while you paste: that is normal."))
    cookie = clean_key(getpass.getpass(say("Key: ")))
    if not cookie:
        number = input(say("I cannot find uid and pass together. Type your uid (only the number): ")).strip()
        cookie = clean_key(f"uid={number};pass={getpass.getpass(say('Now paste only the pass: ')).strip()}")
    if not cookie:
        sys.exit(say("This is not a valid key, nothing was saved"))
    try:
        user = username(cookie)
    except (OSError, urllib.error.URLError) as e:
        sys.exit(say("Academic Torrents is not responding ({0}), nothing was saved", type(e).__name__))
    if not user:
        sys.exit(say("Academic Torrents does not recognise the key, nothing was saved"))
    save(cookie)
    print(say("Done: Lastcopy is linked to the account {0}", user))
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "restart", "lastcopy"], check=True)
    else:
        print(say("Now restart the container: docker restart lastcopy"))


if __name__ == "__main__":
    main()
