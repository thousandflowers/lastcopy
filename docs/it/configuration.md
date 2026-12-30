# Configurazione e copie

Torna al [README](../../README.it.md).

## Configurazione

Quasi tutto si cambia dalla pagina: spazio, velocità, orari, regole, nomi e fonti. I valori salvati lì hanno la precedenza su `/etc/lastcopy/lastcopy.conf`, che contiene quelli di partenza e viene riletto ogni 5 minuti. Fa eccezione `[home]`: dopo una modifica rilancia `install.sh`.

I nomi nel file:

| Sezione | Cosa contiene |
|---|---|
| `[collections]` | `approved`: le fonti accese in partenza. `blocked`: quelle vietate, sempre spente. `updates`: `yes` rinnova una volta al giorno, da GitHub, le fonti consigliate, le parole degli argomenti e le citazioni. Si cambiano solo dal file |
| `[space]`, in GB | `max_total`: il massimo che Lastcopy può usare. `max_per_torrent`: l'archivio più grande. `min_free`: lo spazio da lasciare sempre libero |
| `[schedule]` | `upload_day`, `upload_night`: invio di giorno e di notte, in KB/s. `night_from`, `night_to`: quando inizia e finisce la notte. `max_peers`: quante persone collegate al massimo |
| `[mode]` | `mode`: `propose` chiede prima, `automatic` fa da solo. `paused`: `yes` ferma tutto |
| `[names]` | Come chiamare le fonti sulla pagina |

## Copie dello storico

Ogni notte alle 4:30 lo storico e le scelte vengono copiati nella cartella `lastcopy-backups` del disco. Restano le ultime 7 copie. Per rimetterne una:

```sh
sudo systemctl stop lastcopy
sudo install -m 600 -o lastcopy -g lastcopy /srv/storage/lastcopy-backups/lastcopy-AAAA-MM-GG.db /var/lib/lastcopy/lastcopy.db
sudo systemctl start lastcopy
```

Se il disco è montato altrove, cambia il percorso. Le copie non contengono password né chiavi: quelle stanno in `secrets.conf`, da salvare a parte.
