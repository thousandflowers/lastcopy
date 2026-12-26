"""python3 -m unittest -v   (dati finti, niente rete esterna)"""
import base64
import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pagina
import sciop
import stato
from archivio import Archivio
from cervello import GIORNO, ORA, Cervello
from config import GIB, ConfigErrata, leggi_conf
from motore import MotoreErrore, SenzaVPN
from web import crea_server

QUI = os.path.dirname(os.path.abspath(__file__))
CONF = leggi_conf(f"{QUI}/custode.conf")
RACC = "chronicling-america"
T0 = 1_800_000_000


def up(h, seeder, gib=1, attesa=0, raccolta=RACC, **altro):
    return {"hash": h, "corto": h, "raccolta": raccolta, "nome": "nome-" + h, "byte": int(gib * GIB),
            "seeder": seeder, "attesa": attesa, "valido": True, **altro}


class MotoreFinto:
    configurato = True

    def __init__(self):
        self.su, self.dentro, self.tolti, self.fermi = True, {}, [], None

    def pronto(self):
        return self.su

    def aggiungi(self, s):
        if not self.su:
            raise MotoreErrore("giù")
        self.dentro[s["hash"]] = {"mancano": s["byte"], "caricati": 0}

    def rimuovi(self, h):
        if not self.su:
            raise MotoreErrore("giù")
        del self.dentro[h]
        self.tolti.append(h)

    def stato(self):
        return self.dentro

    def ferma(self, download, tutto):
        self.fermi = (download, tutto)

    def limiti(self, kbs, peer):
        self.lim = (kbs, peer)


class Base(unittest.TestCase):
    def setUp(self):
        self.libero = 500 * GIB
        self.avvisi = []
        self.m = MotoreFinto()
        self.cv = self.nuovo(self.m)

    def nuovo(self, motore, conf=CONF):
        a = Archivio(":memory:")
        self.addCleanup(a.db.close)
        return Cervello(a, motore, lambda t: self.avvisi.append(t) or True, lambda: self.libero, conf)

    def letture(self, *giri, da=T0, cv=None):
        """Una lettura ogni 6 ore. Restituisce l'ora dell'ultima."""
        for i, uploads in enumerate(giri):
            ora = da + i * 6 * ORA
            (cv or self.cv).lettura_riuscita(ora, uploads, [])
        return ora

    def scelti(self, *stati):
        return [s["hash"] for s in self.cv.a.scelte(*(stati or ("proposto",)))]

    def custodisci(self, h="a", seeder=2):
        ora = self.letture(*[[up(h, seeder)]] * 5)
        self.cv.comando("approva", h, ora)
        self.cv.giro(ora)
        self.assertEqual(self.scelti("custodito"), [h])
        return ora


class SpazioFinito(Base):
    def test_rispetta_totale_e_singolo(self):
        giro = [up("grande", 1, 15.1)] + [up(f"t{i}", 1, 14) for i in range(4)]
        self.letture(*[giro] * 5)
        self.assertEqual(self.scelti(), ["t0", "t1"])  # 28 GiB, il terzo sforerebbe i 40
        self.assertEqual([t["hash"] for t in self.cv.troppo_grandi()], ["grande"])

    def test_conta_cio_che_deve_ancora_arrivare(self):
        self.libero = 210 * GIB
        ora = self.letture(*[[up("a", 1, 6), up("b", 2, 6)]] * 5)
        self.assertEqual(self.scelti(), ["a"])
        self.cv.comando("approva", "a", ora)
        self.cv.giro(ora)
        self.assertEqual(self.cv.disponibile(), 4 * GIB)

    def test_sotto_200_ferma_solo_i_download_e_avvisa_una_volta(self):
        ora = self.custodisci()
        self.libero = 199 * GIB
        self.cv.giro(ora + 300)
        self.cv.giro(ora + 600)
        self.assertEqual(self.m.fermi, (True, False))
        self.assertEqual(sum("poco spazio" in t for t in self.avvisi), 1)
        self.assertEqual(self.m.tolti, [])
        self.libero = 202 * GIB
        self.cv.giro(ora + 900)
        self.assertEqual(self.m.fermi, (False, False))

    def test_spazio_finito_dopo_approva_non_aggiunge(self):
        ora = self.letture(*[[up("a", 1, 5)]] * 5)
        self.cv.comando("approva", "a", ora)
        self.libero = 204 * GIB
        self.cv.giro(ora)
        self.assertEqual(self.m.dentro, {})

    def test_disco_staccato(self):
        def via():
            raise OSError
        self.cv._libero = via
        self.letture(*[[up("a", 1)]] * 5)
        self.assertEqual(self.scelti(), [])


