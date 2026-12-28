"""Legge custode.conf e segreti.conf. Se qualcosa non torna, errore chiaro."""
import configparser
import ipaddress
import re
from dataclasses import dataclass

VERSIONE = "0.2.0"  # la stessa del tag e di CHANGELOG.md
GB = 10**9
LIBERI_ALMENO = 10  # GB: sotto, il disco dei film rischia di riempirsi


class ConfigErrata(ValueError):
    pass


@dataclass(frozen=True)
class Casa:
    """Dove gira Custode: vale dall'avvio, e installa.sh ne ricava firewall e servizi."""
    indirizzo: str
    porta: int
    rete: str
    disco: str
    porta_torrent: int
    vpn: str = ""
    vpn_dns: str = ""
    letture_solo_vpn: bool = False

    @property
    def cartella(self):
        return self.disco + "/custode"

    @property
    def copie(self):
        return self.disco + "/custode-copie"


@dataclass(frozen=True)
class Conf:
    approvate: frozenset
    vietate: frozenset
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
    nomi: dict

    def notte(self, ora_del_giorno):
        da, a = self.notte_da, self.notte_a  # la notte può passare la mezzanotte, per esempio dalle 23 alle 6
        return da <= ora_del_giorno < a if da <= a else ora_del_giorno >= da or ora_del_giorno < a

    def upload_kbs(self, ora_del_giorno):
        return self.upload_notte if self.notte(ora_del_giorno) else self.upload_giorno


def controlla_spazio(testi, capienza):
    """I tre valori scritti nella pagina -> byte. ConfigErrata se sono impossibili."""
    nomi = {"massimo_totale": "lo spazio di Custode", "liberi_minimi": "lo spazio da lasciare libero",
            "massimo_per_torrent": "il massimo per torrent"}
    v = {}
    for k, nome in nomi.items():
        t = str(testi.get(k, "")).strip()
        if not (t.isascii() and t.isdigit() and len(t) <= 6 and int(t) > 0):
            raise ConfigErrata(f"{nome} deve essere un numero intero di GB, maggiore di zero")
        v[k] = int(t) * GB
    if v["liberi_minimi"] < LIBERI_ALMENO * GB:
        raise ConfigErrata(f"lascia liberi almeno {LIBERI_ALMENO} GB")
    if v["massimo_per_torrent"] > v["massimo_totale"]:
        raise ConfigErrata("un torrent non può essere più grande di tutto lo spazio di Custode")
    if v["massimo_totale"] + v["liberi_minimi"] > capienza:
        raise ConfigErrata(f"spazio di Custode più spazio libero superano il disco, che è di {capienza // GB} GB")
    return v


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
                    vietate=frozenset(vietate),
                    automatico=modalita == "automatico", pausa=pausa != "no",
                    nomi=dict(c["nomi"]) if c.has_section("nomi") else {},
                    **{k: int(v * GB) for k, v in numeri.items()}, **orari)
    except (OSError, KeyError, ValueError, configparser.Error) as e:
        raise ConfigErrata(f"custode.conf: {e}") from e


def _porta(testo):
    # Sotto 1024 servirebbe root, e i servizi non lo sono.
    if not re.fullmatch(r"[0-9]{4,5}", testo) or not 1024 <= int(testo) <= 65535:
        raise ValueError("le porte vanno da 1024 a 65535")
    return int(testo)


def _disco(testo):
    # Finisce negli script e nei servizi: solo caratteri che lì non hanno un significato.
    if not re.fullmatch(r"(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+", testo):
        raise ValueError("disco deve essere un percorso intero, senza spazi, per esempio /srv/storage")
    if testo.split("/")[1] in ("home", "root", "tmp", "run", "dev", "proc", "sys"):
        raise ValueError("i servizi di Custode non vedono quella cartella: monta il disco in /srv, /mnt o /media")
    return testo


def _vpn(nome, dns, letture):
    if letture.lower() not in ("", "no", "si", "sì"):
        raise ValueError("letture_solo_vpn deve essere si o no")
    solo = letture.lower() in ("si", "sì")
    if not nome:
        if solo:
            raise ValueError("letture_solo_vpn = si ha bisogno di vpn")
        return {}
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", nome) or nome == "lo":
        raise ValueError("vpn deve essere il nome di un'interfaccia, per esempio wg-vpn")
    if not dns:
        raise ValueError("con vpn serve anche vpn_dns, l'indirizzo del DNS della VPN")
    return {"vpn": nome, "vpn_dns": str(ipaddress.IPv4Address(dns)), "letture_solo_vpn": solo}


def leggi_casa(percorso):
    c = configparser.ConfigParser(interpolation=None)
    try:
        with open(percorso, encoding="utf-8") as f:
            c.read_file(f)
        v = {k: c["casa"][k].strip() for k in ("indirizzo", "porta", "rete", "disco", "porta_torrent")}
        indirizzo, rete = ipaddress.IPv4Address(v["indirizzo"]), ipaddress.IPv4Network(v["rete"])
        if indirizzo not in rete:
            raise ValueError("indirizzo non fa parte di rete")
        return Casa(indirizzo=str(indirizzo), porta=_porta(v["porta"]), rete=str(rete),
                    disco=_disco(v["disco"]), porta_torrent=_porta(v["porta_torrent"]),
                    **_vpn(*(c["casa"].get(k, "").strip() for k in ("vpn", "vpn_dns", "letture_solo_vpn"))))
    except (OSError, KeyError, ValueError, configparser.Error) as e:
        raise ConfigErrata(f"custode.conf, [casa]: {e}. Correggi e rilancia installa.sh") from e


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
    return {**s, "academic": c["segreti"].get("academic", "").strip()}  # facoltativo: lo mette custode-chiave
