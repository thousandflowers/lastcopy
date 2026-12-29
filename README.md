# Lastcopy

<picture><source media="(prefers-color-scheme: dark)" srcset="images/header-dark.svg"><img src="images/header.svg" alt="Lastcopy: keeps rare public archives alive, from a disk at home"></picture>

[![tests](https://github.com/thousandflowers/lastcopy/actions/workflows/tests.yml/badge.svg)](https://github.com/thousandflowers/lastcopy/actions/workflows/tests.yml) [Italiano](README.it.md)

Lastcopy keeps public archives alive when they are at risk of disappearing. It looks for torrents with very few complete copies left, downloads them to a disk at home, and shares them for as long as they are needed.

**You need Linux, always on:** a Raspberry Pi, a NAS or a small server, with Debian 13 or [Docker](#with-docker). It does not run on Mac or Windows: from those you only open its page.

It is written in Python, with no libraries to install. You control it from a web page that is only visible on your home network.

The web page is in English, Italian, Chinese and Russian. Terminal messages are in English or Italian. Issues and pull requests in English are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

It does not download anything without your OK, unless you turn on **Run on its own**.

Go straight to: [installation](#installation), [Docker](#with-docker), [updating](#updating), [if something goes wrong](#if-something-goes-wrong).

> **Young project.** It has been running on one Raspberry Pi 3B since 26 December 2026, plus tests in virtual machines and in Docker. It is [written with AI](#made-with-ai). Do not make it the only place where you keep something.

> **Before you start.** Whoever shares a torrent is responsible for it. Lastcopy cannot check licences: turn on only sources with content you have the right to share. The other people taking part see your IP address, as with any torrent, unless you [use a VPN](#using-a-vpn).

<picture><source media="(prefers-color-scheme: dark)" srcset="images/page-dark.png"><img src="images/page.png" alt="The Lastcopy page with 335 archives: what it needs from you, used space, and complete copies of each archive"></picture>

## Why not just seed SciOp?

You can, and it helps: open [SciOp](https://sciop.net), take a torrent and leave it running. Lastcopy does three more things:

1. **It picks what is rare.** It watches the number of complete copies over time and goes where few are left, not where everybody already is.
2. **It leaves when it is no longer needed.** Once an archive is safe, it proposes to let it go, and the space goes to another one.
3. **Many Lastcopys split the work, with no server in the middle.** Each one draws lots by itself, both to choose and to leave: so they do not all take the same archive, and do not all drop it on the same day.

If you want to choose every torrent yourself, a normal torrent program is enough.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/together-dark.svg"><img src="images/together.svg" alt="Six Lastcopys and six archives with one copy left: if all took the same one, five would stay at risk. By drawing lots, four become safer"></picture>

## How it works

<picture><source media="(prefers-color-scheme: dark)" srcset="images/how-dark.svg"><img src="images/how.svg" alt="Five steps: reads, chooses, proposes, cares, lets go"></picture>

1. **Reads.** Every 6 hours it checks how many complete copies each torrent has, for every source you turned on.
2. **Chooses.** A torrent is rare if it has 1 to 3 complete copies. It must stay rare for at least 3 checks over about 24 hours, so a brief dip is not enough.
3. **Proposes.** It shows the proposals that fit in the space you gave it and waits for your OK. With **Run on its own** it decides by itself.
4. **Cares.** It downloads and shares. Every 30 days it reads the files again, to check that they are intact.
5. **Lets go.** After at least 14 days in care, and 7 days in a row with 5 other complete copies, it proposes removing the archive.

These are the starting values. You can change them from the page.

![Six archives are proposed, and nothing is downloaded until you approve](images/approve.gif)

### What it takes first

You choose this on the page, even source by source:

- **Rarest** (the default): torrents with a single copy first. Among these it draws lots, and those with more people waiting come out more often.
- **Most wanted**: more often those with more people waiting, even if they have two or three copies.
- **Smallest first**: to keep as many archives as possible in the space you have.
- **Most useful per GB**: weighs how much space each rescue costs. A 5 GB archive goes ahead of a 60 GB one with the same number of copies.

Each Lastcopy has its own draw, so many Lastcopys save different archives.

### How long it shares

<picture><source media="(prefers-color-scheme: dark)" srcset="images/life-dark.svg"><img src="images/life.svg" alt="The life of one archive, day by day: few copies, your OK, your copy, then five others and it proposes to leave"></picture>

- **While needed** (the default): until the archive is safe, as in step 5.
- **Forever**: it never proposes letting it go.
- **Up to a target**: until it has given back its size a certain number of times. By default it still keeps archives that are rare.

### How it cares

- It is faster at night and slower during the day.
- The first check is one day after the download. Checks run at night, one archive at a time.
- If a file is damaged, it warns you and downloads it again.
- If a download makes no progress for 7 days, it gives up and the space goes to another archive.

### How it lets go

- At least two trackers must confirm the copies, or the only one that answers: a single tracker can inflate the number.
- If none answers, the archive stays.
- It draws lots at each check, so that many Lastcopys do not leave together.
- It usually takes a few days, or a few weeks if there are only just enough copies.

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
- By itself it removes at most one complete archive a day, and never one with fewer than 3 other complete copies. Downloads that never finished can all go together.

It shows torrents with zero complete copies but does not take them: there is nobody to download them from in full.

It leaves out SciOp torrents made only for BitTorrent v2, because Transmission cannot open them. Those that are both v1 and v2 work.

## Sources

Lastcopy reads 7 sites. Each site is divided into **sources**: a source is one collection of torrents, for example "NASA data" or "Chess games, atomic". You turn sources on and off, not whole sites.

| Site | Content |
|---|---|
| [SciOp](https://sciop.net) | Public and scientific data at risk |
| [Academic Torrents](https://academictorrents.com) | Research datasets and courses |
| [LinuxTracker](https://linuxtracker.org) | Free operating systems |
| [Arch Linux](https://archlinux.org/releng/releases/) | Arch Linux releases |
| [Lichess](https://database.lichess.org) | Chess games |
| [OpenFace](https://openface.co) | Artificial intelligence models |
| [Wikimedia](https://meta.wikimedia.org/wiki/Data_dump_torrents) | Old copies of Wikipedia |

As of December 2026 the 7 sites have about 820 sources in all. You can search them by word, topic or site, and turn them on one by one. For SciOp and Academic Torrents you can also paste the link to a collection.

**Only add content you have the right to share.** Lastcopy cannot check this, and whoever shares a torrent is responsible for it.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/sources-dark.png"><img src="images/sources.png" alt="Searching the sources for &quot;climate&quot;, with topic filters"></picture>

## The page

At the top, the title says how many archives are complete and what needs your attention. When Lastcopy's space is full it says so, because no new proposals arrive until there is room. If a rare archive does not fit, it says how much space it needs. If the disk itself is full, it shows the safest archive you keep, and you decide.

Below there are three lists:

- **On the disk:** what you already have, always in view.
- **To approve:** the proposals waiting for your OK.
- **In the queue:** what is downloading or waiting for its turn. It starts closed, and says why it is waiting without opening it.

Each list shows 10 rows, then "Show 10 more". With **Rows per list** you choose from 5 to 100, and the browser remembers it.

Press an archive to see what is inside: how many files, of which kind, and the biggest ones. For an archive you do not have yet, Lastcopy asks the site it comes from. With magnet links the list arrives only after the download starts. There is also a link to its original page and, for the archives you keep, how copies and connected people changed over time.

Further down are the sources, the files you already have, the rules, the space and the activity.

### Languages

The page is available in English, Italian, Chinese and Russian. You choose the language at the top, and each browser remembers its own. Phone alerts have a separate setting, **Language of the alerts**, and start in English. Terminal messages are in Italian if your system is, otherwise in English. Archive names are not translated.

The translations were made with the help of AI: if a sentence sounds wrong, correct it in `languages.json`. To add a language you need one more column in that file, and an entry in `language.js`, in `languages.py` and in the alert setting in `page.html`.

### Files you already have

Maybe the rare archive is already on one of your disks. In **Files you already have**, at the bottom of the page, press Search next to a disk. Lastcopy looks for files and folders that weigh exactly as much as a rare torrent, compares their content, and shows the matches. For each one you choose:

- **Use from here:** nothing is moved and it takes no space, but the disk must stay connected.
- **Copy to Lastcopy:** it copies the archive to its own disk and checks every file. After that you can unplug the disk, or delete the original.

If the disk is connected to your computer, use **Choose a folder**: the browser compares the files there, and sends only the archives you pick. The names of your files never leave the computer.

![A paper with one copy left is found on an old disk, and shared from there](images/disk.gif)

Your files are only read. Before sharing, everything is compared with the torrent, and whatever is not identical is discarded. Only the sources you turned on are searched.

A USB disk plugged into the Raspberry is mounted by itself, read-only, unless something else already uses it. It works with ext4, exFAT, FAT, NTFS, XFS, Btrfs and HFS+. For a Mac disk in APFS, connect it to the Mac and use Choose a folder.

### Adopt an archive

The `/adopt` page asks three questions (what interests you, how much space you have, how you want to help) and suggests up to three archives. People without Lastcopy can open the original site and share the torrent with any program.

![The result of the test: three suggested archives](images/quiz.gif)

## Installation

You need:

- Linux with systemd and `apt`, with `git`, Python 3 and Transmission 4: Debian 13, or a Raspberry Pi OS based on it. Debian 12 has Transmission 3, which does not work: there, use [Docker](#with-docker);
- a disk that is always mounted under `/srv`, `/mnt` or `/media`. Lastcopy expects it at `/srv/storage`, but you can change that. `findmnt /srv/storage` tells you if there is one.

`ufw` is not required. If it is installed, the script adds the rule that lets your home network open the page. It does not turn the firewall on.

It has not been tried on real hardware other than a Raspberry Pi 3B yet: if you try it, [tell me how it went](https://github.com/thousandflowers/lastcopy/issues).

### What it uses

Measured on a Raspberry Pi 3B (1 GB of RAM) while sharing 335 archives, 200 GB in all: 5 big ones and 330 scientific papers.

- **Lastcopy:** about 45 MB of memory, 10 of them in swap, and about 1% of one core out of four.
- **Transmission:** about 100 MB of memory, half of it in swap, and about 4% of one core. While downloading at 2.5 MB/s, with 5 archives, it was 20%.

With this many archives the page takes 2 to 3 seconds to open on that Raspberry Pi.

It cannot take more than this: 240 MB for Transmission and 96 MB for Lastcopy. So you need about 350 MB of free RAM. Both give way to your other programs.

### How to install

On the Raspberry Pi:

```sh
git clone https://github.com/thousandflowers/lastcopy.git
cd lastcopy
sudo sh install.sh
```

The script finds the computer's address and network by itself and writes them to `/etc/lastcopy/lastcopy.conf`. If your disk is somewhere else, or you want to change something, edit the `[home]` section with `sudo nano /etc/lastcopy/lastcopy.conf` and run the script again:

| Setting | What it decides |
|---|---|
| `address`, `port` | Address and port of the page |
| `network` | The network allowed to open it. Also used for the firewall rule |
| `disk` | Where the disk is mounted |
| `torrent_port` | The port other people connect to |
| `vpn`, `vpn_dns`, `readings_vpn_only` | Optional, see [Using a VPN](#using-a-vpn) |

The script creates the `lastcopy` user, asks which torrent program to use, generates the password and starts the services.

**If you already use Transmission:** yours is not touched. Lastcopy starts its own, separate, with its own settings and port. If you do not have it, the script installs the package and blocks its `transmission-daemon` service, which would otherwise start on its own.

To read the page password:

```sh
sudo grep password /etc/lastcopy/secrets.conf
```

Then open the address the script prints at the end. The page asks what you want to save:

- **Whatever is about to disappear:** Lastcopy starts with 22 sources chosen among climate, science, history and public data.
- **Only certain topics:** it uses only the sources about the topics you pick, and adds new ones as they appear. Sources marked as sensitive are never turned on by themselves, and from LinuxTracker it takes at most 40, so as not to overload the site.

![The first screen: whatever is about to disappear, or only certain topics](images/topics.gif)

Choose how much space to give and press **Start**. The first proposals arrive after about a day of checks, and each one waits for your OK.

### Your own torrent program

At the first installation the script asks: **Set it up for me** (the usual choice) or **I'll connect my own app**. With the second one it installs no Transmission, and you connect yours on the page, under **Torrent program**.

- It works with Transmission 4 and qBittorrent 5, or later. The program must be able to write in Lastcopy's folder.
- Lastcopy touches only its own torrents, never yours, and never the settings of your program.
- Lastcopy's VPN and speed limits do not apply there: those of your program do.
- You can change your mind on the page, but only when no archive is in care.
- It is new: tested on Debian 13 with Transmission 4.1 and qBittorrent 5.1, on the same machine as Lastcopy.

To let your program write there, Lastcopy opens its folder to every user of the machine: they can add files, not delete those of others.

### With Docker

For a NAS, or any Linux with Docker. It does not work on Docker Desktop for Mac and Windows, because it needs the network of the host.

1. Download [compose.yaml](compose.yaml) into an empty folder.
2. Open it and write where your disk is, your user (`id` shows the numbers) and your time zone.
3. Start it: `docker compose up -d`
4. Read the address of the page: `docker logs lastcopy`
5. Read the password: `sudo grep password config/secrets.conf`

The settings are in `config/lastcopy.conf`, next to `compose.yaml`. What changes compared with a normal installation:

- **Update:** `docker compose pull && docker compose up -d`. It does not go back by itself if something goes wrong: for that, write the previous version instead of `latest`.
- **Restart:** where this file says `systemctl restart lastcopy`, use `docker restart lastcopy`. Do it also after unplugging and plugging the disk back in.
- **Files you already have:** add a line for each disk to `compose.yaml`, such as `- /path/to/disk:/disks/photos:ro`. `ro` means that it can only be read.
- **Academic Torrents account:** `docker exec -it lastcopy lastcopy-key`
- **VPN:** not supported. If you set one, Lastcopy does not start, rather than share without protection.
- **Firewall:** it is not touched. If you have one, open port 8100 for your home network only.
- **Tried on:** an ARM virtual machine. Not on a real NAS yet.

### First things to check

1. **Space**, at the bottom of the page. By default Lastcopy uses up to 200 GB, always leaves 50 GB free, and takes archives of up to 80 GB each. On a 100 GB disk you could set 40, 20 and 20.
2. **Sources.** Look at which ones are on, turn off those you do not want to share and turn on others: they are all in the same list.

### Updating

```sh
sudo lastcopy-update
```

It downloads the latest version, installs it and checks that it works. If it does not start, it puts the previous one back by itself. Settings, password and archives stay. What changes is listed in [CHANGELOG.md](CHANGELOG.md).

### Optional

- **Academic Torrents account:** `sudo lastcopy-key` asks for your API key, tests it and saves it. The torrents in care then show as hosted by your account.
- **Phone alerts:** in `/etc/lastcopy/secrets.conf`, `ntfy_channel` is the channel to follow in the [ntfy](https://ntfy.sh) app. Alerts are fixed sentences without archive names. You choose their language on the page.

### Being reachable from outside

With the port closed, Lastcopy only shares with the people it contacts. With the port open anyone can connect, and a rare archive gets copied faster. The script opens nothing by itself. To do it:

1. On the Raspberry Pi: `sudo ufw allow 51414 comment 'lastcopy torrent'`
2. On the router: forward port 51414, TCP and UDP, to the Raspberry Pi. IPv6 usually has its own setting.
3. Run the check again: `sudo systemctl restart lastcopy`

If you changed `torrent_port`, use that number.

The page shows the result under **Reachable from outside**. The check runs twice a day through the Transmission project's service, which sees your IP address in order to test the port, or the VPN's address if you use one. You can turn it on and off from the page: it starts on without a VPN, and off with a VPN. If IPv4 stays closed even with the port open, your provider probably uses a shared address (CGNAT). In that case, rely on IPv6.

### Using a VPN

By default Lastcopy uses your home connection. With a WireGuard VPN, torrents only go through it, and **if the VPN drops, nothing gets out**. To stay reachable, pick a provider that gives you an incoming port.

1. Put your provider's file in `/etc/wireguard/wg-vpn.conf`. In the `[Interface]` part, remove the `DNS` line, note its address, and add:

   ```ini
   Table = 7100
   PostUp = systemctl --no-block try-restart lastcopy-download
   ```

   The first line keeps the rest of the Raspberry Pi out of the VPN. The second restarts the torrents when the VPN comes back.
2. Turn it on: `sudo systemctl enable --now wg-quick@wg-vpn`
3. In `/etc/lastcopy/lastcopy.conf`, section `[home]`, set `vpn = wg-vpn`, `vpn_dns =` the address you noted, and `torrent_port =` the port your provider gave you.
4. Open that port on the VPN only: `sudo ufw allow in on wg-vpn to any port PORT`
5. Run `sudo sh install.sh` again. If the block does not work on your system, the script stops and says so.

When the VPN comes back, the torrents restart by themselves in about twenty seconds.

The block covers the torrents. Site readings and alerts go through the VPN when it is up, and through your home connection when it is down. To send them **only** through the VPN, set `readings_vpn_only = yes`: if the VPN drops they stop too, so you will not get the phone alert either. The page stays reachable from home. The `lastcopy-key` command always uses your home connection.

To go back, empty `vpn`, set `readings_vpn_only = no` and run `install.sh` again.

## Configuration

Almost everything can be changed from the page: space, speed, hours, rules, names and sources. Values saved there take priority over `/etc/lastcopy/lastcopy.conf`, which holds the starting ones and is read again every 5 minutes. The exception is `[home]`: after changing it, run `install.sh` again.

The names in the file:

| Section | What it holds |
|---|---|
| `[collections]` | `approved`: the sources that start on. `blocked`: forbidden ones, always off. You can only change those in the file |
| `[space]`, in GB | `max_total`: the most Lastcopy can use. `max_per_torrent`: the biggest archive. `min_free`: space always left free |
| `[schedule]` | `upload_day`, `upload_night`: upload by day and at night, in KB/s. `night_from`, `night_to`: when the night starts and ends. `max_peers`: connected people at most |
| `[mode]` | `mode`: `propose` asks first, `automatic` works by itself. `paused`: `yes` stops everything |
| `[names]` | What to call the sources on the page |

## History backups

Every night at 4:30 the history and your choices are copied to the `lastcopy-backups` folder on the disk. The last 7 copies are kept. To restore one:

```sh
sudo systemctl stop lastcopy
sudo install -m 600 -o lastcopy -g lastcopy /srv/storage/lastcopy-backups/lastcopy-YYYY-MM-DD.db /var/lib/lastcopy/lastcopy.db
sudo systemctl start lastcopy
```

If your disk is mounted elsewhere, change the path. The copies contain no passwords or keys: those are in `secrets.conf`, which you should save separately.

## If something goes wrong

- **The page does not open:** `systemctl status lastcopy`, then `journalctl -u lastcopy -n 30`.
- **"Downloads off":** `systemctl status lastcopy-download`. If you use a VPN, also check `systemctl status wg-quick@wg-vpn`.
- **"The disk is not responding":** `journalctl -u lastcopy -n 30` says why: unplugged, not mounted or read-only. Once the disk is plugged in and mounted again, Lastcopy restarts by itself.
- **"The disk has recorded errors":** save what you need, then check the disk with `fsck` while it is unmounted.
- **The power went out:** you do not need to do anything. The history stays intact, a torrent that Transmission has forgotten is added back, and the last pieces downloaded are read again the day after the download ends.
- **Warnings right after installing:** `systemctl status lastcopy-download` may show that `queue.json` is missing. It is normal on the first start.
- **No proposals:** this is normal on the first day. After that, look at the title: if the space is full, it says so. Otherwise your sources may have no rare archives right now: turn on others.
- **An archive stays at 0%:** the sites may count copies on computers that are off now. You do not need to do anything: Lastcopy keeps trying, and gives up after 7 days without progress. You find it under **Given up**, where you can put it back.
- **Hundreds of archives approved together:** they start one at a time, at least 2 seconds apart, so 330 take about 11 minutes. If a site refuses (error 429), Lastcopy waits as long as it asks, and longer each time. The other sites go on.
- **"open on SciOp" leads nowhere:** you have version 0.7.0. [Update](#updating).

If you report a problem, include the version: `journalctl -u lastcopy | grep "Lastcopy [0-9]" | tail -1`.

## Security

- **No VPN by default.** As with any torrent, the people taking part see your IP address. You can [use a VPN](#using-a-vpn).
- The page only answers your home network. Anyone there can look, but every change asks for the password, and so do the paths of your files and the address of your torrent program.
- The page uses HTTP, not HTTPS: do not expose it to the internet.
- Both services can write only in the `lastcopy` folder on the disk. USB disks that Lastcopy mounts by itself are read-only for everybody.
- Passwords and keys are only in `/etc/lastcopy/secrets.conf`, outside the repository.

## How it is built

<picture><source media="(prefers-color-scheme: dark)" srcset="images/parts-dark.svg"><img src="images/parts.svg" alt="What runs where: Lastcopy and its Transmission at home, sites and trackers on one side, other people on the other"></picture>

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
| `docker/`, `compose.yaml` | The Docker image, and how to start it |

`/state.json` holds everything the page shows, for your own scripts. Paths are there only with the password. It is read-only, and its fields can change: the [changelog](CHANGELOG.md) says when.

To add a site, write a new class in `sites.py` and add it to the `SITES` list. To change the topics, edit `topics.json`.

### Tests

```sh
python3 -m unittest -v
```

They use fake data and no external network.

To see what it would choose right now, without downloading anything:

```sh
sudo -u lastcopy python3 -B /opt/lastcopy/lastcopy.py report
```

## Uninstalling

```sh
sudo sh /opt/lastcopy/uninstall.sh
```

This removes the program, the settings and the history. Downloaded files stay in the `lastcopy` folder on the disk, and the history copies in `lastcopy-backups`. If the script installed the `transmission-daemon` package, it stays, blocked: to use it yourself, `sudo systemctl unmask transmission-daemon`.

## What comes next

The ideas for the next versions are in the [roadmap](ROADMAP.md). If you work with research data, your opinion is the most useful one.

## Made with AI

The code, the tests, the translations and this file were written with Claude, an AI by Anthropic. I decide what it does and how, and I run it at home on my own Raspberry Pi. What was checked is written here: the [tests](#tests), the trials in virtual machines and in Docker, and one Raspberry Pi. No other programmer has reviewed the code yet: if you do, [tell me what you find](https://github.com/thousandflowers/lastcopy/issues).

Lastcopy itself uses no AI: it chooses with fixed rules and a draw, and sends nothing to any AI service.

## License

[GPL-3.0](LICENSE): you can use it, change it and redistribute it. If you distribute a modified version, you must share its code under the same license. The page's font is [Schibsted Grotesk](https://github.com/schibsted/schibsted-grotesk), under the [OFL 1.1](font-license.txt).
