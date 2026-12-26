"""Le decisioni. Non conosce né la rete né la VPN: riceve dati, archivio e motore."""
import logging
import threading
import time

from config import GIB
from motore import MotoreErrore

ORA, GIORNO = 3600, 86400
OGNI_LETTURA = 6 * ORA
RIPROVA = ORA / 2
FRESCA = 13 * ORA              # oltre, i dati sono vecchi: non prendo e non lascio nulla
FINESTRA = 36 * ORA            # dove cerco le letture basse
DISTANZA = 23.5 * ORA          # tra la prima e l'ultima lettura bassa ("su 24 ore")
CUSTODIA_MINIMA = 14 * GIORNO
AL_SICURO_DA = 7 * GIORNO
ALTRI_MINIMI = 5
LETTURE_MINIME_SICURO = 20     # su circa 28 in 7 giorni
FERMO_MASSIMO = 7 * GIORNO
MOTIVI_NO = "scelta non trovata o già cambiata"
log = logging.getLogger("custode")


def gib(b):
    return f"{b / GIB:.1f}".replace(".", ",") + " GiB"


def frase(c, storia, posto):
    seeder = "un solo seeder" if c["seeder"] == 1 else f"solo {c['seeder']} seeder"
    numeri = ", ".join("?" if s["seeder"] is None else str(s["seeder"]) for s in storia)
    attesa = {0: "nessuno in attesa", 1: "1 persona in attesa"}.get(c["attesa"], f"{c['attesa']} persone in attesa")
    return (f"Numero {posto}: ha {seeder} (ultime letture: {numeri}), {attesa} "
            f"e occupa {gib(c['byte'])}, quindi ci sta.")


