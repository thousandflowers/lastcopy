"""Backs up the history (lastcopy.db) to the disk: the SD card is the part that fails first.

backup.py STORE FOLDER"""
import os
import re
import sqlite3
import sys
import time
from contextlib import closing

KEEP = 7
NAME = re.compile(r"lastcopy-\d{4}-\d\d-\d\d\.db")


def backups(folder):
    """The backups, oldest first."""
    try:
        return sorted(n for n in os.listdir(folder) if NAME.fullmatch(n))
    except OSError:
        return []


def latest(folder):
    """When the last backup was made, None if there is none."""
    try:
        return max((os.stat(f"{folder}/{n}").st_mtime for n in backups(folder)), default=None)
    except OSError:
        return None


def make_backup(store, folder, day):
    """Works even while Lastcopy is writing. Old ones are removed only after the new one has been read back."""
    target, temporary = f"{folder}/lastcopy-{day}.db", f"{folder}/in-progress.db"
    if os.path.exists(temporary):  # left by an interrupted backup
        os.unlink(temporary)
    with closing(sqlite3.connect(f"file:{store}?mode=ro", uri=True, timeout=60)) as source, \
            closing(sqlite3.connect(temporary)) as copy:
        source.backup(copy)
        outcome = copy.execute("PRAGMA integrity_check").fetchone()[0]
    if outcome != "ok":
        os.unlink(temporary)
        raise sqlite3.DatabaseError(f"bad backup: {outcome}")
    os.replace(temporary, target)
    for n in backups(folder)[:-KEEP]:
        os.unlink(f"{folder}/{n}")
    return target


if __name__ == "__main__":
    os.umask(0o077)
    if os.path.exists(sys.argv[1]):  # just after installing it does not exist yet
        print("backed up to", make_backup(sys.argv[1], sys.argv[2], time.strftime("%Y-%m-%d")))
