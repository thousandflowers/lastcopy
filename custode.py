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
from functools import partial

import academic
import copia
import disco as salute
import sciop
import siti
import stato
from archivio import Archivio
from cervello import Cervello, gb
from config import VERSIONE, ConfigErrata, leggi_casa, leggi_conf, leggi_segreti
from lingue import dico
from motore import SOCKET, SenzaVPN, Transmission, annuncio_personale, scarica_torrent
from web import crea_server

CONF = os.environ.get("CUSTODE_CONF", "/etc/custode")
DATI = os.environ.get("STATE_DIRECTORY", "/var/lib/custode")
OGNI = 300
log = logging.getLogger("custode")


def spazio(disco):
    guasto = salute.guasto(disco)
    if guasto:
        raise OSError(f"il disco {guasto}")
    s = os.statvfs(disco)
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


def con_academic(cv, uploads, raccolte):
    """Aggiunge Academic Torrents. Se non risponde si va avanti con SciOp: le sue proposte tornano alla lettura dopo."""
    try:
        altri, collezioni = academic.leggi(cv.conf.approvate)
        cv.a.annota("errore_academic", "")
    except academic.AcademicErrore as e:
        log.warning("Academic Torrents non letto: %s", e)
        cv.a.annota("errore_academic", f"Academic Torrents non letto, {e}")
        return uploads, raccolte
    # Lo stesso torrent può stare in tutti e due: vale SciOp, che controlla più tracker.
    gia = {u["hash"] for u in uploads}
    return uploads + [u for u in altri if u["hash"] not in gia], raccolte + collezioni


def con_siti(cv, uploads, raccolte, ora):
    """Aggiunge LinuxTracker, Lichess, OpenFace, Arch Linux e Wikimedia, solo per i gruppi accesi."""
    altri, gruppi, errori = siti.leggi(cv.a, cv.conf.approvate, ora)
    cv.a.annota("errore_siti", "; ".join(sorted(set(errori))))
    gia = {u["hash"] for u in uploads}
    return uploads + [u for u in altri if u["hash"] not in gia], raccolte + gruppi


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
            uploads, raccolte = con_siti(cv, *con_academic(cv, *sciop.leggi()), ora)
            cv.lettura_riuscita(ora, uploads, raccolte)
            log.info("lettura salvata: %d torrent", len(uploads))
        except sciop.SciopErrore as e:
            cv.lettura_fallita(ora, str(e))
    cv.giro(time.time())
    cv.controlla_porta(time.time())
    cv.fonti.aggiorna_catalogo(time.time())


def servizio():
    casa = leggi_casa(f"{CONF}/custode.conf")
    segreti = leggi_segreti(f"{CONF}/segreti.conf")
    chiave = segreti["academic"]
    motore = Transmission(SOCKET, casa.cartella, scarica=partial(scarica_torrent, cookie=chiave),
                          annuncio=partial(annuncio_personale, cookie=chiave) if chiave else None,
                          vpn=casa.vpn)
    cv = Cervello(Archivio(f"{DATI}/custode.db"), motore, ntfy(segreti["canale_ntfy"]), partial(spazio, casa.disco),
                  leggi_conf(f"{CONF}/custode.conf"), errori_disco=partial(salute.errori, casa.disco),
                  ultima_copia=partial(copia.ultima, casa.copie))
    server = crea_server((casa.indirizzo, casa.porta), cv, segreti["password"], [casa.rete])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Custode %s, pagina su http://%s:%d", VERSIONE, casa.indirizzo, casa.porta)
    while True:
        try:
            un_giro(cv)
        except Exception:  # un giro storto non deve spegnere il servizio
            log.exception("giro fallito")
        time.sleep(OGNI)


def rapporto():
    cv = Cervello(Archivio(f"{DATI}/custode.db"), SenzaVPN(), lambda _: False,
                 partial(spazio, leggi_casa(f"{CONF}/custode.conf").disco),
                  leggi_conf(f"{CONF}/custode.conf"))
    s = stato.costruisci(cv, time.time())
    if not s["letture"]:
        return print(dico("Nessuna lettura, per ora: la prima arriva pochi minuti dopo l'avvio, le prime scelte dopo circa un giorno."))
    print(dico("Letture: {0}, l'ultima {1}", s["letture"], s["ultima_lettura"]))
    for titolo, chiave in ((dico("Scelti"), "prossimi"), (dico("Una sola copia, ma troppo grandi"), "troppo_grandi"),
                           (dico("Senza copie complete"), "senza_seeder")):
        print(f"\n{titolo}: {len(s[chiave])}, {gb(sum(v['byte'] for v in s[chiave]))}")
        for v in s[chiave]:
            print(f"- {v['nome']} [{v['raccolta']}] {v.get('perche') or gb(v['byte'])}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    rapporto() if sys.argv[1:] == ["rapporto"] else servizio()
