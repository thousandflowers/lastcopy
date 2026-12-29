#!/bin/bash
# Starts Lastcopy in a container: what install.sh and systemd do on a normal installation.
# If Lastcopy or Transmission stops, the container stops too, and Docker starts it again.
set -euo pipefail
CONF=/config/lastcopy.conf
DB=/config/lastcopy.db
TRANSMISSION=/config/transmission
CHOICE_FILE=/config/transmission-choice  # "no" = the user connected another app: Transmission stays here, turned off
cd /opt/lastcopy
die() { echo "Lastcopy: $1" >&2; exit 1; }
prepare() { python3 prepare.py "$@"; }

if [ "$(id -u)" = 0 ]; then
  [[ "${PUID:=1000}" =~ ^[1-9][0-9]*$ && "${PGID:=1000}" =~ ^[1-9][0-9]*$ ]] || die "PUID and PGID must be numbers, and not 0"
  [ -e "$CONF" ] || install -m 640 lastcopy.conf "$CONF"
  [ -e /config/secrets.conf ] || (umask 077; prepare secrets > /config/secrets.conf)
  prepare complete "$CONF"
  values=$(prepare values "$CONF")
  eval "$values"
  [ -z "$VPN" ] || die "vpn is not supported in Docker: nothing would be blocked if the VPN drops. Empty it in lastcopy.conf"
  mountpoint -q "$DISK" || die "no disk at $DISK: mount yours there, in compose.yaml"
  # Docker happily mounts the empty folder of a disk that is missing: do not fill the system disk.
  [ ! -e "$DB" ] || [ -d "$DISK/lastcopy" ] || die "the lastcopy folder has disappeared from the disk. Is the right disk mounted? If you changed it on purpose, create the folder by hand"
  install -d -m 755 -o "$PUID" -g "$PGID" "$DISK/lastcopy"
  install -d -m 700 -o "$PUID" -g "$PGID" "$DISK/lastcopy-backups" "$TRANSMISSION" "$TRANSMISSION/torrents" /run/lastcopy-download
  if [ ! -e "$TRANSMISSION/settings.json" ]; then
    new=$(mktemp -d)
    prepare generate "$CONF" "$new"
    install -m 600 "$new/transmission.json" "$TRANSMISSION/settings.json"
  fi
  prepare transmission "$CONF" "$TRANSMISSION/settings.json" yes
  chown -R "$PUID:$PGID" /config
  export DISK HOME=/tmp
  exec setpriv --reuid "$PUID" --regid "$PGID" --clear-groups --inh-caps=-all bash "$0"
fi

umask 077
backup() { python3 backup.py "$DB" "$DISK/lastcopy-backups"; }
chores() {
  while sleep 1800; do
    nice -n 5 ionice -c 3 python3 padding.py "$DISK/lastcopy" || true
    [ "$(date +%H%M)" -lt 430 ] || [ -e "$DISK/lastcopy-backups/lastcopy-$(date +%F).db" ] || backup || true
  done
}

# Before a new version touches the history.
backup || echo "Lastcopy: the history backup failed, check the disk" >&2
# After a power cut a .torrent just added can be left empty, and Transmission would never write it again.
find "$TRANSMISSION/torrents" -name "*.torrent" -size 0 -delete
engine=
rm -f /config/transmission-add /config/transmission-remove
start_engine() {
  nice -n 10 ionice -c 3 transmission-daemon -f -g "$TRANSMISSION" &
  engine=$!
}
is_on() { [ ! -s "$CHOICE_FILE" ] || ! grep -q "^no" "$CHOICE_FILE"; }
! is_on || start_engine
nice -n 10 python3 lastcopy.py &
page=$!
chores &
# What the page asks for. A torrent in Transmission's list means an archive in care: then it stays.
requests() {
  if [ -e /config/transmission-add ]; then
    echo yes > "$CHOICE_FILE"
    [ -n "$engine" ] || start_engine
  elif [ -e /config/transmission-remove ]; then
    if [ -n "$(find "$TRANSMISSION/torrents" "$TRANSMISSION/resume" -type f 2>/dev/null | head -n 1)" ]; then
      echo "yes busy" > "$CHOICE_FILE"
    else
      echo no > "$CHOICE_FILE"
      [ -z "$engine" ] || { kill "$engine"; wait "$engine" || true; }
      engine=
    fi
  fi
  rm -f /config/transmission-add /config/transmission-remove
}
stop() {
  trap - TERM INT
  # shellcheck disable=SC2046
  kill $(jobs -p) 2>/dev/null
  # shellcheck disable=SC2086
  wait $page $engine
}
trap 'stop || true; exit 0' TERM INT
outcome=0
while kill -0 "$page" 2>/dev/null && { [ -z "$engine" ] || kill -0 "$engine" 2>/dev/null; }; do
  requests
  sleep 2 &
  wait $! || true
done
kill -0 "$page" 2>/dev/null || wait "$page" || outcome=$?
[ -z "$engine" ] || kill -0 "$engine" 2>/dev/null || wait "$engine" || outcome=$?
echo "Lastcopy: a service stopped, closing the container" >&2
stop || true
exit $((outcome ? outcome : 1))
