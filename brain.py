"""Le decisioni. Non conosce né la rete né la VPN: riceve dati, archivio e motore."""
import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import replace
from itertools import zip_longest

import siti
from academic import PREFISSO
from config import GB, ConfigErrata, controlla_spazio
from fonti import DI_CONF, Fonti, ordina
from lingue import traduci
from motore import MotoreErrore

ORA, GIORNO = 3600, 86400
PESO_TOLLERATO = 1.15  # i siti arrotondano, e un GB può valere 1000 o 1024 MB
TIENI_COLLEGATI = 90 * GIORNO
RIPROVA = ORA / 2
SPOSTA = ORA / 2               # ogni lettura ritarda a caso fino a tanto
USCITA = 3.5 * GIORNO          # in quanto, in media, se ne va chi è di troppo
PORTA_OGNI = 12 * ORA
COPIA_VECCHIA = 3 * GIORNO
FINESTRA = 36 * ORA            # dove cerco le letture basse
DISTANZA = 23.5 * ORA          # tra la prima e l'ultima lettura bassa ("su 24 ore")
MOTIVI_NO = "scelta non trovata o già cambiata"
log = logging.getLogger("custode")


def gb(b):
    return f"{b / GB:.1f}".replace(".", ",") + " GB"


def frase(c, storia, posto):
    seeder = "un solo seeder" if c["seeder"] == 1 else f"solo {c['seeder']} seeder"
    numeri = ", ".join("?" if s["seeder"] is None else str(s["seeder"]) for s in storia)
    attesa = {0: "nessuno in attesa", 1: "1 persona in attesa"}.get(c["attesa"], f"{c['attesa']} persone in attesa")
    return (f"Numero {posto}: ha {seeder} (ultime letture: {numeri}), {attesa} "
            f"e occupa {gb(c['byte'])}, quindi ci sta.")


