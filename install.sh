#!/bin/sh
# Sul Raspberry, dalla cartella del codice: sudo sh installa.sh
# Indirizzo, rete, disco e porte stanno in [casa], in /etc/custode/custode.conf.
set -eu
cd "$(dirname "$0")"
CONF=/etc/custode/custode.conf
TRASMISSIONE=/var/lib/custode-scarica/settings.json
# I messaggi: in italiano se il terminale è in italiano, altrimenti in inglese.
dico() { case "${LC_ALL:-${LANG:-}}" in it*) echo "$1" ;; *) echo "$2" ;; esac; }
prepara() { python3 -B prepara.py "$@"; }

[ "$(id -u)" = 0 ] || { dico "Serve sudo: sudo sh installa.sh" "This needs sudo: sudo sh installa.sh"; exit 1; }
for p in systemctl apt-get ip mountpoint; do
  command -v "$p" >/dev/null || { dico "Manca $p: Custode ha bisogno di un Linux con systemd e apt. Non ho cambiato niente." "$p is missing: Custode needs a Linux with systemd and apt. Nothing was changed."; exit 1; }
done
id custode >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin custode
install -d -m 750 -g custode /etc/custode
[ -e "$CONF" ] || install -m 640 -g custode custode.conf /etc/custode/
# Prima controllo la configurazione: se è sbagliata mi fermo qui e non ho toccato i servizi.
prepara completa "$CONF"
VALORI=$(prepara valori "$CONF")
eval "$VALORI"
mountpoint -q "$DISCO" || dico "Attenzione: in $DISCO non è montato nessun disco. Custode non scarica finché non c'è. Se il tuo disco è altrove, cambia 'disco' in $CONF e rilancia questo script." "Warning: no disk is mounted at $DISCO. Custode downloads nothing until there is one. If your disk is somewhere else, change 'disco' in $CONF and run this script again."

if [ -n "$VPN" ]; then
  ferma() { dico "Custode: $1. Non ho cambiato niente." "Custode: $2. Nothing was changed."; exit 1; }
  [ -e "/sys/class/net/$VPN" ] || ferma "l'interfaccia $VPN non c'è, accendi prima la VPN" "there is no $VPN interface, turn the VPN on first"
  ip -4 route show table 7100 2>/dev/null | grep -q "^default.* $VPN" || ferma "manca Table = 7100 nella configurazione di $VPN" "Table = 7100 is missing from the $VPN configuration"
  # Alcuni kernel non sanno bloccare le interfacce, e systemd lo ignora: provo, invece di fidarmi.
  systemd-run --quiet --wait --pipe -p RestrictNetworkInterfaces=lo -p WorkingDirectory="$PWD" \
    python3 -B prepara.py bloccato "$CONF" || ferma "questo sistema non sa bloccare il traffico fuori dalla VPN" "this system cannot block traffic outside the VPN"
fi

install -d -m 755 /opt/custode
install -m 644 academic.py argomenti.py argomenti.json lingue.json archivio.py cervello.py config.py copia.py custode.py disco.py fonti.py lingue.py motore.py riempitivi.py sciop.py siti.py stato.py tracker.py web.py \
  pagina.html pagina.js adotta.html adotta.js lingua.js carattere.woff2 carattere-licenza.txt LICENSE /opt/custode/
install -m 755 disinstalla.sh /opt/custode/
install -m 755 chiave.py /usr/local/sbin/custode-chiave
install -m 755 aggiorna.sh /usr/local/sbin/custode-aggiorna
if [ ! -e /etc/custode/segreti.conf ]; then
  (umask 077
  python3 - > /etc/custode/segreti.conf <<'PY'
import secrets
print(f"[segreti]\ncanale_ntfy = custode-{secrets.token_hex(24)}\npassword = {secrets.token_urlsafe(12)}")
PY
  )
  chgrp custode /etc/custode/segreti.conf
  chmod 640 /etc/custode/segreti.conf
fi
# Il pacchetto avvierebbe un suo Transmission sulla porta di quello di casa: lo blocco prima.
systemctl mask transmission-daemon
command -v transmission-daemon >/dev/null || apt-get install -y --no-install-recommends transmission-daemon
! mountpoint -q "$DISCO" || install -d -m 755 -o custode -g custode "$DISCO/custode"
! mountpoint -q "$DISCO" || install -d -m 700 -o custode -g custode "$DISCO/custode-copie"

