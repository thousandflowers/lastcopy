"""Di cosa parla una fonte. Le parole di ogni argomento stanno in argomenti.json: per cambiarli si tocca solo quello."""
import json
import os
import re
from functools import lru_cache

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "argomenti.json"), encoding="utf-8") as f:
    ARGOMENTI = json.load(f)


def _regola(parole):
    """'climat*' prende tutte le parole che cominciano così. Il trattino vale anche come spazio."""
    pezzi = [re.escape(p.rstrip("*")).replace(r"\-", "[ -]") + (r"\w*" if p.endswith("*") else "") for p in parole.split()]
    return re.compile(rf"(?<![\w])(?:{'|'.join(pezzi)})(?!\w)", re.I)


REGOLE = {a["id"]: _regola(a["parole"]) for a in ARGOMENTI}


@lru_cache(maxsize=4096)  # la pagina richiede l'elenco spesso, e su un Raspberry rifare i conti si sente
def di(principale, riserva=""):
    """Gli argomenti trovati in titolo ed etichette. Solo se lì non c'è niente guardo la descrizione."""
    for testo in (principale, riserva):
        trovati = [a for a, regola in REGOLE.items() if regola.search(testo)]
        if trovati:
            return trovati
    return []
