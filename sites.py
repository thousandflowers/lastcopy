"""Gli altri siti da cui custode sa leggere: LinuxTracker, Lichess, OpenFace, Arch Linux e le vecchie copie di Wikipedia.

Ogni sito ha dei gruppi (una distribuzione, una variante di scacchi...) che nella pagina si accendono come fonti.
Gli elenchi cambiano poco e si tengono una settimana; le copie si chiedono ogni volta.
"""
import base64
import hashlib
import html
import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import tracker
from academic import AcademicErrore as SitoErrore
from config import VERSIONE

ELENCO_OGNI = 7 * 86400
PAUSA = 1.5
UNITA = {"KB": 2**10, "MB": 2**20, "GB": 2**30, "TB": 2**40}
log = logging.getLogger("custode")


def _apri(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"custode/{VERSIONE}"}), timeout=60)


def _leggi(url, massimo=10_000_000):
    try:
        with _apri(url) as r:
            return r.read(massimo)
    except (OSError, http.client.HTTPException) as e:
        raise SitoErrore(f"{url.split('/')[2]}: {type(e).__name__}") from e


def misura(testo):
    """'7.7 GB' -> byte."""
    m = re.fullmatch(r"([\d.,]+)\s*([KMGT]B)", testo.strip())
    return int(float(m[1].replace(",", "")) * UNITA[m[2]]) if m else None


