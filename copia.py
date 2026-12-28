"""Copia lo storico (custode.db) sul disco: la scheda SD è il pezzo che si rompe prima.

copia.py ARCHIVIO CARTELLA
"""
import os
import re
import sqlite3
import sys
import time
from contextlib import closing

TIENI = 7
NOME = re.compile(r"custode-\d{4}-\d\d-\d\d\.db")


def copie(cartella):
    """Le copie, dalla più vecchia."""
    try:
        return sorted(n for n in os.listdir(cartella) if NOME.fullmatch(n))
    except OSError:
        return []


def ultima(cartella):
    """Quando è stata fatta l'ultima copia, None se non ce n'è."""
    try:
        return max((os.stat(f"{cartella}/{n}").st_mtime for n in copie(cartella)), default=None)
    except OSError:
        return None


def copia(archivio, cartella, giorno):
    """Copia anche mentre Custode scrive. Le vecchie si tolgono solo dopo che la nuova è stata riletta."""
    fatta, provvisoria = f"{cartella}/custode-{giorno}.db", f"{cartella}/in-corso.db"
    if os.path.exists(provvisoria):  # rimasta da una copia interrotta
        os.unlink(provvisoria)
    with closing(sqlite3.connect(f"file:{archivio}?mode=ro", uri=True, timeout=60)) as da, \
            closing(sqlite3.connect(provvisoria)) as a:
        da.backup(a)
        esito = a.execute("PRAGMA integrity_check").fetchone()[0]
    if esito != "ok":
        os.unlink(provvisoria)
        raise sqlite3.DatabaseError(f"copia non buona: {esito}")
    os.replace(provvisoria, fatta)
    for n in copie(cartella)[:-TIENI]:
        os.unlink(f"{cartella}/{n}")
    return fatta


if __name__ == "__main__":
    os.umask(0o077)
    if os.path.exists(sys.argv[1]):  # appena installato non c'è ancora
        print("copiato in", copia(sys.argv[1], sys.argv[2], time.strftime("%Y-%m-%d")))
