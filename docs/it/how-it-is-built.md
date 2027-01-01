# Com'è fatto

Torna al [README](../../README.it.md).

<picture><source media="(prefers-color-scheme: dark)" srcset="../../images/it/parts-dark.svg"><img src="../../images/it/parts.svg" alt="Cosa gira dove: Lastcopy e il suo Transmission in casa, siti e tracker da un lato, le altre persone dall'altro"></picture>

Due servizi separati: `lastcopy` decide e mostra la pagina, `lastcopy-download` è un Transmission dedicato che scarica e condivide.

| File | Compito |
|---|---|
| `lastcopy.py` | Avvio e giro ogni 5 minuti |
| `brain.py` | Tutte le decisioni: cosa prendere, tenere e lasciare |
| `engine.py` | Parla con il suo Transmission |
| `apps.py` | Parla con il tuo Transmission o qBittorrent |
| `connection.py` | Quale programma torrent è in uso |
| `transmission.sh` | Aggiunge o toglie il suo Transmission quando lo chiede la pagina, e nient'altro |
| `sciop.py`, `academic.py`, `sites.py` | Leggono i siti |
| `pauses.py` | Quanto lasciare in pace un sito |
| `tracker.py` | Chiede ai tracker quante copie ci sono |
| `contents.py` | Cosa c'è dentro un archivio |
| `sources.py`, `topics.py`, `topics.json` | Catalogo, preferenze e argomenti |
| `lists.py`, `recommended.json` | Le liste che si rinnovano da sole una volta al giorno dal ramo `main`, e le fonti consigliate a tutti |
| `curated.json` | Archivi scelti a mano perché difficili da rifare o da ottenere: dove sono, i loro argomenti e il perché |
| `people.json` | I dataset con persone riconoscibili: come riconoscerli, cosa c'è dentro, chi li ha ritirati se qualcuno l'ha fatto, e la fonte pubblica |
| `citations.json`, `count_citations.py`, `checked.json` | Quante volte sono citati, il programma che li riconta prima di una versione e le pubblicazioni controllate a mano che deve tenere |
| `store.py` | Storico e scelte, in SQLite |
| `web.py`, `state.py` | Server della pagina e dati che mostra |
| `page.*`, `adopt.*` | Le due pagine |
| `languages.json`, `language.js`, `languages.py` | Le traduzioni della pagina e degli avvisi |
| `mine.py`, `mine.js` | Trova gli archivi rari tra i file che hai già |
| `plug.sh`, `lastcopy-disk@.service`, `99-lastcopy.rules` | Montano in sola lettura un disco USB quando lo colleghi |
| `disk.py` | Controlla che il disco stia bene |
| `backup.py` | La copia notturna dello storico |
| `config.py` | Legge e controlla `lastcopy.conf` e `secrets.conf` |
| `account.py` | Il comando `lastcopy-key`, per l'account Academic Torrents |
| `lastcopy-vpn.conf`, `lastcopy-readings.conf` | Il blocco della VPN, usato solo se la imposti |
| `update.sh` | Il comando `lastcopy-update` |
| `prepare.py` | Per `install.sh`: legge `[home]` e prepara servizi e firewall |
| `padding.py` | Recupera lo spazio dei file di soli zeri in alcuni torrent |
| `docker/`, `compose.yaml`, `compose-vpn.yaml` | L'immagine Docker, e come avviarla, anche dietro una VPN |
| `alive.py` | In Docker, dice se la pagina risponde |

`/state.json` contiene tutto quello che mostra la pagina, per i tuoi script. I percorsi ci sono solo con la password. Si può solo leggere, e i suoi campi possono cambiare: il [changelog](../../CHANGELOG.md), in inglese, dice quando.

Per aggiungere un sito si scrive una nuova classe in `sites.py` e la si mette nell'elenco `SITES`. Per cambiare gli argomenti basta modificare `topics.json`.

## Prove

```sh
python3 -m unittest -v
```

Usano dati finti, senza rete esterna.

Per vedere cosa sceglierebbe adesso, senza scaricare niente:

```sh
sudo -u lastcopy python3 -B /opt/lastcopy/lastcopy.py report
```
