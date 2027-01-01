# How it is built

Back to the [README](../README.md).

<picture><source media="(prefers-color-scheme: dark)" srcset="../images/parts-dark.svg"><img src="../images/parts.svg" alt="What runs where: Lastcopy and its Transmission at home, sites and trackers on one side, other people on the other"></picture>

There are two separate services: `lastcopy` decides and shows the page, `lastcopy-download` is a dedicated Transmission that downloads and shares.

| File | Job |
|---|---|
| `lastcopy.py` | Startup, and a round every 5 minutes |
| `brain.py` | Every decision: what to take, keep and let go |
| `engine.py` | Talks to its own Transmission |
| `apps.py` | Talks to your Transmission or qBittorrent |
| `connection.py` | Which torrent program is in use |
| `transmission.sh` | Adds or removes its own Transmission when the page asks, and nothing else |
| `sciop.py`, `academic.py`, `sites.py` | Read the sites |
| `pauses.py` | How long to leave a site alone |
| `tracker.py` | Asks trackers how many copies exist |
| `contents.py` | What is inside an archive |
| `sources.py`, `topics.py`, `topics.json` | Catalogue, preferences and topics |
| `lists.py`, `recommended.json` | The lists that renew themselves once a day from the `main` branch, and the sources recommended to everyone |
| `curated.json` | Archives chosen by hand because they are hard to make or to get again: where they are, their topics, and why |
| `people.json` | Datasets with recognizable people: how to recognize them, what is inside, who withdrew them if somebody did, and the public source |
| `citations.json`, `count_citations.py`, `checked.json` | Times cited, the program that counts them again before a version, and the publications checked by hand that it must keep |
| `store.py` | History and choices, in SQLite |
| `web.py`, `state.py` | The page's server and the data it shows |
| `page.*`, `adopt.*` | The two pages |
| `languages.json`, `language.js`, `languages.py` | The translations of the page and the alerts |
| `mine.py`, `mine.js` | Finds rare archives among the files you already have |
| `plug.sh`, `lastcopy-disk@.service`, `99-lastcopy.rules` | Mount a USB disk read-only when you plug it in |
| `disk.py` | Checks that the disk is healthy |
| `backup.py` | The nightly copy of the history |
| `config.py` | Reads and checks `lastcopy.conf` and `secrets.conf` |
| `account.py` | The `lastcopy-key` command, for the Academic Torrents account |
| `lastcopy-vpn.conf`, `lastcopy-readings.conf` | The VPN block, used only if you set one |
| `update.sh` | The `lastcopy-update` command |
| `prepare.py` | For `install.sh`: reads `[home]` and prepares services and firewall |
| `padding.py` | Recovers the space used by all-zero files in some torrents |
| `docker/`, `compose.yaml`, `compose-vpn.yaml` | The Docker image, and how to start it, also behind a VPN |
| `alive.py` | In Docker, says whether the page answers |

`/state.json` holds everything the page shows, for your own scripts. Paths are there only with the password. It is read-only, and its fields can change: the [changelog](../CHANGELOG.md) says when.

To add a site, write a new class in `sites.py` and add it to the `SITES` list. To change the topics, edit `topics.json`.

## Tests

```sh
python3 -m unittest -v
```

They use fake data and no external network.

To see what it would choose right now, without downloading anything:

```sh
sudo -u lastcopy python3 -B /opt/lastcopy/lastcopy.py report
```
