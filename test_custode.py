"""python3 -m unittest -v   (dati finti, niente rete esterna)"""
import ast
import html.parser
import base64
import http.client
import json
import re
import os
import shutil
import socket
import socketserver
import sqlite3
import struct
import subprocess
import tempfile
import time
import threading
import unittest
import unittest.mock
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import academic
import argomenti
import chiave
import copia
import custode
import disco
import prepara
import sciop
import siti
import stato
import tracker
from argomenti import ARGOMENTI
from archivio import Archivio
from fonti import ordina
import lingue
from lingue import LINGUE, PAROLE
from cervello import GIORNO, ORA, Cervello
from config import GB, ConfigErrata, leggi_casa, leggi_conf, leggi_segreti
from riempitivi import libera
from motore import MotoreErrore, SenzaVPN, Transmission, annuncio_personale, scarica_torrent
from web import crea_server

QUI = os.path.dirname(os.path.abspath(__file__))
CONF = leggi_conf(f"{QUI}/custode.conf")
RACC = "chronicling-america"
T0 = 1_800_000_000


def up(h, seeder, gb=1, attesa=0, raccolta=RACC, **altro):
    return {"hash": h, "corto": h, "raccolta": raccolta, "nome": "nome-" + h, "byte": int(gb * GB),
            "seeder": seeder, "attesa": attesa, "valido": True, **altro}


def valori(totale=200, liberi=50, torrent=80):
    return {"massimo_totale": str(totale), "liberi_minimi": str(liberi), "massimo_per_torrent": str(torrent)}