NUOVI=$(mktemp -d)
trap 'rm -rf "$NUOVI"' EXIT
prepara genera "$CONF" "$NUOVI"
install -d -m 700 -o custode -g custode /var/lib/custode-scarica /var/lib/custode-scarica/torrents
if [ ! -e "$TRASMISSIONE" ]; then
  install -m 600 -o custode -g custode "$NUOVI/scarica.json" "$TRASMISSIONE"
else
  esito=0
  prepara transmission "$CONF" "$TRASMISSIONE" || esito=$?
  case $esito in
    0) ;;
    3) systemctl stop custode-scarica  # da acceso riscriverebbe il file con i valori vecchi
       prepara transmission "$CONF" "$TRASMISSIONE" si ;;
    *) exit "$esito" ;;
  esac
fi
install -m 644 "$NUOVI/custode.service" "$NUOVI/custode-scarica.service" "$NUOVI/custode-riempitivi.service" "$NUOVI/custode-copia.service" custode-riempitivi.timer custode-copia.timer /etc/systemd/system/

AGGIUNTA=/etc/systemd/system/custode-scarica.service.d/vpn.conf
if [ -n "$VPN" ]; then
  if ! cmp -s "$NUOVI/vpn.conf" "$AGGIUNTA" || ! cmp -s "$NUOVI/resolv.conf" /etc/custode/resolv.conf; then
    systemctl stop custode-scarica
    install -D -m 644 "$NUOVI/vpn.conf" "$AGGIUNTA"
    install -m 644 "$NUOVI/resolv.conf" /etc/custode/resolv.conf
  fi
elif [ -e "$AGGIUNTA" ]; then
  systemctl stop custode-scarica
  rm -f "$AGGIUNTA" /etc/custode/resolv.conf
  rmdir --ignore-fail-on-non-empty "${AGGIUNTA%/*}"
  for v in 4 6; do for p in 5100 5101; do ip "-$v" rule del pref "$p" 2>/dev/null || true; done; done
fi

LETTURE=/etc/systemd/system/custode.service.d/letture.conf
if [ -e "$NUOVI/letture.conf" ]; then
  install -D -m 644 "$NUOVI/letture.conf" "$LETTURE"
elif [ -e "$LETTURE" ]; then
  rm -f "$LETTURE"
  rmdir --ignore-fail-on-non-empty "${LETTURE%/*}"
  for v in 4 6; do ip "-$v" rule del pref 5102 2>/dev/null || true; done
fi

# La regola di adesso resta scritta, così se cambi indirizzo o disinstalli tolgo proprio quella.
REGOLA="$RETE $INDIRIZZO $PORTA"
if [ -e /etc/custode/firewall ] && [ "$(cat /etc/custode/firewall)" != "$REGOLA" ]; then
  read -r rete indirizzo porta < /etc/custode/firewall
  ! command -v ufw >/dev/null || ufw delete allow proto tcp from "$rete" to "$indirizzo" port "$porta"
  rm -f /etc/custode/firewall
fi
# Senza ufw non c'è niente da aprire: chi può vedere la pagina lo controlla comunque web.py.
if command -v ufw >/dev/null; then
  ufw allow proto tcp from "$RETE" to "$INDIRIZZO" port "$PORTA" comment 'custode pagina'
  echo "$REGOLA" > /etc/custode/firewall
fi

systemctl daemon-reload
systemctl enable custode custode-scarica
systemctl enable --now custode-riempitivi.timer custode-copia.timer
# Prima che la versione nuova tocchi lo storico.
systemctl start custode-copia || dico "Attenzione: la copia dello storico non è riuscita. Controlla il disco: journalctl -u custode-copia" "Warning: the history backup failed. Check the disk: journalctl -u custode-copia"
systemctl start custode-scarica  # se scarica già, non lo interrompo
systemctl restart custode
# Il codice intero resta qui: se un aggiornamento va male, custode-aggiorna torna a questo.
if [ "$PWD" != /opt/custode/sorgente ]; then
  rm -rf /opt/custode/sorgente
  install -d -m 755 /opt/custode/sorgente
  tar -c --exclude=./.git --exclude=__pycache__ . | tar -x --no-same-owner -C /opt/custode/sorgente
fi
dico "Pagina: http://$INDIRIZZO:$PORTA
Password: sudo grep password /etc/custode/segreti.conf" "Page: http://$INDIRIZZO:$PORTA
Password: sudo grep password /etc/custode/segreti.conf"
