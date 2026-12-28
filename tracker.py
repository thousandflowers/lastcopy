"""Asks a UDP tracker how many complete copies there are, without joining any swarm (BEP 15)."""
import random
import socket
import struct

PROTOCOL = 0x41727101980
PER_REQUEST = 70
TIMEOUT = 6


def _talk(s, head, body, action):
    code = random.getrandbits(32)
    s.send(head + struct.pack(">II", action, code) + body)
    r = s.recv(4096)
    if len(r) < 8 or struct.unpack(">II", r[:8]) != (action, code):
        raise OSError("unexpected answer from the tracker")
    return r[8:]


def copies(host, port, hashes, timeout=TIMEOUT):
    """{hash: (complete copies, people waiting)}. OSError if the tracker does not answer."""
    last = OSError("no address")
    for family, _, _, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.settimeout(timeout)
                s.connect(address)
                found = {}
                for i in range(0, len(hashes), PER_REQUEST):
                    group = hashes[i:i + PER_REQUEST]
                    connection = _talk(s, struct.pack(">Q", PROTOCOL), b"", 0)[:8]
                    r = _talk(s, connection, b"".join(map(bytes.fromhex, group)), 2)
                    if len(r) < 12 * len(group):
                        raise OSError("partial answer from the tracker")
                    for n, h in enumerate(group):
                        complete, _, waiting = struct.unpack(">III", r[12 * n:12 * n + 12])
                        found[h] = (complete, waiting)
                return found
        except OSError as e:
            last = e
    raise last
