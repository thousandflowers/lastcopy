"""Whether the disk is healthy. A USB disk can vanish and stay "mounted": free space looks normal, the files do not."""
import os
import re


# Since 6.x, after an error ext4 keeps "rw" and adds emergency_ro.
READ_ONLY = {"ro", "emergency_ro", "shutdown"}


def _mounted(disk, root):
    """(device number, name, filesystem options) of the last mount there, None if there is none."""
    found = None
    with open(f"{root}/proc/self/mountinfo", encoding="utf-8") as f:
        for row in f:
            before, _, after = row.partition(" - ")
            fields, fs = before.split(), after.split()
            if re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), fields[4]) == disk:
                found = fields[2], os.path.basename(fs[1]), fs[2].split(",")
    return found


def fault(disk, root=""):
    """Why the disk cannot be used, or None."""
    m = _mounted(disk, root)
    if not m:
        return "is not mounted"
    number, _, options = m
    # Devices starting with 0 are not real disks (tmpfs, btrfs): there is nothing to look for there.
    if not number.startswith("0:") and not os.path.exists(f"{root}/sys/dev/block/{number}"):
        return "was unplugged"
    # The options of the filesystem, not of the service, which always sees the disk as read-only.
    if READ_ONLY.intersection(options):
        return "became read-only, usually because of an error"
    return None


def replaced(disk, root="", device=lambda path: os.stat(path).st_dev):
    """True if the disk was plugged in again but this process still sees the old mount: systemd gave it a view of its own,
    with the folder it can write in held in place. Only a restart gives it the new one."""
    m = _mounted(disk, root)
    if not m or m[0].startswith("0:"):
        return False
    try:
        d = device(disk)
    except OSError:
        return False
    return m[0] != f"{os.major(d)}:{os.minor(d)}"


def errors(disk, root=""):
    """How many errors ext4 has recorded since the last disk check. 0 if unknown."""
    m = _mounted(disk, root)
    try:
        with open(f"{root}/sys/fs/ext4/{m[1]}/errors_count", encoding="ascii") as f:
            return int(f.read())
    except (OSError, ValueError, TypeError):
        return 0
