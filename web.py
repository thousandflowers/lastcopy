"""Pagina e JSON per la rete di casa. Guardare è libero, i comandi chiedono la password."""
import base64
import binascii
import hmac
import html
import ipaddress
import json
import logging
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pagina
import stato
from config import ConfigErrata

log = logging.getLogger("custode")
CORPO_MASSIMO = 4096


def crea_server(indirizzo, cervello, password, reti):
    reti = [ipaddress.ip_network(r) for r in reti]

    class Gestore(BaseHTTPRequestHandler):
        timeout = 20

        def _rispondi(self, codice, corpo, tipo="text/html; charset=utf-8", **testate):
            dati = corpo.encode()
            self.send_response(codice)
            for k, v in {"Content-Type": tipo, "Content-Length": len(dati), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; "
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
            percorso, _, domanda = self.path.partition("?")
            if percorso == "/impostazioni.js":
                return self._rispondi(200, pagina.SCRIPT, "text/javascript; charset=utf-8")
            if percorso == "/anteprima":
                try:
                    dati = cervello.anteprima(dict(urllib.parse.parse_qsl(domanda[:CORPO_MASSIMO])), time.time())
                except ConfigErrata as e:
                    return self._rispondi(400, f"<p>Non va bene: {html.escape(str(e))}.</p>")
                return self._rispondi(200, pagina.anteprima(dati))
            if percorso not in ("/", "/comando", "/stato.json"):
                return self._rispondi(404, "Non c'è")
            s = stato.costruisci(cervello, time.time())
            if percorso != "/stato.json":
                return self._rispondi(200, pagina.html(s))
            self._rispondi(200, json.dumps(s, ensure_ascii=False, indent=1), "application/json; charset=utf-8")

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
                else:
                    messaggio = cervello.comando(azione, d.get("id", ""), ora)
            except ConfigErrata as e:
                codice, messaggio = 400, f"Non salvato: {e}"
            self._rispondi(codice, pagina.html(stato.costruisci(cervello, ora), messaggio))

        def log_message(self, formato, *argomenti):
            log.debug(formato, *argomenti)

    return ThreadingHTTPServer(indirizzo, Gestore)
