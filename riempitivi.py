"""Libera il disco dai riempitivi dei torrent ibridi: file di soli zeri in .pad, che SciOp non conta nella dimensione.
fallocate -d toglie solo i blocchi già a zero: chi legge il file trova gli stessi byte."""
import os
import subprocess
import sys

BLOCCO = 4096


def libera(cartella):
    liberati = 0
    for dove, _, nomi in os.walk(cartella):
        if os.path.basename(dove) != ".pad":
            continue
        for nome in nomi:
            f = os.path.join(dove, nome)
            prima = os.lstat(f).st_blocks * 512
            if prima > 2 * BLOCCO:  # sotto resta solo la coda, che non si può togliere
                subprocess.run(["fallocate", "-d", f], check=True)
                liberati += prima - os.lstat(f).st_blocks * 512
    return liberati


if __name__ == "__main__":
    print(f"liberati {libera(sys.argv[1]) / 1e6:.1f} MB")
