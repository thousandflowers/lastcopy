#!/usr/bin/env python3
"""Collega custode al tuo account Academic Torrents: chiede la chiave API senza mostrarla, la prova e la salva.

Uso, sul Raspberry: sudo custode-chiave
"""
import configparser
import getpass
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/custode")  # questo file è installato da solo in /usr/local/sbin
from lingue import dico  # noqa: E402

SEGRETI = "/etc/custode/segreti.conf"
PROVA = "https://academictorrents.com/apiv2/test"


def pulisci(testo):
    """Accetta uid=..;pass=.. scritto con ; oppure &, con o senza virgolette. None se non è una chiave."""
    uid = re.search(r"\buid\W{1,4}(\d+)", testo)
    chiave = re.search(r"\bpass\W{1,4}([0-9A-Za-z]{16,128})\b", testo)
    return f"uid={uid[1]};pass={chiave[1]}" if uid and chiave else None


def nome_utente(cookie, prova=PROVA):
    r = urllib.request.Request(prova, headers={"User-Agent": "custode"})
    r.add_unredirected_header("Cookie", cookie)
    with urllib.request.urlopen(r, timeout=30) as risposta:
        trovato = re.search(r"Your username is (\S+)", risposta.read(20000).decode("utf-8", "replace"))
    return trovato[1] if trovato else None


def salva(cookie, percorso=SEGRETI):
    c = configparser.ConfigParser(interpolation=None)
    with open(percorso, encoding="utf-8") as f:
        c.read_file(f)
    c["segreti"]["academic"] = cookie
    vecchio, nuovo = os.stat(percorso), percorso + ".nuovo"
    with open(os.open(nuovo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        c.write(f)
    os.chown(nuovo, vecchio.st_uid, vecchio.st_gid)
    os.chmod(nuovo, vecchio.st_mode & 0o777)
    os.replace(nuovo, percorso)


def main():
    if os.geteuid() != 0:
        sys.exit(dico("Serve sudo: sudo custode-chiave"))
    print(dico("Incolla la chiave API di Academic Torrents e premi Invio. Non si vede niente mentre incolli: è normale."))
    cookie = pulisci(getpass.getpass(dico("Chiave: ")))
    if not cookie:
        numero = input(dico("Non trovo uid e pass insieme. Scrivi il tuo uid (solo il numero): ")).strip()
        cookie = pulisci(f"uid={numero};pass={getpass.getpass(dico('Ora incolla solo il pass: ')).strip()}")
    if not cookie:
        sys.exit(dico("Non è una chiave valida, non ho salvato niente"))
    try:
        utente = nome_utente(cookie)
    except (OSError, urllib.error.URLError) as e:
        sys.exit(dico("Academic Torrents non risponde ({0}), non ho salvato niente", type(e).__name__))
    if not utente:
        sys.exit(dico("Academic Torrents non riconosce la chiave, non ho salvato niente"))
    salva(cookie)
    subprocess.run(["systemctl", "restart", "custode"], check=True)
    print(dico("Fatto: Custode è collegato all'account {0}", utente))


if __name__ == "__main__":
    main()
