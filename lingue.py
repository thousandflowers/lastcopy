"""Le traduzioni di avvisi, pagina e terminale, dallo stesso file. La frase italiana fa da chiave."""
import json
import os
import re

QUI = os.path.dirname(os.path.abspath(__file__))
LINGUE = ("it", "en", "zh", "ru")  # dalla seconda in poi, nell'ordine delle colonne di lingue.json
with open(os.path.join(QUI, "lingue.json"), encoding="utf-8") as _f:
    PAROLE = json.load(_f)


def traduci(frase, lingua):
    return PAROLE[frase][LINGUE.index(lingua) - 1] if lingua != "it" and frase in PAROLE else frase


def dico(frase, *valori):
    """Una frase per il terminale: in italiano se il terminale è in italiano, altrimenti in inglese."""
    lingua = "it" if (os.environ.get("LC_ALL") or os.environ.get("LANG", "")).startswith("it") else "en"
    frase = traduci(frase, lingua)
    return re.sub(r"\{(\d)\}", lambda m: str(valori[int(m[1])]), frase)


def errore(testo):
    """Un errore già scritto in italiano, con dentro altri errori: lo ritrovo dalla forma della frase."""
    if testo in PAROLE:
        return dico(testo)
    for frase in PAROLE:
        if frase.startswith(("custode.conf", "{0} manca")) and "{0}" in frase:
            m = re.fullmatch(re.escape(frase).replace(r"\{0\}", "(.+)"), testo)
            if m:
                return dico(frase, errore(m[1]))
    return testo
