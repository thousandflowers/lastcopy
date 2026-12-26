#!/usr/bin/env python3
"""Custode: tiene al sicuro i torrent di SciOp con pochi seeder.

custode.py            avvia il servizio
custode.py rapporto   stampa cosa sceglierebbe adesso e perché
"""
import logging
import os
import sys
import threading
import time
import urllib.request

import sciop
import stato
from archivio import Archivio
from cervello import Cervello, gb
from config import ConfigErrata, leggi_conf, leggi_segreti
from motore import SenzaVPN
from web import crea_server

CONF = os.environ.get("CUSTODE_CONF", "/etc/custode")
DATI = os.environ.get("STATE_DIRECTORY", "/var/lib/custode")
DISCO = "/srv/storage"
INDIRIZZO = ("192.168.1.50", 8100)
RETE = ["192.168.1.0/24"]
OGNI = 300
log = logging.getLogger("custode")


def spazio():
    if not os.path.ismount(DISCO):
        raise OSError("disco non montato")
    s = os.statvfs(DISCO)
    return s.f_bavail * s.f_frsize, s.f_blocks * s.f_frsize


def ntfy(canale):
    def avvisa(testo):
        try:
            r = urllib.request.Request("https://ntfy.sh/" + canale, data=testo.encode(), method="POST")
            with urllib.request.urlopen(r, timeout=20):
                return True
        except OSError as e:  # senza canale nel registro
            log.warning("avviso non partito: %s", type(e).__name__)
            return False
    return avvisa


def un_giro(cv):
    ora = time.time()
    try:
        cv.partenza = leggi_conf(f"{CONF}/custode.conf")
        cv.a.annota("errore_config", "")
    except ConfigErrata as e:  # resto con l'ultima configurazione buona
        log.error("%s", e)
        cv.a.annota("errore_config", e)
    if cv.lettura_dovuta(ora):
        try:
            uploads, raccolte = sciop.leggi()
            cv.lettura_riuscita(ora, uploads, raccolte)
            log.info("lettura salvata: %d torrent", len(uploads))
        except sciop.SciopErrore as e:
            cv.lettura_fallita(ora, str(e))
    cv.giro(time.time())


def servizio():
    segreti = leggi_segreti(f"{CONF}/segreti.conf")
    # Per aggiungere la VPN: un'altra classe in motore.py al posto di SenzaVPN().
    cv = Cervello(Archivio(f"{DATI}/custode.db"), SenzaVPN(), ntfy(segreti["canale_ntfy"]), spazio,
                  leggi_conf(f"{CONF}/custode.conf"))
    server = crea_server(INDIRIZZO, cv, segreti["password"], RETE)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("pagina su http://%s:%d", *INDIRIZZO)
    while True:
        try:
            un_giro(cv)
        except Exception:  # un giro storto non deve spegnere il servizio
            log.exception("giro fallito")
        time.sleep(OGNI)


def rapporto():
    cv = Cervello(Archivio(f"{DATI}/custode.db"), SenzaVPN(), lambda _: False, spazio,
                  leggi_conf(f"{CONF}/custode.conf"))
    s = stato.costruisci(cv, time.time())
    print(f"Letture: {s['letture']}, ultima {s['ultima_lettura']}, VPN {s['vpn']}")
    for titolo, chiave in (("SCELTI", "prossimi"), ("TROPPO GRANDI, 1 SEEDER", "troppo_grandi"),
                           ("SENZA SEEDER", "senza_seeder")):
        print(f"\n{titolo}: {len(s[chiave])}, {gb(sum(v['byte'] for v in s[chiave]))}")
        for v in s[chiave]:
            print(f"- {v['nome']} [{v['raccolta']}] {v.get('perche') or gb(v['byte'])}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    rapporto() if sys.argv[1:] == ["rapporto"] else servizio()