class ApiSpenta(Base):
    def test_errore_chiaro_se_non_risponde(self):
        with self.assertRaises(sciop.SciopErrore):
            sciop.leggi("http://127.0.0.1:9", pausa=0)

    def test_lettura_a_meta_o_rotta_scartata(self):
        risposte = {"meta": {"items": [], "pages": 1, "total": 50}, "rotta": {"boh": 1}}

        class Api(BaseHTTPRequestHandler):
            def do_GET(self):
                dati = json.dumps(risposte[self.path.split("/")[1]]).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(dati)

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for caso in risposte:
            with self.subTest(caso), self.assertRaises(sciop.SciopErrore):
                sciop.leggi(f"http://127.0.0.1:{s.server_port}/{caso}", pausa=0)

    def test_dati_vecchi_non_prende_e_non_lascia(self):
        ora = self.letture(*[[up("a", 1)]] * 5)
        self.cv.comando("approva", "a", ora)
        self.cv.lettura_fallita(ora + 6 * ORA, "spenta")
        self.assertFalse(self.cv.lettura_dovuta(ora + 6 * ORA + 60))
        self.assertTrue(self.cv.lettura_dovuta(ora + 7 * ORA))
        self.cv.giro(ora + 25 * ORA)
        self.assertEqual(self.m.dentro, {})
        self.assertIn("Custode: SciOp non risponde da un giorno", self.avvisi)


class VpnCaduta(Base):
    def test_senza_vpn_approva_non_fa_partire_niente(self):
        self.cv = self.nuovo(SenzaVPN(), replace(CONF, automatico=True))
        ora = self.letture(*[[up("a", 1)]] * 5)
        self.assertEqual(self.cv.comando("approva", "a", ora), "Approvato: in attesa della VPN")
        for i in range(10):
            self.cv.giro(ora + i * 300)
        s = stato.costruisci(self.cv, ora)
        self.assertEqual((s["custoditi"], s["in_attesa"][0]["stato"]), ([], "in attesa della VPN"))
        self.assertIn("In attesa della vpn", pagina.html(s).replace("VPN", "vpn"))
        with self.assertRaises(MotoreErrore):
            SenzaVPN().aggiungi({})

    def test_cade_durante_la_custodia(self):
        ora = self.custodisci()
        self.m.su = False
        for i in range(1, 9 * 24 * 12):  # 9 giorni giù
            self.cv.giro(ora + i * 300)
        self.assertEqual(self.avvisi.count("Custode: la VPN non è attiva, è tutto fermo"), 1)
        self.assertEqual((self.m.tolti, self.scelti("custodito")), ([], ["a"]))
        self.m.su = True
        self.cv.giro(ora + 9 * GIORNO)  # il tempo senza VPN non conta come download fermo
        self.assertEqual(self.scelti("custodito"), ["a"])