def _pulito(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def impronta(dati):
    """Hash v1 e byte totali di un file .torrent."""
    def salta(i):
        c = dati[i:i + 1]
        if c == b"i":
            return dati.index(b"e", i) + 1
        if c in (b"l", b"d"):
            i += 1
            while dati[i:i + 1] != b"e":
                i = salta(i)
            return i + 1
        due = dati.index(b":", i)
        return due + 1 + int(dati[i:due])
    i = 1
    while dati[i:i + 1] != b"e":
        fine_chiave = salta(i)
        fine = salta(fine_chiave)
        if dati[i:fine_chiave] == b"4:info":
            info = dati[fine_chiave:fine]
            return hashlib.sha1(info).hexdigest(), sum(int(n) for n in re.findall(rb"6:lengthi(\d+)e", info))
        i = fine
    raise ValueError("file .torrent senza info")


class Sito:
    """Un sito con elenco stabile e copie chieste ai tracker."""
    prefisso = nome = ""
    tracker = ()
    peso_a_parole = False  # True se il peso lo scrive una persona: quello vero si controlla quando arriva

    def gruppi(self):
        """[(gruppo, titolo, descrizione)]"""
        raise NotImplementedError

    def elenco(self, gruppo, noti):
        """[(hash, corto, nome, byte)]. noti = {corto: (hash, byte)} già letti, per non richiederli."""
        raise NotImplementedError

    def file(self, s):
        """Indirizzo del file .torrent, oppure un link magnet."""
        raise NotImplementedError

    def indirizzo(self, gruppo):
        """La pagina di un gruppo, da aprire nel browser."""
        return self.base

    def pagina(self, s):
        raise NotImplementedError

    def collezione(self, a, raccolta, ora):
        gruppo = raccolta.removeprefix(self.prefisso)
        chiave = "elenco:" + raccolta
        if ora - float(a.nota(chiave, 0)) > ELENCO_OGNI:
            noti = {r["corto"]: (r["hash"], r["byte"]) for r in a.righe("SELECT * FROM elenchi WHERE raccolta=?", raccolta)}
            a.salva_elenco(raccolta, self.elenco(gruppo, noti))
            a.annota(chiave, ora)
        righe = a.righe("SELECT * FROM elenchi WHERE raccolta=?", raccolta)
        numeri = self._copie([r["hash"] for r in righe])
        return [{"hash": r["hash"], "corto": r["corto"], "raccolta": raccolta, "nome": r["nome"], "leggibile": r["nome"],
                 "byte": r["byte"], "seeder": numeri[r["hash"]][0], "attesa": numeri[r["hash"]][1], "valido": True}
                for r in righe]

    def _copie(self, hashes):
        """Il numero più alto tra i tracker che rispondono: meglio credere raro un torrent in meno che uno in più."""
        risposte = []
        for host, porta in self.tracker:
            try:
                risposte.append(tracker.copie(host, porta, hashes))
            except OSError as e:
                log.warning("tracker %s: %s", host, type(e).__name__)
        if not risposte:
            raise SitoErrore(f"{self.nome}: nessun tracker risponde")
        return {h: tuple(max(r[h][i] for r in risposte) for i in (0, 1)) for h in hashes}


class Arch(Sito):
    prefisso, nome = "arch/", "Arch Linux"
    tracker = (("tracker.opentrackr.org", 1337),)
    base = "https://archlinux.org/releng/releases/"
    RIGA = re.compile(r'btih:([0-9a-f]{40})&amp;dn=([\w.-]+)".*?<td>[\d-]+</td>.*?/releng/releases/([\d.]+)/"'
                      r'.*?<td>([\d.]+\s[KMGT]B)</td>', re.S)

    def gruppi(self):
        return [("versioni", "Arch Linux, tutte le versioni", "Le immagini mensili dal 2010 a oggi")]

    def elenco(self, gruppo, noti):
        pagina = _leggi(self.base).decode("utf-8", "replace")
        voci = [(m[1], m[3], m[2], misura(m[4])) for riga in pagina.split("<tr>") if (m := self.RIGA.search(riga))]
        if not voci:
            raise SitoErrore("Arch Linux: pagina in un formato che non conosco")
        return voci

    def file(self, s):
        return f"{self.base}{s['corto']}/torrent/"

    def pagina(self, s):
        return f"{self.base}{s['corto']}/"


class Lichess(Sito):
    prefisso, nome = "lichess/", "Lichess"
    tracker = (("tracker.torrent.eu.org", 451), ("tracker.opentrackr.org", 1337))
    base = "https://database.lichess.org/"
    LINK = re.compile(r'href="((\w+)/[\w.-]+\.torrent)"')

    def _link(self):
        trovati = self.LINK.findall(_leggi(self.base).decode("utf-8", "replace"))
        if not trovati:
            raise SitoErrore("Lichess: pagina in un formato che non conosco")
        return trovati

    def gruppi(self):
        nudo = lambda v: re.sub(r"([A-Z])", r" \1", v).lower()
        return [(v, f"Partite di scacchi, {nudo(v)}", "Tutte le partite giocate su Lichess, un file al mese")
                for v in dict.fromkeys(v for _, v in self._link())]

    def elenco(self, gruppo, noti):
        voci = []
        for corto, variante in self._link():
            if variante != gruppo:
                continue
            if corto not in noti:
                try:
                    noti = {**noti, corto: impronta(_leggi(self.base + corto))}
                except (ValueError, IndexError) as e:
                    raise SitoErrore("Lichess: file .torrent non valido") from e
                time.sleep(PAUSA)
            voci.append((noti[corto][0], corto, corto.split("/")[1].removesuffix(".pgn.zst.torrent"), noti[corto][1]))
        return voci

    def file(self, s):
        return self.base + s["corto"]

    def pagina(self, s):
        return self.base


class OpenFace(Sito):
    prefisso, nome = "openface/", "OpenFace"
    tracker = (("tracker.openface.co", 6969), ("tracker.opentrackr.org", 1337))
    base = "https://openface.co/api/v1/"
    GRUPPI = {"modelli": "model", "dataset": "dataset"}
    LIBERE = frozenset({"apache-2.0", "mit", "cc-by-4.0", "cc0-1.0", "odc-by", "cc-by-sa-4.0"})
    # Modelli a cui hanno tolto apposta le protezioni: fuori.
    FUORI = re.compile(r"abliterat|uncensor|heretic|nsfw|jailbr", re.I)

    def gruppi(self):
        return [("modelli", "Modelli di IA aperti", "Solo licenze libere e senza file che possono eseguire codice"),
                ("dataset", "Dati per l'IA aperti", "Solo licenze libere e senza file che possono eseguire codice")]

    def _va_bene(self, m):
        return (m.get("license") in self.LIBERE and not (m.get("security") or {}).get("has_pickle_files")
                and not self.FUORI.search(" ".join([m["repo_id"], *(m.get("tags") or [])]))
                and re.fullmatch(r"[0-9a-f]{40}", m.get("infohash_v1") or "")
                and re.fullmatch(r"[0-9a-f]{64}", m.get("infohash_v2") or ""))

    def elenco(self, gruppo, noti):
        voci = []
        try:
            with _apri(self.base + "snapshot/catalog.jsonl") as r:
                for riga in r:  # pesa 140 MB: una riga alla volta
                    m = json.loads(riga)["manifest"]
                    if m["repo_type"] == self.GRUPPI.get(gruppo) and self._va_bene(m):
                        voci.append((m["infohash_v1"], m["infohash_v2"], m["repo_id"], int(m["total_size_bytes"])))
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
            raise SitoErrore(f"OpenFace: {type(e).__name__}") from e
        return voci

    def file(self, s):
        return f"{self.base}torrents/{s['corto']}.torrent"

    def pagina(self, s):
        return "https://openface.co/"


class LinuxTracker(Sito):
    """Qui le copie sono nell'elenco, una distribuzione alla volta: niente memoria e niente tracker UDP."""
    prefisso, nome = "linuxtracker/", "LinuxTracker"
    base = "https://linuxtracker.org/torrents/"
    PAGINE_MASSIME = 80
    CELLA = re.compile(r"<td[^>]*>(.*?)</td>", re.S)

    def gruppi(self):
        pagina = _leggi(self.base).decode("utf-8", "replace")
        trovati = re.findall(r'<option value="(\d+)"[^>]*>([^<]+)', pagina)
        if not trovati:
            raise SitoErrore("LinuxTracker: pagina in un formato che non conosco")
        return [(n, _pulito(titolo), "Sistema operativo libero") for n, titolo in trovati]

    @staticmethod
    def _numero(cella):
        """'5 +15 ext' -> 20: le copie del loro tracker più quelle degli altri."""
        return sum(int(n) for n in re.findall(r"\d+", _pulito(cella).replace(",", "")))

    def righe(self, pagina):
        voci = []
        for riga in pagina.split("<tr>")[1:]:
            m = re.search(r'class="torrent-name" href="/torrents/([0-9a-f]{40})/">(.*?)</a>', riga, re.S)
            celle = self.CELLA.findall(riga)
            if m and len(celle) >= 6 and misura(_pulito(celle[3])):
                voci.append((m[1], _pulito(m[2]), misura(_pulito(celle[3])), self._numero(celle[4]), self._numero(celle[5])))
        return voci

    def collezione(self, a, raccolta, ora):
        gruppo, voci = raccolta.removeprefix(self.prefisso), {}
        if not gruppo.isdigit():
            raise SitoErrore("LinuxTracker: gruppo sconosciuto")
        for n in range(1, self.PAGINE_MASSIME + 1):
            pagina = _leggi(f"{self.base}?q=&category={gruppo}&page={n}").decode("utf-8", "replace")
            if n == 1 and "<table" not in pagina and "torrent" not in pagina:
                raise SitoErrore("LinuxTracker: pagina in un formato che non conosco")
            nuove = [v for v in self.righe(pagina) if v[0] not in voci]
            voci.update({v[0]: v for v in nuove})
            if not nuove or f"page={n + 1}" not in pagina:
                break
            time.sleep(PAUSA)
        return [{"hash": h, "corto": h, "raccolta": raccolta, "nome": nome, "leggibile": nome, "byte": byte,
                 "seeder": copie, "attesa": attesa, "valido": True} for h, nome, byte, copie, attesa in voci.values()]

    def indirizzo(self, gruppo):
        return f"{self.base}?q=&category={gruppo}"

    def file(self, s):
        return f"https://rss.linuxtracker.org/download/{s['hash']}.torrent"

    def pagina(self, s):
        return f"{self.base}{s['hash']}/"


class Wikimedia(Sito):
    """Vecchie copie di Wikipedia condivise dalle persone: solo link magnet, con il peso scritto a mano nella pagina."""
    prefisso, nome = "wikimedia/", "Wikimedia"
    tracker = (("tracker.opentrackr.org", 1337), ("tracker.torrent.eu.org", 451))
    base = "https://meta.wikimedia.org/wiki/Data_dump_torrents"
    peso_a_parole = True
    PESO = re.compile(r"\(\s*([\d.,]+)\s*([KMGT])(?:i?B|o)\b")

    def gruppi(self):
        return [("copie", "Wikipedia, vecchie copie", "Le enciclopedie com'erano anni fa. Molte non sono più sul sito ufficiale")]

    @staticmethod
    def _hash(magnet):
        m = re.search(r"urn:btih:(?:([0-9a-fA-F]{40})|([A-Za-z2-7]{32}))(?:&|$)", magnet)
        return m and (m[1].lower() if m[1] else base64.b32decode(m[2].upper()).hex())

    def elenco(self, gruppo, noti):
        pagina, voci, fine = _leggi(self.base).decode("utf-8", "replace"), {}, 0
        for m in re.finditer(r'href="(magnet:[^"]+)"', pagina):
            magnet, prima = html.unescape(m[1]), _pulito(pagina[fine:m.start()])
            fine = m.end()
            h, pesi = self._hash(magnet), self.PESO.findall(prima)
            if not h or not pesi:  # senza peso non so se ci sta
                continue
            nome = urllib.parse.parse_qs(magnet.partition("?")[2]).get("dn", [""])[0]
            nome = nome if nome and nome != h else (re.findall(r"[a-z_]+wik\w*-\d{8}[\w.-]*", prima) or [h])[-1]
            voci[h] = (h, h, nome[:200], misura(f"{pesi[-1][0]} {pesi[-1][1]}B"))
        if not voci:
            raise SitoErrore("Wikimedia: pagina in un formato che non conosco")
        return list(voci.values())

    def file(self, s):
        # La pagina la può cambiare chiunque: dei suoi link tengo solo l'hash, i tracker li metto io.
        tr = "".join("&tr=" + urllib.parse.quote(f"udp://{host}:{porta}/announce", safe="") for host, porta in self.tracker)
        return f"magnet:?xt=urn:btih:{s['hash']}{tr}"

    def pagina(self, s):
        return self.base


SITI = (LinuxTracker(), Lichess(), OpenFace(), Arch(), Wikimedia())


def di(raccolta):
    """Il sito di una raccolta, None se è di SciOp o di Academic Torrents."""
    return next((s for s in SITI if raccolta.startswith(s.prefisso)), None)


def leggi(a, approvate, ora):
    """Le fonti accese di tutti i siti. Se una non risponde si saltano solo i suoi torrent, fino alla lettura dopo."""
    voci, raccolte, errori = [], [], []
    for raccolta in sorted(r for r in approvate if di(r)):
        try:
            voci += di(raccolta).collezione(a, raccolta, ora)
        except SitoErrore as e:
            log.warning("%s non letta: %s", raccolta, e)
            errori.append(str(e))
            continue
        t = a.una("SELECT titolo FROM catalogo WHERE slug=?", raccolta)
        raccolte.append({"slug": raccolta, "titolo": t["titolo"] if t else raccolta, "minaccia": "", "fonte_online": None})
    return voci, raccolte, errori
