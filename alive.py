"""Docker's health check, see docker/Dockerfile: 0 if the page answers. Broken means that nobody answers, or that the page is stuck.
A disk that is missing or a VPN that is off are not faults of the container: the page says those."""
import http.client
import sys

from config import ConfigError, read_home

CONF = "/etc/lastcopy/lastcopy.conf"
LISTEN = "/run/lastcopy-listen"  # the address where the page listens, written by start.sh
WAIT = 20  # seconds, less than the timeout of the health check


def answers(address, host, wait=WAIT):
    """progress.json is short, but goes through the history, the disk and the torrent program: a page stuck on one of them counts as broken."""
    c = http.client.HTTPConnection(*address, timeout=wait)
    try:
        c.request("GET", "/progress.json", headers={"Host": host})
        return c.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        c.close()


def main():
    try:
        home = read_home(CONF)
        with open(LISTEN, encoding="utf-8") as f:
            address = f.read().strip()
    except (ConfigError, OSError) as e:
        sys.exit(f"Lastcopy: {e}")
    sys.exit(0 if answers((address, home.port), f"{home.address}:{home.port}") else "Lastcopy: the page does not answer")


if __name__ == "__main__":
    main()