class SeederCheOscillano(Base):
    def prova(self, *seeder):
        self.letture(*[[up("a", s)] for s in seeder])
        return self.scelti() == ["a"]

    def test_ventiquattro_ore_servono_tutte(self):
        self.assertFalse(self.prova(1, 1, 1, 1))

    def test_stabile(self):
        self.assertTrue(self.prova(2, 2, 2, 2, 2))

    def test_oscilla_ma_basso_tre_volte_su_24_ore(self):
        self.assertTrue(self.prova(2, 5, 3, 4, 2))

    def test_basso_solo_due_volte(self):
        self.assertFalse(self.prova(2, 5, 6, 4, 2))

    def test_adesso_e_risalito(self):
        self.assertFalse(self.prova(2, 2, 2, 2, 2, 6))

    def test_zero_e_dato_mancante(self):
        self.assertFalse(self.prova(1, 1, 1, 1, 0))
        self.assertEqual([t["hash"] for t in self.cv.senza_seeder()], ["a"])

    def test_dato_mancante(self):
        self.assertFalse(self.prova(1, 1, 1, 1, None))

    def test_ordine(self):
        giro = [up("d", 2, 1, 9), up("c", 1, 3, 1), up("b", 1, 2, 1), up("a", 1, 9, 5)]
        self.letture(*[giro] * 5)
        self.assertEqual(self.scelti(), ["a", "b", "c", "d"])

    def custodia(self, seeder_per_lettura, conf=CONF):
        self.cv.conf = conf
        ora = self.custodisci()
        self.m.dentro["a"]["mancano"] = 0
        self.cv.giro(ora + 300)
        for i, s in enumerate(seeder_per_lettura, 1):
            self.cv.lettura_riuscita(ora + i * 6 * ORA, [up("a", s)], [])
            self.cv.giro(ora + i * 6 * ORA + 300)
        return ora

    def test_al_sicuro_chiede(self):
        self.custodia([6] * 57)
        self.assertEqual(self.cv.a.scelte("custodito")[0]["chiede_lascio"], 1)
        self.assertEqual(self.m.tolti, [])

    def test_automatico_lascia_ma_non_prima_di_14_giorni(self):
        auto = replace(CONF, automatico=True)
        self.custodia([6] * 55, auto)
        self.assertEqual(self.m.tolti, [])
        self.cv = self.nuovo(self.m)
        self.m.dentro.clear()
        self.custodia([6] * 57, auto)
        self.assertEqual(self.m.tolti, ["a"])

    def test_cinque_con_me_non_bastano_e_un_calo_riparte_da_capo(self):
        auto = replace(CONF, automatico=True)
        self.custodia([5] * 60, auto)
        self.assertEqual(self.m.tolti, [])
        self.cv = self.nuovo(self.m)
        self.m.dentro.clear()
        self.custodia([8] * 50 + [4] + [8] * 10, auto)
        self.assertEqual(self.m.tolti, [])

    def test_ultime_tre_copie_mai_da_solo(self):
        ora = self.custodia([3])
        s = self.cv.a.scelte("custodito")[0]
        self.assertFalse(self.cv._lascia(s, ora + 6 * ORA + 300, "lasciato"))

    def test_download_fermo_rinuncia_uno_al_giorno(self):
        ora = self.letture(*[[up("a", 1), up("b", 1)]] * 5)
        for h in "ab":
            self.cv.comando("approva", h, ora)
        fermi = []
        for i in range(8 * 24 * 12 + 12):
            self.cv.giro(ora + i * 300)
            if len(self.m.tolti) > len(fermi):
                fermi.append(i * 300)
        self.assertEqual(len(fermi), 2)
        self.assertGreaterEqual(fermi[0], 7 * GIORNO)
        self.assertGreaterEqual(fermi[1] - fermi[0], GIORNO)


class SparitoDaSciop(Base):
    def test_proposta_ritirata(self):
        ora = self.letture(*[[up("a", 1), up("b", 5)]] * 5)
        self.assertEqual(self.scelti(), ["a"])
        self.cv.lettura_riuscita(ora + 6 * ORA, [up("b", 5)], [])
        self.assertEqual(self.scelti(), [])

    def test_rimosso_dai_moderatori(self):
        self.letture(*[[up("a", 1)]] * 4, [up("a", 1, valido=False)])
        self.assertEqual(self.scelti(), [])

    def test_approvato_ma_sparito_non_parte(self):
        ora = self.letture(*[[up("a", 1), up("b", 5)]] * 5)
        self.cv.comando("approva", "a", ora)
        self.cv.lettura_riuscita(ora + 6 * ORA, [up("b", 5)], [])
        self.cv.giro(ora + 6 * ORA)
        self.assertEqual(self.m.dentro, {})

    def test_custodito_resta(self):
        self.cv.conf = replace(CONF, automatico=True)
        ora = self.custodisci()
        self.m.dentro["a"]["mancano"] = 0
        self.cv.giro(ora + 300)
        for i in range(1, 80):
            self.cv.lettura_riuscita(ora + i * 6 * ORA, [up("b", 9)], [])
            self.cv.giro(ora + i * 6 * ORA + 1)
        self.assertEqual((self.m.tolti, self.scelti("custodito")), ([], ["a"]))
        self.assertIsNone(self.cv.altri_custodi(self.cv.a.scelte("custodito")[0], ora + 79 * 6 * ORA))


