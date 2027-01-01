#!/bin/sh
# On the Raspberry, from the code folder: sudo sh install.sh
# Address, network, disk and ports are under [home], in /etc/lastcopy/lastcopy.conf.
set -eu
cd "$(dirname "$0")"
CONF=/etc/lastcopy/lastcopy.conf
TRANSMISSION=/var/lib/lastcopy-download/settings.json
CHOICE_FILE=/etc/lastcopy/transmission-choice  # "yes", "package" = installed by this script, "no" = the user's own app
# Messages: in Italian if the terminal is in Italian, otherwise in English.
say() { case "${LC_ALL:-${LANG:-}}" in it*) echo "$2" ;; *) echo "$1" ;; esac; }
prepare() { python3 -B prepare.py "$@"; }

[ "$PWD" != /opt/lastcopy ] || { say "Lastcopy is installed in /opt/lastcopy: download the code to another folder, and run this from there. Nothing was changed." "Lastcopy si installa in /opt/lastcopy: scarica il codice in un'altra cartella e lancia questo da lì. Non ho cambiato niente."; exit 1; }
[ "$(id -u)" = 0 ] || { say "This needs sudo: sudo sh install.sh" "Serve sudo: sudo sh install.sh"; exit 1; }
for p in systemctl apt-get ip mountpoint; do
  command -v "$p" >/dev/null || { say "$p is missing: Lastcopy needs a Linux with systemd and apt. Nothing was changed." "Manca $p: Lastcopy ha bisogno di un Linux con systemd e apt. Non ho cambiato niente."; exit 1; }
done
# Asked once, and only if somebody is there to answer. Updates keep the choice; an installation from before the question has Transmission.
CHOICE=yes
if [ -s "$CHOICE_FILE" ]; then
  read -r CHOICE _ < "$CHOICE_FILE" || true
elif [ ! -e /etc/systemd/system/lastcopy-download.service ] && [ -t 0 ]; then
  say "Lastcopy needs a program that downloads and shares torrents.
  1) Set it up for me (default)
  2) I'll connect my own app" "A Lastcopy serve un programma che scarica e condivide i torrent.
  1) Preparalo tu (consigliato)
  2) Collego la mia app"
  printf '[1] '
  read -r answer || answer=1
  [ "$answer" != 2 ] || CHOICE=no
fi
case "$CHOICE" in yes | no | package) ;; *) CHOICE=yes ;; esac
# Transmission 3 does not know the private socket Lastcopy uses: everything would seem fine, but nothing would download.
if [ "$CHOICE" = no ]; then
  T=
elif command -v transmission-daemon >/dev/null; then
  T=$(transmission-daemon --version 2>&1 | sed -n 's/^transmission-daemon \([0-9]*\).*/\1/p')
else
  T=$(LC_ALL=C apt-cache policy transmission-daemon | sed -n 's/^ *Candidate: \([0-9]*\).*/\1/p')
fi
case "$T" in 1 | 2 | 3)
  say "Lastcopy needs Transmission 4, and this system has version $T. Use Debian 13, a Raspberry Pi OS based on it, or Docker. Nothing was changed." "Lastcopy ha bisogno di Transmission 4, e questo sistema ha la $T. Usa Debian 13, un Raspberry Pi OS basato su quello, oppure Docker. Non ho cambiato niente."
  exit 1 ;;
esac
id lastcopy >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin lastcopy
install -d -m 750 -g lastcopy /etc/lastcopy
[ -e "$CONF" ] || install -m 640 -g lastcopy lastcopy.conf /etc/lastcopy/
# The settings are checked first: if they are wrong it stops here, before touching the services.
prepare complete "$CONF"
VALUES=$(prepare values "$CONF")
eval "$VALUES"
mountpoint -q "$DISK" || say "Warning: no disk is mounted at $DISK. Lastcopy downloads nothing until there is one. If your disk is somewhere else, change 'disk' in $CONF and run this script again." "Attenzione: in $DISK non è montato nessun disco. Lastcopy non scarica finché non c'è. Se il tuo disco è altrove, cambia 'disk' in $CONF e rilancia questo script."

