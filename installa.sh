#!/bin/sh
# Su lampone, dalla cartella del codice: sudo sh installa.sh
set -eu
cd "$(dirname "$0")"
id custode >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin custode
install -d -m 755 /opt/custode
install -d -m 750 -g custode /etc/custode
install -m 644 academic.py argomenti.py argomenti.json archivio.py cervello.py config.py custode.py fonti.py motore.py riempitivi.py sciop.py siti.py stato.py tracker.py web.py \
  pagina.html pagina.js adotta.html adotta.js carattere.woff2 /opt/custode/
install -m 755 disinstalla.sh /opt/custode/
install -m 755 chiave.py /usr/local/sbin/custode-chiave
[ -e /etc/custode/custode.conf ] || install -m 640 -g custode custode.conf /etc/custode/
if [ ! -e /etc/custode/segreti.conf ]; then
  umask 077
  python3 - > /etc/custode/segreti.conf <<'PY'
import secrets
print(f"[segreti]\ncanale_ntfy = custode-{secrets.token_hex(24)}\npassword = {secrets.token_urlsafe(12)}")
PY
  chgrp custode /etc/custode/segreti.conf
  chmod 640 /etc/custode/segreti.conf
fi
# Il pacchetto avvierebbe un suo Transmission sulla porta di quello di casa: lo blocco prima.
systemctl mask transmission-daemon
command -v transmission-daemon >/dev/null || apt-get install -y --no-install-recommends transmission-daemon
mountpoint -q /srv/storage && install -d -m 755 -o custode -g custode /srv/storage/custode
install -d -m 700 -o custode -g custode /var/lib/custode-scarica
[ -e /var/lib/custode-scarica/settings.json ] || install -m 600 -o custode -g custode scarica.json /var/lib/custode-scarica/settings.json
install -m 644 custode.service custode-scarica.service custode-riempitivi.service custode-riempitivi.timer /etc/systemd/system/
ufw allow proto tcp from 192.168.1.0/24 to 192.168.1.50 port 8100 comment 'custode pagina'
systemctl daemon-reload
systemctl enable custode custode-scarica
systemctl enable --now custode-riempitivi.timer
systemctl start custode-scarica  # se scarica già, non lo interrompo
systemctl restart custode
