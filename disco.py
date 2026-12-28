"""Se il disco sta bene. Un disco USB può sparire e restare "montato": lo spazio libero sembra normale, i file no."""
import os
import re


# Dal 6.x, dopo un errore ext4 lascia scritto "rw" e aggiunge emergency_ro.
BLOCCATO = {"ro", "emergency_ro", "shutdown"}


def _montato(disco, radice):
    """(numero del dispositivo, nome, opzioni del filesystem) dell'ultimo montaggio lì, None se non c'è."""
    trovato = None
    with open(f"{radice}/proc/self/mountinfo", encoding="utf-8") as f:
        for riga in f:
            prima, _, dopo = riga.partition(" - ")
            campi, fs = prima.split(), dopo.split()
            if re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), campi[4]) == disco:
                trovato = campi[2], os.path.basename(fs[1]), fs[2].split(",")
    return trovato


def guasto(disco, radice=""):
    """Perché il disco non si può usare, oppure None."""
    m = _montato(disco, radice)
    if not m:
        return "non è montato"
    numero, _, opzioni = m
    # I dispositivi con 0 davanti non sono dischi veri (tmpfs, btrfs): lì non c'è niente da cercare.
    if not numero.startswith("0:") and not os.path.exists(f"{radice}/sys/dev/block/{numero}"):
        return "è stato staccato"
    # Le opzioni del filesystem, non quelle del servizio, che vede sempre il disco in sola lettura.
    if BLOCCATO.intersection(opzioni):
        return "è passato in sola lettura, di solito per un errore"
    return None


def errori(disco, radice=""):
    """Quanti errori ha segnato ext4 dall'ultimo controllo del disco. 0 se non si sa."""
    m = _montato(disco, radice)
    try:
        with open(f"{radice}/sys/fs/ext4/{m[1]}/errors_count", encoding="ascii") as f:
            return int(f.read())
    except (OSError, ValueError, TypeError):
        return 0