class Regole(Base):
    def test_solo_raccolte_approvate(self):
        self.letture(*[[up("x", 1, raccolta="altro"), up("a", 1)]] * 5)
        self.assertEqual(self.scelti(), ["a"])

    def test_vietata_vince_e_config_errata(self):
        with open(f"{QUI}/custode.conf", encoding="utf-8") as f:
            testo = f.read()
        with tempfile.TemporaryDirectory() as d:
            for nuovo in (testo.replace("vietate =", "vietate = usfs-treesearch"),
                          testo.replace("= proponi", "= forse"), testo.replace("= 15", "= tanto"), "ciao"):
                with open(d + "/c", "w", encoding="utf-8") as f:
                    f.write(nuovo)
                if "vietate = usfs" in nuovo:
                    self.assertNotIn("usfs-treesearch", leggi_conf(d + "/c").approvate)
                else:
                    self.assertRaises(ConfigErrata, leggi_conf, d + "/c")

    def test_rifiuta_annulla_pausa(self):
        ora = self.letture(*[[up("a", 1)]] * 5)
        self.cv.comando("rifiuta", "a", ora)
        self.assertEqual(self.scelti(), [])
        self.cv.comando("annulla", "a", ora)
        self.assertEqual(self.scelti(), ["a"])
        self.cv.comando("approva", "a", ora)
        self.cv.comando("pausa", "", ora)
        self.cv.giro(ora)
        self.assertEqual((self.m.dentro, self.m.fermi), ({}, (False, True)))

    def test_avvisi_senza_nomi_e_una_volta(self):
        ora = self.letture(*[[up("segreto", 1)]] * 5)
        self.cv.giro(ora)
        self.cv.lettura_riuscita(ora + 6 * ORA, [up("segreto", 1)], [])
        self.cv.giro(ora + 6 * ORA)
        self.assertEqual(self.avvisi, ["Custode: c'è una scelta da guardare"])


class Pagina(Base):
    def setUp(self):
        super().setUp()
        self.cv = self.nuovo(SenzaVPN())
        self.letture(*[[up("a", 1, nome="<script>x</script>")]] * 5)
        self.s = crea_server(("127.0.0.1", 0), self.cv, "giusta", ["127.0.0.0/8"])
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.host = f"127.0.0.1:{self.s.server_port}"

    def chiedi(self, metodo, percorso, corpo=None, **testate):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=5)
        c.request(metodo, percorso, corpo, testate)
        r = c.getresponse()
        testo = r.read().decode()
        c.close()
        return r.status, testo

    def comando(self, password="giusta", origine=None, **d):
        return self.chiedi("POST", "/comando", urllib.parse.urlencode(d), Origin=origine or "http://" + self.host,
                           Authorization="Basic " + base64.b64encode(b"x:" + password.encode()).decode())

    def test_pagina_json_ed_escape(self):
        codice, testo = self.chiedi("GET", "/")
        self.assertEqual(codice, 200)
        self.assertNotIn("<script>", testo)
        self.assertEqual(json.loads(self.chiedi("GET", "/stato.json")[1])["vpn"], "non ancora scelta")
        self.assertEqual(self.chiedi("GET", "/../custode.db")[0], 404)

    def test_comandi_protetti(self):
        self.assertEqual(self.comando("sbagliata", azione="approva", id="a")[0], 401)
        self.assertEqual(self.comando(origine="http://cattivo", azione="approva", id="a")[0], 403)
        self.assertEqual(self.chiedi("GET", "/", Host="cattivo")[0], 403)
        self.assertEqual(self.scelti(), ["a"])

    def test_approva_mostra_in_attesa(self):
        codice, testo = self.comando(azione="approva", id="a")
        self.assertEqual(codice, 200)
        self.assertIn("in attesa della VPN", testo)
        self.assertEqual(self.scelti("approvato"), ["a"])

    def test_fuori_casa(self):
        s = crea_server(("127.0.0.1", 0), self.cv, "x", ["192.168.1.0/24"])
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=5)
        c.request("GET", "/")
        self.assertEqual(c.getresponse().status, 403)
        c.close()


if __name__ == "__main__":
    unittest.main()
