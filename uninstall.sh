#!/bin/sh
# Stops and removes Lastcopy, only its own things: sudo sh /opt/lastcopy/uninstall.sh
# Messages: in Italian if the terminal is in Italian, otherwise in English.
say() { case "${LC_ALL:-${LANG:-}}" in it*) echo "$2" ;; *) echo "$1" ;; esac; }
for u in lastcopy-transmission.path lastcopy lastcopy-download lastcopy-padding.timer lastcopy-backup.timer; do
  systemctl disable --now "$u" 2>/dev/null  # lastcopy-download is missing if you connected your own app
done
if command -v ufw >/dev/null && [ -e /etc/lastcopy/firewall ]; then
  read -r network address port < /etc/lastcopy/firewall
  ufw delete allow proto tcp from "$network" to "$address" port "$port"
fi
disk=$(sed -n 's/^disk *= *//p' /etc/lastcopy/lastcopy.conf)
rm -f /etc/systemd/system/lastcopy.service /etc/systemd/system/lastcopy-download.service /etc/systemd/system/lastcopy-padding.* /etc/systemd/system/lastcopy-backup.* /etc/systemd/system/lastcopy-disk@.service /etc/systemd/system/lastcopy-transmission.* /etc/udev/rules.d/99-lastcopy.rules
if [ -e /etc/systemd/system/lastcopy-download.service.d/vpn.conf ]; then
  rm -f /etc/systemd/system/lastcopy-download.service.d/vpn.conf
  rmdir /etc/systemd/system/lastcopy-download.service.d
  if [ -e /etc/systemd/system/lastcopy.service.d/readings.conf ]; then
    rm -f /etc/systemd/system/lastcopy.service.d/readings.conf
    rmdir /etc/systemd/system/lastcopy.service.d
  fi
  for v in 4 6; do for p in 5100 5101 5102; do ip "-$v" rule del pref "$p" 2>/dev/null; done; done
fi
systemctl daemon-reload
rm -f /usr/local/sbin/lastcopy-key /usr/local/sbin/lastcopy-update
rm -rf /opt/lastcopy /etc/lastcopy /var/lib/lastcopy /var/lib/lastcopy-download
userdel lastcopy
say "Lastcopy removed. Downloaded files stay in ${disk:-/srv/storage}/lastcopy, history backups in ${disk:-/srv/storage}/lastcopy-backups." "Lastcopy tolto. I file scaricati restano in ${disk:-/srv/storage}/lastcopy, le copie dello storico in ${disk:-/srv/storage}/lastcopy-backups."
[ "$(systemctl is-enabled transmission-daemon 2>/dev/null)" != masked ] || say "The transmission-daemon package stays installed and blocked. If you want to use it: sudo systemctl unmask transmission-daemon" "Il pacchetto transmission-daemon resta installato e bloccato. Se vuoi usarlo: sudo systemctl unmask transmission-daemon"
