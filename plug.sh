#!/bin/bash
# A USB disk was just connected: if nobody else uses it, it is mounted read-only, so Lastcopy can look for rare archives.
# Read-only means that nothing on it can change, by any program. When you unplug it, systemd removes the mount.
set -euo pipefail
device="/dev/$1"
sleep "${2:-15}"  # whoever mounts disks on this computer comes first
[ -b "$device" ] || exit 0
! findmnt -n -S "$device" >/dev/null || exit 0
! findmnt -n --fstab --evaluate -S "$device" >/dev/null || exit 0
kind=$(blkid -o value -s TYPE "$device" || true)
name=$(blkid -o value -s LABEL "$device" | tr -cs 'A-Za-z0-9._\n' '-' | sed 's/^[-.]*//;s/-*$//' || true)
options=ro,nosuid,nodev,noexec
owner=",uid=$(id -u lastcopy),gid=$(id -g lastcopy)"
case $kind in
  ext3|ext4) options+=,noload ;;  # without this even a read-only mount can write the journal
  xfs) options+=,norecovery ;;
  ext2|btrfs) ;;
  vfat|exfat) options+=$owner ;;
  ntfs) kind=ntfs3; options+=$owner ;;
  hfsplus) options+=$owner ;;
  *) echo "Lastcopy: $device cannot be read here (format: ${kind:-unknown}). Connect it to your computer and use the page"; exit 0 ;;
esac
# The same disk must always be in the same place, whichever port it is in: the archives shared from it are found there.
id=$(blkid -o value -s UUID "$device" | tr -cd 'A-Za-z0-9' | cut -c1-8)
where="/media/lastcopy-${name:-disk}-${id:-$1}"
systemd-mount --quiet --collect --fsck=no -t "$kind" -o "$options" "$device" "$where"
echo "Lastcopy: $device is readable in $where, and nothing can write on it"