if [ -n "$VPN" ]; then
  refuse() { say "Lastcopy: $1. Nothing was changed." "Lastcopy: $2. Non ho cambiato niente."; exit 1; }
  [ -e "/sys/class/net/$VPN" ] || refuse "there is no $VPN interface, turn the VPN on first" "l'interfaccia $VPN non c'è, accendi prima la VPN"
  ip -4 route show table 7100 2>/dev/null | grep -q "^default.* $VPN" || refuse "Table = 7100 is missing from the $VPN configuration" "manca Table = 7100 nella configurazione di $VPN"
  # Some kernels cannot block interfaces, and systemd ignores it: test it instead of trusting it.
  systemd-run --quiet --wait --pipe -p RestrictNetworkInterfaces=lo -p WorkingDirectory="$PWD" \
    python3 -B prepare.py is_blocked "$CONF" || refuse "this system cannot block traffic outside the VPN" "questo sistema non sa bloccare il traffico fuori dalla VPN"
fi

install -d -m 755 /opt/lastcopy
install -m 644 academic.py apps.py backup.py brain.py config.py connection.py contents.py disk.py engine.py languages.py lastcopy.py lists.py mine.py padding.py pauses.py sciop.py sites.py sources.py state.py store.py topics.py tracker.py web.py languages.json topics.json citations.json curated.json withdrawn.json recommended.json \
  page.html page.js mine.js adopt.html adopt.js language.js dodo.js icon.svg font.woff2 font-license.txt LICENSE /opt/lastcopy/
install -m 755 uninstall.sh plug.sh transmission.sh /opt/lastcopy/
install -m 755 account.py /usr/local/sbin/lastcopy-key
install -m 755 update.sh /usr/local/sbin/lastcopy-update
if [ ! -s /etc/lastcopy/secrets.conf ]; then  # it takes its name only when it is whole
  (umask 077; prepare secrets > /etc/lastcopy/secrets.conf.new)
  chgrp lastcopy /etc/lastcopy/secrets.conf.new
  chmod 640 /etc/lastcopy/secrets.conf.new
  mv /etc/lastcopy/secrets.conf.new /etc/lastcopy/secrets.conf
fi
# If you already use Transmission, yours is not touched. Otherwise the package would start one on its own: block that first.
if [ "$CHOICE" != no ] && ! command -v transmission-daemon >/dev/null; then
  systemctl mask transmission-daemon
  apt-get install -y --no-install-recommends transmission-daemon
  CHOICE=package  # only then can it be removed, one day
fi
echo "$CHOICE" > "$CHOICE_FILE"
chmod 644 "$CHOICE_FILE"
! mountpoint -q "$DISK" || install -d -m 755 -o lastcopy -g lastcopy "$DISK/lastcopy"
! mountpoint -q "$DISK" || install -d -m 700 -o lastcopy -g lastcopy "$DISK/lastcopy-backups"

NEW=$(mktemp -d)
trap 'rm -rf "$NEW"' EXIT
prepare generate "$CONF" "$NEW"
if [ "$CHOICE" != no ]; then
  install -d -m 700 -o lastcopy -g lastcopy /var/lib/lastcopy-download
  # Not as root: Transmission can write in there, and could have left a link to somewhere else.
  runuser -u lastcopy -- install -d -m 700 /var/lib/lastcopy-download/torrents
fi
if [ "$CHOICE" = no ]; then
  :
elif [ ! -e "$TRANSMISSION" ]; then
  install -m 600 -o lastcopy -g lastcopy "$NEW/transmission.json" "$TRANSMISSION"
else
  outcome=0
  prepare transmission "$CONF" "$TRANSMISSION" || outcome=$?
  case $outcome in
    0) ;;
    3) systemctl stop lastcopy-download  # while running it would write the old values back
       prepare transmission "$CONF" "$TRANSMISSION" yes ;;
    *) exit "$outcome" ;;
  esac
fi
install -m 644 "$NEW/lastcopy.service" "$NEW/lastcopy-padding.service" "$NEW/lastcopy-backup.service" lastcopy-padding.timer lastcopy-backup.timer lastcopy-disk@.service lastcopy-transmission.service lastcopy-transmission.path /etc/systemd/system/
if [ "$CHOICE" != no ]; then
  install -m 644 "$NEW/lastcopy-download.service" /etc/systemd/system/