class MotoreFinto:
    configurato = True
    vpn = True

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

    def ferma(self, download, tutto, fermi=()):
        self.fermi, self.a_mano = (download, tutto), list(fermi)

    def limiti(self, kbs, peer, download=0):
        self.lim, self.giu = (kbs, peer), download

    def firma(self, h):
        self.firmati = getattr(self, "firmati", []) + [h]
        return self.risposta_firma

    risposta_firma = None
    viste = [50, 50]  # copie complete dette dai tracker

    def copie(self, h):
        return self.viste

    def ricontrolla(self, h):
        self.riletti = getattr(self, "riletti", []) + [h]
        self.dentro[h]["in_controllo"] = True

    def raggiungibile(self):
        self.controlli = getattr(self, "controlli", 0) + 1
        return self.da_fuori

    da_fuori = {"porta": 51414, "ipv4": False, "ipv6": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.libero = 500 * GB
        self.avvisi = []
        self.m = MotoreFinto()
        self.cv = self.nuovo(self.m)

    def nuovo(self, motore, conf=CONF):
        a = Archivio(":memory:")
        self.addCleanup(a.db.close)
        cv = Cervello(a, motore, lambda t: self.avvisi.append(t) or True, lambda: (self.libero, 1000 * GB), conf)
        cv.sorte = lambda cosa: 0  # niente caso: l'ordine e i tempi sono quelli esatti. Il caso si prova in ACaso
        return cv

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
        giro = [up("grande", 1, 81)] + [up(f"t{i}", 1, 70) for i in range(4)]
        self.letture(*[giro] * 5)
        self.assertEqual(self.scelti(), ["t0", "t1"])  # 140 GB, il terzo sforerebbe i 200
        self.assertEqual([t["hash"] for t in self.cv.troppo_grandi()], ["grande"])

    def test_avanza_spazio_e_lo_riempie_con_i_piccoli(self):
        self.letture(*[[up("a", 1, 80, 9), up("b", 1, 80, 8), up("c", 1, 70, 7), up("d", 3, 30, 1)]] * 5)
        self.assertEqual(self.scelti(), ["a", "b", "d"])

    def test_conta_cio_che_deve_ancora_arrivare(self):
        self.libero = 60 * GB
        ora = self.letture(*[[up("a", 1, 6), up("b", 2, 6)]] * 5)
        self.assertEqual(self.scelti(), ["a"])
        self.cv.comando("approva", "a", ora)
        self.cv.giro(ora)
        self.cv.proponi(ora)
        self.assertEqual((self.scelti("custodito"), self.scelti()), (["a"], []))

    def test_sotto_il_minimo_ferma_solo_i_download_e_avvisa_una_volta(self):
        ora = self.custodisci()
        self.libero = 49 * GB
        self.cv.giro(ora + 300)
        self.cv.giro(ora + 600)
        self.assertEqual(self.m.fermi, (True, False))
        self.assertEqual(sum("poco spazio" in t for t in self.avvisi), 1)
        self.assertEqual(self.m.tolti, [])
        self.libero = 52 * GB
        self.cv.giro(ora + 900)
        self.assertEqual(self.m.fermi, (False, False))

    def test_spazio_finito_dopo_approva_non_aggiunge(self):
        ora = self.letture(*[[up("a", 1, 5)]] * 5)
        self.cv.comando("approva", "a", ora)
        self.libero = 54 * GB
        self.cv.giro(ora)
        self.assertEqual(self.m.dentro, {})

    def test_approvati_in_eccesso_entrano_quelli_che_ci_stanno(self):
        ora = self.letture(*[[up("a", 1, 80), up("b", 1, 80)]] * 5)
        for h in "ab":
            self.cv.comando("approva", h, ora)
        self.cv.salva_impostazioni(valori(100), ora)
        self.assertEqual((self.scelti("custodito"), self.scelti("approvato")), (["a"], ["b"]))

    def test_disco_staccato(self):
        def via():
            raise OSError
        self.cv._spazio = via
        self.letture(*[[up("a", 1)]] * 5)
        self.assertEqual(self.scelti(), [])


class SaluteDisco(Base):
    def finto(self, opzioni="rw", numero="8:1", c_e=True, errori=None, dove="/srv/storage"):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        def scrivi(nome, testo):
            os.makedirs(os.path.dirname(d.name + nome), exist_ok=True)
            with open(d.name + nome, "w", encoding="utf-8") as f:
                f.write(testo)
        scrivi("/proc/self/mountinfo", "20 1 179:2 / / rw - ext4 /dev/mmcblk0p2 rw\n"
               f"564 530 {numero} / {dove} ro,nosuid shared:370 master:212 - ext4 /dev/sda1 {opzioni}\n")
        if c_e:
            scrivi("/sys/dev/block/8:1", "")
        if errori is not None:
            scrivi("/sys/fs/ext4/sda1/errors_count", f"{errori}\n")
        return d.name

    def test_guasto(self):
        q = "/srv/storage"
        self.assertIsNone(disco.guasto(q, self.finto()))  # il servizio lo vede in sola lettura: è normale
        self.assertIsNone(disco.guasto(q, self.finto(numero="0:44", c_e=False)))
        self.assertIsNone(disco.guasto("/srv/a b", self.finto(dove="/srv/a\\040b")))
        self.assertEqual(disco.guasto(q, self.finto(dove="/srv/altro")), "non è montato")
        self.assertEqual(disco.guasto(q, self.finto(c_e=False)), "è stato staccato")
        for opzioni in ("ro,errors=remount-ro", "rw,errors=remount-ro,emergency_ro"):
            self.assertIn("sola lettura", disco.guasto(q, self.finto(opzioni=opzioni)))

    def test_errori(self):
        self.assertEqual([disco.errori("/srv/storage", self.finto(errori=n)) for n in (None, 0, 3)], [0, 0, 3])
        self.assertEqual(disco.errori("/srv/altro", self.finto(errori=3)), 0)

    def test_ferma_tutto_e_avvisa_con_la_frase_giusta(self):
        ora = self.custodisci()
        self.cv._spazio = lambda: (_ for _ in ()).throw(OSError("il disco è stato staccato"))
        self.avvisi.clear()
        for i in (1, 2):
            self.cv.giro(ora + i * 300)
        self.assertEqual((self.m.fermi, self.avvisi), ((True, True), ["Custode: il disco non risponde, è tutto fermo"]))
        self.cv._spazio = lambda: (500 * GB, 1000 * GB)
        self.cv.errori_disco = lambda: 2
        self.cv.giro(ora + 900)
        self.assertEqual((self.m.fermi, self.avvisi[1:]), ((False, False), ["Custode: il disco ha segnato degli errori, va controllato"]))
        self.assertEqual(stato.costruisci(self.cv, ora + 900)["errori_disco"], 2)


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
        self.assertEqual(self.cv.comando("approva", "a", ora), "Approvato: parte quando il download è acceso")
        for i in range(10):
            self.cv.giro(ora + i * 300)
        s = stato.costruisci(self.cv, ora)
        self.assertEqual((s["custoditi"], s["in_attesa"][0]["stato"]), ([], "parte quando il download è acceso"))
        self.assertEqual(s["in_attesa"][0]["stato"], "parte quando il download è acceso")
        with self.assertRaises(MotoreErrore):
            SenzaVPN().aggiungi({})

    def test_cade_durante_la_custodia(self):
        ora = self.custodisci()
        self.m.su = False
        for i in range(1, 9 * 24 * 12):  # 9 giorni giù
            self.cv.giro(ora + i * 300)
        self.assertEqual(self.avvisi.count("Custode: il download non risponde, è tutto fermo"), 1)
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
        giro = [up("e", 2, 1, 1), up("d", 3, 1, 9), up("c", 1, 3, 1), up("b", 1, 2, 1), up("a", 1, 9, 5)]
        self.letture(*[giro] * 5)
        self.assertEqual(self.scelti(), ["a", "b", "c", "d", "e"])

    def custodia(self, seeder_per_lettura, conf=CONF):
        self.cv.partenza = conf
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

    def test_copie_gonfiate_da_un_tracker_non_bastano(self):
        for automatico in (True, False):
            for viste, va in (([0, 1, 90], False), ([], False), ([4], False), ([0, 4, 4, 5, 6, 9], True), ([6], True)):
                with self.subTest(automatico=automatico, viste=viste):
                    self.m = MotoreFinto()
                    self.m.viste = viste
                    self.cv = self.nuovo(self.m)
                    self.custodia([8] * 57, replace(CONF, automatico=automatico))
                    chiede = [s["chiede_lascio"] for s in self.cv.a.scelte("custodito")]
                    self.assertEqual((self.m.tolti, chiede), (["a"], []) if va and automatico else ([], [int(va)]))

    def test_una_domanda_gia_fatta_non_va_e_viene(self):
        ora = self.custodia([8] * 57) + 57 * 6 * ORA
        self.m.viste = [4, 4]  # i tracker cambiano idea
        self.cv.giro(ora + 600)
        self.assertEqual(self.cv.a.scelte("custodito")[0]["chiede_lascio"], 1)
        self.cv.partenza = replace(CONF, automatico=True)  # ma da solo non cancella
        self.cv.giro(ora + 900)
        self.assertEqual(self.m.tolti, [])

    def test_avanzamento_dal_vivo(self):
        ora = self.custodisci()
        self.m.dentro["a"].update(mancano=GB // 4, velocita=5)
        self.assertEqual(stato.avanzamento(self.cv)["torrent"], {"a": {"mancano": GB // 4, "velocita": 5, "peer": 0}})
        self.assertEqual(stato.costruisci(self.cv, ora)["custoditi"][0]["mancano"], GB // 4)
        self.m.stato = lambda: (_ for _ in ()).throw(MotoreErrore("giù"))
        self.assertEqual(stato.avanzamento(self.cv)["torrent"], {})
        self.assertEqual(stato.costruisci(self.cv, ora)["custoditi"][0]["mancano"], GB)

    def test_i_riempitivi_non_falsano_la_percentuale(self):
        self.custodisci()
        self.m.dentro["a"].update(totale=2 * GB, mancano=GB)
        self.assertEqual(self.cv.vivi()["a"]["mancano"], GB // 2)
        self.m.dentro["a"].update(mancano=1)
        self.assertEqual(self.cv.vivi()["a"]["mancano"], 1)  # mai zero prima della fine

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
        self.cv.partenza = replace(CONF, automatico=True)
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
                          testo.replace("= proponi", "= forse"), testo.replace("= 80", "= tanto"), "ciao"):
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


@unittest.skipUnless(shutil.which("fallocate"), "solo su Linux")
class Riempitivi(unittest.TestCase):
    def test_libera_solo_gli_zeri_dentro_pad(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as d:
            os.makedirs(d + "/x/.pad")
            for nome, dati in (("x/.pad/1", bytes(1 << 20)), ("x/.pad/2", b"a" * (1 << 20)), ("x/vero", bytes(1 << 20))):
                with open(f"{d}/{nome}", "wb") as f:
                    f.write(dati)
                    f.flush()
                    os.fsync(f.fileno())
            self.assertGreater(libera(d), 1_000_000)
            for nome, dati, pieno in (("x/.pad/1", bytes(1 << 20), False), ("x/.pad/2", b"a" * (1 << 20), True),
                                      ("x/vero", bytes(1 << 20), True)):
                with open(f"{d}/{nome}", "rb") as f:
                    self.assertEqual(f.read(), dati)
                self.assertEqual(os.stat(f"{d}/{nome}").st_blocks * 512 >= 1 << 20, pieno)


class FileTorrent(unittest.TestCase):
    def test_indirizzo_v2_se_c_e(self):
        chiesti = []

        class G(BaseHTTPRequestHandler):
            def do_GET(self):
                chiesti.append(self.path)
                self.send_response(200)
                self.end_headers()
                t = {"v1_infohash": "uno", "v2_infohash": "due" if "ibrido" in self.path else None, "file_name": "x y.torrent"}
                self.wfile.write(json.dumps({"torrent": t}).encode() if "/api/" in self.path else b"d8:announce")

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for corto, codice in (("ibrido", "due"), ("vecchio", "uno")):
            self.assertEqual(scarica_torrent({"corto": corto}, f"http://127.0.0.1:{s.server_port}"), b"d8:announce")
            self.assertEqual(chiesti[-1], f"/torrents/{codice}/x%20y.torrent")


class TransmissionVero(unittest.TestCase):
    """Un finto Transmission dietro la presa: conta cosa gli viene chiesto."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(d.cleanup)
        self.chiesti, self.torrent, self.porte, prova = [], [], {}, self

        class G(BaseHTTPRequestHandler):
            def do_POST(self):
                q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                buono = self.headers["X-Transmission-Session-Id"] == "s1"
                self.send_response(200 if buono else 409)
                self.send_header("X-Transmission-Session-Id", "s1")
                self.end_headers()
                if buono:
                    prova.chiesti.append((q["method"], q["arguments"]))
                    esito = prova.porte.get(q["arguments"].get("ip_protocol"), "success")
                    r = {"torrent-get": {"torrents": prova.torrent}, "session-get": {"peer-port": 50000},
                         "port-test": {"port-is-open": esito is True},
                         "torrent-add": {"torrent-added": {"hashString": "a"}}}.get(q["method"], {})
                    self.wfile.write(json.dumps({"result": esito if isinstance(esito, str) else "success", "arguments": r}).encode())

            def address_string(self):
                return ""

            def log_message(self, *a):
                pass

        class Presa(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True
        s = Presa(d.name + "/x", G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.m = Transmission(d.name + "/x", "/c", lambda s: b"d")

    def test_aggiunge_nella_sua_cartella_e_controlla_il_torrent(self):
        self.assertTrue(self.m.pronto())
        self.m.aggiungi({"hash": "a", "nome": "x"})
        self.assertEqual(self.chiesti[-1][1]["download-dir"], "/c/a")
        self.assertRaises(MotoreErrore, self.m.aggiungi, {"hash": "altro", "nome": "x"})
        self.assertEqual(self.chiesti[-1], ("torrent-remove", {"ids": ["a"], "delete-local-data": True}))

    def test_ferma_solo_quello_che_serve(self):
        t = lambda h, manca, stato: {"hashString": h, "leftUntilDone": manca, "uploadedEver": 0, "rateDownload": 7, "status": stato,
                                     "sizeWhenDone": 10, "peersConnected": 3}
        self.torrent = [t("scarica", 5, 4), t("condivide", 0, 6)]
        self.m.ferma(download=True, tutto=False)
        self.assertEqual(self.chiesti[-1], ("torrent-stop", {"ids": ["scarica"]}))
        self.m.ferma(download=False, tutto=True)
        self.assertEqual(self.chiesti[-1], ("torrent-stop", {"ids": ["scarica", "condivide"]}))
        self.torrent = [t("scarica", 5, 0), t("condivide", 0, 6)]
        self.m.ferma(download=False, tutto=False)
        self.assertEqual(self.chiesti[-1], ("torrent-start", {"ids": ["scarica"]}))

    def test_firma(self):
        self.assertIsNone(self.m.firma("a"))
        base, url = "https://at.example/announce.php", "https://at.example/announce.php?passkey=" + "k" * 32
        self.torrent = [{"trackerList": f"udp://uno/announce\n\n{base}\nudp://due/announce\n"}]
        self.m.annuncio = lambda h: url
        self.assertTrue(self.m.firma("a"))
        metodo, dati = self.chiesti[-1]
        self.assertEqual((metodo, dati["ids"]), ("torrent-set", ["a"]))
        self.assertEqual(dati["trackerList"].split(), ["udp://uno/announce", "udp://due/announce", url])
        self.m.annuncio = lambda h: None
        self.assertIs(self.m.firma("a"), False)

    def test_dice_quanti_sono_collegati(self):
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 1, "rateDownload": 0, "status": 6,
                         "sizeWhenDone": 10, "peersConnected": 4}]
        self.assertEqual(self.m.stato()["a"]["peer"], 4)
        self.assertIn("peersConnected", self.chiesti[-1][1]["fields"])

    def test_raggiungibile(self):
        self.porte = {"ipv4": False, "ipv6": True}
        self.assertEqual(self.m.raggiungibile(), {"porta": 50000, "ipv4": False, "ipv6": True})
        self.porte = {"ipv4": True, "ipv6": "Couldn't test port: No Response (0)"}  # per esempio, niente IPv6 in casa
        self.assertEqual(self.m.raggiungibile(), {"porta": 50000, "ipv4": True, "ipv6": None})

    def test_ricontrolla(self):
        self.m.ricontrolla("a")
        self.assertEqual(self.chiesti[-1], ("torrent-verify", {"ids": ["a"]}))
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 1, "rateDownload": 0, "status": 2,
                         "sizeWhenDone": 10, "peersConnected": 4}]
        self.assertTrue(self.m.stato()["a"]["in_controllo"])

    def test_copie_dai_tracker(self):
        t = lambda host, n: {"host": host, "seederCount": n}
        self.torrent = [{"trackerStats": [t("uno.org:80", 9), t("uno.org:443", 8), t("https://due.org:443", 4), t("muto.org:1", -1)]}]
        self.assertEqual(self.m.copie("a"), [4, 9])  # uno.org conta una volta sola
        self.assertEqual(self.chiesti[-1][1]["ids"], ["a"])
        self.torrent = []
        self.assertEqual(self.m.copie("a"), [])

    def test_magnet(self):
        self.m.scarica = lambda s: "magnet:?xt=urn:btih:a"
        self.m.aggiungi({"hash": "a", "nome": "x"})
        self.assertEqual(self.chiesti[-1][1], {"filename": "magnet:?xt=urn:btih:a", "download-dir": "/c/a"})
        self.torrent = [{"hashString": "a", "leftUntilDone": 0, "uploadedEver": 0, "rateDownload": 0, "status": 4,
                         "sizeWhenDone": 0, "peersConnected": 0, "metadataPercentComplete": 0}]
        self.assertIsNone(self.m.stato()["a"]["mancano"])
        self.m.ferma(download=True, tutto=False)  # disco pieno: si ferma anche lui
        self.assertEqual(self.chiesti[-1], ("torrent-stop", {"ids": ["a"]}))

    def test_vpn_spenta(self):
        self.assertTrue(self.m.pronto())
        self.m.vpn = "wg-non-esiste"
        self.assertRaises(MotoreErrore, self.m.pronto)

    def test_spento(self):
        self.assertRaises(MotoreErrore, Transmission("/tmp/non-esiste", "/c").pronto)


class Academic(Base):
    """Un sito finto che risponde come academictorrents.com."""
    H = "8b89d5825ca251ea355277d1f6e014891aa24875"
    CSV = ("TYPE,NAME,INFOHASH,SIZEBYTES,MIRRORS,DOWNLOADERS,TIMESCOMPLETED,DATEADDED,DATEMODIFIED\n"
           f'Dataset,"Marte, mosaico",{H.upper()},45537078919,3,2,304,1,2\n'
           "Dataset,rotto,zzz,10,1,0,0,1,2\nDataset,senza numero,8b202f57d4bf3304c10fcd11bdee224c3a9ff16f,5,?,0,0,1,2\n")

    def setUp(self):
        super().setUp()
        self.pagine, prova = {"/collection/nasa.csv": self.CSV, f"/download/{self.H}": "d4:infoe"}, self

        class G(BaseHTTPRequestHandler):
            def do_GET(self):
                prova.cookie = self.headers["Cookie"]
                corpo = prova.pagine.get(self.path)
                self.send_response(200 if corpo is not None else 404)
                self.end_headers()
                self.wfile.write((corpo or "").encode())

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.base = f"http://127.0.0.1:{s.server_port}"

    def leggi(self, *approvate):
        return academic.leggi(approvate, self.base, 0)

    def test_legge_solo_le_sue_e_scarta_le_righe_rotte(self):
        voci, raccolte = self.leggi("academic/nasa", RACC)
        self.assertEqual([(v["hash"], v["seeder"], v["attesa"], v["nome"]) for v in voci],
                         [(self.H, 3, 2, "Marte, mosaico"), ("8b202f57d4bf3304c10fcd11bdee224c3a9ff16f", None, 0, "senza numero")])
        self.assertEqual([r["slug"] for r in raccolte], ["academic/nasa"])
        self.assertEqual(self.leggi(RACC), ([], []))

    def test_errore_se_manca_o_cambia_formato(self):
        self.assertEqual(len(self.leggi("academic/nasa", "academic/assente")[0]), 2)  # cancellata: si salta
        self.pagine["/collection/nasa.csv"] = "<html>manutenzione</html>"
        self.assertRaises(academic.AcademicErrore, self.leggi, "academic/nasa")

    def test_insieme_a_sciop(self):
        vera = academic.leggi
        self.addCleanup(setattr, academic, "leggi", vera)
        academic.leggi = lambda _: ([up("a", 9, raccolta="academic/nasa"), up("b", 1, raccolta="academic/nasa")], [])
        uploads, _ = custode.con_academic(self.cv, [up("a", 1)], [])
        self.assertEqual([(u["hash"], u["seeder"]) for u in uploads], [("a", 1), ("b", 1)])

        def giu(_):
            raise academic.AcademicErrore("spento")
        academic.leggi = giu
        self.assertEqual(len(custode.con_academic(self.cv, [up("a", 1)], [])[0]), 1)
        self.assertIn("spento", stato.costruisci(self.cv, T0)["errore"])

    def test_account(self):
        buona = "uid=7;pass=" + "a1" * 16
        for scritto in (buona, buona.replace(";", "&"), f'"{buona}"', f"uid: 7, pass: {'a1' * 16}"):
            self.assertEqual(chiave.pulisci(scritto), buona)
        for scritto in ("", "a1" * 16, "uid=7;pass=corta", "uid=x;pass=" + "a1" * 16):
            self.assertIsNone(chiave.pulisci(scritto))
        self.pagine["/prova"] = "API Key Received\nYour username is prova\n"
        self.assertEqual(chiave.nome_utente(buona, self.base + "/prova"), "prova")
        self.assertEqual(self.cookie, buona)
        self.pagine["/prova"] = "Invalid"
        self.assertIsNone(chiave.nome_utente(buona, self.base + "/prova"))
        with tempfile.TemporaryDirectory() as d:
            p = d + "/segreti.conf"
            with open(p, "w") as f:
                f.write("[segreti]\ncanale_ntfy = c\npassword = p%x\n")
            os.chmod(p, 0o640)
            self.assertEqual(leggi_segreti(p)["academic"], "")
            chiave.salva(buona, p)
            self.assertEqual(leggi_segreti(p), {"canale_ntfy": "c", "password": "p%x", "academic": buona})
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o640)
        scarica_torrent({"hash": self.H, "raccolta": "academic/nasa"}, academic=self.base, cookie=buona)
        self.assertEqual(self.cookie, buona)

    def test_annuncio_personale(self):
        url = "https://academictorrents.com/announce.php?passkey=" + "0e" * 16
        self.pagine[f"/download/{self.H}"] = f"d8:announce{len(url)}:{url}4:infoe"
        self.assertEqual(annuncio_personale(self.H, "uid=1", self.base), url)
        self.assertIsNone(annuncio_personale("0" * 40, "uid=1", self.base))

    def test_firma_una_volta_sola(self):
        ora = self.custodisci()
        self.cv.giro(ora + 300)
        prima = len(self.m.firmati)
        self.m.risposta_firma = True
        for i in (2, 3, 4):
            self.cv.giro(ora + 300 * i)
        self.assertEqual(len(self.m.firmati), prima + 1)
        self.assertEqual(self.cv.a.nota("firma:a"), "si")

    def test_scarica_il_file_e_mostra_il_link_giusto(self):
        s = {"hash": self.H, "corto": self.H, "raccolta": "academic/nasa"}
        self.assertEqual(scarica_torrent(s, academic=self.base), b"d4:infoe")
        self.cv.partenza = replace(CONF, approvate=frozenset({"academic/nasa", RACC}))
        self.letture(*[[up("a", 1, raccolta="academic/nasa"), up("b", 1)]] * 5)
        voci = {v["id"]: (v["fonte"], v["link"]) for v in stato.costruisci(self.cv, T0 + 24 * ORA)["prossimi"]}
        self.assertEqual(voci, {"a": ("Academic Torrents", "https://academictorrents.com/details/a"),
                                "b": ("SciOp", "https://sciop.net/uploads/b")})


class FontiEModalita(Base):
    ALTRA = "noaa-altra"

    def pronta(self, *uploads, conf=CONF):
        self.cv.partenza = conf
        for i in range(5):
            self.cv.lettura_riuscita(T0 + i * 6 * ORA, list(uploads), [{"slug": s, "titolo": s, "minaccia": "", "fonte_online": 1}
                                                                       for s in (RACC, self.ALTRA)])
        return T0 + 24 * ORA

    def cambia(self, azione, ora=T0 + 24 * ORA, **d):
        return self.cv.cambia_fonti(azione, d, ora)

    def test_modalita_di_scelta(self):
        self.pronta(up("raro", 1, 9), up("cercato", 3, 8, 50), up("piccolo", 2, 1))
        self.assertEqual(self.scelti(), ["raro", "cercato", "piccolo"][:1] + ["cercato", "piccolo"])
        self.cambia("preferenze", scelta="richiesti")
        self.assertEqual(self.scelti()[0], "cercato")
        self.cambia("preferenze", scelta="numerosi")
        self.assertEqual(self.scelti(), ["piccolo", "cercato", "raro"])
        self.cambia("preferenze", scelta="convenienti")
        self.assertEqual(self.scelti(), ["cercato", "piccolo", "raro"])  # 0,5 - 2 - 9 GB per ogni copia che manca
        for storto in ({"scelta": "x"}, {"seed": ""}, {"obiettivo": "0"}, {"obiettivo": "nan"}, {"obiettivo": "101"}, {"automatico": "1"}):
            self.assertRaises(ConfigErrata, self.cambia, "preferenze", **storto)

    def test_convenienti_pesa_lo_spazio(self):
        self.cambia("preferenze", scelta="convenienti")
        # Stesse copie: decide il peso. Una copia sola vale il doppio di due. Sotto 1 GB il peso non conta più.
        self.pronta(up("grosso", 2, 60), up("leggero", 2, 5), up("unico", 1, 9), up("briciola", 3, 0.001), up("granello", 2, 0.5))
        self.assertEqual(self.scelti(), ["granello", "briciola", "unico", "leggero", "grosso"])

    def test_modalita_per_fonte_si_alternano(self):
        self.pronta(up("a1", 1, 9), up("a2", 1, 10), up("b1", 3, 1, raccolta=self.ALTRA), up("b2", 1, 5, raccolta=self.ALTRA))
        self.assertEqual(self.scelti(), ["a1", "a2"])
        self.assertEqual(self.cambia("fonte", id=self.ALTRA, accesa="si"), "Fonte accesa")
        self.cambia("scelta_fonte", id=self.ALTRA, scelta="numerosi")
        self.assertEqual(self.scelti(), ["a1", "b1", "a2", "b2"])
        self.cambia("fonte", id=RACC, accesa="no")
        self.assertEqual(self.scelti(), ["b1", "b2"])
        self.assertRaises(ConfigErrata, self.cambia, "fonte", id="inventata", accesa="si")
        self.assertRaises(ConfigErrata, self.cambia, "scelta_fonte", id=RACC, scelta="boh")

    def test_vietata_non_si_accende(self):
        self.pronta(up("b", 1, raccolta=self.ALTRA), conf=replace(CONF, vietate=frozenset({self.ALTRA})))
        self.assertRaises(ConfigErrata, self.cambia, "fonte", id=self.ALTRA, accesa="si")

    def test_condivisione(self):
        ora = self.custodisci(seeder=3)
        self.m.dentro["a"].update(mancano=0, caricati=3 * GB)
        self.letture(*[[up("a", 3)]] * 1, da=ora + 300)
        self.cv.giro(ora + 600)
        puo = lambda: self.cv.puo_andare(self.cv.a.scelte("custodito")[0], ora + 600)
        self.assertFalse(puo())
        self.cambia("preferenze", seed="obiettivo", obiettivo="2,5")
        self.assertFalse(puo())  # ridato il triplo, ma restano solo 2 altre copie
        self.cambia("preferenze", tieni_rari="no")
        self.assertTrue(puo())
        self.cambia("preferenze", obiettivo="4")
        self.assertFalse(puo())
        self.cambia("preferenze", seed="sempre", obiettivo="1")
        self.assertFalse(puo())

    def test_fai_da_solo(self):
        ora = self.pronta(up("a", 1))
        self.cv.giro(ora)
        self.assertEqual(self.scelti("custodito"), [])
        self.cambia("preferenze", automatico="si")
        self.cv.giro(ora + 1)
        self.assertEqual(self.scelti("custodito"), ["a"])

    def test_numeri_dalla_pagina(self):
        ora = self.pronta(up("a", 4), up("b", 1))
        self.assertEqual(self.scelti(), ["b"])
        self.cambia("preferenze", raro_fino_a="4", upload_giorno="700", upload_notte="700", download="2000", peer_massimi="50")
        self.assertEqual(self.scelti(), ["b", "a"])
        self.assertEqual((self.m.lim, self.m.giu), ((700, 50), 2000))
        self.cambia("preferenze", ore_lettura="3")
        self.assertTrue(self.cv.lettura_dovuta(ora + 3 * ORA))
        self.assertEqual(stato.costruisci(self.cv, ora)["preferenze"]["upload_giorno"], 700)
        for storto in ({"raro_fino_a": "0"}, {"ore_lettura": "5"}, {"notte_da": "24"}, {"upload_giorno": "-1"}, {"download": "1e3"}, {"altre_copie": ""}):
            self.assertRaises(ConfigErrata, self.cambia, "preferenze", **storto)
        self.cambia("preferenze_partenza")
        self.assertEqual(self.scelti(), ["b"])
        self.assertEqual(self.m.lim[1], CONF.peer_massimi)

    def test_notte_che_passa_la_mezzanotte(self):
        c = replace(CONF, notte_da=23, notte_a=6, upload_giorno=1, upload_notte=2)
        self.assertEqual([c.upload_kbs(h) for h in (22, 23, 0, 5, 6)], [1, 2, 2, 2, 1])

    def test_nome_di_una_fonte(self):
        self.pronta(up("a", 1))
        self.cambia("nome_fonte", id=RACC, nome="  Vecchi   giornali ")
        self.assertEqual(stato.costruisci(self.cv, T0 + 24 * ORA)["prossimi"][0]["raccolta"], "Vecchi giornali")
        self.cambia("nome_fonte", id=RACC, nome="")
        self.assertEqual(self.cv.conf.nomi[RACC], CONF.nomi[RACC])
        self.assertRaises(ConfigErrata, self.cambia, "nome_fonte", id=RACC, nome="x" * 81)

    def test_avvisi_spenti(self):
        ora = self.pronta(up("a", 1))
        self.cambia("preferenze", avvisi="no")
        self.avvisi.clear()
        self.cv.giro(ora)
        self.assertEqual(self.avvisi, [])

    def test_ferma_togli_e_rimetti_uno_solo(self):
        ora = self.custodisci()
        self.assertEqual(self.cv.comando("ferma", "a", ora), "Fermato")
        self.assertEqual(self.m.a_mano, ["a"])
        self.cv.giro(ora + 600)
        self.assertEqual(self.cv.a.scelte("custodito")[0]["fermo"], 0)
        self.assertEqual(self.cv.comando("riparti", "a", ora), "Ripartito")
        self.assertEqual(self.m.a_mano, [])
        self.m.su = False
        self.assertIn("non ho cancellato", self.cv.comando("togli", "a", ora))
        self.assertEqual(self.scelti("custodito"), ["a"])
        self.m.su = True
        self.cv.comando("togli", "a", ora)
        self.assertEqual((self.m.tolti, self.scelti("lasciato")), (["a"], ["a"]))
        self.cv.comando("ripensa", "a", ora)
        self.assertEqual(self.scelti(), ["a"])
        for azione in ("ferma", "togli", "ripensa"):
            self.assertIn("non trovata", self.cv.comando(azione, "a", ora))

    def test_link(self):
        r = self.cv.fonti.riconosci
        self.assertEqual(r("https://academictorrents.com/collection/nasa-datasets"), "academic/nasa-datasets")
        self.assertEqual(r(" academictorrents.com/collection/space-data--image-archives.csv?x=1 "), "academic/space-data--image-archives")
        self.assertEqual(r("https://sciop.net/datasets/noaa-altra/"), "noaa-altra")
        for storto in ("", "nasa", "https://altro.com/collection/x", "https://academictorrents.com.altro.com/collection/x",
                       "https://academictorrents.com/collection/../login.php", "file:///etc/passwd"):
            self.assertRaises(ConfigErrata, r, storto)

    def test_catalogo_e_aggiungi(self):
        self.addCleanup(setattr, siti, "SITI", siti.SITI)
        siti.SITI = ()
        veri = academic.catalogo, academic.collezione
        self.addCleanup(lambda: (setattr(academic, "catalogo", veri[0]), setattr(academic, "collezione", veri[1])))
        academic.catalogo = lambda: [{"slug": "academic/x", "titolo": "X", "descrizione": "prova", "torrent": 2}]
        chieste = []

        def collezione(slug):
            chieste.append(slug)
            if slug == "academic/assente":
                raise academic.Sparita("x")
            return [up("a", 1, 2), up("b", 9, 3)]
        academic.collezione = collezione
        self.pronta(up("c", 2, 4))
        for i in range(4):
            self.cv.fonti.aggiorna_catalogo(T0 + i)
        self.assertEqual(chieste, ["academic/x"])
        self.cambia("aggiungi_fonte", link="https://academictorrents.com/collection/nuova")
        self.assertRaises(ConfigErrata, self.cambia, "aggiungi_fonte", link="https://academictorrents.com/collection/assente")
        voci = {f["id"]: (f["rari"], f["rari_gb"], f["accesa"]) for f in self.cv.fonti.elenco(self.cv.conf)}
        self.assertEqual(voci, {RACC: (1, 4.0, True), "academic/x": (1, 2.0, False), "academic/nuova": (1, 2.0, True)})

    def test_legge_la_pagina_del_catalogo(self):
        riga = ('<tr><td><a href="/collection/nasa"><b>Dati &amp; NASA</b></a><div class="coll-descr">Marte <b>e</b> Luna</div></td>'
                "<td>2020-09-04</td><td>13</td><td>215.82GB</td></tr>")
        vero = academic._prendi
        self.addCleanup(setattr, academic, "_prendi", vero)
        academic._prendi = lambda url: riga
        self.assertEqual(academic.catalogo(), [{"slug": "academic/nasa", "titolo": "Dati & NASA", "descrizione": "Marte e Luna", "torrent": 13}])
        academic._prendi = lambda url: "<html>"
        self.assertRaises(academic.AcademicErrore, academic.catalogo)


class TrackerFinto:
    """Un tracker UDP che risponde le copie scritte in numeri."""
    def __init__(self, prova, numeri, a_meta=False):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 0))
        self.porta, self.numeri, self.a_meta = self.s.getsockname()[1], numeri, a_meta
        threading.Thread(target=self.gira, daemon=True).start()
        prova.addCleanup(self.s.close)

    def gira(self):
        while True:
            try:
                d, chi = self.s.recvfrom(4096)
            except OSError:
                return
            _, azione, codice = struct.unpack(">QII", d[:16])
            r = struct.pack(">II", azione, codice)
            if azione == 0:
                r += struct.pack(">Q", 99)
            else:
                hh = [d[i:i + 20].hex() for i in range(16, len(d), 20)]
                r += b"".join(struct.pack(">III", *self.numeri.get(h, (0, 0, 0))) for h in hh[:1 if self.a_meta else None])
            self.s.sendto(r, chi)


class QuattroSiti(Base):
    H = ["%040x" % n for n in range(1, 101)]

    def test_tracker(self):
        t = TrackerFinto(self, {self.H[0]: (2, 9, 5), self.H[99]: (7, 0, 1)})
        r = tracker.copie("127.0.0.1", t.porta, self.H, 2)  # più di 70: due richieste
        self.assertEqual((len(r), r[self.H[0]], r[self.H[99]], r[self.H[1]]), (100, (2, 5), (7, 1), (0, 0)))
        rotto = TrackerFinto(self, {}, a_meta=True)
        self.assertRaises(OSError, tracker.copie, "127.0.0.1", rotto.porta, self.H[:3], 2)

    def risponde(self, pagine):
        """Al posto della rete. Le chiavi sono pezzi di indirizzo."""
        chiesti = []

        def leggi(url, massimo=0):
            chiesti.append(url)
            for k, v in pagine.items():
                if url.endswith(k):
                    return v if isinstance(v, bytes) else v.encode()
            raise siti.SitoErrore("non c'è")
        for modulo, nome, nuovo in ((siti, "_leggi", leggi), (siti, "PAUSA", 0)):
            self.addCleanup(setattr, modulo, nome, getattr(modulo, nome))
            setattr(modulo, nome, nuovo)
        return chiesti

    def copie(self, numeri):
        self.addCleanup(setattr, tracker, "copie", tracker.copie)
        tracker.copie = lambda host, porta, hh: {h: numeri.get(h, (0, 0)) for h in hh}

    def test_arch(self):
        riga = (f'<tr><td><a href="magnet:?xt=urn:btih:{self.H[0]}&amp;dn=archlinux-2016.06.01-x86_64.iso"></a></td><td>2016-06-01</td>'
                '<td><a href="/releng/releases/2016.06.01/">2016.06.01</a></td><td>4.5</td><td>No</td><td>1.5\xa0GB</td></tr>')
        self.risponde({"/releases/": "<table>" + riga})
        self.copie({self.H[0]: (2, 1)})
        v = siti.di("arch/versioni").collezione(self.cv.a, "arch/versioni", T0)
        self.assertEqual([(x["hash"], x["nome"], x["byte"], x["seeder"], x["attesa"]) for x in v],
                         [(self.H[0], "archlinux-2016.06.01-x86_64.iso", int(1.5 * 2**30), 2, 1)])
        self.assertEqual(siti.di("arch/versioni").file(v[0]), "https://archlinux.org/releng/releases/2016.06.01/torrent/")

    def test_lichess_apre_ogni_file_una_volta_sola(self):
        import hashlib
        info = b"d6:lengthi42e4:name1:xe"
        chiesti = self.risponde({"lichess.org/": '<a href="atomic/a_1.pgn.zst.torrent"><a href="horde/b.pgn.zst.torrent">',
                                 "a_1.pgn.zst.torrent": b"d8:announce3:udp4:info" + info + b"8:url-list1:ue"})
        self.copie({})
        s, r = siti.di("lichess/atomic"), "lichess/atomic"
        v = s.collezione(self.cv.a, r, T0)
        self.assertEqual([(x["hash"], x["byte"], x["nome"]) for x in v], [(hashlib.sha1(info).hexdigest(), 42, "a_1")])
        self.assertEqual(len(chiesti), 2)
        s.collezione(self.cv.a, r, T0 + GIORNO)
        self.assertEqual(len(chiesti), 2)  # elenco in memoria
        s.collezione(self.cv.a, r, T0 + 8 * GIORNO)
        self.assertEqual(len(chiesti), 3)  # riletto l'elenco, non il file
        self.assertEqual(len(s.gruppi()), 2)

    def test_openface_filtra(self):
        buono = {"repo_id": "x/y", "repo_type": "model", "license": "mit", "infohash_v1": self.H[0], "infohash_v2": "a" * 64,
                 "total_size_bytes": 5, "tags": [], "security": {"has_pickle_files": False}}
        cattivi = [{"license": "other"}, {"repo_id": "x/y-Uncensored"}, {"security": {"has_pickle_files": True}},
                   {"repo_type": "dataset"}, {"infohash_v1": None}, {"infohash_v2": "../x"}]
        righe = [json.dumps({"manifest": {**buono, **c}}).encode() for c in [{}, *cattivi]]

        class R(list):
            __enter__, __exit__ = lambda s: s, lambda s, *a: None
        self.addCleanup(setattr, siti, "_apri", siti._apri)
        siti._apri = lambda url: R(righe)
        self.assertEqual(siti.OpenFace().elenco("modelli", {}), [(self.H[0], "a" * 64, "x/y", 5)])

    def test_linuxtracker_pagine_e_copie_esterne(self):
        def riga(h, copie):
            return (f'<tr>\n<td><a class="torrent-name" href="/torrents/{h}/">Uno &amp; due</a></td><td>X</td><td>oggi</td>'
                    f"<td>7.5 GB</td><td><strong>{copie}</strong></td><td><strong>1</strong><small>+2 ext</small></td></tr>")
        chiesti = self.risponde({"category=5&page=1": "<table>" + riga(self.H[0], "1</strong><small>+1 ext</small><strong>") + "?category=5&page=2",
                                 "category=5&page=2": "<table>" + riga(self.H[1], "0")})
        v = siti.di("linuxtracker/5").collezione(self.cv.a, "linuxtracker/5", T0)
        self.assertEqual([(x["hash"], x["seeder"], x["attesa"], x["nome"]) for x in v],
                         [(self.H[0], 2, 3, "Uno & due"), (self.H[1], 0, 3, "Uno & due")])
        self.assertEqual(len(chiesti), 2)
        self.assertRaises(siti.SitoErrore, siti.di("linuxtracker/x").collezione, self.cv.a, "linuxtracker/../x", T0)

    def test_wikimedia_solo_hash_e_peso(self):
        import base64
        b32 = base64.b32encode(bytes.fromhex(self.H[1])).decode()
        voce = lambda testo, link: f'<li>{testo} (<a href="{link}">magnet</a>)</li>'
        self.risponde({"Data_dump_torrents":
                       voce("enwiki-20200401-pages.xml.bz2 (16.72 GiB)", f"magnet:?xt=urn:btih:{self.H[0]}&amp;dn=enwiki-20200401&amp;tr=udp%3a%2f%2f192.168.1.1%3a80")
                       + voce("frwiki-20250601-pages.xml.bz2 (6.40 Go --&gt; 30 Go)", f"magnet:?xt=urn:btih:{b32}")
                       + voce("senza peso", f"magnet:?xt=urn:btih:{self.H[2]}&amp;dn=x")})
        self.copie({self.H[0]: (1, 0)})
        s = siti.di("wikimedia/copie")
        v = s.collezione(self.cv.a, "wikimedia/copie", T0)
        self.assertEqual({x["hash"]: (x["nome"], x["byte"], x["seeder"]) for x in v},
                         {self.H[0]: ("enwiki-20200401", int(16.72 * 2**30), 1),
                          self.H[1]: ("frwiki-20250601-pages.xml.bz2", int(6.4 * 2**30), 0)})
        # I tracker scritti nella pagina non passano: la può cambiare chiunque.
        magnet = scarica_torrent({"hash": self.H[0], "corto": self.H[0], "raccolta": "wikimedia/copie"})
        self.assertTrue(magnet.startswith("magnet:?xt=urn:btih:" + self.H[0]))
        self.assertNotIn("192.168", magnet)
        self.risponde({"Data_dump_torrents": "<p>vuota</p>"})
        self.assertRaises(siti.SitoErrore, s.elenco, "copie", {})

    def test_magnet_piu_pesante_del_previsto(self):
        self.cv.a.salva_lettura(T0, [up(h, 1, gb=10, raccolta=r) for h, r in
                                     (("a", "wikimedia/copie"), ("b", "wikimedia/copie"), ("c", RACC))], [])
        for h in "abc":
            self.cv.a.scrivi("INSERT INTO scelte(hash,stato,dal) VALUES(?,'custodito',?)", h, T0)
        self.m.dentro = {"a": {"mancano": None, "caricati": 0, "totale": 0},
                              "b": {"mancano": 11 * GB, "caricati": 0, "totale": int(10.7 * GB)},
                              "c": {"mancano": 5 * GB, "caricati": 0, "totale": 20 * GB}}
        self.cv.giro(T0 + 60)
        a = next(s for s in self.cv.a.scelte("custodito") if s["hash"] == "a")
        self.assertEqual((a["mancano"], a["completo"]), (10 * GB, None))  # non si sa ancora: non è completo
        self.m.dentro["a"] = {"mancano": 90 * GB, "caricati": 0, "totale": 90 * GB}
        self.cv.giro(T0 + 120)
        self.assertEqual(self.m.tolti, ["a"])
        self.assertEqual([s["hash"] for s in self.cv.a.scelte("rinunciato")], ["a"])

    def test_un_sito_giu_non_ferma_gli_altri(self):
        self.risponde({"category=5&page=1": "<table>"})
        voci, raccolte, errori = siti.leggi(self.cv.a, {"arch/versioni", "linuxtracker/5", RACC, "academic/x"}, T0)
        self.assertEqual((voci, [r["slug"] for r in raccolte], len(errori)), ([], ["linuxtracker/5"], 1))

    def test_dal_catalogo_alla_proposta(self):
        self.addCleanup(setattr, siti, "leggi", siti.leggi)
        self.cv.a.scrivi("INSERT INTO catalogo(slug,titolo,descrizione,letto) VALUES('arch/versioni','Arch','',1)")
        self.assertIn("un giorno", self.cv.cambia_fonti("fonte", {"id": "arch/versioni", "accesa": "si"}, T0))
        siti.leggi = lambda a, approvate, ora: ([up(self.H[0], 1, raccolta="arch/versioni")]
                                                if "arch/versioni" in approvate else [], [], ["Arch: prova"])
        for i in range(5):
            self.cv.lettura_riuscita(T0 + i * 6 * ORA, *custode.con_siti(self.cv, [up("a", 1)], [], T0))
        s = stato.costruisci(self.cv, T0 + 24 * ORA)
        self.assertEqual({v["id"]: v["fonte"] for v in s["prossimi"]}, {"a": "SciOp", self.H[0]: "Arch Linux"})
        self.assertIn("Arch: prova", s["errore"])
        voce = next(f for f in self.cv.fonti.elenco(self.cv.conf) if f["id"] == "arch/versioni")
        self.assertEqual((voce["da"], voce["accesa"]), ("Arch Linux", True))


class Argomenti(Base):
    def test_descrizione_senza_segni(self):
        self.assertEqual(sciop.senza_segni("## Fonte\n\n**Tutti** i [dati](https://x.y/z) di `a_b`\n- uno"), "Fonte Tutti i dati di a_b uno")
        self.assertEqual(sciop.senza_segni(None), "")

    def test_parole(self):
        self.assertEqual(argomenti.di("NOAA Weather Data SciOp"), ["clima"])
        self.assertEqual(argomenti.di("Natural Language Processing Datasets"), ["ia"])
        self.assertEqual(argomenti.di("Presidio Trust", "national-parks"), ["clima"])  # la descrizione solo se serve
        self.assertEqual(argomenti.di("Misc"), [])
        ids = [a["id"] for a in argomenti.ARGOMENTI]
        self.assertEqual(len(ids), len(set(ids)))

    def test_nell_elenco(self):
        self.cv.a.scrivi("INSERT INTO catalogo(slug,titolo,descrizione,letto) VALUES('linuxtracker/7','Debian','',1),"
                         "('academic/a b','Misc','',1)")
        self.cv.lettura_riuscita(T0, [up("a", 1), up("b", 1, raccolta="x")], [
            {"slug": RACC, "titolo": "Chronicling America", "minaccia": "", "fonte_online": True, "descrizione": "Giornali", "etichette": "history gov"},
            {"slug": "x", "titolo": "X", "minaccia": "", "fonte_online": True, "etichette": "video sensitive-material"}])
        f = {x["id"]: x for x in self.cv.fonti.elenco(self.cv.conf)}
        self.assertEqual((f[RACC]["argomenti"], f[RACC]["descrizione"], f[RACC]["link"], f[RACC]["sensibile"]),
                         (["storia"], "Giornali", "https://sciop.net/datasets/" + RACC, False))
        self.assertEqual((f["x"]["argomenti"], f["x"]["sensibile"]), (["media"], True))
        self.assertEqual((f["linuxtracker/7"]["argomenti"], f["linuxtracker/7"]["link"]),
                         (["sistemi"], "https://linuxtracker.org/torrents/?q=&category=7"))
        self.assertEqual((f["academic/a b"]["argomenti"], f["academic/a b"]["link"]),
                         ([], "https://academictorrents.com/collection/a%20b"))

    @unittest.skipUnless(shutil.which("node"), "serve node")
    def test_adozione(self):
        f = lambda id, tema, rari, gb, torrent=10, **k: {"id": id, "nome": id, "argomenti": [tema] if tema else [], "rari": rari, "rari_gb": gb,
                                                         "torrent": torrent, "accesa": False, "vietata": False, "sensibile": False, **k}
        fonti = [f("poco", "clima", 1, 5), f("tanto", "clima", 9, 90), f("enorme", "clima", 1, 5000, 1), f("arte", "storia", 5, 20),
                 f("triste", "storia", 10, 1, sensibile=True), f("no", "storia", 10, 1, vietata=True), f("boh", None, 10, 1),
                 f("ignota", "clima", None, None), f("mia", "clima", 10, 1, accesa=True)]
        def prova(**r):
            js = f"console.log(JSON.stringify(require('{QUI}/adotta.js').scegli({json.dumps(fonti)},{json.dumps(r)}).map(f=>[f.id,f.entrano])))"
            return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # Una per argomento, poi le altre; quella già accesa per ultima.
        self.assertEqual(prova(temi=[], spazio=50, modo="rischio"), [["tanto", 5], ["arte", 5], ["poco", 1]])
        self.assertEqual(prova(temi=["clima"], spazio=50, modo="intero"), [["poco", 1], ["mia", 10]])
        self.assertEqual(prova(temi=["storia"], spazio=1, modo="intero"), [])


class Collegati(Base):
    def test_storico_tiene_il_massimo_dell_ora_e_scade(self):
        ora = self.custodisci() // ORA * ORA + 10 * ORA
        for minuti, n in ((0, 0), (5, 3), (10, 1), (60, 2)):
            self.m.dentro["a"]["peer"] = n
            self.cv.giro(ora + minuti * 60)
        s = stato.costruisci(self.cv, ora + 61 * 60)["custoditi"][0]
        self.assertEqual(s["peer"], 2)
        self.assertEqual(s["storia_collegati"][-2:], [[ora, 3], [ora + ORA, 2]])
        self.assertEqual(len(s["storia_rete"]), 5)
        self.assertEqual(s["storia_rete"][0][1:], [2, 0])
        self.cv.giro(ora + 91 * GIORNO)
        self.assertEqual(self.cv.a.una("SELECT COUNT(*) n FROM collegati")["n"], 1)

    def test_motore_spento_non_segna_zero(self):
        ora = self.custodisci()
        prima = self.cv.a.una("SELECT COUNT(*) n FROM collegati")["n"]
        self.m.su = False
        self.cv.giro(ora + 300)
        self.assertEqual(self.cv.a.una("SELECT COUNT(*) n FROM collegati")["n"], prima)


class CopiaStorico(Base):
    def test_copia_tiene_sette_e_si_rilegge(self):
        with tempfile.TemporaryDirectory() as d:
            a = Archivio(d + "/custode.db")
            self.addCleanup(a.db.close)
            a.salva_lettura(T0, [up("a", 1)], [])
            self.assertIsNone(copia.ultima(d))
            for g in range(1, 10):
                copia.copia(d + "/custode.db", d, f"2026-12-{g:02}")
            self.assertEqual(copia.copie(d), [f"custode-2026-12-{g:02}.db" for g in range(3, 10)])
            self.assertIsNotNone(copia.ultima(d))
            b = Archivio(d + "/custode-2026-12-09.db")
            self.addCleanup(b.db.close)
            self.assertEqual([t["hash"] for t in b.presenti()], ["a"])

    def test_originale_rovinato_non_tocca_le_copie_buone(self):
        with tempfile.TemporaryDirectory() as d:
            for nome in ("/custode.db", "/custode-2026-12-01.db"):
                with open(d + nome, "wb") as f:
                    f.write(b"non sono un archivio" * 500)
            self.assertRaises(sqlite3.DatabaseError, copia.copia, d + "/custode.db", d, "2026-12-02")
            self.assertEqual(copia.copie(d), ["custode-2026-12-01.db"])

    def test_avvisa_se_manca_da_tre_giorni(self):
        ora = self.letture([up("a", 9)])
        frase = "Custode: lo storico non viene copiato da tre giorni"
        self.cv.giro(ora + 2 * GIORNO)
        self.assertNotIn(frase, self.avvisi)
        self.cv.giro(ora + 4 * GIORNO)
        self.cv.giro(ora + 5 * GIORNO)
        self.assertEqual(self.avvisi.count(frase), 1)
        self.cv.ultima_copia = lambda: ora + 5 * GIORNO
        self.assertFalse(self.cv.senza_copia(ora + 6 * GIORNO))


class FileRovinati(Base):
    def setUp(self):
        super().setUp()
        self.ora = self.letture(*[[up("a", 1), up("b", 1)]] * 5)
        for h in "ab":
            self.cv.comando("approva", h, self.ora)
        self.cv.giro(self.ora)
        for t in self.m.dentro.values():
            t["mancano"] = 0
        self.cv.giro(self.ora + 300)
        self.m.riletti = []
        self.cv.partenza = replace(self.cv.partenza, notte_da=0, notte_a=24)  # sempre notte, salvo dove serve

    def test_comincia_solo_di_notte(self):
        self.cv.partenza = replace(self.cv.partenza, notte_da=3, notte_a=6)
        giorno = time.mktime(time.localtime(self.ora + 3 * GIORNO)[:3] + (0, 0, 0, 0, 0, -1))
        for ora in (0, 2.9, 6, 12, 23):
            self.cv.giro(giorno + ora * ORA)
        self.assertEqual(self.m.riletti, [])
        self.cv.giro(giorno + GIORNO + 3 * ORA)
        self.assertEqual(self.m.riletti, ["a"])

    def voce(self, h, ora):
        return next(t for t in stato.costruisci(self.cv, ora)["custoditi"] if t["id"] == h)

    def test_la_prima_volta_il_giorno_dopo(self):
        """Dopo uno stacco di corrente un archivio appena finito può risultare completo senza esserlo."""
        self.cv.giro(self.ora + GIORNO)
        self.assertEqual(self.m.riletti, [])
        self.cv.giro(self.ora + 300 + GIORNO)
        self.assertEqual(self.m.riletti, ["a"])

    def test_uno_alla_volta_ogni_trenta_giorni(self):
        self.cv.a.scrivi("UPDATE scelte SET controllato=completo")
        dopo = self.ora + 300 + 30 * GIORNO
        self.cv.giro(dopo - 600)
        self.assertEqual(self.m.riletti, [])
        for i in range(3):
            self.cv.giro(dopo + i * 300)
        self.assertEqual(self.m.riletti, ["a"])
        self.assertTrue(self.voce("a", dopo)["in_controllo"])
        self.m.dentro["a"]["in_controllo"] = False
        self.cv.giro(dopo + 900)
        self.assertEqual((bool(self.voce("a", dopo)["controllato"]), self.voce("a", dopo)["danni"]), (True, None))
        self.cv.giro(dopo + 1200)
        self.assertEqual(self.m.riletti, ["a", "b"])
        self.m.dentro["b"]["in_controllo"] = False
        self.cv.giro(dopo + 1500)
        self.cv.giro(dopo + 1800)
        self.assertEqual(self.m.riletti, ["a", "b"])

    def test_danni_avvisa_e_non_cancella(self):
        dopo = self.ora + 300 + 30 * GIORNO
        self.avvisi.clear()
        self.cv.giro(dopo)
        self.m.dentro["a"].update(mancano=GB // 2)
        self.cv.giro(dopo + 300)  # sta ancora rileggendo: non conta
        self.assertEqual(self.cv.a.scelte("custodito")[0]["mancano"], 0)
        self.m.dentro["a"].update(in_controllo=False)
        self.cv.giro(dopo + 600)
        self.cv.giro(dopo + 900)
        frase = "Custode: ho trovato dei file rovinati, li sto riscaricando"
        self.assertEqual((self.avvisi.count(frase), bool(self.voce("a", dopo)["danni"])), (1, True))
        for i in range(8 * 24):  # nessuno glieli ridà: aspetta, non rinuncia
            self.cv.giro(dopo + 1200 + i * ORA)
        self.assertEqual((self.m.tolti, self.scelti("custodito")), ([], ["a", "b"]))

    def test_interrotto_da_una_pausa_non_vale(self):
        dopo = self.ora + 300 + 30 * GIORNO
        for ferma, riparti in (("pausa", "riprendi"), ("ferma", "riparti")):
            self.cv.giro(dopo)
            self.assertEqual(self.m.riletti[-1], "a")
            self.cv.comando(ferma, "a", dopo + 60)
            self.m.dentro["a"]["in_controllo"] = False  # Transmission, fermandosi, smette di rileggere
            self.cv.giro(dopo + 300)
            self.cv.comando(riparti, "a", dopo + 400)
            self.assertIsNone(self.voce("a", dopo)["controllato"])
            self.m.dentro["b"]["in_controllo"] = False
            self.cv.a.scrivi("UPDATE scelte SET in_controllo=NULL")
            self.m.dentro["a"]["in_controllo"] = False
            dopo += 600

    def test_mai_in_pausa_o_se_spento(self):
        self.cv.fonti.salva_preferenze({"ricontrollo": "0"})
        self.cv.giro(self.ora + 90 * GIORNO)
        self.cv.fonti.salva_preferenze({"ricontrollo": "30"})
        self.cv.a.annota("pausa", "si")
        self.cv.giro(self.ora + 91 * GIORNO)
        self.assertEqual(self.m.riletti, [])


class Perso(Base):
    """Dopo uno stacco di corrente Transmission può dimenticare un torrent aggiunto da poco."""
    def setUp(self):
        super().setUp()
        self.ora = self.letture(*[[up("a", 1)]] * 5)
        self.cv.comando("approva", "a", self.ora)
        self.cv.giro(self.ora)
        self.m.dentro.clear()
        self.messi = []
        self.m.aggiungi = lambda s: (self.messi.append(s["hash"]), self.m.dentro.update({s["hash"]: {"mancano": 0, "caricati": 0}}))

    def test_lo_rimette_una_volta(self):
        self.cv.giro(self.ora + 300)
        self.cv.giro(self.ora + 600)
        self.assertEqual(self.messi, ["a"])
        self.assertEqual(self.cv.a.scelte("custodito")[0]["hash"], "a")

    def test_fermo_non_lo_rimette(self):
        self.cv.a.scrivi("UPDATE scelte SET pausa=1")
        self.cv.giro(self.ora + 300)
        self.assertEqual(self.messi, [])

    def test_se_il_sito_non_risponde_riprova_dopo_un_ora(self):
        def giu(s):
            self.messi.append(s["hash"])
            raise MotoreErrore("sito giù")
        self.m.aggiungi = giu
        for minuti in (5, 10, 60, 66):
            self.cv.giro(self.ora + minuti * 60)
        self.assertEqual(self.messi, ["a", "a"])


def frasi_js(testo):
    """Le chiavi di ogni T`...`, anche annidati, e di ogni pl(n, uno, molti)."""
    def leggi(i):  # i è subito dopo l'apice
        k, n = "", 0
        while testo[i] != "`":
            if testo.startswith("${", i):
                k, n, i, aperte = k + "{%d}" % n, n + 1, i + 2, 1
                while aperte:
                    if testo[i] == "`":
                        i = leggi(i + 1)[1]
                    aperte += (testo[i] == "{") - (testo[i] == "}")
                    i += 1
            else:
                k, i = k + testo[i], i + 1
        return k, i + 1 if testo[i + 1:i + 2] == "`" else i
    chiavi = {leggi(m.end())[0] for m in re.finditer(r"\bT`", testo)}
    return chiavi | {f"{a}|{b}" for a, b in re.findall(r"pl\([^;]*?, '([^']+)', '([^']+)'\)", testo)}


class Traduzioni(Base):
    def sorgente(self, nome):
        with open(f"{QUI}/{nome}", encoding="utf-8") as f:
            return f.read()

    def frasi_html(self, nome):
        trovate = set()

        class Lettore(html.parser.HTMLParser):
            muto = False

            def handle_starttag(self, tag, attrs):
                self.muto = tag in ("style", "script") or (tag == "option" and dict(attrs).get("value") in LINGUE)
                trovate.update(v for k, v in attrs if k in ("aria-label", "placeholder"))

            def handle_data(self, d):
                if not self.muto:
                    trovate.add(d.strip())
        Lettore().feed(self.sorgente(nome))
        return {f for f in trovate if re.search("[a-z]", f) and f != "Custode"}

    def frasi_server(self):
        """Quelle che arrivano alla pagina o al telefono, lette dal codice."""
        def testi(nodo):
            if isinstance(nodo, ast.JoinedStr):
                n = iter(range(9))
                return ["".join(p.value if isinstance(p, ast.Constant) else "{%d}" % next(n) for p in nodo.values)]
            if isinstance(nodo, ast.Constant):
                return [nodo.value] if isinstance(nodo.value, str) else []
            if isinstance(nodo, ast.IfExp):
                return testi(nodo.body) + testi(nodo.orelse)
            return []
        trovate = set()
        for nome, funzioni in (("fonti.py", None), ("cervello.py", None), ("config.py", None), ("prepara.py", None), ("chiave.py", None), ("custode.py", None)):
            for f in ast.walk(ast.parse(self.sorgente(nome))):
                if not isinstance(f, ast.FunctionDef) or (funzioni and f.name not in funzioni):
                    continue
                for n in ast.walk(f):
                    if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("ConfigErrata", "ValueError", "_una_volta", "_avvisa", "dico"):
                        trovate.update(testi(n.args[0 if getattr(n.func, "id", "") == "dico" else -1]))
                    elif isinstance(n, (ast.Return, ast.Assign)) and n.value and f.name in ("comando", "cambia_fonti", "salva_impostazioni"):
                        trovate.update(testi(n.value))
        # I gruppi dei siti: (nome, titolo, descrizione). I titoli che arrivano dal sito sono variabili, non testo.
        for n in ast.walk(ast.parse(self.sorgente("siti.py"))):
            if isinstance(n, ast.Tuple) and len(n.elts) == 3 and isinstance(n.elts[2], ast.Constant) and " " in str(n.elts[2].value):
                trovate.update(testi(n.elts[1]) + testi(n.elts[2]))
        return {f for f in trovate if len(f) > 4}

    def test_nessuna_frase_senza_traduzione(self):
        usate = {k for f in ("pagina.js", "adotta.js") for k in frasi_js(self.sorgente(f))}
        usate |= self.frasi_html("pagina.html") | self.frasi_html("adotta.html") | self.frasi_server()
        usate |= {a["nome"] for a in ARGOMENTI} | set(CONF.nomi.values())
        self.assertGreater(len(usate), 300)  # se non ne trova, è il test a essere rotto
        self.assertEqual(sorted(usate - set(PAROLE)), [])

    def test_ogni_traduzione_tiene_i_valori_e_le_forme(self):
        for k, v in PAROLE.items():
            with self.subTest(k):
                self.assertEqual(len(v), len(LINGUE) - 1)
                self.assertTrue(all(x.strip() for x in v))
                if "|" in k:
                    self.assertEqual([x.count("|") for x in v], [1, 0, 2])
                for x in v:
                    self.assertEqual(sorted(re.findall(r"\{\d\}", x)), sorted(re.findall(r"\{\d\}", k)))

    def test_avvisi_nella_lingua_scelta(self):
        self.assertEqual(self.cv.fonti.preferenze()["lingua"], "it")
        self.cv.fonti.salva_preferenze({"lingua": "ru"})
        self.cv._una_volta("prova", True, "Custode: c'è una scelta da guardare")
        self.assertEqual(self.avvisi[-1], "Custode: нужно ваше решение")
        self.cv.fonti.torna_alla_partenza()
        self.assertEqual(self.cv.fonti.preferenze()["lingua"], "ru")
        with self.assertRaises(ConfigErrata):
            self.cv.fonti.salva_preferenze({"lingua": "xx"})

    def test_terminale_in_italiano_o_in_inglese(self):
        guasto = "custode.conf, [casa]: le porte vanno da 1024 a 65535. Correggi e rilancia installa.sh"
        for ambiente, atteso in (({"LANG": "it_IT.UTF-8"}, guasto), ({"LANG": "it_IT.UTF-8", "LC_ALL": "C"}, None), ({"LANG": "en_GB.UTF-8"}, None), ({}, None)):
            with self.subTest(ambiente), unittest.mock.patch.dict(os.environ, ambiente, clear=True):
                self.assertEqual(lingue.errore(guasto), atteso or "custode.conf, [casa]: ports go from 1024 to 65535. Correct it and run installa.sh again")
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(lingue.errore("custode.conf: notte_da manca o non è valido"), "custode.conf: notte_da is missing or not valid")
            self.assertEqual(lingue.errore("mai vista"), "mai vista")
        # Negli script ogni messaggio ha le due lingue: dico "italiano" "inglese"
        for nome in ("installa.sh", "aggiorna.sh", "disinstalla.sh"):
            for m in re.finditer(r'\bdico ("[^"]*")(.?)', self.sorgente(nome)):
                self.assertEqual(m[2], " ", f"{nome}: {m[1]}")

    @unittest.skipUnless(shutil.which("node"), "serve node")
    def test_plurali_e_frasi_del_server(self):
        def prova(lingua, js):
            finto = ("Object.defineProperty(globalThis,'navigator',{value:{languages:['%s-XX']},configurable:true});"
                     "globalThis.localStorage={getItem:()=>null};" % lingua)
            codice = finto + "const PAROLE=" + json.dumps(PAROLE) + ";" + self.sorgente("lingua.js").replace("\ntraduciPagina();", "") + f";console.log({js})"
            return subprocess.run(["node", "-e", codice], capture_output=True, text=True, check=True).stdout.strip()
        giorni = "[1,2,5,21].map(n=>pl(n,'giorno','giorni')).join()"
        self.assertEqual(prova("it", giorni), "1 giorno,2 giorni,5 giorni,21 giorni")
        self.assertEqual(prova("en", giorni), "1 day,2 days,5 days,21 days")
        self.assertEqual(prova("ru", giorni), "1 день,2 дня,5 дней,21 день")
        self.assertEqual(prova("zh", giorni), "1 天,2 天,5 天,21 天")
        self.assertEqual(prova("de", "lingua"), "en")
        self.assertEqual(prova("en", "dalServer('Non salvato: scrivi un numero intero tra 3 e 50')"), "Not saved: enter a whole number between 3 and 50")
        self.assertEqual(prova("en", "dalServer('Non salvato: lo spazio di Custode deve essere un numero intero di GB, maggiore di zero')"),
                         "Not saved: Custode's space must be a whole number of GB, greater than zero")
        fonte = json.dumps({"nome": "Partite di scacchi, antichess", "titolo": "Un titolo del sito", "descrizione": None})
        self.assertEqual(json.loads(prova("en", f"JSON.stringify(nomeTradotto({fonte}))")),
                         {"nome": "Chess games, antichess", "titolo": "Un titolo del sito", "descrizione": None})
        self.assertEqual(prova("en", "dalServer('frase mai vista')"), "frase mai vista")


class ACaso(Base):
    """Tanti Custode uguali non devono fare tutti la stessa cosa nello stesso momento."""

    def tanti(self, n, **conf):
        nati = [self.nuovo(MotoreFinto(), replace(CONF, **conf)) for _ in range(n)]
        for cv in nati:
            del cv.sorte  # torna quella vera
        return nati

    def test_la_sorte_resta_uguale_ma_cambia_in_ogni_custode(self):
        a, b = self.tanti(2)
        self.assertEqual(a.sorte("x"), a.sorte("x"))
        self.assertNotEqual(a.sorte("x"), b.sorte("x"))
        rinato = Cervello(a.a, a.motore, a._avvisa, a._spazio, a.partenza)  # dopo un riavvio
        self.assertEqual(a.sorte("x"), rinato.sorte("x"))
        self.assertTrue(all(0 <= a.sorte(i) < 1 for i in range(1000)))

    def test_scelgono_archivi_diversi_ma_prima_le_copie_uniche(self):
        giro = [up(f"u{i}", 1, 40, attesa=i % 5) for i in range(20)] + [up(f"d{i}", 2, 1, attesa=90) for i in range(5)]
        presi = []
        for cv in self.tanti(20):
            self.letture(*[giro] * 5, cv=cv)
            scelti = [s["hash"] for s in sorted(cv.a.scelte("proposto"), key=lambda s: s["posto"])]
            self.assertTrue(all(h[0] == "u" for h in scelti[:5]), scelti)
            presi += scelti[:5]
        self.assertGreater(len(set(presi)), 14)  # senza caso sarebbero sempre gli stessi 5

    def test_chi_e_piu_atteso_esce_piu_spesso(self):
        lista = [up("tanto", 1, attesa=9), up("poco", 1, attesa=0)]
        primi = [ordina(lista, "rari", cv.sorte)[0]["hash"] for cv in self.tanti(200)]
        self.assertTrue(150 < primi.count("tanto") < 200, primi.count("tanto"))  # in media 182

    def test_non_lasciano_tutti_insieme(self):
        nati = self.tanti(20, automatico=True)
        for cv in nati:
            self.letture(*[[up("a", 1)]] * 5, cv=cv)
            cv.comando("approva", "a", T0 + 24 * ORA)
            cv.giro(T0 + 24 * ORA)
            cv.motore.dentro["a"]["mancano"] = 0
        minimo, prima, insieme = 20, 20, 0
        for i in range(5, 5 + 60 * 4):
            ora, restano = T0 + i * 6 * ORA, sum("a" in cv.motore.dentro for cv in nati)
            minimo, insieme, prima = min(minimo, restano), max(insieme, prima - restano), restano
            for cv in nati:
                cv.motore.viste = [restano, restano]
                cv.lettura_riuscita(ora, [up("a", restano)], [])
                cv.giro(ora)
        self.assertLess(minimo, 20)   # qualcuno libera il posto
        self.assertGreaterEqual(minimo, 4)
        self.assertLess(insieme, 8)   # senza caso escono tutti e 20 nello stesso giro

    def test_le_letture_si_spostano_e_chi_non_risponde_aspetta_sempre_di_piu(self):
        prossime = {round(cv.prossima_lettura() - T0) for cv in self.tanti(10) if self.letture([], cv=cv)}
        self.assertGreater(len(prossime), 5)
        self.assertTrue(all(6 * ORA <= p < 6.5 * ORA for p in prossime))
        attese = []
        for _ in range(5):
            self.cv.lettura_fallita(T0, "giù")
            attese.append((float(self.cv.a.nota("riprova_dopo")) - T0) / ORA)
        self.assertEqual(attese, [0.5, 1, 2, 3, 3])
        self.letture([])
        self.cv.lettura_fallita(T0, "giù")
        self.assertEqual(float(self.cv.a.nota("riprova_dopo")) - T0, 0.5 * ORA)


class DaFuori(Base):
    def setUp(self):
        super().setUp()
        self.m.vpn = ""

    def test_con_la_vpn_parte_spento(self):
        acceso = lambda: stato.costruisci(self.cv, T0)["preferenze"]["controlla_porta"]
        self.assertTrue(acceso())
        self.m.vpn = "wg-vpn"
        self.assertEqual((acceso(), self.porta(T0), getattr(self.m, "controlli", 0)), (False, None, 0))
        self.cv.fonti.salva_preferenze({"controlla_porta": "si"})
        self.assertEqual((acceso(), self.porta(T0)["ipv6"], self.m.controlli), (True, True, 1))
        self.cv.fonti.salva_preferenze({"controlla_porta": "no"})
        self.assertIsNone(self.porta(T0 + GIORNO))

    def porta(self, ora):
        self.cv.controlla_porta(ora)
        return stato.costruisci(self.cv, ora)["da_fuori"]

    def test_due_volte_al_giorno_e_prima_se_non_si_sa(self):
        self.assertIsNone(stato.costruisci(self.cv, T0)["da_fuori"])
        self.assertEqual({k: v for k, v in self.porta(T0).items() if k != "quando"}, self.m.da_fuori)
        self.porta(T0 + 11 * ORA)
        self.assertEqual(self.m.controlli, 1)
        self.m.da_fuori = {"porta": 51414, "ipv4": None, "ipv6": None}
        self.porta(T0 + 12 * ORA)
        self.porta(T0 + 13 * ORA)
        self.assertEqual(self.m.controlli, 3)

    def test_motore_spento_o_in_pausa(self):
        self.m.raggiungibile = lambda: (_ for _ in ()).throw(MotoreErrore("giù"))
        self.assertIsNone(self.porta(T0))
        self.cv.motore = SenzaVPN()
        self.assertIsNone(self.porta(T0 + GIORNO))


class Nomi(Base):
    def test_leggibili(self):
        for file, parti, atteso in (
                ("fu_jennings_ver01", ["fu-jennings-ver01"], "Jennings"), ("az_darkruby_ver02-PROPER", [], "Darkruby"),
                ("ex1906", None, "EX1906"), ("treesearch_pdfs", [], "Treesearch pdfs"), ("x", [None], "X"),
                ("visibleproofs", ["forensic-views-of-the-body"], "Forensic views of the body")):
            with self.subTest(file):
                self.assertEqual(sciop.leggibile(file, parti), atteso)

    def test_nella_pagina(self):
        ora = self.letture([up("a", 1, leggibile="Jennings"), up("b", 1)])
        voci = {v["id"]: (v["nome"], v["file"], v["raccolta"]) for v in stato.costruisci(self.cv, ora)["candidati"]}
        self.assertEqual(voci, {"a": ("Jennings", "nome-a", "Giornali storici"),
                                "b": ("nome-b", "nome-b", "Giornali storici")})

    def test_archivio_vecchio(self):
        with tempfile.TemporaryDirectory() as d:
            a = Archivio(d + "/x.db")
            a.salva_lettura(T0, [up("a", 1)], [])
            a.scrivi("ALTER TABLE torrent DROP COLUMN leggibile")
            a.db.close()
            b = Archivio(d + "/x.db")
            self.assertEqual((b.ultima_lettura()["ts"], b.presenti()[0]["leggibile"]), (T0, None))
            b.salva_lettura(T0 + 1, [up("a", 1, leggibile="A")], [])
            self.assertEqual(b.presenti()[0]["leggibile"], "A")
            b.db.close()


class Impostazioni(Base):
    def test_partenza(self):
        self.assertEqual((CONF.massimo_totale, CONF.liberi_minimi, CONF.massimo_per_torrent),
                         (200 * GB, 50 * GB, 80 * GB))

    def test_valori_impossibili(self):
        cattivi = [valori(0), valori(-5), valori("1e3"), valori("nan"), valori("12.5"), valori(""), valori("٢٠٠"),
                   valori("9" * 50), valori(951), valori(liberi=9), valori(liberi=900), valori(50, torrent=51), {}]
        for v in cattivi:
            with self.subTest(v):
                self.assertRaises(ConfigErrata, self.cv.salva_impostazioni, v, T0)
        self.assertEqual((self.cv.conf, self.cv.a.nota("impostazioni")), (CONF, None))

    def test_restano_dopo_riavvio_e_si_torna_indietro(self):
        with tempfile.TemporaryDirectory() as d:
            def avvia():
                a = Archivio(d + "/x.db")
                self.addCleanup(a.db.close)
                return Cervello(a, self.m, lambda t: True, lambda: (self.libero, 1000 * GB), CONF)
            avvia().salva_impostazioni(valori(120, 60, 40), T0)
            cv = avvia()
            cv.partenza = CONF  # rileggere custode.conf non cancella le tue scelte
            self.assertEqual((cv.conf.massimo_totale, cv.conf.liberi_minimi, cv.conf.massimo_per_torrent),
                             (120 * GB, 60 * GB, 40 * GB))
            cv.salva_impostazioni(None, T0)
            self.assertEqual(avvia().conf, CONF)

    def test_archivio_vecchio_tiene_le_letture(self):
        with tempfile.TemporaryDirectory() as d:
            a = Archivio(d + "/x.db")
            a.salva_lettura(T0, [up("a", 1)], [])
            a.scrivi("ALTER TABLE scelte DROP COLUMN si_lascio")
            a.db.close()
            b = Archivio(d + "/x.db")
            self.assertEqual(b.ultima_lettura()["ts"], T0)
            b.scrivi("UPDATE scelte SET si_lascio=1")
            b.db.close()

    def test_valgono_subito_anche_con_dati_vecchi(self):
        for dopo in (0, 3 * GIORNO):
            with self.subTest(dopo):
                self.cv = self.nuovo(self.m)
                ora = self.letture(*[[up("a", 1, 70), up("b", 1, 30)]] * 5)
                self.assertEqual(self.scelti(), ["b", "a"])
                self.cv.salva_impostazioni(valori(torrent=40), ora + dopo)
                self.assertEqual(self.scelti(), ["b"])

    def test_prima_delle_24_ore_la_pagina_ha_i_provvisori(self):
        ora = self.letture([up("a", 1, 70), up("b", 1, 30), up("grande", 1, 300), up("tanti", 4), up("zero", 0)])
        s = stato.costruisci(self.cv, ora)
        self.assertEqual(([c["id"] for c in s["candidati"]], s["provvisori"], s["prossimi"], s["osservate"]),
                         (["b", "a", "grande"], True, [], 5))
        self.assertEqual(self.scelti(), [])
        ora = self.letture(*[[up("a", 1, 70)]] * 5)
        self.assertFalse(stato.costruisci(self.cv, ora)["provvisori"])

    def custodisci_tre(self):
        giro = [up("a", 1, 50), up("b", 2, 50), up("c", 3, 50)]
        ora = self.letture(*[giro] * 5)
        for h in "abc":
            self.cv.comando("approva", h, ora)
        self.cv.giro(ora)
        self.assertEqual(sorted(self.m.dentro), ["a", "b", "c"])
        return ora

    def test_abbassare_non_cancella_e_aspetta_il_si(self):
        for auto in (False, True):
            with self.subTest(automatico=auto):
                self.m = MotoreFinto()
                self.cv = self.nuovo(self.m, replace(CONF, automatico=auto))
                ora, meno = self.custodisci_tre(), valori(60, torrent=50)
                self.assertEqual([s["hash"] for s in self.cv.da_lasciare(ora, replace(self.cv.conf, massimo_totale=60 * GB))], ["c", "b"])
                self.assertIn("aspetto il tuo sì", self.cv.salva_impostazioni(meno, ora))
                for i in range(1, 600):
                    self.cv.giro(ora + i * 300)
                self.assertEqual(self.m.tolti, [])
                ora += 600 * 300
                self.assertEqual(self.cv.comando("lascia", "a", ora), "scelta non trovata o già cambiata")
                self.assertEqual(self.cv.comando("lascia", "c", ora), "Lasciato")
                self.assertIn("uno al giorno", self.cv.comando("lascia", "b", ora))
                self.cv.giro(ora + 300)
                self.assertEqual(self.m.tolti, ["c"])
                self.cv.giro(ora + GIORNO + 300)
                self.assertEqual((self.m.tolti, self.scelti("custodito")), (["c", "b"], ["a"]))

    def test_non_propone_di_lasciare_piu_del_necessario(self):
        ora = self.letture(*[[up("piccolo", 3, 5), up("grande", 2, 70), up("a", 1, 60)]] * 5)
        for h in ("piccolo", "grande", "a"):
            self.cv.comando("approva", h, ora)
        self.cv.giro(ora)
        self.assertEqual([s["hash"] for s in self.cv.da_lasciare(ora, replace(self.cv.conf, massimo_totale=80 * GB))], ["grande"])

    def test_rialzare_ritira_il_si(self):
        ora = self.custodisci_tre()
        self.m.su = False
        self.cv.salva_impostazioni(valori(110), ora)
        self.assertIn("Segnato", self.cv.comando("lascia", "c", ora))
        self.cv.salva_impostazioni(None, ora)
        self.m.su = True
        self.cv.giro(ora + 300)
        self.assertEqual((self.m.tolti, [s["si_lascio"] for s in self.cv.a.scelte("custodito")]), ([], [0, 0, 0]))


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

    def test_file_della_pagina(self):
        for percorso in ("/", "/comando", "/pagina.js", "/stato.json"):
            self.assertEqual(self.chiedi("GET", percorso)[0], 200, percorso)
        self.assertNotIn("<script>", self.chiedi("GET", "/")[1])  # la CSP vieta gli script scritti nella pagina
        self.assertEqual(json.loads(self.chiedi("GET", "/stato.json")[1])["vpn"], "non ancora scelta")
        for percorso in ("/../custode.db", "/web.py", "/pagina.html", "/custode.conf", "/%2e%2e/segreti.conf"):
            self.assertEqual(self.chiedi("GET", percorso)[0], 404, percorso)
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=5)
        c.request("GET", "/carattere.woff2")
        risposta = c.getresponse()
        self.assertEqual((risposta.status, risposta.read(4)), (200, b"wOF2"))
        c.close()

    def test_piu_scelte_insieme(self):
        self.letture(*[[up("a", 1), up("b", 1), up("c", 1)]] * 5, da=T0 + 2 * GIORNO)
        self.assertTrue(json.loads(self.comando(azione="approva", id="a b")[1])["ok"])
        self.assertEqual((sorted(self.scelti("approvato")), self.scelti()), (["a", "b"], ["c"]))
        self.comando(azione="annulla", id="a b")
        self.assertEqual((self.scelti("approvato"), sorted(self.scelti())), ([], ["a", "b", "c"]))
        self.assertFalse(json.loads(self.comando(azione="approva", id="mai-visto")[1])["ok"])

    def test_comandi_protetti(self):
        self.assertEqual(self.comando("sbagliata", azione="approva", id="a")[0], 401)
        self.assertEqual(self.comando(origine="http://cattivo", azione="approva", id="a")[0], 403)
        self.assertEqual(self.chiedi("GET", "/", Host="cattivo")[0], 403)
        self.assertEqual(self.scelti(), ["a"])

    def test_approva_mostra_in_attesa(self):
        codice, testo = self.comando(azione="approva", id="a")
        self.assertEqual(codice, 200)
        r = json.loads(testo)
        self.assertEqual((r["ok"], r["messaggio"]), (True, "Approvato: parte quando il download è acceso"))
        self.assertEqual(r["stato"]["in_attesa"][0]["stato"], "parte quando il download è acceso")
        self.assertEqual(self.scelti("approvato"), ["a"])

    def test_salva_dalla_pagina(self):
        v = {**valori(150, 60, 70), "azione": "salva"}
        self.assertEqual(self.comando("sbagliata", **v)[0], 401)
        self.assertEqual(self.comando(origine="http://cattivo", **v)[0], 403)
        self.assertEqual(self.cv.conf, CONF)
        codice, testo = self.comando(**v)
        self.assertEqual((codice, self.cv.conf.massimo_totale), (200, 150 * GB))
        self.assertTrue(json.loads(testo)["stato"]["impostazioni"]["cambiate"])
        codice, testo = self.comando(azione="salva", **valori(99999))
        self.assertEqual((codice, self.cv.conf.massimo_totale), (400, 150 * GB))
        self.assertIn("Non salvato", testo)
        self.assertEqual((self.comando(azione="ripristina")[0], self.cv.conf), (200, CONF))

    def test_da_qui_la_vpn_non_si_tocca(self):
        self.comando(azione="salva", vpn="attiva", configurato="1", automatico="1", modalita="automatico", **valori())
        s = json.loads(self.chiedi("GET", "/stato.json")[1])
        self.assertEqual((s["vpn"], s["modalita"], type(self.cv.motore)), ("non ancora scelta", "proponi", SenzaVPN))
        self.comando(azione="approva", id="a")
        self.assertEqual((self.scelti("approvato"), self.scelti("custodito")), (["a"], []))

    def test_fuori_casa(self):
        s = crea_server(("127.0.0.1", 0), self.cv, "x", ["192.168.1.0/24"])
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=5)
        c.request("GET", "/")
        self.assertEqual(c.getresponse().status, 403)
        c.close()



class Installazione(unittest.TestCase):
    """Cosa installa.sh ricava da [casa]."""
    QUI_VICINO = {"indirizzo": "10.0.0.7", "rete": "10.0.0.0/24"}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        self.conf = self.d + "/custode.conf"
        shutil.copy(f"{QUI}/custode.conf", self.conf)

    def scrivi(self, testo):
        with open(self.conf, "w", encoding="utf-8") as f:
            f.write(testo)

    def leggi(self, nome):
        with open(f"{self.d}/{nome}", encoding="utf-8") as f:
            return f.read()

    def casa(self, **cambi):
        v = {"porta": 8100, "disco": "/srv/storage", "porta_torrent": 51414, **self.QUI_VICINO, **cambi}
        self.scrivi("[casa]\n" + "".join(f"{k} = {x}\n" for k, x in v.items()))
        return leggi_casa(self.conf)

    def test_riempie_solo_i_vuoti(self):
        self.assertRaises(ConfigErrata, leggi_casa, self.conf)  # appena scaricato: niente indirizzi di nessuno
        prepara.completa(self.conf, lambda: self.QUI_VICINO)
        c = leggi_casa(self.conf)
        self.assertEqual((c.indirizzo, c.rete, c.porta, c.cartella), ("10.0.0.7", "10.0.0.0/24", 8100, "/srv/storage/custode"))
        prima = self.leggi("custode.conf")
        prepara.completa(self.conf, lambda: self.fail("è già completo"))
        self.assertEqual(self.leggi("custode.conf"), prima)
        self.assertEqual(leggi_conf(self.conf), CONF)

    def test_una_configurazione_vecchia_riceve_casa_e_tiene_il_resto(self):
        vecchia = "# mia\n[raccolte]\napprovate =\n    una\n    # nota\n[spazio]\nmassimo_totale = 7\n"
        self.scrivi(vecchia)
        os.chmod(self.conf, 0o640)
        prepara.completa(self.conf, lambda: self.QUI_VICINO)
        self.assertEqual(leggi_casa(self.conf).indirizzo, "10.0.0.7")
        self.assertTrue(self.leggi("custode.conf").endswith(vecchia))
        self.assertEqual(os.stat(self.conf).st_mode & 0o777, 0o640)

    def test_valori_impossibili(self):
        for storto in ({"indirizzo": "192.168.1.5"}, {"indirizzo": "casa"}, {"rete": "10.0.0.7/24"}, {"porta": 80}, {"porta": "8100;reboot"},
                       {"disco": "/"}, {"disco": "srv"}, {"disco": "/srv/$(reboot)"}, {"disco": "/srv/../etc"}, {"disco": "/srv/mio disco"},
                       {"disco": "/home/pi/disco"}, {"porta_torrent": 70000}, {"vpn": "wg-vpn"}, {"vpn": "lo", "vpn_dns": "10.1.1.1"},
                       {"vpn": "wg vpn", "vpn_dns": "10.1.1.1"}, {"vpn": "wg-vpn", "vpn_dns": "casa"},
                       {"letture_solo_vpn": "si"}, {"vpn": "wg-vpn", "vpn_dns": "10.1.1.1", "letture_solo_vpn": "forse"}):
            with self.subTest(storto):
                self.assertRaises(ConfigErrata, self.casa, **storto)

    def test_genera_i_servizi(self):
        casa = self.casa(disco="/mnt/usb-1", porta_torrent=50000)
        prepara.genera(casa, self.d)
        tutto = {n: self.leggi(n) for n in prepara.MODELLI}
        for nome, testo in tutto.items():
            self.assertNotIn("@", testo, nome)
            self.assertNotIn("/srv/storage", testo, nome)
        self.assertIn("ReadWritePaths=/mnt/usb-1/custode\n", tutto["custode-scarica.service"])
        self.assertIn("mnt-usb\\x2d1.mount", tutto["custode.service"])
        s = json.loads(tutto["scarica.json"])
        self.assertEqual((s["peer-port"], s["download-dir"]), (50000, "/mnt/usb-1/custode"))

    def test_vpn(self):
        self.assertEqual(self.casa().vpn, "")  # facoltativa, anche in un file che non ne parla
        prepara.genera_vpn(self.casa(vpn="wg-vpn", vpn_dns="10.1.1.1"), self.d, 997)
        self.assertEqual(self.leggi("resolv.conf"), "nameserver 10.1.1.1\n")
        testo = self.leggi("vpn.conf")
        self.assertIn("RestrictNetworkInterfaces=wg-vpn\n", testo)
        self.assertIn("After=wg-quick@wg-vpn.service\n", testo)
        self.assertEqual(testo.count("uidrange 997-997 "), 4)
        self.assertNotIn("letture.conf", os.listdir(self.d))
        prepara.genera_vpn(self.casa(vpn="wg-vpn", vpn_dns="10.1.1.1", letture_solo_vpn="si"), self.d, 997)
        self.assertEqual(self.leggi("letture.conf").count("uidrange 997-997 unreachable"), 2)

    def test_transmission_gia_installato_cambia_solo_se_serve(self):
        casa = self.casa()
        for porta, cartella in (("peer-port", "download-dir"), ("peer_port", "download_dir")):  # il 4.1 cambia i nomi
            s = {porta: 51414, cartella: "/srv/storage/custode", "mia": 1}
            self.assertIsNone(prepara.aggiorna_transmission(s, casa))
            self.assertEqual(prepara.aggiorna_transmission({**s, porta: 1}, casa), s)

    def test_nessun_indirizzo_di_casa_nel_codice(self):
        for nome in os.listdir(QUI):
            if nome.endswith((".py", ".sh", ".service", ".json", ".conf")) and nome != "test_custode.py":
                with open(f"{QUI}/{nome}", encoding="utf-8") as f:
                    self.assertNotIn("192.168.", f.read(), nome)


if __name__ == "__main__":
    unittest.main()
