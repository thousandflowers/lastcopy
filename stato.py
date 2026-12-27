"""Un solo dizionario per la pagina, il JSON e il rapporto."""
import datetime
import json

from dataclasses import replace

from cervello import GIORNO, ORA
import siti
from academic import PREFISSO
from fonti import DI_CONF
from motore import MotoreErrore


GIORNI_COLLEGATI = 7
GIORNI_RETE = 30


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes") if ts else None


def _fonte(t):
    if t["raccolta"].startswith(PREFISSO):
        return {"fonte": "Academic Torrents", "link": f"https://academictorrents.com/details/{t['hash']}"}
    sito = siti.di(t["raccolta"])
    if sito:
        return {"fonte": sito.nome, "link": sito.pagina(t)}
    return {"fonte": "SciOp", "link": f"https://sciop.net/uploads/{t['corto']}"}


def _spazio(c):
    return {k: getattr(c, k) for k in ("massimo_totale", "liberi_minimi", "massimo_per_torrent")}


def avanzamento(cv):
    """Solo i numeri che cambiano di continuo: la pagina li chiede ogni pochi secondi."""
    try:
        return {"libero": cv.libero(), "torrent": {h: {"mancano": t["mancano"], "velocita": t.get("velocita", 0),
                                                   "peer": t.get("peer", 0)}
                                                   for h, t in cv.vivi().items()}}
    except (MotoreErrore, OSError):
        return {"libero": cv.libero(), "torrent": {}}


def costruisci(cv, ora):
    with cv.blocco:
        a, pronto, conf = cv.a, cv.motore_pronto(), cv.conf  # una volta sola: conf si ricalcola a ogni uso
        vivi = avanzamento(cv)["torrent"]
        adesso = {t["hash"]: t for t in a.presenti()}

        def _voce(t, **altro):
            return {"id": t["hash"], "nome": t["leggibile"] or t["nome"], "file": t["nome"], "byte": t["byte"],
                    "raccolta": conf.nomi.get(t["raccolta"]) or t["titolo"] or t["raccolta"],
                    **_fonte(t), "seeder": a.ultimo_seeder(t["hash"]),
                    "in_attesa": adesso.get(t["hash"], {}).get("attesa", 0), **altro}
        vpn = ("attiva" if cv.motore.vpn else "senza VPN") if pronto else ("non attiva" if cv.motore.configurato else "non ancora scelta")
        prima = a.una("SELECT MIN(ts) ts, COUNT(*) n FROM letture")
        ultima = a.ultima_lettura()
        impegnati = a.scelte("approvato", "custodito")
        custoditi = [_voce(s, dal=_iso(s["dal"]), giorni=int((ora - s["dal"]) / 86400),
                           completo=bool(s["completo"]), altri_custodi=cv.altri_custodi(s, ora),
                           mancano=vivi.get(s["hash"], {}).get(
                               "mancano", s["byte"] if s["mancano"] is None else s["mancano"]),
                           velocita=vivi.get(s["hash"], {}).get("velocita", 0),
                           peer=vivi.get(s["hash"], {}).get("peer"),
                           storia_collegati=[[r["ts"], r["peer"]] for r in
                                             a.collegati_per_ora(s["hash"], ora - GIORNI_COLLEGATI * GIORNO)],
                           storia_rete=[[int(r["ts"]), r["seeder"], r["attesa"]] for r in
                                        a.storia(s["hash"], ora - GIORNI_RETE * GIORNO)],
                           fermato=bool(s["pausa"]), in_controllo=bool(s["in_controllo"]),
                           controllato=_iso(s["controllato"]), danni=_iso(s["danni"]),
                           detto_si=bool(s["si_lascio"]), caricati=s["caricati"], chiede_di_lasciare=bool(s["chiede_lascio"]))
                     for s in a.scelte("custodito")]
        semplici = lambda *stati: [_voce(s, perche=s["motivo"], quando=_iso(s["fine"] or s["dal"] or s["proposta"]))
                                   for s in a.scelte(*stati)]
        # Tutti i possibili, nell'ordine giusto: la pagina ci riempie lo spazio mentre provi valori nuovi.
        senza_limite = replace(conf, massimo_per_torrent=float("inf"))
        candidati = cv.candidati(ora, senza_limite, provvisori=cv.storia_corta()) if cv.dati_freschi(ora) else []
        return {
            "aggiornato": _iso(ora),
            "vpn": vpn,
            "acceso": pronto,
            "da_fuori": json.loads(a.nota("da_fuori", "null")) if cv.vuole_porta() else None,
            "modalita": "automatico" if conf.automatico else "proponi",
            "pausa": cv.in_pausa(),
            "errore": a.nota("errore_config") or a.nota("errore_sciop") or a.nota("errore_academic") or a.nota("errore_siti") or None,
            "ultima_copia": _iso(cv.ultima_copia()),
            "errori_disco": cv.errori_disco(),
            "letture": prima["n"],
            "ultima_lettura": _iso(ultima and ultima["ts"]),
            "prossima_lettura": _iso(ultima and ultima["ts"] + cv.ogni_lettura()),
            "prime_scelte_dal": _iso(prima["ts"] + 24 * ORA) if prima["ts"] and cv.storia_corta() else None,
            "spazio": {"libero_sul_disco": cv.libero(), "minimo_libero": conf.liberi_minimi,
                       "occupato_o_promesso": sum(s["byte"] for s in impegnati), "massimo": conf.massimo_totale},
            "caricati_in_tutto": a.una("SELECT COALESCE(SUM(caricati),0) n FROM scelte")["n"],
            "preferenze": {**cv.fonti.preferenze(), "automatico": conf.automatico, "controlla_porta": cv.vuole_porta(), **{k: getattr(conf, k) for k in DI_CONF}},
            "fonti_accese": len(conf.approvate),
            "impostazioni": {"valori": _spazio(conf), "partenza": _spazio(cv.partenza),
                             "cambiate": bool(cv.scelti_da_te), "capienza_disco": cv.disco()[1]},
            "da_lasciare_per_spazio": [_voce(s, altri_custodi=cv.altri_custodi(s, ora), detto_si=bool(s["si_lascio"]))
                                       for s in cv.da_lasciare(ora)],
            "custoditi": custoditi,
            "in_attesa": [{**v, "stato": "in coda, parte quando c'è posto" if pronto else "parte quando il download è acceso"}
                          for v in semplici("approvato")],
            "candidati": [_voce(t) for t in candidati],
            "provvisori": cv.storia_corta(),
            "osservate": len(cv.ammessi()),
            "prossimi": semplici("proposto"),
            "lasciati": semplici("lasciato"),
            "rinunciati": semplici("rinunciato"),
            "rifiutati": semplici("rifiutato"),
            "senza_seeder": [_voce(t) for t in cv.senza_seeder()],
            "troppo_grandi": [_voce(t) for t in cv.troppo_grandi()],
        }
