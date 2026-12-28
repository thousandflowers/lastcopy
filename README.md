# Custode

[Italiano](README.it.md)

Custode ("caretaker" in Italian) keeps public archives alive when they are at risk of disappearing. It looks for torrents with very few complete copies left, downloads them to a disk at home, and shares them for as long as they are needed.

It runs on a Raspberry Pi 3B, in Python, with no libraries to install. You control it from a web page that is only visible on your home network.

The web page is in English, Italian, Chinese and Russian. Terminal messages are in English or Italian. The code and the names in the settings file are in Italian: this file explains the ones you need. Issues and pull requests in English are welcome.

It does not download anything without your OK. While it shares, the other people taking part see your IP address, as with any torrent, unless you [use a VPN](#using-a-vpn).

![The Custode page: used space, archives in care, and complete copies of each one](immagini/en/pagina.png)

## How it works

1. **Reads.** Every 6 hours it checks how many complete copies each torrent has, for every source you turned on.
2. **Chooses.** A torrent is rare if it has 1 to 3 complete copies. It must stay rare for at least 3 checks over about 24 hours, so a brief dip is not enough.
3. **Proposes.** It shows the proposals that fit in the space you gave it and waits for your OK. In automatic mode it decides by itself.
4. **Cares.** It downloads and shares, faster at night and slower during the day. One day after the download, and then every 30 days, it reads each archive again, one at a time and at night: if a file is damaged, it warns you and downloads it again.
5. **Lets go.** It proposes removing an archive only when it is safe: after at least 14 days in care, and with at least 5 other complete copies for 7 days in a row. The number must be confirmed by at least two trackers, or by the only one that answers, because a single tracker can inflate it. If none answers, the archive stays. It then draws lots at each check to see whether it is its turn, so as not to leave together with other Custodes: usually a few days, or a few weeks if there are only just enough copies.

These are the starting values. You can change them from the page.

### What it takes first

You choose this on the page, even source by source:

- **Rarest** (the default): torrents with a single copy first. Among these it draws lots, and those with more people waiting come out more often.
- **Most wanted**: more often those with more people waiting, even if they have two or three copies.
- **Most archives**: smallest first.
- **Most useful per GB**: weighs how much space each rescue costs. A 5 GB archive goes ahead of a 60 GB one with the same number of copies.

Each Custode has its own draw, so many Custodes save different archives.

### How long it shares

- **While needed** (the default): until the archive is safe, as in step 5.
- **Forever**: it never proposes letting it go.
- **Up to a target**: until it has given back its size a certain number of times. By default it still keeps archives that are rare.

### When it alerts you

The page always shows the current state. You get a phone alert if:

- there is a proposal or a choice to look at;
- the disk does not respond, has recorded errors or is almost full;
- some files are damaged;
- downloading has stopped, SciOp has not answered for a day, or the history has not been backed up for three days.

### What it does not do

- It takes nothing from sources that are off or forbidden.
- It never goes below the space you want to keep free (50 GB by default). If space runs out, it stops downloading.
- It does not work on an unhealthy disk: if it is unplugged or read-only it stops everything, and if the system has recorded errors it warns you.
- It does not download if its data about copies is old.
- By itself it removes at most one archive a day, and never a complete one if fewer than 3 other complete copies exist.

It shows torrents with zero complete copies but does not take them: there is nobody to download them from in full.

## Sources

| Site | Content |
|---|---|
| [SciOp](https://sciop.net) | Public and scientific data at risk |
| [Academic Torrents](https://academictorrents.com) | Research datasets and courses |
| [LinuxTracker](https://linuxtracker.org) | Free operating systems |
| [Arch Linux](https://archlinux.org/releng/releases/) | Arch Linux releases |
| [Lichess](https://database.lichess.org) | Chess games |
| [OpenFace](https://openface.co) | Artificial intelligence models |
| [Wikimedia](https://meta.wikimedia.org/wiki/Data_dump_torrents) | Old copies of Wikipedia |

As of December 2026 there are 820 sources. You can search them by word, topic or site, and turn them on one by one. For SciOp and Academic Torrents you can also paste the link to a collection.

**Only add content you have the right to share.** Custode cannot check this, and whoever shares a torrent is responsible for it.

![Searching the sources for "climate", with topic filters](immagini/en/fonti.png)

### Languages

The page is available in Italian, English, Chinese and Russian. You choose the language at the top, and each browser remembers its own. Phone alerts have a separate setting, **Language of the alerts**, and start in Italian. Terminal messages are in Italian if your system is, otherwise in English. Archive names are not translated.

The English, Chinese and Russian translations were made with the help of AI: if a sentence sounds wrong, correct it in `lingue.json`. To add a language you need one more column in that file, and an entry in `lingua.js`, in `lingue.py` and in the alert setting in `pagina.html`.

### Adopt an archive

The `/adotta` page asks three questions (what interests you, how much space you have, how you want to help) and suggests up to three archives. People without Custode can open the original site and share the torrent with any program.

![The result of the test: three suggested archives](immagini/en/adotta.png)

## Installation

You need:

- Linux with systemd and `apt`, for example Raspberry Pi OS or Debian, with `git` and Python 3;
- a disk that is always mounted under `/srv`, `/mnt` or `/media`. Custode expects it at `/srv/storage`, but you can change that. `findmnt /srv/storage` tells you if there is one.

`ufw` is not required. If it is installed, the script adds the rule that lets your home network open the page. It does not turn the firewall on.

Tested on one Raspberry Pi 3B, running since 26 December 2026, and on virtual machines with Debian 13. It has not been tried on other hardware yet: if you try it, [tell me how it went](https://github.com/thousandflowers/custode/issues).

### What it uses

Measured on a Raspberry Pi 3B (1 GB of RAM) with 5 archives, one of them downloading at 2.5 MB/s:

- **Custode:** 15 MB of RAM, less than 1% of one core.
- **Transmission:** about 110 MB of RAM, on average 14% of one core out of four, 20% while downloading.

With 20 archives being shared, tested in a virtual machine, Transmission's RAM grew by about 20 MB compared with no archives. Speed and connected people matter more than the number of archives.

It cannot take more than this: 240 MB for Transmission and 96 MB for Custode. So you need about 350 MB of free RAM. Both give way to your other programs.

### How to install

On the Raspberry Pi:

```sh
git clone https://github.com/thousandflowers/custode.git
cd custode
sudo sh installa.sh
```

The script finds the computer's address and network by itself and writes them to `/etc/custode/custode.conf`. If your disk is somewhere else, or you want to change something, edit the `[casa]` (home) section with `sudo nano /etc/custode/custode.conf` and run the script again:

| Setting | What it decides |
|---|---|
| `indirizzo`, `porta` | Address and port of the page |
| `rete` | The network allowed to open it. Also used for the firewall rule |
| `disco` | Where the disk is mounted |
| `porta_torrent` | The port other people connect to |
| `vpn`, `vpn_dns`, `letture_solo_vpn` | Optional, see [Using a VPN](#using-a-vpn) |

The script creates the `custode` user, installs Transmission if it is missing, generates the password and starts the services.

**If you already use Transmission:** the script blocks the system's `transmission-daemon` service, because Custode uses its own. Yours keeps running until the next reboot, then does not start again. To get it back: `sudo systemctl unmask transmission-daemon`. Docker versions are not touched.

To read the page password:

```sh
sudo grep password /etc/custode/segreti.conf
```

Then open the address the script prints at the end. The first proposals arrive after about a day of checks, and each one waits for your OK.

### First things to check

1. **Space**, at the bottom of the page. By default Custode uses up to 200 GB, always leaves 50 GB free, and takes archives of up to 80 GB each. On a 100 GB disk you could set 40, 20 and 20.
2. **Sources.** 22 are already on, chosen among climate, science, history and public data. Turn off the ones you do not want to share and turn on others: they are all in the same list.

### Updating

```sh
sudo custode-aggiorna
```

It downloads the latest version, installs it and checks that it works. If it does not start, it puts the previous one back by itself. Settings, password and archives stay. What changes is listed in [CHANGELOG.md](CHANGELOG.md) (in Italian).

### Optional

- **Academic Torrents account:** `sudo custode-chiave` asks for your API key, tests it and saves it. The torrents in care then show as hosted by your account.
- **Phone alerts:** in `/etc/custode/segreti.conf`, `canale_ntfy` is the channel to follow in the [ntfy](https://ntfy.sh) app. Alerts are fixed sentences without archive names. You choose their language on the page.

### Being reachable from outside

With the port closed, Custode only shares with the people it contacts. With the port open anyone can connect, and a rare archive gets copied faster. The script opens nothing by itself. To do it:

1. On the Raspberry Pi: `sudo ufw allow 51414 comment 'custode torrent'`
2. On the router: forward port 51414, TCP and UDP, to the Raspberry Pi. IPv6 usually has its own setting.
3. Run the check again: `sudo systemctl restart custode`

If you changed `porta_torrent`, use that number.

The page shows the result under **Reachable from outside**. The check runs twice a day through the Transmission project's service, which sees your IP address in order to test the port, or the VPN's address if you use one. You can turn it on and off from the page: it starts on without a VPN, and off with a VPN. If IPv4 stays closed even with the port open, your provider probably uses a shared address (CGNAT). In that case, rely on IPv6.

### Using a VPN

By default Custode uses your home connection. With a WireGuard VPN, torrents only go through it, and **if the VPN drops, nothing gets out**. To stay reachable, pick a provider that gives you an incoming port.

1. Put your provider's file in `/etc/wireguard/wg-vpn.conf`. In the `[Interface]` part, remove the `DNS` line, note its address, and add:

   ```ini
   Table = 7100
   PostUp = systemctl --no-block try-restart custode-scarica
   ```

   The first line keeps the rest of the Raspberry Pi out of the VPN. The second restarts the torrents when the VPN comes back.
2. Turn it on: `sudo systemctl enable --now wg-quick@wg-vpn`
3. In `/etc/custode/custode.conf`, section `[casa]`, set `vpn = wg-vpn`, `vpn_dns =` the address you noted, and `porta_torrent =` the port your provider gave you.
4. Open that port on the VPN only: `sudo ufw allow in on wg-vpn to any port PORT`
5. Run `sudo sh installa.sh` again. If the block does not work on your system, the script stops and says so.

When the VPN comes back, the torrents restart by themselves in about twenty seconds.

The block covers the torrents. Site readings and alerts go through the VPN when it is up, and through your home connection when it is down. To send them **only** through the VPN, set `letture_solo_vpn = si`: if the VPN drops they stop too, so you will not get the phone alert either. The page stays reachable from home. The `custode-chiave` command always uses your home connection.

To go back, empty `vpn`, set `letture_solo_vpn = no` and run `installa.sh` again.

## Configuration

Almost everything can be changed from the page: space, speed, hours, rules, names and sources. Values saved there take priority over `/etc/custode/custode.conf`, which holds the starting ones and is read again every 5 minutes. The exception is `[casa]`: after changing it, run `installa.sh` again.

The names in the file:

| Section | What it holds |
|---|---|
| `[raccolte]` (collections) | `approvate`: the sources that start on. `vietate`: forbidden ones, always off. You can only change those in the file |
| `[spazio]` (space), in GB | `massimo_totale`: the most Custode can use. `massimo_per_torrent`: the biggest archive. `liberi_minimi`: space always left free |
| `[orari]` (hours) | `upload_giorno`, `upload_notte`: upload by day and at night, in KB/s. `notte_da`, `notte_a`: when the night starts and ends. `peer_massimi`: connected people at most |
| `[modo]` (mode) | `modalita`: `proponi` asks first, `automatico` works by itself. `pausa`: `si` stops everything |
| `[nomi]` (names) | What to call the sources on the page |

## History backups

Every night at 4:30 the history and your choices are copied to the `custode-copie` folder on the disk. The last 7 copies are kept. To restore one:

```sh
sudo systemctl stop custode
sudo install -m 600 -o custode -g custode /srv/storage/custode-copie/custode-YYYY-MM-DD.db /var/lib/custode/custode.db
sudo systemctl start custode
```

If your disk is mounted elsewhere, change the path. The copies contain no passwords or keys: those are in `segreti.conf`, which you should save separately.

## If something goes wrong

- **The page does not open:** `systemctl status custode`, then `journalctl -u custode -n 30`.
- **"Downloads off":** `systemctl status custode-scarica`. If you use a VPN, also check `systemctl status wg-quick@wg-vpn`.
- **"The disk is not responding":** `journalctl -u custode -n 30` says why: unplugged, not mounted or read-only. Once the disk is plugged in and mounted again, Custode restarts by itself.
- **"The disk has recorded errors":** save what you need, then check the disk with `fsck` while it is unmounted.
- **The power went out:** you do not need to do anything. The history stays intact, a torrent that Transmission has forgotten is added back, and the last pieces downloaded are read again the day after the download ends.
- **Warnings right after installing:** `systemctl status custode-scarica` may show that `queue.json` is missing. It is normal on the first start.
- **No proposals:** this is normal on the first day. After that, check whether your sources have rare archives and whether there is space.

If you report a problem, include the version: `journalctl -u custode | grep "Custode [0-9]" | tail -1`.

## Security

- **No VPN by default.** As with any torrent, the people taking part see your IP address. You can [use a VPN](#using-a-vpn).
- The page only answers your home network. Anyone there can look, but every change asks for the password.
- The page uses HTTP, not HTTPS: do not expose it to the internet.
- The service that decides can only read the disk. The one that downloads only writes to the `custode` folder on the disk.
- Passwords and keys are only in `/etc/custode/segreti.conf`, outside the repository.

## How it is built

There are two separate services: `custode` decides and shows the page, `custode-scarica` is a dedicated Transmission that downloads and shares.

| File | Job |
|---|---|
| `custode.py` | Startup, and a round every 5 minutes |
| `cervello.py` | Every decision: what to take, keep and let go |
| `motore.py` | Talks to Transmission |
| `sciop.py`, `academic.py`, `siti.py` | Read the sites |
| `tracker.py` | Asks trackers how many copies exist |
| `fonti.py`, `argomenti.py`, `argomenti.json` | Catalogue, preferences and topics |
| `archivio.py` | History and choices, in SQLite |
| `web.py`, `stato.py` | The page's server and the data it shows |
| `pagina.*`, `adotta.*` | The two pages |
| `lingue.json`, `lingua.js`, `lingue.py` | The translations of the page and the alerts |
| `disco.py` | Checks that the disk is healthy |
| `copia.py` | The nightly copy of the history |
| `config.py` | Reads and checks `custode.conf` and `segreti.conf` |
| `chiave.py` | The `custode-chiave` command, for the Academic Torrents account |
| `custode-vpn.conf`, `custode-letture.conf` | The VPN block, used only if you set one |
| `aggiorna.sh` | The `custode-aggiorna` command |
| `prepara.py` | For `installa.sh`: reads `[casa]` and prepares services and firewall |
| `riempitivi.py` | Recovers the space used by all-zero files in some torrents |

To add a site, write a new class in `siti.py` and add it to the `SITI` list. To change the topics, edit `argomenti.json`.

### Tests

```sh
python3 -m unittest -v
```

They use fake data and no external network.

To see what it would choose right now, without downloading anything:

```sh
sudo -u custode python3 -B /opt/custode/custode.py rapporto
```

## Uninstalling

```sh
sudo sh /opt/custode/disinstalla.sh
```

This removes the program, the settings and the history. Downloaded files stay in the `custode` folder on the disk, and the history copies in `custode-copie`. The `transmission-daemon` package stays installed and blocked: if you use it yourself, `sudo systemctl unmask transmission-daemon`.

## License

[GPL-3.0](LICENSE): you can use it, change it and redistribute it. If you distribute a modified version, you must share its code under the same license. The page's font is [Schibsted Grotesk](https://github.com/schibsted/schibsted-grotesk), under the [OFL 1.1](carattere-licenza.txt).
