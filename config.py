"""Legge custode.conf e segreti.conf. Se qualcosa non torna, errore chiaro."""
import configparser
from dataclasses import dataclass

GIB = 2**30


class ConfigErrata(ValueError):
    pass


@dataclass(frozen=True)
class Conf:
    approvate: frozenset
    massimo_totale: int
    massimo_per_torrent: int
    liberi_minimi: int
    upload_giorno: int
    upload_notte: int
    notte_da: int
    notte_a: int
    peer_massimi: int
    automatico: bool
    pausa: bool

    def upload_kbs(self, ora_del_giorno):
        return self.upload_notte if self.notte_da <= ora_del_giorno < self.notte_a else self.upload_giorno


def leggi_conf(percorso):
    c = configparser.ConfigParser(interpolation=None)
    try:
        with open(percorso, encoding="utf-8") as f:
            c.read_file(f)
        vietate = set(c["raccolte"].get("vietate", "").split())
        modalita = c["modo"]["modalita"].strip().lower()
        if modalita not in ("proponi", "automatico"):
            raise ValueError("modalita deve essere proponi o automatico")
        pausa = c["modo"]["pausa"].strip().lower()
        if pausa not in ("si", "sì", "no"):
            raise ValueError("pausa deve essere si o no")
        numeri = {k: c["spazio"].getfloat(k) for k in ("massimo_totale", "massimo_per_torrent", "liberi_minimi")}
        orari = {k: c["orari"].getint(k) for k in
                 ("upload_giorno", "upload_notte", "notte_da", "notte_a", "peer_massimi")}
        for k, v in {**numeri, **orari}.items():
            if v is None or not 0 <= v < 1e6:
                raise ValueError(f"{k} manca o non è valido")
        return Conf(approvate=frozenset(set(c["raccolte"]["approvate"].split()) - vietate),
                    automatico=modalita == "automatico", pausa=pausa != "no",
                    **{k: int(v * GIB) for k, v in numeri.items()}, **orari)
    except (OSError, KeyError, ValueError, configparser.Error) as e:
        raise ConfigErrata(f"custode.conf: {e}") from e


def leggi_segreti(percorso):
    c = configparser.ConfigParser(interpolation=None)
    try:
        with open(percorso, encoding="utf-8") as f:
            c.read_file(f)
        s = {k: c["segreti"][k].strip() for k in ("canale_ntfy", "password")}
    except (OSError, KeyError, configparser.Error) as e:
        raise ConfigErrata("segreti.conf manca o è incompleto") from e
    if not all(s.values()):
        raise ConfigErrata("segreti.conf ha un valore vuoto")
    return s