class Cervello:
    def __init__(self, archivio, motore, avvisa, spazio_libero, conf):
        self.a, self.motore, self.conf = archivio, motore, conf
        self._avvisa, self._libero = avvisa, spazio_libero
        self.blocco = threading.RLock()
        self._ultimo_giro = None

    # ---------- letture ----------
    def lettura_dovuta(self, ora):
        u = self.a.ultima_lettura()
        return ora >= float(self.a.nota("riprova_dopo", 0)) and (not u or ora - u["ts"] >= OGNI_LETTURA)

    def lettura_riuscita(self, ora, uploads, raccolte):
        with self.blocco:
            self.a.salva_lettura(ora, uploads, raccolte)
            self.a.annota("errore_sciop", "")
            self.proponi(ora)

    def lettura_fallita(self, ora, errore):
        with self.blocco:
            log.warning("SciOp non letto: %s", errore)
            self.a.annota("errore_sciop", errore)
            self.a.annota("riprova_dopo", ora + RIPROVA)

    def dati_freschi(self, ora):
        u = self.a.ultima_lettura()
        return bool(u) and ora - u["ts"] <= FRESCA

    # ---------- spazio ----------
    def libero(self):
        """Byte liberi, None se il disco non è montato."""
        try:
            return self._libero()
        except OSError:
            return None

    def disponibile(self):
        """Quanto posso ancora prendere, contando ciò che è già promesso ma non ancora sul disco."""
        libero = self.libero()
        if libero is None:
            return 0
        impegnati = self.a.scelte("approvato", "custodito")
        occupato = sum(s["byte"] for s in impegnati)
        da_scaricare = sum(s["byte"] if s["mancano"] is None else s["mancano"] for s in impegnati)
        return max(0, min(self.conf.massimo_totale - occupato, libero - da_scaricare - self.conf.liberi_minimi))

    # ---------- scelta ----------
    def ammessi(self):
        return [t for t in self.a.presenti() if t["raccolta"] in self.conf.approvate]

    def candidati(self, ora):
        decisi = {s["hash"] for s in self.a.scelte("approvato", "custodito", "rifiutato", "lasciato", "rinunciato")}
        buoni = []
        for t in self.ammessi():
            if t["hash"] in decisi or t["seeder"] not in (1, 2, 3) or t["byte"] > self.conf.massimo_per_torrent:
                continue
            storia = self.a.storia(t["hash"], ora - FINESTRA)
            basse = [s["ts"] for s in storia if s["seeder"] in (1, 2, 3)]
            if len(basse) >= 3 and basse[-1] - basse[0] >= DISTANZA:
                buoni.append({**t, "storia": storia})
        return sorted(buoni, key=lambda t: (t["seeder"], -t["attesa"], t["byte"], t["hash"]))

    def proponi(self, ora):
        """Rifà la lista delle proposte. Quelle già decise da te non si toccano."""
        if not self.dati_freschi(ora):
            return
        resto, piano = self.disponibile(), []
        for c in self.candidati(ora):
            if c["byte"] <= resto:
                resto -= c["byte"]
                piano.append(c)
        prima = {s["hash"]: s for s in self.a.scelte("proposto")}
        with self.a.db:
            self.a.db.execute("DELETE FROM scelte WHERE stato='proposto'")
            for n, c in enumerate(piano, 1):
                v = prima.get(c["hash"], {})
                self.a.db.execute("INSERT INTO scelte(hash,stato,posto,motivo,proposta,avvisato) "
                                  "VALUES(?,'proposto',?,?,?,?)",
                                  (c["hash"], n, frase(c, c["storia"], n), v.get("proposta", ora),
                                   v.get("avvisato", 0)))

    def senza_seeder(self):
        return [t for t in self.ammessi() if t["seeder"] == 0]

    def troppo_grandi(self):
        return sorted((t for t in self.ammessi()
                       if t["seeder"] == 1 and t["byte"] > self.conf.massimo_per_torrent),
                      key=lambda t: (-t["attesa"], t["byte"]))

    # ---------- comandi dalla pagina ----------
    def comando(self, azione, hash_, ora):
        """Restituisce una frase per la pagina."""
        with self.blocco:
            if azione in ("pausa", "riprendi"):
                self.a.annota("pausa", "si" if azione == "pausa" else "no")
                return "In pausa" if azione == "pausa" else "Ripartito"
            if azione == "approva":
                ok = self.a.scrivi("UPDATE scelte SET stato='approvato', dal=? WHERE hash=? AND stato='proposto'",
                                   ora, hash_)
                if not ok:
                    return MOTIVI_NO
                return "Approvato" if self.motore_pronto() else "Approvato: in attesa della VPN"
            if azione == "rifiuta":
                ok = self.a.scrivi("UPDATE scelte SET stato='rifiutato', fine=? WHERE hash=? AND stato='proposto'",
                                   ora, hash_)
                self.proponi(ora)
                return "Rifiutato" if ok else MOTIVI_NO
            if azione == "annulla":
                ok = self.a.scrivi("DELETE FROM scelte WHERE hash=? AND stato IN ('approvato','rifiutato')", hash_)
                self.proponi(ora)
                return "Annullato" if ok else MOTIVI_NO
            if azione == "lascia":
                s = next((s for s in self.a.scelte("custodito") if s["hash"] == hash_ and s["chiede_lascio"]), None)
                return "Lasciato" if s and self._lascia(s, ora, "lasciato", da_solo=False) else MOTIVI_NO
            return "Comando sconosciuto"

    def in_pausa(self):
        return self.conf.pausa or self.a.nota("pausa") == "si"

    # ---------- giro ogni 5 minuti ----------
    def motore_pronto(self):
        try:
            return bool(self.motore.pronto())
        except (MotoreErrore, OSError):
            return False

    def giro(self, ora):
        with self.blocco:
            passati = min(ora - self._ultimo_giro, 900) if self._ultimo_giro else 0
            self._ultimo_giro = ora
            libero, pronto = self.libero(), self.motore_pronto()
            # Un GiB di margine per ripartire, così non accende e spegne di continuo.
            era_poco = self.a.nota("avviso:spazio") == "si"
            poco = libero is None or libero < self.conf.liberi_minimi + (GIB if era_poco else 0)
            if pronto:
                try:
                    self.motore.ferma(download=poco, tutto=self.in_pausa())
                    self.motore.limiti(self.conf.upload_kbs(time.localtime(ora).tm_hour), self.conf.peer_massimi)
                    self._aggiorna_custoditi(ora, 0 if poco or self.in_pausa() else passati)
                    if not self.in_pausa():
                        if not poco:
                            self._prendi(ora)
                        self._valuta_lasci(ora)
                except (MotoreErrore, OSError) as e:
                    log.warning("motore: %s", e)
                    pronto = False
            self._avvisi(ora, poco, pronto)

    def _aggiorna_custoditi(self, ora, passati):
        stato = self.motore.stato()
        for s in self.a.scelte("custodito"):
            m = stato.get(s["hash"])
            if not m:
                continue
            avanza = s["mancano"] is None or m["mancano"] < s["mancano"]
            completo = s["completo"] or (ora if m["mancano"] == 0 else None)
            fermo = 0 if avanza or completo else s["fermo"] + passati
            self.a.scrivi("UPDATE scelte SET mancano=?, caricati=?, completo=?, fermo=? WHERE hash=?",
                          m["mancano"], m["caricati"], completo, fermo, s["hash"])

    def _prendi(self, ora):
        if not self.dati_freschi(ora):
            return
        if self.conf.automatico:
            self.a.scrivi("UPDATE scelte SET stato='approvato', dal=? WHERE stato='proposto'", ora)
        adesso = {t["hash"]: t for t in self.ammessi()}
        for s in self.a.scelte("approvato"):
            t = adesso.get(s["hash"])
            # disponibile() conta già questo torrent tra gli impegnati: basta che non sfori.
            if not t or not t["seeder"] or t["byte"] > self.conf.massimo_per_torrent or not self._ci_sta():
                continue
            self.motore.aggiungi(s)
            self.a.scrivi("UPDATE scelte SET stato='custodito', dal=? WHERE hash=?", ora, s["hash"])

    def _ci_sta(self):
        libero = self.libero()
        impegnati = self.a.scelte("approvato", "custodito")
        da_scaricare = sum(s["byte"] if s["mancano"] is None else s["mancano"] for s in impegnati)
        return (libero is not None and sum(s["byte"] for s in impegnati) <= self.conf.massimo_totale
                and libero - da_scaricare >= self.conf.liberi_minimi)

    def altri_custodi(self, s, ora):
        """Copie complete oltre alla mia, dall'ultima lettura. None se non lo so."""
        storia = self.a.storia(s["hash"], ora - FRESCA)
        if not storia or storia[-1]["seeder"] is None or storia[-1]["ts"] != self.a.ultima_lettura()["ts"]:
            return None
        return max(0, storia[-1]["seeder"] - (1 if s["completo"] else 0))

    def al_sicuro(self, s, ora):
        if not s["completo"] or ora - s["completo"] < CUSTODIA_MINIMA or self.altri_custodi(s, ora) is None:
            return False
        storia = self.a.storia(s["hash"], ora - AL_SICURO_DA)
        return (len(storia) >= LETTURE_MINIME_SICURO
                and all(x["seeder"] is not None and x["seeder"] - 1 >= ALTRI_MINIMI for x in storia))

    def _valuta_lasci(self, ora):
        for s in self.a.scelte("custodito"):
            if not s["completo"] and s["fermo"] >= FERMO_MASSIMO:
                self._lascia(s, ora, "rinunciato")
            elif self.al_sicuro(s, ora):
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
            altri = self.altri_custodi(s, ora)
            if altri is None or altri < 3:  # sarei tra le ultime 3 copie complete
                return False
        try:
            self.motore.rimuovi(s["hash"])
        except (MotoreErrore, OSError) as e:
            log.warning("non lasciato: %s", e)
            return False
        self.a.scrivi("UPDATE scelte SET stato=?, fine=?, chiede_lascio=0 WHERE hash=?", stato, ora, s["hash"])
        return True

    # ---------- avvisi: solo frasi fisse, mai nomi ----------
    def _avvisi(self, ora, poco, pronto):
        u = self.a.ultima_lettura()
        self._una_volta("spazio", poco, "Custode: poco spazio sul disco, niente download")
        self._una_volta("sciop", bool(u) and ora - u["ts"] > GIORNO, "Custode: SciOp non risponde da un giorno")
        if self.motore.configurato:
            self._una_volta("vpn", not pronto, "Custode: la VPN non è attiva, è tutto fermo")
        if self.a.una("SELECT 1 x FROM scelte WHERE stato='proposto' AND avvisato=0"):
            if self._avvisa("Custode: c'è una scelta da guardare"):
                self.a.scrivi("UPDATE scelte SET avvisato=1 WHERE stato='proposto'")
        self._una_volta("lascio", bool(self.a.una("SELECT 1 x FROM scelte WHERE stato='custodito' AND chiede_lascio")),
                        "Custode: c'è una scelta da guardare")

    def _una_volta(self, chiave, attivo, testo):
        gia = self.a.nota("avviso:" + chiave) == "si"
        if attivo and not gia and self._avvisa(testo):
            self.a.annota("avviso:" + chiave, "si")
        elif not attivo and gia:
            self.a.annota("avviso:" + chiave, "no")
