#!/bin/sh
# Adds or removes Lastcopy's own Transmission. lastcopy-transmission.service starts it when the page leaves a request.
# It takes no parameters and never reads what is in the request: the only two things it can do are written here.
set -u
DATA=/var/lib/lastcopy
CHOICE_FILE=/etc/lastcopy/transmission-choice
CODE=/opt/lastcopy/source  # owned by root, left there by install.sh
export DEBIAN_FRONTEND=noninteractive

note() { echo "$1" > "$CHOICE_FILE"; chmod 644 "$CHOICE_FILE"; }
# A torrent in Transmission's own list means an archive in care: this does not trust what the page says.
is_empty() { [ -z "$(find /var/lib/lastcopy-download/torrents /var/lib/lastcopy-download/resume -type f 2>/dev/null | head -n 1)" ]; }

add() {
  [ "$1" = no ] || return 0
  apt-get update || true
  note yes
  sh "$CODE/install.sh" < /dev/null || note "no failed"
}

remove() {
  [ "$1" != no ] || return 0
  is_empty || { note "$1 busy"; return 0; }  # without stopping anything
  systemctl stop lastcopy-download
  if ! is_empty; then
    systemctl start lastcopy-download
    note "$1 busy"
    return 0
  fi
  note no
  if ! sh "$CODE/install.sh" < /dev/null; then
    note "$1 failed"
    systemctl start lastcopy-download
    return 0
  fi
  # Only the package this script installed, only if nobody uses it: still blocked, not running, and no other package needs it (dpkg refuses).
  if [ "$1" = package ] && [ "$(systemctl is-enabled transmission-daemon 2>/dev/null)" = masked ] && ! pgrep -x transmission-da >/dev/null; then
    dpkg --remove transmission-daemon && systemctl unmask transmission-daemon || true
  fi
}

# In a function: install.sh replaces this file while it runs.
main() {
  trap 'rm -f "$DATA/transmission-add" "$DATA/transmission-remove"' EXIT
  choice=yes
  [ ! -s "$CHOICE_FILE" ] || read -r choice _ < "$CHOICE_FILE"
  if [ -e "$DATA/transmission-remove" ]; then remove "$choice"
  elif [ -e "$DATA/transmission-add" ]; then add "$choice"; fi
}
main
exit 0
