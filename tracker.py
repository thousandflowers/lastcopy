"""Chiede a un tracker UDP quante copie complete ci sono, senza entrare in nessuno sciame (BEP 15)."""
import random
import socket
import struct

PROTOCOLLO = 0x41727101980
PER_VOLTA = 70
ATTESA = 6


def _parla(s, testa, corpo, azione):
    codice = random.getrandbits(32)
    s.send(testa + struct.pack(">II", azione, codice) + corpo)
    r = s.recv(4096)
    if len(r) < 8 or struct.unpack(">II", r[:8]) != (azione, codice):
        raise OSError("risposta inattesa dal tracker")
    return r[8:]


def copie(host, porta, hashes, attesa=ATTESA):
    """{hash: (copie complete, persone in attesa)}. OSError se il tracker non risponde."""
    ultimo = OSError("nessun indirizzo")
    for famiglia, _, _, _, indirizzo in socket.getaddrinfo(host, porta, type=socket.SOCK_DGRAM):
        try:
            with socket.socket(famiglia, socket.SOCK_DGRAM) as s:
                s.settimeout(attesa)
                s.connect(indirizzo)
                trovate = {}
                for i in range(0, len(hashes), PER_VOLTA):
                    gruppo = hashes[i:i + PER_VOLTA]
                    collegamento = _parla(s, struct.pack(">Q", PROTOCOLLO), b"", 0)[:8]
                    r = _parla(s, collegamento, b"".join(map(bytes.fromhex, gruppo)), 2)
                    if len(r) < 12 * len(gruppo):
                        raise OSError("risposta a metà dal tracker")
                    for n, h in enumerate(gruppo):
                        complete, _, attesa_ = struct.unpack(">III", r[12 * n:12 * n + 12])
                        trovate[h] = (complete, attesa_)
                return trovate
        except OSError as e:
            ultimo = e
    raise ultimo
