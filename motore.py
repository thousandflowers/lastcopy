"""Il pezzo che scarica e condivide. La VPN, se c'è, la impone il servizio (custode-vpn.conf): qui si guarda solo se è accesa."""
import base64
import http.client
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

import siti
from academic import PREFISSO
from config import VERSIONE

SOCKET = "/run/custode-scarica/rpc.sock"
TORRENT_MASSIMO = 50_000_000  # byte del file .torrent


class MotoreErrore(Exception):
    """Il motore non ha eseguito il comando."""


class SenzaVPN:
    """Non scarica e non condivide niente: solo osservazione."""
    configurato = False
    vpn = False

    def pronto(self):
        return False

    def aggiungi(self, scelta):
        raise MotoreErrore("in attesa della VPN")

    def rimuovi(self, hash_):
        raise MotoreErrore("in attesa della VPN")

    def stato(self):
        return {}

    def ferma(self, download, tutto, fermi=()):
        pass

    def limiti(self, upload_kbs, peer, download_kbs=0):
        pass

    def firma(self, hash_):
        return None

    def copie(self, hash_):
        return []

    def raggiungibile(self):
        return None

    def ricontrolla(self, hash_):
        raise MotoreErrore("in attesa della VPN")


class _Presa(http.client.HTTPConnection):
    def __init__(self, percorso):
        super().__init__("localhost", timeout=60)
        self.percorso = percorso

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.percorso)


def _prendi(url, cookie=""):
    r = urllib.request.Request(url, headers={"User-Agent": f"custode/{VERSIONE}"})
    if cookie:  # se il sito rimanda altrove, la chiave non lo segue
        r.add_unredirected_header("Cookie", cookie)
    with urllib.request.urlopen(r, timeout=60) as risposta:
        return risposta.read(TORRENT_MASSIMO + 1)


def scarica_torrent(s, base="https://sciop.net", academic="https://academictorrents.com", cookie=""):
    """I byte del file .torrent, oppure un link magnet. cookie: la chiave API di Academic Torrents, così il torrent risulta ospitato dal tuo account."""
    if s.get("raccolta", "").startswith(PREFISSO):
        # Senza ".torrent" in fondo: con quello il sito dà una copia in cache, uguale per tutti e senza il tuo account.
        return _controlla(_prendi(f"{academic}/download/{urllib.parse.quote(s['hash'])}", cookie))
    sito = siti.di(s.get("raccolta", ""))
    if sito:
        indirizzo = sito.file(s)
        return indirizzo if indirizzo.startswith("magnet:") else _controlla(_prendi(indirizzo))
    try:
        t = json.loads(_prendi(f"{base}/api/v1/uploads/{urllib.parse.quote(s['corto'])}"))["torrent"]
        # L'indirizzo usa il codice v2 quando c'è, anche se lo sciame si riconosce dal v1.
        codice, nome = t.get("v2_infohash") or t["v1_infohash"], t["file_name"]
        dati = _prendi(f"{base}/torrents/{urllib.parse.quote(codice)}/{urllib.parse.quote(nome)}")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise MotoreErrore(f"SciOp: risposta inattesa, {type(e).__name__}") from e
    return _controlla(dati)


def annuncio_personale(hash_, cookie, academic="https://academictorrents.com"):
    """L'indirizzo del tracker con il tuo account, None se Academic Torrents non ha questo torrent."""
    try:
        dati = scarica_torrent({"hash": hash_, "raccolta": PREFISSO}, academic=academic, cookie=cookie)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    m = re.search(rb"\d+:(https?://[\w./:-]+/announce\.php\?passkey=[0-9A-Za-z]{32})", dati)
    return m[1].decode() if m else None


def _controlla(dati):
    if len(dati) > TORRENT_MASSIMO or not dati.startswith(b"d"):
        raise MotoreErrore("file .torrent non valido")
    return dati


