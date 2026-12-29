"""Frees the disk from the padding of hybrid torrents: files of zeros in .pad, which SciOp does not count in the size.
fallocate -d removes only blocks that are already zero: whoever reads the file finds the same bytes."""
import os
import subprocess
import sys

BLOCK = 4096


def free_up(folder):
    freed = 0
    for where, _, names in os.walk(folder):
        if os.path.basename(where) != ".pad":
            continue
        for name in names:
            f = os.path.join(where, name)
            before = os.lstat(f).st_blocks * 512
            if before > 2 * BLOCK:  # below this only the tail is left, which cannot be removed
                if subprocess.run(["fallocate", "-d", f], check=False).returncode:  # written by the user's own app: not ours to change
                    continue
                freed += before - os.lstat(f).st_blocks * 512
    return freed


if __name__ == "__main__":
    print(f"freed {free_up(sys.argv[1]) / 1e6:.1f} MB")
