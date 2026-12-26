#!/bin/sh
# Spegne e toglie Custode, solo le sue cose: sudo sh /opt/custode/disinstalla.sh
systemctl disable --now custode custode-scarica custode-riempitivi.timer
ufw delete allow proto tcp from 192.168.1.0/24 to 192.168.1.50 port 8100
rm -f /etc/systemd/system/custode.service /etc/systemd/system/custode-scarica.service /etc/systemd/system/custode-riempitivi.*
systemctl daemon-reload
rm -rf /opt/custode /etc/custode /var/lib/custode /var/lib/custode-scarica
userdel custode
echo "Custode tolto. I file scaricati restano in /srv/storage/custode."
