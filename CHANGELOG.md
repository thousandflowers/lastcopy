# Changelog

Versions are the tags of this repository. This file mostly lists what changes in behaviour: rules, starting values, and what to do when you update.

## Unreleased

- **Fixed: a wrong hash from SciOp could lead out of Lastcopy's folder.** If SciOp had been broken into, cancelling the upload of your own files could delete another folder on the disk, above all with Docker. Now an entry whose hash is not a real one is left out.
- **Fixed: one `.torrent` file made on purpose could stop the others.** Lists nested without end are now a bad file like any other: it is tried again after an hour, and the queue goes on.

## 0.9.3

- **The page is faster with many archives.** In 0.9.2 it took about twice as long to prepare, and on a Raspberry Pi 3 with hundreds of archives `lastcopy-update` gave up waiting and put the version before back. Now it takes less than in 0.9.1.
- `lastcopy-update` waits for the page up to 20 seconds instead of 5.

## 0.9.2

- **Whoever wants to download finds a place.** With many archives, all the connections were taken by people who already had everything and by calls nobody answered, so others were turned away. Lastcopy's own Transmission no longer calls those who already have everything (peer exchange, PEX, is off: people are still found through trackers and DHT), and the starting limit of connected people goes from 100 to 400. If `lastcopy.conf` still says 100, it counts as 400. To have fewer, choose the number on the page.
- **Common Voice is always left out**, in every version and from every source. What you already keep stays.
- **Five datasets with recognizable people are never proposed, but you can choose them:** MS-Celeb-1M, VGGFace2, Illinois DOC labeled faces, Duke MTMC and 80 Million Tiny Images. The first time, the page says what is inside, who withdrew it if somebody did, and where it is written.
- **An archive let go can come back.** If it becomes rare again (1 to 3 copies for about a day), it is proposed again, or taken with **Run on its own**. Before, once let go it was never proposed again. It comes back only with fewer copies than when it left, so it does not come and go. What you removed or refused yourself stays out. Archives that an earlier version let go by itself, without asking you, stay out too: press Put back to have them considered again.
- **qBittorrent 5.4**: its new limit on the number of seeds does not stop Lastcopy's archives.

## 0.9.1

- **Sources that are off are left alone.** LinuxTracker, Lichess and OpenFace are read only if one of their sources is on. While they are off, Lastcopy reads at most one page of LinuxTracker and one of Lichess, the first time, to know the names. The first start no longer opens the 1,300 `.torrent` files of Lichess: only those of the variants you turn on.
- **Far fewer requests when they are on.** The pages of LinuxTracker are read once a week, and the copies are asked from the trackers, as for the other sites. The catalog of OpenFace is downloaded once a week instead of twice, and the page of Lichess is read once a week instead of ten times.
- **The copies of LinuxTracker can go down.** Its pages add up what many trackers see, so the same people could count more than once. Now the highest number among the trackers counts. Some torrents can become rare for this reason.
- The sources of these three sites that you never turned on stay "Not counted yet".

## 0.9.0

