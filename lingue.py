"""Le traduzioni degli avvisi sul telefono e della pagina, dallo stesso file. La frase italiana fa da chiave."""
import json
import os

QUI = os.path.dirname(os.path.abspath(__file__))
LINGUE = ("it", "en", "zh", "ru")  # dalla seconda in poi, nell'ordine delle colonne di lingue.json
with open(os.path.join(QUI, "lingue.json"), encoding="utf-8") as _f:
    PAROLE = json.load(_f)


def traduci(frase, lingua):
    return PAROLE[frase][LINGUE.index(lingua) - 1] if lingua != "it" and frase in PAROLE else frase
