"""Il pezzo che scarica e condivide. È l'unico punto da cambiare quando ci sarà la VPN.

Oggi esiste solo SenzaVPN, che non sa fare nessuna delle due cose.
La versione con la VPN dovrà avere gli stessi metodi.
"""


class MotoreErrore(Exception):
    """Il motore non ha eseguito il comando."""


class SenzaVPN:
    configurato = False

    def pronto(self):
        """True solo se la VPN è su ed è verificata."""
        return False

    def aggiungi(self, scelta):
        raise MotoreErrore("in attesa della VPN")

    def rimuovi(self, hash_):
        """Toglie il torrent e SOLO i file creati da Custode."""
        raise MotoreErrore("in attesa della VPN")

    def stato(self):
        """{hash: {"mancano": byte, "caricati": byte}}"""
        return {}

    def ferma(self, download, tutto):
        """download=True ferma solo i download, tutto=True anche la condivisione."""

    def limiti(self, upload_kbs, peer):
        pass