elif [ -e /etc/systemd/system/lastcopy-download.service ]; then
  systemctl disable --now lastcopy-download
  rm -f /etc/systemd/system/lastcopy-download.service
  systemctl reset-failed lastcopy-download 2>/dev/null || true
fi
install -m 644 99-lastcopy.rules /etc/udev/rules.d/
! command -v udevadm >/dev/null || udevadm control --reload || true

VPN_PART=/etc/systemd/system/lastcopy-download.service.d/vpn.conf
if [ -n "$VPN" ] && [ "$CHOICE" != no ]; then
  if ! cmp -s "$NEW/vpn.conf" "$VPN_PART" || ! cmp -s "$NEW/resolv.conf" /etc/lastcopy/resolv.conf; then
    systemctl stop lastcopy-download
    install -D -m 644 "$NEW/vpn.conf" "$VPN_PART"
    install -m 644 "$NEW/resolv.conf" /etc/lastcopy/resolv.conf
  fi
elif [ -e "$VPN_PART" ]; then
  systemctl stop lastcopy-download 2>/dev/null || true
  rm -f "$VPN_PART"
  rmdir --ignore-fail-on-non-empty "${VPN_PART%/*}"
  for v in 4 6; do for p in 5100 5101; do ip "-$v" rule del pref "$p" 2>/dev/null || true; done; done
fi

READINGS=/etc/systemd/system/lastcopy.service.d/readings.conf
if [ -e "$NEW/readings.conf" ]; then
  install -D -m 644 "$NEW/readings.conf" "$READINGS"
elif [ -e "$READINGS" ]; then
  rm -f "$READINGS"
  rmdir --ignore-fail-on-non-empty "${READINGS%/*}"
  for v in 4 6; do ip "-$v" rule del pref 5102 2>/dev/null || true; done
fi

# The current rule is written down, so that changing address or uninstalling removes exactly that one.
RULE="$NETWORK $ADDRESS $PORT"
if [ -e /etc/lastcopy/firewall ] && [ "$(cat /etc/lastcopy/firewall)" != "$RULE" ]; then
  read -r network address port < /etc/lastcopy/firewall
  ! command -v ufw >/dev/null || ufw delete allow proto tcp from "$network" to "$address" port "$port"
  rm -f /etc/lastcopy/firewall
fi
# Without ufw there is nothing to open: web.py checks who can see the page anyway.
if command -v ufw >/dev/null; then
  ufw allow proto tcp from "$NETWORK" to "$ADDRESS" port "$PORT" comment 'lastcopy page'
  echo "$RULE" > /etc/lastcopy/firewall
fi

systemctl daemon-reload
systemctl enable lastcopy
[ "$CHOICE" = no ] || systemctl enable lastcopy-download
systemctl enable --now lastcopy-padding.timer lastcopy-backup.timer lastcopy-transmission.path
# Before the new version touches the history.
systemctl start lastcopy-backup || say "Warning: the history backup failed. Check the disk: journalctl -u lastcopy-backup" "Attenzione: la copia dello storico non è riuscita. Controlla il disco: journalctl -u lastcopy-backup"
# If it is already downloading, it is not interrupted. Without the disk it cannot start: that is not a reason to stop halfway.
[ "$CHOICE" = no ] || systemctl start lastcopy-download || { ! mountpoint -q "$DISK" || exit 1; say "Warning: downloads are off until the disk is connected. Then: sudo systemctl start lastcopy-download" "Attenzione: i download restano spenti finché il disco non è collegato. Poi: sudo systemctl start lastcopy-download"; }
systemctl restart lastcopy
# The whole code stays here: if an update goes wrong, lastcopy-update goes back to this one.
if [ "$PWD" != /opt/lastcopy/source ]; then
  rm -rf /opt/lastcopy/source
  install -d -m 755 /opt/lastcopy/source
  tar -c --exclude=./.git --exclude=__pycache__ . | tar -x --no-same-owner -C /opt/lastcopy/source
fi
say "Page: http://$ADDRESS:$PORT
Password: sudo grep password /etc/lastcopy/secrets.conf" "Pagina: http://$ADDRESS:$PORT
Password: sudo grep password /etc/lastcopy/secrets.conf"
[ "$CHOICE" != no ] || say "Connect your app: http://$ADDRESS:$PORT/#engine" "Collega la tua app: http://$ADDRESS:$PORT/#engine"
