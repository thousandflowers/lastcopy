"""python3 -m unittest test_docker   What is different in a container: the health check, and the VPN of another container."""
import http.client
import os
import re
import shutil
import socket
import tempfile
import threading
import unittest
import unittest.mock

import alive
import prepare
from config import ConfigError, read_home
from test_promises import WithPage
from web import create_server

HERE = os.path.dirname(os.path.abspath(__file__))
GIVEN = {"HOME_ADDRESS": "10.0.0.7/24", "VPN_INTERFACE": "tun0", "TORRENT_PORT": "50000"}


def text_of(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


class Alive(WithPage):
    def setUp(self):
        super().setUp()
        self.address, self.host = ("127.0.0.1", self.port), f"127.0.0.1:{self.port}"

    def test_the_page_answers(self):
        self.assertTrue(alive.answers(self.address, self.host))

    def test_somebody_else_answers_or_nobody(self):
        self.assertFalse(alive.answers(self.address, "bad"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()
        self.assertFalse(alive.answers(free, self.host))

    def test_a_page_stuck_on_the_history_is_not_alive(self):
        """It happened before 0.8.0: the page went on accepting requests, and never answered."""
        with self.brain.store.lock:
            self.assertFalse(alive.answers(self.address, self.host, wait=.3))
        self.assertTrue(alive.answers(self.address, self.host))


class BehindAnotherContainer(WithPage):
    """The page listens on Docker's address, but the browser asks for the one of the computer at home."""
    def setUp(self):
        super().setUp()
        s = create_server(("127.0.0.1", 0), self.brain, "right", ["10.0.0.0/24", "127.0.0.0/8"], "10.0.0.7:8100")
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.port = s.server_port

    def status(self, host):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", "/", headers={"Host": host})
        return c.getresponse().status

    def test_only_the_address_at_home_is_right(self):
        self.assertEqual(self.status("10.0.0.7:8100"), 200)
        self.assertEqual(self.status(f"127.0.0.1:{self.port}"), 403)


class Compose(unittest.TestCase):
    """What compose-vpn.yaml writes in lastcopy.conf."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.conf = d.name + "/lastcopy.conf"
        shutil.copy(f"{HERE}/lastcopy.conf", self.conf)

    def complete(self, **given):
        with unittest.mock.patch.dict(os.environ, given, clear=True):
            prepare.main("complete", self.conf)
        return read_home(self.conf)

    def test_writes_what_it_was_given(self):
        h = self.complete(**GIVEN)
        self.assertEqual((h.address, h.network, h.vpn, h.torrent_port), ("10.0.0.7", "10.0.0.0/24", "tun0", 50000))

    def test_a_change_in_compose_wins(self):
        self.complete(**GIVEN)
        h = self.complete(**{**GIVEN, "HOME_ADDRESS": "10.0.0.9/24"})
        self.assertEqual((h.address, h.vpn), ("10.0.0.9", "tun0"))

    def test_the_vpn_stays_when_compose_no_longer_has_it(self):
        """Then start.sh finds the way out open and refuses to start: never without the VPN by mistake."""
        self.complete(**GIVEN)
        self.assertEqual(self.complete().vpn, "tun0")

    def test_an_old_config_without_vpn_receives_it(self):
        with open(self.conf, "w", encoding="utf-8") as f:
            f.write("[home]\naddress = 10.0.0.7\nport = 8100\nnetwork = 10.0.0.0/24\ndisk = /srv/storage\ntorrent_port = 51414\n\n[space]\nvpn = no\n")
        self.assertEqual(self.complete(**GIVEN).vpn, "tun0")
        with open(self.conf, encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("[space]\nvpn = no\n"))

    def test_without_the_address_at_home_it_says_so(self):
        """From inside the VPN the only address to be found is the one of the VPN."""
        with unittest.mock.patch.object(prepare, "find_network", lambda: self.fail("it must not look for it")):
            with self.assertRaisesRegex(ConfigError, "HOME_ADDRESS"):
                self.complete(VPN_INTERFACE="tun0")

    def test_impossible_addresses(self):
        for wrong in ("10.0.0.7", "home/24", "10.0.0.7/99", "fd00::1/64", "/24"):
            with self.subTest(wrong), self.assertRaisesRegex(ConfigError, "HOME_ADDRESS"):
                self.complete(**{**GIVEN, "HOME_ADDRESS": wrong})

    def test_the_two_files_differ_only_in_the_network(self):
        """The one with the VPN must not lose a protection added to the other."""
        def service(name):
            lines = text_of(name).split("\n  lastcopy:\n")[1].splitlines()
            return {re.sub(r"\s+#.*", "", x).strip() for x in lines if x.strip() and not x.strip().startswith("#")}
        plain, vpn = service("compose.yaml"), service("compose-vpn.yaml")
        self.assertEqual(plain - vpn, {"network_mode: host"})
        self.assertLessEqual({"network_mode: service:vpn", "VPN_INTERFACE: tun0"}, vpn - plain)


class WayOut(unittest.TestCase):
    DEFAULT, CARD = ("route", "show", "default"), ("addr", "show", "dev", "eth0")
    ROUTES = {DEFAULT: [{"dev": "tun0", "gateway": "10.2.0.1"}, {"dev": "eth0", "gateway": "172.18.0.1"}],
              CARD: [{"ifname": "eth0", "addr_info": [{"local": "172.18.0.2", "prefixlen": 16}]}]}

    def side(self, routes):
        with unittest.mock.patch.object(prepare, "ip", lambda *a: routes[a]):
            return prepare.docker_side("tun0")

    def test_the_page_listens_on_dockers_side_never_on_the_vpn(self):
        self.assertEqual(self.side(self.ROUTES), ("eth0", "172.18.0.2/16"))

    def test_without_dockers_side_it_stops(self):
        for routes in ({self.DEFAULT: []}, {self.DEFAULT: [{"dev": "tun0"}]}, {**self.ROUTES, self.CARD: [{"addr_info": []}]}):
            with self.subTest(routes), self.assertRaises(ConfigError):
                self.side(routes)

    def test_the_packet_leaves_from_dockers_side(self):
        """From the VPN's side it would get out, and prove nothing."""
        for error, expected in ((PermissionError(), True), (None, False)):
            with self.subTest(expected), unittest.mock.patch.object(prepare.socket, "socket") as fake:
                s = fake.return_value.__enter__.return_value
                s.sendto.side_effect = error
                self.assertEqual(prepare.is_blocked("172.18.0.2"), expected)
                s.bind.assert_called_once_with(("172.18.0.2", 0))

    def test_ipv6_must_be_closed_too(self):
        lines = {"public": "fd000000000000000000000000000002 02 40 00 80 eth0", "link": "fe800000000000000000000000000002 02 40 20 80 eth0",
                 "vpn": "fd000000000000000000000000000009 03 40 00 80 tun0"}
        for cards, error, expected in ((("public",), PermissionError(), True), (("public",), None, False), (("link", "vpn"), None, True),
                                       (("vpn", "public"), None, False), (("public",), OSError(prepare.errno.ENETUNREACH, ""), True), ((), None, True)):
            with self.subTest(cards=cards, error=error), tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(prepare.socket, "socket") as fake:
                with open(f"{d}/table", "w", encoding="ascii") as f:
                    f.write("".join(lines[c] + "\n" for c in cards))
                fake.return_value.__enter__.return_value.sendto.side_effect = error
                self.assertEqual(prepare.is_blocked_6("tun0", f"{d}/table"), expected)
        self.assertTrue(prepare.is_blocked_6("tun0", "/nowhere/if_inet6"))


if __name__ == "__main__":
    unittest.main()
