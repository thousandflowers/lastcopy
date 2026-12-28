"""Le parti di installa.sh che dipendono da [casa] in custode.conf.

prepara.py completa CONF             riempie indirizzo e rete se mancano
prepara.py valori CONF               stampa i valori per lo script
prepara.py genera CONF CARTELLA      scrive servizi e scarica.json
prepara.py bloccato CONF             riesce solo se da qui non esce niente in rete
prepara.py transmission CONF FILE    esce con 3 se le impostazioni di Transmission vanno cambiate
prepara.py transmission CONF FILE si le cambia (a Transmission fermo: quando si spegne riscrive il file)
"""
import ipaddress
import json
import os
import pwd
import re
import socket
import subprocess
import sys

from config import ConfigErrata, leggi_casa
from lingue import errore

QUI = os.path.dirname(os.path.abspath(__file__))
MODELLI = ("custode.service", "custode-scarica.service", "custode-riempitivi.service", "custode-copia.service", "scarica.json")
DA_CAMBIARE = 3


def trova_rete():
    """L'indirizzo con cui questo computer esce, e la sua rete. Non manda niente: legge solo le rotte."""
    def ip(*a):
        return json.loads(subprocess.run(["ip", "-j", "-4", *a], check=True, capture_output=True, text=True).stdout)
    try:
        rotta = ip("route", "get", "1.1.1.1")[0]
        for a in ip("addr", "show", "dev", rotta["dev"])[0]["addr_info"]:
            if a["local"] == rotta["prefsrc"]:
                return {"indirizzo": a["local"], "rete": str(ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network)}
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError):
        pass
    raise ConfigErrata("non trovo l'indirizzo di questo computer: scrivi indirizzo e rete in [casa], in custode.conf")


def _sezione(testo):
    """[casa] fino alla sezione dopo, oppure None."""
    return re.search(r"(?ms)^\[casa\][^\n]*\n.*?(?=^\[|\Z)", testo)


def completa(percorso, trova=trova_rete):
    with open(percorso, encoding="utf-8") as f:
        prima = testo = f.read()
    if not _sezione(testo):  # installazione di prima che esistesse [casa]
        with open(f"{QUI}/custode.conf", encoding="utf-8") as f:
            testo = _sezione(f.read())[0].rstrip() + "\n\n" + testo
    s = _sezione(testo)
    vuoti = re.findall(r"(?m)^(indirizzo|rete)[ \t]*=[ \t]*$", s[0])
    if vuoti:
        nuova, trovati = s[0], trova()
        for k in vuoti:
            nuova = re.sub(rf"(?m)^{k}[ \t]*=[ \t]*$", f"{k} = {trovati[k]}", nuova)
        testo = testo[:s.start()] + nuova + testo[s.end():]
    if testo != prima:
        _riscrivi(percorso, testo)


def _riscrivi(percorso, testo):
    """Tutto o niente, con lo stesso proprietario e gli stessi permessi."""
    vecchio, nuovo = os.stat(percorso), percorso + ".nuovo"
    with open(os.open(nuovo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(testo)
    os.chown(nuovo, vecchio.st_uid, vecchio.st_gid)
    os.chmod(nuovo, vecchio.st_mode & 0o777)
    os.replace(nuovo, percorso)


def montaggio(disco):
    """/mnt/usb-1 -> mnt-usb\\x2d1.mount, come systemd-escape."""
    return disco[1:].replace("-", r"\x2d").replace("/", "-") + ".mount"


def genera(casa, dove):
    for nome in MODELLI:
        with open(f"{QUI}/{nome}", encoding="utf-8") as f:
            testo = f.read().replace("@DISCO@", casa.disco).replace("@MONTAGGIO@", montaggio(casa.disco))
        if nome == "scarica.json":
            testo = json.dumps(aggiorna_transmission(json.loads(testo), casa), indent=2) + "\n"
        with open(f"{dove}/{nome}", "w", encoding="utf-8") as f:
            f.write(testo)


def genera_vpn(casa, dove, uid):
    def modello(nome):
        with open(f"{QUI}/{nome}", encoding="utf-8") as f:
            return f.read().replace("@VPN@", casa.vpn).replace("@UID@", str(uid))
    file = {"vpn.conf": modello("custode-vpn.conf"), "resolv.conf": f"nameserver {casa.vpn_dns}\n"}
    if casa.letture_solo_vpn:
        file["letture.conf"] = modello("custode-letture.conf")
    for nome, contenuto in file.items():
        with open(f"{dove}/{nome}", "w", encoding="utf-8") as f:
            f.write(contenuto)


def bloccato():
    """True se da qui non esce niente. Il pacchetto è per un indirizzo riservato agli esempi: non arriva a nessuno."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.sendto(b"x", ("192.0.2.1", 9))
        except PermissionError:
            return True
    return False


def aggiorna_transmission(impostazioni, casa):
    """Le impostazioni nuove, None se vanno già bene. I nomi hanno - oppure _ a seconda della versione."""
    nuove = dict(impostazioni)
    for nome, valore in (("peer-port", casa.porta_torrent), ("download-dir", casa.cartella)):
        altro = nome.replace("-", "_")
        nuove[altro if altro in nuove else nome] = valore
    return None if nuove == impostazioni else nuove


def main(cosa, conf, *resto):
    if cosa == "completa":
        return completa(conf)
    casa = leggi_casa(conf)
    if cosa == "valori":  # leggi_casa lascia passare solo caratteri innocui per la shell
        print(f"INDIRIZZO={casa.indirizzo} PORTA={casa.porta} RETE={casa.rete} DISCO={casa.disco} VPN={casa.vpn}")
    elif cosa == "genera":
        genera(casa, *resto)
        if casa.vpn:
            genera_vpn(casa, *resto, pwd.getpwnam("custode").pw_uid)
    elif cosa == "bloccato":
        sys.exit(0 if bloccato() else 1)
    elif cosa == "transmission":
        with open(resto[0], encoding="utf-8") as f:
            nuove = aggiorna_transmission(json.load(f), casa)
        if nuove and resto[1:] == ("si",):
            _riscrivi(resto[0], json.dumps(nuove, indent=4) + "\n")
        elif nuove:
            sys.exit(DA_CAMBIARE)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ConfigErrata, OSError, ValueError) as e:
        sys.exit(f"Custode: {errore(str(e))}")