class Cervello:
    def __init__(self, archivio, motore, avvisa, spazio, conf, errori_disco=lambda: 0, ultima_copia=lambda: None):
        """spazio() -> (byte liberi, byte totali) del disco, OSError se non si può usare. errori_disco() -> quanti."""
        self.errori_disco, self.ultima_copia = errori_disco, ultima_copia
        self.a, self.motore, self.partenza = archivio, motore, conf
        self._spazio = spazio
        self._avvisa = lambda testo: avvisa(traduci(testo, self.fonti.preferenze()["lingua"]))
        self.scelti_da_te = json.loads(archivio.nota("impostazioni") or "{}")
        self.fonti = Fonti(archivio)
        self.blocco = threading.RLock()
        self._seme = archivio.nota("seme") or secrets.token_hex(16)
        archivio.annota("seme", self._seme)
        self._ultimo_giro = None
        self._guasto = ""
        self._porta_dopo = 0
        self._rimetti_dopo = 0

    @property
    def conf(self):
        """custode.conf, con sopra i valori salvati dalla pagina."""
        p = self.fonti.preferenze()
        da_solo = p["automatico"]
        return replace(self.partenza, **self.scelti_da_te, **{k: p[k] for k in DI_CONF if p[k] is not None},
                       nomi={**self.partenza.nomi, **self.fonti.nomi()},
                       approvate=self.fonti.approvate(self.partenza.approvate, self.partenza.vietate),
                       automatico=self.partenza.automatico if da_solo is None else da_solo)

    # ---------- letture ----------
    def sorte(self, cosa):
        """Un numero da 0 a 1 (escluso), sempre uguale per la stessa cosa ma diverso in ogni Custode."""
        return int.from_bytes(hashlib.sha256(f"{self._seme}:{cosa}".encode()).digest()[:6], "big") / 2**48

    def ogni_lettura(self):
        return self.fonti.preferenze()["ore_lettura"] * ORA

    def fresca(self):
        """Oltre questa età i dati sono vecchi: non prendo e non lascio nulla."""
        return 2 * self.ogni_lettura() + ORA

    def lettura_dovuta(self, ora):
        prossima = self.prossima_lettura()
        return ora >= float(self.a.nota("riprova_dopo", 0)) and (not prossima or ora >= prossima)

    def prossima_lettura(self):
        """Non sempre alla stessa distanza: tanti Custode non devono finire per leggere i siti insieme."""
        u = self.a.ultima_lettura()
        return u and u["ts"] + self.ogni_lettura() + self.sorte(f"lettura {u['ts']}") * SPOSTA

    def lettura_riuscita(self, ora, uploads, raccolte):
        with self.blocco:
            self.a.salva_lettura(ora, uploads, raccolte)
            self.a.annota("errore_sciop", "")
            self.a.annota("letture_fallite", 0)
            self.proponi(ora)

    def lettura_fallita(self, ora, errore):
        with self.blocco:
            log.warning("SciOp non letto: %s", errore)
            self.a.annota("errore_sciop", errore)
            # Ogni volta aspetto il doppio, fino a metà del tempo tra due letture, più altrettanto a caso.
            fallite = int(self.a.nota("letture_fallite", 0))
            attesa = min(RIPROVA * 2 ** min(fallite, 10), self.ogni_lettura() / 2)
            self.a.annota("letture_fallite", fallite + 1)
            self.a.annota("riprova_dopo", ora + attesa * (1 + self.sorte(f"riprova {ora}")))

    def dati_freschi(self, ora):
        u = self.a.ultima_lettura()
        return bool(u) and ora - u["ts"] <= self.fresca()

    # ---------- spazio ----------
    def libero(self):
        """Byte liberi, None se il disco non è montato."""
        return self.disco()[0]

    def disco(self):
        try:
            return self._spazio()
        except OSError as e:
            if str(e) != self._guasto:  # la pagina chiede ogni pochi secondi: lo scrivo una volta
                log.error("%s", e)
            self._guasto = str(e)
            return None, None

    def _entra(self, byte, conf, occupato, da_scaricare):
        libero = self.libero()
        return (libero is not None and byte <= conf.massimo_per_torrent and occupato + byte <= conf.massimo_totale
                and libero - da_scaricare - byte >= conf.liberi_minimi)

    def _impegni(self, *stati):
        """(byte occupati a download finito, byte ancora da scaricare)."""
        ss = self.a.scelte(*stati)
        return sum(s["byte"] for s in ss), sum(s["byte"] if s["mancano"] is None else s["mancano"] for s in ss)

    def da_lasciare(self, ora, conf=None):
        """Cosa lascerei per rientrare nello spazio. Prima i sì già dati, poi i più al sicuro."""
        eccesso = self._impegni("custodito")[0] - (conf or self.conf).massimo_totale
        if eccesso <= 0:
            return []

        def chiave(s):  # con SciOp spento vale l'ultimo numero conosciuto
            return not s["si_lascio"], (1 if s["completo"] else 0) - self.a.ultimo_seeder(s["hash"])
        lista = []
        for s in sorted(self.a.scelte("custodito"), key=chiave):
            if eccesso > 0:
                lista.append(s)
                eccesso -= s["byte"]
        for s in list(lista):  # tolgo chi, alla fine, non serve per rientrare
            if not s["si_lascio"] and eccesso + s["byte"] <= 0:
                lista.remove(s)
                eccesso += s["byte"]
        return lista

    # ---------- scelta ----------
    def ammessi(self):
        approvate = self.conf.approvate  # una volta sola: conf si ricalcola a ogni uso
        return [t for t in self.a.presenti() if t["raccolta"] in approvate]

    def storia_corta(self):
        """True finché le letture non coprono 24 ore: fino ad allora non propongo niente."""
        e = self.a.una("SELECT MAX(ts)-MIN(ts) d FROM letture")["d"]
        return e is None or e < DISTANZA

    def candidati(self, ora, conf=None, provvisori=False):
        """provvisori=True salta le 24 ore di storia: serve solo per l'anteprima nella pagina."""
        conf = conf or self.conf
        decisi = {s["hash"] for s in self.a.scelte("approvato", "custodito", "rifiutato", "lasciato", "rinunciato")}
        buoni, raro = [], range(1, self.fonti.preferenze()["raro_fino_a"] + 1)
        for t in self.ammessi():
            if t["hash"] in decisi or t["seeder"] not in raro or t["byte"] > conf.massimo_per_torrent:
                continue
            storia = self.a.storia(t["hash"], ora - FINESTRA)
            basse = [s["ts"] for s in storia if s["seeder"] in raro]
            if provvisori or (len(basse) >= 3 and basse[-1] - basse[0] >= DISTANZA):
                buoni.append({**t, "storia": storia})
        # Ogni fonte può avere la sua modalità: le liste si alternano, così nessuna passa sempre per ultima.
        generale, per_fonte, liste = self.fonti.preferenze()["scelta"], self.fonti.scelte_per_fonte(), {}
        for t in buoni:
            liste.setdefault(per_fonte.get(t["raccolta"], generale), []).append(t)
        pronte = [ordina(liste[k], k, self.sorte) for k in sorted(liste, key=lambda k: k != generale)]
        return [t for fila in zip_longest(*pronte) for t in fila if t]

    def _riempi(self, lista, conf):
        """Prende in ordine; chi non entra lascia il posto ai più piccoli che seguono."""
        occupato, da_scaricare = self._impegni("approvato", "custodito")
        piano = []
        for c in lista:
            if self._entra(c["byte"], conf, occupato, da_scaricare):
                occupato, da_scaricare = occupato + c["byte"], da_scaricare + c["byte"]
                piano.append(c)
        return piano

    def proponi(self, ora):
        """Rifà la lista delle proposte. Quelle già decise da te non si toccano."""
        prima = {s["hash"]: s for s in self.a.scelte("proposto")}
        # Con dati vecchi non cerco nulla di nuovo: tolgo solo ciò che non entra più.
        piano = self._riempi(self.candidati(ora) if self.dati_freschi(ora) else prima.values(), self.conf)
        with self.a.db:
            self.a.db.execute("DELETE FROM scelte WHERE stato='proposto'")
            for n, c in enumerate(piano, 1):
                v = prima.get(c["hash"], {})
                self.a.db.execute("INSERT INTO scelte(hash,stato,posto,motivo,proposta,avvisato) "
                                  "VALUES(?,'proposto',?,?,?,?)",
                                  (c["hash"], n, frase(c, c["storia"], n) if "storia" in c else c["motivo"],
                                   v.get("proposta", ora), v.get("avvisato", 0)))

    # ---------- impostazioni ----------
    def _valida(self, testi):
        capienza = self.disco()[1]
        if capienza is None:
            raise ConfigErrata("il disco non risponde, riprova più tardi")
        return controlla_spazio(testi, capienza)

    def salva_impostazioni(self, testi, ora):
        """testi=None torna ai valori di partenza."""
        with self.blocco:
            nuovi = {} if testi is None else self._valida(testi)
            self.a.annota("impostazioni", json.dumps(nuovi))
            self.scelti_da_te = nuovi
            self.proponi(ora)
            self.giro(ora)
            fatto = "Salvato" if nuovi else "Tornato ai valori di partenza"
            if self.da_lasciare(ora):
                return fatto + ". Occupo più del nuovo massimo: nell'elenco vedi cosa lascerei, aspetto il tuo sì"
            return fatto

    def cambia_fonti(self, azione, d, ora):
        """Fonti e modalità dalla pagina. ConfigErrata se il valore non va."""
        slug = d.get("id", "")
        if azione == "aggiungi_fonte":
            slug = self.fonti.riconosci(d.get("link", ""))
            self.fonti.scopri(slug, ora)  # può metterci un po': fuori dal blocco
        with self.blocco:
            if azione == "preferenze":
                self.fonti.salva_preferenze(d)
                self.giro(ora)  # velocità e orari valgono subito
                fatto = "Salvato"
            elif azione == "preferenze_partenza":
                self.fonti.torna_alla_partenza()
                self.giro(ora)
                fatto = "Tornato ai valori di partenza"
            elif azione == "nome_fonte":
                self.fonti.rinomina(slug, d.get("nome", ""))
                fatto = "Salvato"
            elif azione == "scelta_fonte":
                self.fonti.scegli(slug, d.get("scelta", ""))
                fatto = "Salvato"
            else:
                accesa = azione == "aggiungi_fonte" or d.get("accesa") == "si"
                self.fonti.accendi(slug, accesa, self.partenza.vietate)
                fatto = ("Fonte spenta, quello che hai già preso resta" if not accesa
                         else "Fonte accesa, prime proposte tra circa un giorno" if slug.startswith(PREFISSO) or siti.di(slug)
                         else "Fonte accesa")
            self.proponi(ora)
            return fatto

    def senza_seeder(self):
        return [t for t in self.ammessi() if t["seeder"] == 0]

    def troppo_grandi(self):
        massimo = self.conf.massimo_per_torrent
        return sorted((t for t in self.ammessi()
                       if t["seeder"] == 1 and t["byte"] > massimo),
                      key=lambda t: (-t["attesa"], t["byte"]))

    # ---------- comandi dalla pagina ----------
    def comando(self, azione, hash_, ora):
        """Restituisce una frase per la pagina. approva e annulla accettano più id separati da spazi."""
        with self.blocco:
            if azione in ("pausa", "riprendi"):
                self.a.annota("pausa", "si" if azione == "pausa" else "no")
                return "In pausa" if azione == "pausa" else "Ripartito"
            if azione == "approva":
                ok = sum(self.a.scrivi("UPDATE scelte SET stato='approvato', dal=? WHERE hash=? AND stato='proposto'",
                                       ora, h) for h in hash_.split())
                if not ok:
                    return MOTIVI_NO
                return "Approvato" if self.motore_pronto() else "Approvato: parte quando il download è acceso"
            if azione == "rifiuta":
                ok = self.a.scrivi("UPDATE scelte SET stato='rifiutato', fine=? WHERE hash=? AND stato='proposto'",
                                   ora, hash_)
                self.proponi(ora)
                return "Rifiutato" if ok else MOTIVI_NO
            if azione == "annulla":
                ok = sum(self.a.scrivi("DELETE FROM scelte WHERE hash=? AND stato IN ('approvato','rifiutato')", h)
                         for h in hash_.split())
                self.proponi(ora)
                return "Annullato" if ok else MOTIVI_NO
            if azione == "lascia":
                chiesti = {s["hash"]: s for s in self.da_lasciare(ora)
                           + [s for s in self.a.scelte("custodito") if s["chiede_lascio"]]}
                if hash_ not in chiesti:
                    return MOTIVI_NO
                self.a.scrivi("UPDATE scelte SET si_lascio=1 WHERE hash=?", hash_)
                if self._lascia(chiesti[hash_], ora, "lasciato", da_solo=False):
                    return "Lasciato"
                return "Segnato: lo lascio appena posso, al massimo uno al giorno"
            if azione in ("ferma", "riparti"):
                ok = self.a.scrivi("UPDATE scelte SET pausa=? WHERE hash=? AND stato='custodito'", int(azione == "ferma"), hash_)
                self.giro(ora)
                return MOTIVI_NO if not ok else "Fermato" if azione == "ferma" else "Ripartito"
            if azione == "togli":  # lo hai chiesto tu e hai confermato: subito, senza le attese di _lascia
                s = next((s for s in self.a.scelte("custodito") if s["hash"] == hash_), None)
                if not s:
                    return MOTIVI_NO
                try:
                    self.motore.rimuovi(hash_)
                except (MotoreErrore, OSError) as e:
                    log.warning("non tolto: %s", e)
                    return "Il download non risponde, non ho cancellato niente"
                self.a.scrivi("UPDATE scelte SET stato='lasciato', fine=?, chiede_lascio=0, pausa=0 WHERE hash=?", ora, hash_)
                self.proponi(ora)
                return "Tolto, i file sono cancellati"
            if azione == "ripensa":
                ok = self.a.scrivi("DELETE FROM scelte WHERE hash=? AND stato IN ('lasciato','rinunciato')", hash_)
                self.proponi(ora)
                return "Rimesso tra i possibili" if ok else MOTIVI_NO
            return "Comando sconosciuto"

    def in_pausa(self):
        return self.conf.pausa or self.a.nota("pausa") == "si"

    # ---------- giro ogni 5 minuti ----------
    def motore_pronto(self):
        try:
            return bool(self.motore.pronto())
        except (MotoreErrore, OSError):
            return False

    def vuole_porta(self):
        """Il controllo passa da un servizio esterno. Finché non scegli: acceso senza VPN, spento con la VPN."""
        p = self.fonti.preferenze()["controlla_porta"]
        return not self.motore.vpn if p is None else p

    def controlla_porta(self, ora):
        """Può metterci un minuto: va chiamata senza tenere il blocco."""
        if not self.vuole_porta():
            self._porta_dopo = 0  # se lo riaccendi, parte al giro dopo
            return
        if ora < self._porta_dopo:
            return
        try:
            esito = self.motore.raggiungibile()
        except (MotoreErrore, OSError) as e:
            log.warning("porta non controllata: %s", e)
            esito = None
        si_sa = bool(esito) and (esito["ipv4"], esito["ipv6"]) != (None, None)
        self._porta_dopo = ora + (PORTA_OGNI if si_sa else ORA)
        with self.blocco:
            self.a.annota("da_fuori", json.dumps(esito and {**esito, "quando": ora}))

    def giro(self, ora):
        with self.blocco:
            passati = min(ora - self._ultimo_giro, 900) if self._ultimo_giro else 0
            self._ultimo_giro = ora
            libero, pronto = self.libero(), self.motore_pronto()
            # Un GB di margine per ripartire, così non accende e spegne di continuo.
            era_poco = self.a.nota("avviso:spazio") == "si"
            guasto = libero is None
            poco = guasto or libero < self.conf.liberi_minimi + (GB if era_poco else 0)
            if pronto:
                try:
                    self.motore.ferma(download=poco, tutto=guasto or self.in_pausa(),
                                      fermi=[s["hash"] for s in self.a.scelte("custodito") if s["pausa"]])
                    self.motore.limiti(self.conf.upload_kbs(time.localtime(ora).tm_hour), self.conf.peer_massimi,
                                       self.fonti.preferenze()["download"])
                    self._aggiorna_custoditi(ora, 0 if poco or self.in_pausa() else passati)
                    self._firma()
                    # Fermarlo interrompe la rilettura: quella non vale, si rifà.
                    self.a.scrivi("UPDATE scelte SET in_controllo=NULL WHERE in_controllo AND (pausa OR ?)", int(guasto or self.in_pausa()))
                    if not (guasto or self.in_pausa()):
                        self._ricontrolla(ora)
                    if not self.in_pausa():
                        if not poco:
                            self._rimetti(ora)
                            self._prendi(ora)
                        self._valuta_lasci(ora)
                except (MotoreErrore, OSError) as e:
                    log.warning("motore: %s", e)
                    pronto = False
            self._avvisi(ora, poco, pronto, guasto)

    def vivi(self):
        """Lo stato del motore, con quanto manca nella misura di SciOp, che non conta i riempitivi."""
        byte = {s["hash"]: s["byte"] for s in self.a.scelte("custodito")}
        return {h: {**t, "mancano": byte.get(h, 0) if t["mancano"] is None else -(-t["mancano"] * min(byte.get(h, t["totale"]), t["totale"]) // t["totale"])
                    if t.get("totale") else t["mancano"]} for h, t in self.motore.stato().items()}

    def _aggiorna_custoditi(self, ora, passati):
        stato = self.vivi()
        self.a.segna_collegati(ora, {h: t.get("peer", 0) for h, t in stato.items()}, ora - TIENI_COLLEGATI)
        for s in self.a.scelte("custodito"):
            m = stato.get(s["hash"])
            if not m:
                continue
            sito = siti.di(s["raccolta"])
            if sito and sito.peso_a_parole and m.get("totale", 0) > s["byte"] * PESO_TOLLERATO:
                self.motore.rimuovi(s["hash"])
                self.a.scrivi("UPDATE scelte SET stato='rinunciato', fine=?, motivo=? WHERE hash=?",
                              ora, "pesa più di quanto diceva la pagina", s["hash"])
                continue
            if m.get("in_controllo"):  # i numeri cambiano mentre rilegge: valgono alla fine
                continue
            avanza = s["mancano"] is None or m["mancano"] < s["mancano"]
            completo = s["completo"] or (ora if m["mancano"] == 0 else None)
            fermo = 0 if avanza or completo else s["fermo"] + (0 if s["pausa"] else passati)
            self.a.scrivi("UPDATE scelte SET mancano=?, caricati=?, completo=?, fermo=? WHERE hash=?",
                          m["mancano"], m["caricati"], completo, fermo, s["hash"])

    def _ricontrolla(self, ora):
        """Rilegge un archivio alla volta: un disco può rovinare i file senza dire niente.
        Ne comincia uno solo di notte. La prima volta dopo un giorno: se la corrente va via, gli ultimi pezzi possono non essere arrivati sul disco."""
        stato, custoditi = self.vivi(), self.a.scelte("custodito")
        if any(t.get("in_controllo") for t in stato.values()):
            return
        for s in custoditi:
            if s["in_controllo"] and s["hash"] in stato:
                danni = ora if stato[s["hash"]]["mancano"] else None
                if danni:
                    log.error("file rovinati, li riscarico: %s", s["hash"])
                self.a.scrivi("UPDATE scelte SET in_controllo=NULL, controllato=?, danni=? WHERE hash=?", ora, danni, s["hash"])
                return
        if not self.conf.notte(time.localtime(ora).tm_hour):  # tiene occupato il disco anche per ore
            return
        ogni = self.fonti.preferenze()["ricontrollo"] * GIORNO
        da_fare = [s for s in custoditi if ogni and s["completo"] and not s["pausa"] and s["mancano"] == 0 and s["hash"] in stato
                   and ora - max(s["completo"], s["controllato"] or 0) >= (ogni if s["controllato"] else min(ogni, GIORNO))]
        if da_fare:
            s = min(da_fare, key=lambda s: max(s["completo"], s["controllato"] or 0))
            self.motore.ricontrolla(s["hash"])
            self.a.scrivi("UPDATE scelte SET in_controllo=? WHERE hash=?", ora, s["hash"])

    def _firma(self):
        """Mette il tuo account Academic Torrents su un torrent per giro, una volta sola per ognuno."""
        for s in self.a.scelte("custodito"):
            if self.a.nota("firma:" + s["hash"]) is not None:
                continue
            try:
                fatto = self.motore.firma(s["hash"])
            except (MotoreErrore, OSError) as e:  # senza indirizzo nel registro: contiene la chiave
                log.warning("account non aggiunto: %s", type(e).__name__)
                return
            if fatto is not None:
                self.a.annota("firma:" + s["hash"], "si" if fatto else "no")
            return

    def _rimetti(self, ora):
        """Se la corrente va via, Transmission può dimenticare un torrent. I file già sul disco li rilegge da solo."""
        if ora < self._rimetti_dopo:
            return
        stato = self.motore.stato()
        for s in self.a.scelte("custodito"):
            if s["hash"] in stato or s["pausa"]:
                continue
            try:
                self.motore.aggiungi(s)
                log.warning("Transmission l'aveva perso, rimesso: %s", s["hash"])
            except (MotoreErrore, OSError) as e:
                log.warning("perso e non rimesso, riprovo tra un'ora: %s", e)
                self._rimetti_dopo = ora + ORA

    def _prendi(self, ora):
        if not self.dati_freschi(ora):
            return
        if self.conf.automatico:
            self.a.scrivi("UPDATE scelte SET stato='approvato', dal=? WHERE stato='proposto'", ora)
        adesso = {t["hash"]: t for t in self.ammessi()}
        for s in self.a.scelte("approvato"):
            t = adesso.get(s["hash"])
            if t and t["seeder"] and self._entra(t["byte"], self.conf, *self._impegni("custodito")):
                try:
                    self.motore.aggiungi(s)
                except (MotoreErrore, OSError) as e:  # uno storto non blocca gli altri, riprovo al prossimo giro
                    log.warning("non aggiunto: %s", e)
                    continue
                self.a.scrivi("UPDATE scelte SET stato='custodito', dal=? WHERE hash=?", ora, s["hash"])

    def altri_custodi(self, s, ora):
        """Copie complete oltre alla mia, dall'ultima lettura. None se non lo so."""
        storia = self.a.storia(s["hash"], ora - self.fresca())
        if not storia or storia[-1]["seeder"] is None or storia[-1]["ts"] != self.a.ultima_lettura()["ts"]:
            return None
        return max(0, storia[-1]["seeder"] - (1 if s["completo"] else 0))

    def copie_confermate(self, s, ora):
        """Copie oltre alla mia dette dalle fonti E da almeno due tracker: uno solo può gonfiare. None se non lo so."""
        altri = self.altri_custodi(s, ora)
        if altri is None:
            return None
        try:
            viste = self.motore.copie(s["hash"])
        except (MotoreErrore, OSError) as e:
            log.warning("copie non controllate: %s", e)
            return None
        if not viste:
            return None
        seconda = viste[-2:][0]  # la seconda più alta, o l'unica
        return min(altri, max(0, seconda - (1 if s["completo"] else 0)))

    def _confermato(self, s, ora):
        """L'ultimo controllo prima di lasciare, dopo puo_andare."""
        p = self.fonti.preferenze()
        if p["seed"] == "obiettivo" and not p["tieni_rari"]:
            return True
        soglia = p["altre_copie"] if p["seed"] == "servono" else 3
        if not self._tocca_a_me(s, soglia, ora):
            return False
        copie = self.copie_confermate(s, ora)
        return copie is not None and copie >= soglia

    def _tocca_a_me(self, s, soglia, ora):
        """Un sorteggio a ogni lettura. Tanti Custode vedono le stesse copie: se uscissero tutti, l'archivio tornerebbe
        raro. Meno copie ci sono in più, meno è probabile uscire: così escono pochi per volta e poi si fermano."""
        altri = self.altri_custodi(s, ora)
        if altri is None:
            return False
        di_troppo = (altri + 1 - soglia) / (altri + 1)
        return self.sorte(f"uscita {s['hash']} {self.a.ultima_lettura()['ts']}") < di_troppo * self.ogni_lettura() / USCITA

    def al_sicuro(self, s, ora):
        p = self.fonti.preferenze()
        if not s["completo"] or ora - s["completo"] < p["custodia_minima"] * GIORNO or self.altri_custodi(s, ora) is None:
            return False
        storia = self.a.storia(s["hash"], ora - p["giorni_sicuro"] * GIORNO)
        attese = p["giorni_sicuro"] * GIORNO / self.ogni_lettura()  # qualcuna può mancare, il 30%
        return (len(storia) >= attese * 0.7
                and all(x["seeder"] is not None and x["seeder"] - 1 >= p["altre_copie"] for x in storia))

    def puo_andare(self, s, ora):
        """Se proporre di lasciarlo, secondo la modalità di condivisione scelta nella pagina."""
        p = self.fonti.preferenze()
        if p["seed"] == "servono":
            return self.al_sicuro(s, ora)
        if p["seed"] == "sempre" or not s["completo"] or s["caricati"] < p["obiettivo"] * s["byte"]:
            return False
        altri = self.altri_custodi(s, ora)
        return not p["tieni_rari"] or (altri is not None and altri >= 3)

    def _valuta_lasci(self, ora):
        per_spazio = {s["hash"] for s in self.da_lasciare(ora)}
        for s in self.a.scelte("custodito"):
            if s["si_lascio"] and (s["hash"] in per_spazio or self.puo_andare(s, ora)):
                self._lascia(s, ora, "lasciato", da_solo=False)
                continue
            if s["si_lascio"]:  # il motivo non c'è più, quindi nemmeno il sì
                self.a.scrivi("UPDATE scelte SET si_lascio=0 WHERE hash=?", s["hash"])
            if not s["completo"] and s["fermo"] >= self.fonti.preferenze()["fermo_massimo"] * GIORNO:
                self._lascia(s, ora, "rinunciato")
            elif self.puo_andare(s, ora):
                # Una domanda già fatta resta: i tracker vanno e vengono, e l'avviso ripartirebbe ogni volta.
                if (self.conf.automatico or not s["chiede_lascio"]) and not self._confermato(s, ora):
                    continue
                if self.conf.automatico:
                    self._lascia(s, ora, "lasciato")
                else:
                    self.a.scrivi("UPDATE scelte SET chiede_lascio=1 WHERE hash=?", s["hash"])
            elif s["chiede_lascio"]:
                self.a.scrivi("UPDATE scelte SET chiede_lascio=0 WHERE hash=?", s["hash"])

    def _lascia(self, s, ora, stato, da_solo=True):
        cambi = self.a.una("SELECT COUNT(*) n FROM scelte WHERE stato IN ('lasciato','rinunciato') AND fine>?",
                           ora - GIORNO)["n"]
        if cambi or not self.motore_pronto():
            return False
        if da_solo and s["completo"]:
            altri = self.copie_confermate(s, ora)
            if altri is None or altri < 3:  # sarei tra le ultime 3 copie complete
                return False
        try:
            self.motore.rimuovi(s["hash"])
        except (MotoreErrore, OSError) as e:
            log.warning("non lasciato: %s", e)
            return False
        self.a.scrivi("UPDATE scelte SET stato=?, fine=?, chiede_lascio=0 WHERE hash=?", stato, ora, s["hash"])
        return True

    def senza_copia(self, ora):
        """True se lo storico non viene copiato da giorni."""
        da = self.ultima_copia() or self.a.una("SELECT MIN(ts) ts FROM letture")["ts"]
        return da is not None and ora - da > COPIA_VECCHIA

    # ---------- avvisi: solo frasi fisse, mai nomi ----------
    def _avvisi(self, ora, poco, pronto, guasto):
        if not self.fonti.preferenze()["avvisi"]:
            return
        u = self.a.ultima_lettura()
        self._una_volta("disco", guasto, "Custode: il disco non risponde, è tutto fermo")
        self._una_volta("errori_disco", self.errori_disco() > 0, "Custode: il disco ha segnato degli errori, va controllato")
        self._una_volta("copia", not guasto and self.senza_copia(ora), "Custode: lo storico non viene copiato da tre giorni")
        self._una_volta("danni", bool(self.a.una("SELECT 1 x FROM scelte WHERE stato='custodito' AND danni AND mancano>0")),
                        "Custode: ho trovato dei file rovinati, li sto riscaricando")
        self._una_volta("spazio", poco and not guasto, "Custode: poco spazio sul disco, niente download")
        self._una_volta("sciop", bool(u) and ora - u["ts"] > GIORNO, "Custode: SciOp non risponde da un giorno")
        if self.motore.configurato:
            self._una_volta("vpn", not pronto and not guasto, "Custode: il download non risponde, è tutto fermo")
        if self.a.una("SELECT 1 x FROM scelte WHERE stato='proposto' AND avvisato=0"):
            if self._avvisa("Custode: c'è una scelta da guardare"):
                self.a.scrivi("UPDATE scelte SET avvisato=1 WHERE stato='proposto'")
        self._una_volta("lascio", bool(self.da_lasciare(ora) or self.a.una(
                            "SELECT 1 x FROM scelte WHERE stato='custodito' AND chiede_lascio")),
                        "Custode: c'è una scelta da guardare")

    def _una_volta(self, chiave, attivo, testo):
        gia = self.a.nota("avviso:" + chiave) == "si"
        if attivo and not gia and self._avvisa(testo):
            self.a.annota("avviso:" + chiave, "si")
        elif not attivo and gia:
            self.a.annota("avviso:" + chiave, "no")
