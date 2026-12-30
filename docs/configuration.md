# Configuration and backups

Back to the [README](../README.md).

## Configuration

Almost everything can be changed from the page: space, speed, hours, rules, names and sources. Values saved there take priority over `/etc/lastcopy/lastcopy.conf`, which holds the starting ones and is read again every 5 minutes. The exception is `[home]`: after changing it, run `install.sh` again.

The names in the file:

| Section | What it holds |
|---|---|
| `[collections]` | `approved`: the sources that start on. `blocked`: forbidden ones, always off. `updates`: `yes` renews once a day, from GitHub, the recommended sources, the words of the topics and the times cited. You can only change those in the file |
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
