"""Un solo dizionario per la pagina, il JSON e il rapporto."""
import datetime

from cervello import DISTANZA, ORA, OGNI_LETTURA


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes") if ts else None


def _voce(t, **altro):
    return {"id": t["hash"], "nome": t["nome"], "raccolta": t["titolo"] or t["raccolta"], "byte": t["byte"],
            "link": f"https://sciop.net/uploads/{t['corto']}", **altro}


def _spazio(c):
    return {k: getattr(c, k) for k in ("massimo_totale", "liberi_minimi", "massimo_per_torrent")}


def costruisci(cv, ora):
    with cv.blocco:
        a, pronto = cv.a, cv.motore_pronto()
        vpn = "attiva" if pronto else ("non attiva" if cv.motore.configurato else "non ancora scelta")
        prima = a.una("SELECT MIN(ts) ts, COUNT(*) n FROM letture")
        ultima = a.ultima_lettura()
        impegnati = a.scelte("approvato", "custodito")
        custoditi = [_voce(s, dal=_iso(s["dal"]), giorni=int((ora - s["dal"]) / 86400),
                           completo=bool(s["completo"]), altri_custodi=cv.altri_custodi(s, ora),
                           caricati=s["caricati"], chiede_di_lasciare=bool(s["chiede_lascio"]))
                     for s in a.scelte("custodito")]
        semplici = lambda *stati: [_voce(s, perche=s["motivo"], quando=_iso(s["fine"] or s["dal"] or s["proposta"]))
                                   for s in a.scelte(*stati)]
        return {
            "aggiornato": _iso(ora),
            "vpn": vpn,
            "modalita": "automatico" if cv.conf.automatico else "proponi",
            "pausa": cv.in_pausa(),
            "errore": a.nota("errore_config") or a.nota("errore_sciop") or None,
            "letture": prima["n"],
            "ultima_lettura": _iso(ultima and ultima["ts"]),
            "prossima_lettura": _iso(ultima and ultima["ts"] + OGNI_LETTURA),
            "prime_scelte_dal": _iso(prima["ts"] + 24 * ORA) if prima["ts"] and ora - prima["ts"] < DISTANZA else None,
            "spazio": {"libero_sul_disco": cv.libero(), "minimo_libero": cv.conf.liberi_minimi,
                       "occupato_o_promesso": sum(s["byte"] for s in impegnati), "massimo": cv.conf.massimo_totale},
            "caricati_in_tutto": a.una("SELECT COALESCE(SUM(caricati),0) n FROM scelte")["n"],
            "impostazioni": {"valori": _spazio(cv.conf), "partenza": _spazio(cv.partenza),
                             "cambiate": bool(cv.scelti_da_te), "capienza_disco": cv.disco()[1]},
            "da_lasciare_per_spazio": [_voce(s, altri_custodi=cv.altri_custodi(s, ora), detto_si=bool(s["si_lascio"]))
                                       for s in cv.da_lasciare(ora)],
            "custoditi": custoditi,
            "in_attesa": [{**v, "stato": "in coda, parte quando c'è posto" if pronto else "in attesa della VPN"}
                          for v in semplici("approvato")],
            "prossimi": semplici("proposto"),
            "lasciati": semplici("lasciato"),
            "rinunciati": semplici("rinunciato"),
            "rifiutati": semplici("rifiutato"),
            "senza_seeder": [_voce(t, in_attesa=t["attesa"]) for t in cv.senza_seeder()],
            "troppo_grandi": [_voce(t, in_attesa=t["attesa"]) for t in cv.troppo_grandi()],
        }
