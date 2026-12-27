#!/bin/sh
# Spegne e toglie Custode, solo le sue cose: sudo sh /opt/custode/disinstalla.sh
systemctl disable --now custode custode-scarica custode-riempitivi.timer
if read -r rete indirizzo porta < /etc/custode/firewall; then
  ufw delete allow proto tcp from "$rete" to "$indirizzo" port "$porta"
fi
disco=$(sed -n 's/^disco *= *//p' /etc/custode/custode.conf)
rm -f /etc/systemd/system/custode.service /etc/systemd/system/custode-scarica.service /etc/systemd/system/custode-riempitivi.*
systemctl daemon-reload
rm -rf /opt/custode /etc/custode /var/lib/custode /var/lib/custode-scarica
userdel custode
echo "Custode tolto. I file scaricati restano in ${disco:-/srv/storage}/custode."