class Transmission:
    """Il Transmission di Custode (custode-scarica.service), non quello di casa."""
    configurato = True

    def __init__(self, presa, cartella, scarica=scarica_torrent, annuncio=None, vpn=""):
        self.vpn = vpn
        self.annuncio = annuncio
        self.presa, self.cartella, self.scarica, self.sessione = presa, cartella, scarica, ""

    def _chiedi(self, metodo, **argomenti):
        corpo = json.dumps({"method": metodo, "arguments": argomenti})
        for _ in range(2):  # la prima volta risponde 409 con il codice di sessione da usare
            c = _Presa(self.presa)
            try:
                c.request("POST", "/transmission/rpc", corpo, {"X-Transmission-Session-Id": self.sessione})
                r = c.getresponse()
                testo = r.read()
            except (OSError, http.client.HTTPException) as e:
                raise MotoreErrore(f"Transmission non risponde: {type(e).__name__}") from e
            finally:
                c.close()
            if r.status != 409:
                break
            self.sessione = r.getheader("X-Transmission-Session-Id", "")
        try:
            d = json.loads(testo)
        except ValueError as e:
            raise MotoreErrore(f"Transmission: risposta {r.status}") from e
        if d.get("result") != "success":
            raise MotoreErrore(f"Transmission: {d.get('result')}")
        return d.get("arguments", {})

    def _torrent(self):
        return self._chiedi("torrent-get", fields=["hashString", "leftUntilDone", "sizeWhenDone", "uploadedEver",
                                                   "rateDownload", "status", "peersConnected", "metadataPercentComplete"])["torrents"]

    def pronto(self):
        if self.vpn and not os.path.exists(f"/sys/class/net/{self.vpn}"):
            raise MotoreErrore("la VPN è spenta")
        self._chiedi("session-get", fields=["version"])
        return True

    def aggiungi(self, scelta):
        dati = self.scarica(scelta)
        cosa = {"filename": dati} if isinstance(dati, str) else {"metainfo": base64.b64encode(dati).decode()}
        d = self._chiedi("torrent-add", **cosa, **{"download-dir": f"{self.cartella}/{scelta['hash']}"})
        nuovo = d.get("torrent-added")
        t = nuovo or d.get("torrent-duplicate") or {}
        if t.get("hashString") != scelta["hash"]:
            if nuovo:
                self.rimuovi(nuovo["hashString"])
            raise MotoreErrore("il torrent ricevuto è diverso da quello scelto")

    def rimuovi(self, hash_):
        """Toglie il torrent e SOLO i suoi file, che stanno in una cartella tutta sua."""
        self._chiedi("torrent-remove", ids=[hash_], **{"delete-local-data": True})

    @staticmethod
    def _senza_elenco(t):
        """Un magnet appena aggiunto: finché non arriva l'elenco dei file, Transmission dice che mancano 0 byte."""
        return t.get("metadataPercentComplete", 1) < 1

    def stato(self):
        """mancano è None se ancora non si sa."""
        return {t["hashString"]: {"mancano": None if self._senza_elenco(t) else t["leftUntilDone"], "caricati": t["uploadedEver"],
                                  "velocita": t["rateDownload"], "totale": t["sizeWhenDone"],
                                  "in_controllo": t["status"] in (1, 2),
                                  "peer": t["peersConnected"]} for t in self._torrent()}

    def ricontrolla(self, hash_):
        """Rilegge tutti i file e li confronta con il torrent. I pezzi rovinati Transmission li riscarica da solo."""
        self._chiedi("torrent-verify", ids=[hash_])

    def raggiungibile(self):
        """Se da internet si arriva alla porta. Lo prova il servizio del progetto Transmission. None = non si sa."""
        def aperta(protocollo):
            try:
                return bool(self._chiedi("port-test", ip_protocol=protocollo).get("port-is-open"))
            except MotoreErrore:
                return None
        return {"porta": self._chiedi("session-get", fields=["peer-port"]).get("peer-port"),
                "ipv4": aperta("ipv4"), "ipv6": aperta("ipv6")}

    def copie(self, hash_):
        """Quante copie complete dice ogni tracker, dal più basso. Chi non risponde non c'è."""
        viste = {}
        for t in self._chiedi("torrent-get", ids=[hash_], fields=["trackerStats"])["torrents"]:
            for r in t["trackerStats"]:
                if r["seederCount"] >= 0:
                    nome = r["host"].split("//")[-1].rsplit(":", 1)[0]  # lo stesso tracker può avere più porte
                    viste[nome] = max(viste.get(nome, 0), r["seederCount"])
        return sorted(viste.values())

    def ferma(self, download, tutto, fermi=()):
        """download=True ferma solo i download, tutto=True anche la condivisione, fermi = quelli fermati a mano."""
        a_mano, fermi, attivi = set(fermi), [], []
        for t in self._torrent():
            da_fermare = tutto or t["hashString"] in a_mano or (download and (t["leftUntilDone"] > 0 or self._senza_elenco(t)))
            if da_fermare != (t["status"] == 0):
                (fermi if da_fermare else attivi).append(t["hashString"])
        if fermi:
            self._chiedi("torrent-stop", ids=fermi)
        if attivi:
            self._chiedi("torrent-start", ids=attivi)

    def firma(self, hash_):
        """Aggiunge il tracker con il tuo account. True fatto, False non esiste lì, None nessun account collegato."""
        if not self.annuncio:
            return None
        url = self.annuncio(hash_)
        if not url:
            return False
        t = self._chiedi("torrent-get", ids=[hash_], fields=["trackerList"])["torrents"]
        if not t:
            raise MotoreErrore("torrent sparito")
        # Tolgo lo stesso tracker senza account, così non mi annuncio due volte.
        altri = [r for r in t[0]["trackerList"].splitlines() if r.split("?")[0] != url.split("?")[0]]
        self._chiedi("torrent-set", ids=[hash_], trackerList="\n".join([*altri, "", url]).strip())
        return True

    def limiti(self, upload_kbs, peer, download_kbs=0):
        """download_kbs=0 vuol dire senza limite."""
        self._chiedi("session-set", **{"speed-limit-up": upload_kbs, "speed-limit-up-enabled": True,
                                       "peer-limit-global": peer, "speed-limit-down": download_kbs,
                                       "speed-limit-down-enabled": download_kbs > 0})