- **A VPN in Docker.** `compose-vpn.yaml` puts Lastcopy behind Gluetun: if the VPN drops, nothing gets out. At each start Lastcopy checks that it cannot get out without the VPN, otherwise it does not start. See [Network and VPN](docs/network.md#with-a-vpn-in-docker).
- **Docker says whether Lastcopy is well.** `docker ps` shows `healthy` when the page answers, and `docker compose up -d --wait` ends with an error when it does not.
- **Search and filters in your own archives**, when they are more than 10: to let go, in the queue, with problems. A filter with nothing inside does not appear.
- Fixed: in Russian, on medium screens, some words on the page overlapped.

## 0.8.0

- **Gentler with the sites.** The `.torrent` files are asked one at a time, at least 2 seconds apart for each site. After a refusal (error 429) only that site is left alone, for as long as it asks, and longer each time.
- **One site down does not stop the others.** Each list has its own age. An archive is let go only when its own site has recent numbers. Before, with SciOp down for about 13 hours, everything stopped.
- **The page no longer waits** while archives are being added.
- **The page no longer stops answering.** Two requests reading the history at the same moment could wait for each other forever, until a restart.
- **The first start has three steps**: what to save (the most precious, your topics, or sources one by one), what comes first when space is short, then how much space and who decides. "Always ask me" is already chosen. The largest archive follows the space: 10, 50 or 80 GB, and 15 with "As many archives as possible". After Start the disk bar stays on the page.
- **Each proposal says why**: chosen by hand, cited by other studies, people waiting, or last copy.
- **One handle on the disk bar.** On the left what is taken: other files, your archives, the proposed ones. On the right what stays free. Solid orange is what is already downloaded, orange stripes are the next to download, and pointing at a block shows its name above it. The space always free is now only in the settings, with the same value as before. While you drag, the top of the page stays still.
- "Archives have more copies" counts only the copies of other people. The number may go down after the update.
- **Safer decisions**, after a review of the code before the announcement:
  - A size corrected on a Wikimedia page no longer deletes complete archives.
  - If a site serves another torrent under the same name, it is refused before touching the good files.
  - A yes to letting an archive go is asked again if, while waiting, it became rare.
  - With the disk faulty, nothing is let go or removed.
  - Your own files are checked again when their disk comes back, before being shared.
  - A clock that jumps ahead no longer stops the readings.
  - Files that disappear, for example because the disk was unplugged just after a download, are noticed and downloaded again. Before, the archive could still look complete.
  - A check just started is no longer taken as finished if you click on the page in that moment.
  - After the disk is plugged in again, Lastcopy really restarts by itself. Before, it kept looking at the old one until you restarted it.
  - Archives let go no longer leave an empty folder behind.
- **Safer installation.** It gets to the end without the disk, an interrupted first run no longer leaves a broken password file, and root no longer follows links left in Transmission's folder.
- **"Approve all" works with thousands of archives.** They are sent in groups. If one fails, the page says how many are missing.
- **The page says which list was not read.** The others go on, and nothing is let go from the missing one. After a refusal without a time (error 429) the site is really left alone.
- Only complete archives leave one a day. Downloads that never finished are given up together, and the days without internet no longer count.
- **Paths need the password.** `/mine.json` answers 401 without it, and `/state.json` leaves out the paths of your files, and the address, user and folder of your torrent program. Press Show on the page to see them. New fields: `locked`, and `link` is `true` instead of the path.
- **Your own torrent program (experimental).** Transmission is now optional: you can connect your own Transmission 4 or qBittorrent 5 from the page. Lastcopy touches only its own torrents. Existing installations stay as they are.
- **New order: useful to research.** Under "What it takes first" you can ask for the data that other research cites most. The numbers come from OpenAlex, are inside Lastcopy: your computer does not ask OpenAlex. Known for 177 datasets of Academic Torrents; the others follow, rarest first.
- **A mix, for new installations.** One archive chosen by hand because it is hard to make again, one useful to research and one of the rarest, in turn. Each installation draws its own archives, so different people save different ones. The others keep the order they had. The archives chosen by hand say why, who chose them, and link the study if there is one. Anyone can suggest one with a form on GitHub. When the topics change, what you turned on or off by hand stays.
- **The disk bar also shows the other files**: what is on the disk and Lastcopy did not put there.
- **Archives that nobody could find.** With an Academic Torrents account connected, Lastcopy added it to each archive, and after that the archive was no longer announced to the trackers. It looked fine, but almost nobody could find it on your computer. Now it is announced at once, and those left silent are announced within minutes of the update.
- **Lists renew themselves.** Once a day Lastcopy reads newer lists from its GitHub page: recommended sources, words of the topics and times cited. You do not need a new version for that. They only change what is proposed and in which order: nothing is downloaded without your OK, unless you chose automatic. To turn this off, write `updates = no` under `[collections]` in `lastcopy.conf`.
- New recommended source, on for everyone who did not choose topics: `joes-recommended-mirror-list` of Academic Torrents. You can turn it off on the page.

## 0.7.2

- Fixed: since 0.7.0, "open on SciOp" and "open on Academic Torrents" led nowhere for the archives you keep.
- The title counts the archives that are complete, instead of showing only the one that is late. When the space is full it says so, also while something is still arriving.
- The closed queue says why it is waiting.
- Names from Academic Torrents no longer show codes such as `&#039;`. Those you already have are corrected at the next check of the sources.
- In `/state.json` the address of an archive is now `page`. `link` is only the path of your own files.

## 0.7.1

- **Shorter lists on the page.** What is already downloaded is always in view. What is downloading or waiting is in the queue, which starts closed. Each list shows 10 rows, then "Show more". You choose how many, from 5 to 100: the browser remembers it.
- Archives that need an answer from you come first.
- Small archives show their size in MB instead of "0 GB".

## 0.7.0

- **Files you already have.** One of your disks may already hold a rare archive. Press Search next to a disk, and Lastcopy finds the archives that are identical to a rare torrent, also if you renamed the files. Then you choose: share them from where they are, or copy them to Lastcopy's disk. Your files are only read: never moved, changed or deleted.
- **Also from your computer.** Choose a folder on a disk connected to the computer: the browser compares it there, without sending the names of your files, and sends only the archives you pick.
- **A USB disk is ready by itself.** When you plug one in and nothing else uses it, it is mounted read-only under `/media`. With Docker you add a line to `compose.yaml` instead.
- If a disk is unplugged, sharing stops, and starts again when it is back. If a file changes, Lastcopy stops sharing that archive after the next check, and never downloads over it.
- The service that shows the page can now write in the `lastcopy` folder of the disk, to receive copies. Before, it could only read.
- The OpenFace list is read in its compact form: 13 MB instead of 140, with the same torrents.

## 0.6.1

- Fixed: a SciOp archive made only for BitTorrent v2 could be proposed, but Transmission cannot open it. Now it is left out. Torrents that are both v1 and v2 work as before.
- Fixed: on Debian 12 the installation seemed fine, but nothing could download, because its Transmission is too old. Now the script says so and stops before changing anything. Debian 13 or Docker is needed.

## 0.6.0

- **A first screen that asks one thing.** Whatever is about to disappear, or only certain topics. Then the space, and Start. Before, a new installation looked empty for a day.
- **What changed since you keep them.** Three boxes at the top: the archive that recovered most, how many have more copies than when you took them, and how much you gave to others.
- **What is inside.** Open an archive to see how many files it has, of which kind, and the biggest ones. Also before you approve it.
- **When the space is full.** Lastcopy says which rare archive does not fit, and offers the space it needs. If the disk has no room, it shows the safest archive you keep. Nothing changes until you confirm.
- On a phone, the list of sources is folded into one row: the page is much shorter.
- On a phone, menus and switches are easier to press, and the iPhone no longer zooms in when you touch a field.
- One word for each thing: an archive is what you keep, a source is where it comes from.
- Chosen topics also turn on the sources that arrive later. Sensitive sources are never turned on this way, and at most 40 from LinuxTracker.
- Fixed: a few SciOp sources appeared in the list but could not be turned on.
- LinuxTracker is read more slowly, to weigh less on the site.

## 0.5.0

- **Docker.** An image for NAS and other Linux systems, with a `compose.yaml` ready to edit. The VPN is not supported there.
- **Your own Transmission is no longer blocked.** If `transmission-daemon` was already installed, the script does not touch it. If an earlier version blocked yours: `sudo systemctl unmask transmission-daemon`.
- The choice "Most archives" is now called **Smallest first**. It works as before.
- README: how AI was used, what makes it different from just seeding, what a source is, and warnings at the top. The uninstall command was wrong: it is `uninstall.sh`.

## 0.4.0

- **New name: Lastcopy.** It was called Custode. The code, commands, services and settings are now in English. The page stays in English, Italian, Chinese and Russian.
- The rules and the other starting values do not change.
- On a new installation, phone alerts start in English instead of Italian.
- `lastcopy-update` cannot come from Custode 0.3.1 or earlier: the old names are not recognised.

## 0.3.1

- Installation no longer stops if `ufw` is missing.
- Terminal messages are in English if the system is not in Italian.
- The names of the 22 starting sources are translated into the language of the page. The ones you changed stay as they are.
- English, Chinese and Russian translations revised.
- The main README is in English, the Italian one is `README.it.md`.

## 0.3.0

- **Choices partly by lot.** Many installations with the same sources all chose the same archives. Now each one has its own draw: with **Rarest**, single copies always stay in front, and those with more people waiting come out more often. The order of the proposals can change; archives already taken do not.
- **Leaving on different days.** When an archive is safe, each installation draws lots at every check to see whether it is its turn to let it go. With many extra copies a few days are usually enough; if there are only just enough, it can take a few weeks. This way they do not all leave together, making it rare again.
- **Spread-out checks.** Each check is delayed at random by up to half an hour. If SciOp does not answer, the wait doubles at every attempt, up to half the time between two checks, plus as much again at random.

## 0.2.0

- The page is in Italian, English, Chinese and Russian. The first time it follows the browser's language, then the one you choose at the top. Phone alerts can be changed too, from **Language of the alerts**: they start in Italian.
- One command to update: it installs the latest version, checks that it works and, if it does not start, puts the previous one back. Rules and starting values do not change.
- Uninstalling also removes the commands for the account and for updating.

## 0.1.0

The first numbered version.

### What it does

- Reads 7 sites, proposes torrents with few copies left, downloads and shares them.
- Controlled from a page on the home network. Anyone there can look, every change asks for the password.
- Optional WireGuard VPN: if it drops, the torrents stop. A setting also stops site readings and alerts.
- Checks the disk, reads the kept files again and backs up the history every night.
- After a power cut it adds back by itself the torrents that Transmission has forgotten.

### Starting values

- Rare: 1 to 3 complete copies, for at least 3 checks over about 24 hours. One check every 6 hours.
- Safe: at least 14 days in care and at least 5 other copies for 7 days, confirmed by at least two trackers, or by the only one that answers.
- Space: up to 200 GB, 50 GB always free, 80 GB at most per archive.
- Files read again one day after the download, then every 30 days. It starts only at night (from 3 to 6), one at a time.
- Port check: on without a VPN, off with a VPN.
- Automatic mode off: it downloads nothing without your OK.
