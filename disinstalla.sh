#!/bin/sh
# Spegne e toglie Custode, solo le sue cose: sudo sh /opt/custode/disinstalla.sh
systemctl disable --now custode
ufw delete allow proto tcp from 192.168.1.0/24 to 192.168.1.50 port 8100
rm -f /etc/systemd/system/custode.service
systemctl daemon-reload
rm -rf /opt/custode /etc/custode /var/lib/custode
userdel custode
echo "Custode tolto."
