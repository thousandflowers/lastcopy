#!/bin/sh
# Spegne e toglie Custode, solo le sue cose: sudo sh /opt/custode/disinstalla.sh
# I messaggi: in italiano se il terminale è in italiano, altrimenti in inglese.
dico() { case "${LC_ALL:-${LANG:-}}" in it*) echo "$1" ;; *) echo "$2" ;; esac; }
systemctl disable --now custode custode-scarica custode-riempitivi.timer custode-copia.timer
if command -v ufw >/dev/null && [ -e /etc/custode/firewall ]; then
  read -r rete indirizzo porta < /etc/custode/firewall
  ufw delete allow proto tcp from "$rete" to "$indirizzo" port "$porta"
fi
disco=$(sed -n 's/^disco *= *//p' /etc/custode/custode.conf)
rm -f /etc/systemd/system/custode.service /etc/systemd/system/custode-scarica.service /etc/systemd/system/custode-riempitivi.* /etc/systemd/system/custode-copia.*
if [ -e /etc/systemd/system/custode-scarica.service.d/vpn.conf ]; then
  rm -f /etc/systemd/system/custode-scarica.service.d/vpn.conf
  rmdir /etc/systemd/system/custode-scarica.service.d
  if [ -e /etc/systemd/system/custode.service.d/letture.conf ]; then
    rm -f /etc/systemd/system/custode.service.d/letture.conf
    rmdir /etc/systemd/system/custode.service.d
  fi
  for v in 4 6; do for p in 5100 5101 5102; do ip "-$v" rule del pref "$p" 2>/dev/null; done; done
fi
systemctl daemon-reload
rm -f /usr/local/sbin/custode-chiave /usr/local/sbin/custode-aggiorna
rm -rf /opt/custode /etc/custode /var/lib/custode /var/lib/custode-scarica
userdel custode
dico "Custode tolto. I file scaricati restano in ${disco:-/srv/storage}/custode, le copie dello storico in ${disco:-/srv/storage}/custode-copie.
Il pacchetto transmission-daemon resta installato e bloccato. Se lo usi tu: sudo systemctl unmask transmission-daemon" "Custode removed. Downloaded files stay in ${disco:-/srv/storage}/custode, history backups in ${disco:-/srv/storage}/custode-copie.
The transmission-daemon package stays installed and blocked. If you use it yourself: sudo systemctl unmask transmission-daemon"
