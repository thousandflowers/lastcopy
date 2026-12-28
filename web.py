"""File della pagina e JSON per la rete di casa. Guardare è libero, i comandi chiedono la password."""
import base64
import binascii
import hmac
import ipaddress
import json
import logging
import os
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import stato
from argomenti import ARGOMENTI
from cervello import MOTIVI_NO
from config import ConfigErrata
from lingue import PAROLE

log = logging.getLogger("custode")
CORPO_MASSIMO = 16384  # "Approva tutte" manda tutti gli id insieme
QUI = os.path.dirname(os.path.abspath(__file__))
PAGINA = ("pagina.html", "text/html; charset=utf-8")
FILE = {"/": PAGINA, "/comando": PAGINA, "/pagina.js": ("pagina.js", "text/javascript; charset=utf-8"),
        "/adotta": ("adotta.html", "text/html; charset=utf-8"), "/adotta.js": ("adotta.js", "text/javascript; charset=utf-8"),
        "/lingua.js": ("lingua.js", "text/javascript; charset=utf-8"),
        "/carattere.woff2": ("carattere.woff2", "font/woff2")}
JSON = "application/json; charset=utf-8"


def crea_server(indirizzo, cervello, password, reti):
    reti = [ipaddress.ip_network(r) for r in reti]

    class Gestore(BaseHTTPRequestHandler):
        timeout = 20

        def _rispondi(self, codice, corpo, tipo="text/plain; charset=utf-8", **testate):
            dati = corpo if isinstance(corpo, bytes) else corpo.encode()
            self.send_response(codice)
            for k, v in {"Content-Type": tipo, "Content-Length": len(dati), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; font-src 'self'; "
                         "form-action 'self'; frame-ancestors 'none'",
                         **{k.replace("_", "-"): v for k, v in testate.items()}}.items():
                self.send_header(k, str(v))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(dati)

        def _di_casa(self):
            ip = ipaddress.ip_address(self.client_address[0])
            nome = "{}:{}".format(*self.server.server_address)
            # Il controllo su Host ferma i siti che fingono di essere questo indirizzo.
            if any(ip in r for r in reti) and self.headers.get("Host") == nome:
                return True
            self._rispondi(403, "Solo dalla rete di casa")
            return False

        def _password_giusta(self):
            try:
                tipo, dato = self.headers.get("Authorization", "").split(" ", 1)
                data = base64.b64decode(dato, validate=True).split(b":", 1)[1] if tipo == "Basic" else b""
            except (ValueError, IndexError, binascii.Error):
                return False
            if hmac.compare_digest(data, password.encode()):
                return True
            time.sleep(1)
            return False

        def do_GET(self):
            if not self._di_casa():
                return
            percorso = self.path.partition("?")[0]
            if percorso == "/stato.json":
                s = stato.costruisci(cervello, time.time())
                return self._rispondi(200, json.dumps(s, ensure_ascii=False, indent=1), JSON)
            if percorso == "/avanzamento.json":
                return self._rispondi(200, json.dumps(stato.avanzamento(cervello)), JSON)
            if percorso == "/fonti.json":
                with cervello.blocco:
                    elenco = cervello.fonti.elenco(cervello.conf)
                return self._rispondi(200, json.dumps(elenco, ensure_ascii=False), JSON)
            if percorso == "/argomenti.json":
                voci = [{"id": a["id"], "nome": a["nome"]} for a in ARGOMENTI]
                return self._rispondi(200, json.dumps(voci, ensure_ascii=False), JSON)
            if percorso not in FILE:
                return self._rispondi(404, "Non c'è")
            nome, tipo = FILE[percorso]
            with open(os.path.join(QUI, nome), "rb") as f:
                dati = f.read()
            if nome == "lingua.js":
                dati = f"const PAROLE = {json.dumps(PAROLE, ensure_ascii=False)};\n".encode() + dati
            # Il carattere non cambia mai: il browser se lo tiene.
            tieni = {"Cache_Control": "max-age=31536000"} if tipo == "font/woff2" else {}
            self._rispondi(200, dati, tipo, **tieni)

        do_HEAD = do_GET

        def do_POST(self):
            if not self._di_casa():
                return
            if self.headers.get("Origin") != "http://" + self.headers["Host"] or self.path != "/comando":
                return self._rispondi(403, "Comando rifiutato")
            if not self._password_giusta():
                return self._rispondi(401, "Serve la password", WWW_Authenticate='Basic realm="Custode"')
            try:
                lunghezza = int(self.headers.get("Content-Length", ""))
            except ValueError:
                lunghezza = -1
            if not 0 <= lunghezza <= CORPO_MASSIMO:
                return self._rispondi(400, "Richiesta non valida")
            d = dict(urllib.parse.parse_qsl(self.rfile.read(lunghezza).decode("utf-8", "replace")))
            ora = time.time()
            codice, azione = 200, d.get("azione", "")
            try:
                if azione in ("salva", "ripristina"):
                    messaggio = cervello.salva_impostazioni(d if azione == "salva" else None, ora)
                elif azione in ("preferenze", "preferenze_partenza", "fonte", "scelta_fonte", "nome_fonte", "aggiungi_fonte"):
                    messaggio = cervello.cambia_fonti(azione, d, ora)
                else:
                    messaggio = cervello.comando(azione, d.get("id", ""), ora)
            except ConfigErrata as e:
                codice, messaggio = 400, f"Non salvato: {e}"
            ok = codice == 200 and messaggio not in (MOTIVI_NO, "Comando sconosciuto")
            self._rispondi(codice, json.dumps({"ok": ok, "messaggio": messaggio,
                                               "stato": stato.costruisci(cervello, ora)}, ensure_ascii=False), JSON)

        def log_message(self, formato, *argomenti):
            log.debug(formato, *argomenti)

    return ThreadingHTTPServer(indirizzo, Gestore)
