"""Files the user already has: finds the rare archives among them and shares them from where they are, or from a copy.
The user's files are only ever read. A folder weighs exactly as much as its torrent: that is how the few possible ones
are found, without asking the sites for a thousand listings. Then the content itself is compared."""
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import threading
import time
from collections import defaultdict
from dataclasses import replace

import contents
import sites
from contents import PADDING, _items, _number, _text, pairs
from engine import EngineError

log = logging.getLogger("lastcopy")
PLACES = ("/mnt/", "/media/", "/srv/", "/run/media/", "/disks/")  # what the services can see, as in config.py
JUNK = re.compile(r"^(lost\+found|\.DS_Store|Thumbs\.db|desktop\.ini|\._.*)$", re.I)  # systems add them by themselves
CHUNK, DELAY, RETRY = 1 << 20, 1.5, 60
WORKING = ("files", "check")
NOT_READ = (EngineError, OSError, ValueError, http.client.HTTPException)


class MineError(Exception):
    """A sentence for the page."""


def disks(own, root=""):
    """The disks to look at, Lastcopy's own included: [(path, bytes)]."""
    found = {}
    with open(f"{root}/proc/self/mountinfo", encoding="utf-8") as f:
        for row in f:
            path = re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), row.split()[4])
            inside_own = path.startswith((own + "/lastcopy", own + "/lastcopy-backups"))
            if (path == own or path.startswith(PLACES)) and not inside_own:
                try:
                    s = os.statvfs(path)
                except OSError:
                    continue
                if s.f_blocks:
                    found[path] = s.f_blocks * s.f_frsize
    return sorted(found.items())


class Layout:
    """The files of a .torrent as BitTorrent v1 sees them, padding included, and the fingerprints of the pieces."""
    def __init__(self, data):
        try:
            info = dict(pairs(data, next(i for k, i in pairs(data, 0) if k == b"info")))
            self.piece, self.pieces = _number(data, info[b"piece length"]), _text(data, info[b"pieces"])[0]
            name = self._part(_text(data, info[b"name"])[0])
            self.single = b"files" not in info
            if self.single:
                self.files = [((name,), _number(data, info[b"length"]), False)]
            else:
                self.files = [self._file(data, name, i) for i in _items(data, info[b"files"])]
        except (KeyError, StopIteration, IndexError, UnicodeDecodeError) as e:
            raise ValueError(f"unexpected .torrent file, {type(e).__name__}") from e
        if self.piece <= 0 or not self.files or not self.pieces:
            raise ValueError("empty .torrent file")

    @staticmethod
    def _part(raw):
        """The names come from strangers: none may lead out of the folder."""
        part = raw.decode()
        if part in ("", ".", "..") or "/" in part or "\0" in part:
            raise ValueError("unsafe name in the .torrent file")
        return part

    def _file(self, data, name, i):
        f = dict(pairs(data, i))
        path = tuple(self._part(_text(data, p)[0]) for p in _items(data, f[b"path"]))
        padding = b"p" in (_text(data, f[b"attr"])[0] if b"attr" in f else b"") or bool(PADDING.search("/".join(path)))
        return (name, *path), _number(data, f[b"length"]), padding

    def pair(self, root):
        """{position: file of the user}, None if something is missing. A renamed file is found by its size, if it is the only one."""
        if self.single:
            return {0: root} if _size(root) == self.files[0][1] else None
        found, missing = {}, []
        for n, (path, size, padding) in enumerate(self.files):
            if padding:
                continue
            place = os.path.join(root, *path[1:])
            if _size(place) == size:
                found[n] = place
            else:
                missing.append(n)
        if missing:
            taken, by_size = set(found.values()), defaultdict(list)
            for where, _, names in os.walk(root):
                for f in (os.path.join(where, x) for x in names):
                    if f not in taken:
                        by_size[_size(f)].append(f)
            for n in missing:
                same = by_size[self.files[n][1]]
                if len(same) != 1:
                    return None
                found[n] = same[0]
        return found

    def same_content(self, found):
        """Compares the first, the middle and the last piece: enough to discard whatever only weighs the same."""
        total, n = sum(f[1] for f in self.files), len(self.pieces) // 20
        for i in {0, n // 2, n - 1}:
            start, end, at, h = i * self.piece, min((i + 1) * self.piece, total), 0, hashlib.sha1()
            for k, (_, size, padding) in enumerate(self.files):
                a, b = max(start, at), min(end, at + size)
                if a < b:
                    if padding:
                        h.update(bytes(b - a))
                    else:
                        with open(found[k], "rb") as f:
                            f.seek(a - at)
                            h.update(f.read(b - a))
                at += size
            if h.digest() != self.pieces[i * 20:i * 20 + 20]:
                return False
        return True


def _size(path):
    """Bytes of a real file, -1 for anything else. Links are not followed."""
    try:
        return os.lstat(path).st_size if os.path.isfile(path) and not os.path.islink(path) else -1
    except OSError:
        return -1


class Mine:
    def __init__(self, brain, folder, places=None):
        self.brain, self.folder = brain, folder
        self.places = places or (lambda: disks(os.path.dirname(folder)))
        self.search, self._layouts, self._progress = None, {}, {}
        self._stop, self._wake = threading.Event(), threading.Event()

    # ---------- what is worth looking for ----------
    def wanted(self):
        """The rare torrents of the sources turned on, also those with no copies left: the user may have the last one."""
        with self.brain.lock:
            kept = {s["hash"] for s in self.brain.store.choices("kept")} | {h for h, j in self.jobs().items() if j["step"] != "upload"}
            limit = self.brain.sources.preferences()["rare_up_to"]
            return [t for t in [*self.brain.allowed(), *(t for t, _ in self.brain.people())] if t["hash"] not in kept and t["size"] and t["seeders"] is not None
                    and t["seeders"] <= limit and not getattr(sites.of(t["collection"]), "approximate_size", False)]

    def rare(self):
        """For the browser, which compares the weights by itself: the names of the user's files never leave the computer."""
        rare = self.wanted()
        return [{"id": t["hash"], "name": t["label"] or t["name"], "size": t["size"], "seeders": t["seeders"], "people": self._notice(t["hash"])} for t in rare]

    def _notice(self, hash_):
        with self.brain.lock:
            return self.brain.notice(next((which for t, which in self.brain.people() if t["hash"] == hash_), None))

    # ---------- search ----------
    def look(self, path):
        if path not in dict(self.places()):
            raise MineError("That disk is not connected")
        if self.search and not self.search["done"]:
            raise MineError("A search is already running")
        self._stop.clear()
        self.search = {"path": path, "files": 0, "unreadable": 0, "found": [], "done": False}
        threading.Thread(target=self._look, args=(path, self.search), daemon=True).start()

    def stop(self):
        self._stop.set()

    def _look(self, path, s):
        try:
            by_size = defaultdict(list)
            for t in self.wanted():
                by_size[t["size"]].append(t)
            possible = {}
            self._weigh(path, by_size, possible, s)
            for t, places in possible.values():
                if self._stop.is_set():
                    break
                self._compare(t, places, s)
        except Exception:  # the page must not wait forever
            log.exception("search failed")
        s["done"] = True

    def _weigh(self, path, by_size, possible, s):
        """Bytes in a folder. On the way it notes every file and folder that weighs as much as a rare torrent."""
        total = 0

        def note(where, size):
            for t in by_size.get(size, ()):
                possible.setdefault(t["hash"], (t, []))[1].append(where)
        try:
            entries = list(os.scandir(path))
        except OSError:
            s["unreadable"] += 1
            return 0
        for e in entries:
            if self._stop.is_set():
                break
            try:
                if e.is_symlink() or JUNK.match(e.name) or e.path in (self.folder, self.folder + "-backups"):
                    continue
                if e.is_dir():
                    size = self._weigh(e.path, by_size, possible, s)
                    total += 0 if e.name == ".pad" else size
                elif e.is_file():
                    size = e.stat().st_size
                    s["files"] += 1
                    total += 0 if PADDING.search(e.name) else size
                    note(e.path, size)
            except OSError:
                s["unreadable"] += 1
        if total:
            note(path, total)
        return total

    def _compare(self, t, places, s):
        try:
            layout = self._layout(t)
        except NOT_READ as e:
            return log.info("not compared: %s", e)
        for where in places:
            try:
                found = layout.pair(where)
                if found and layout.same_content(found):
                    s["found"].append({"id": t["hash"], "name": t["label"] or t["name"], "size": t["size"],
                                       "seeders": t["seeders"], "path": where})
                    break  # the same archive twice on the disk: one is enough
            except OSError:
                s["unreadable"] += 1
        time.sleep(DELAY)

    def _torrent(self, hash_):
        with self.brain.lock:
            t = self.brain.store.one("SELECT * FROM torrent WHERE hash=?", hash_)
        if not t:
            raise MineError("This archive is no longer in the lists")
        return t

    def _data(self, t):
        data = self.brain.fetch(dict(t))
        if isinstance(data, str):
            raise ValueError("only a magnet link: nothing to compare with")
        return data

    def _layout(self, t):
        data = self._data(t)
        layout = Layout(data)
        names = contents.names(data)
        if sites.never(t["hash"], *names):
            raise ValueError("this dataset is always left out")
        which = sites.people(t["hash"], *names)
        if which:
            self.brain.store.set_note("people:" + t["hash"], which)
        return layout

    # ---------- jobs: written in the history, so they go on after a restart ----------
    def jobs(self):
        with self.brain.lock:
            return self.brain.jobs()

    def _save(self, hash_, job):
        with self.brain.lock:
            self.brain.store.set_note("job:" + hash_, json.dumps(job))

    def _place(self, hash_, path=()):
        """The hash comes from a site: it must be one folder inside Lastcopy's, never a way out of it."""
        if hash_ in ("", ".", "..") or "/" in hash_ or "\0" in hash_:
            raise MineError("This archive is no longer in the lists")
        return os.path.join(self.folder, hash_, *path)

    def _room(self, size):
        b = self.brain
        promised = sum(j["size"] for j in self.jobs().values() if j["way"] != "link" and j["step"] in ("files", "upload"))
        used, to_download = b._commitments("approved", "kept")
        if not b._fits(size, replace(b.conf, max_per_torrent=size), used + promised, to_download + promised):
            raise MineError("It does not fit in the space of Lastcopy. Give it more space, or use it from where it is")

    def _begin(self, t, way, step, origin):
        with self.brain.lock:
            if t["hash"] in {s["hash"] for s in self.brain.store.choices("kept")} or t["hash"] in self.jobs():
                raise MineError("Lastcopy already has it")
            if (self._notice(t["hash"]) or {"told": True})["told"] is False:
                raise MineError("It is about real people: read the notice first")
            if way != "link":
                self._room(t["size"])
            self._save(t["hash"], {"way": way, "step": step, "from": origin, "name": t["label"] or t["name"], "size": t["size"]})

    def use(self, hash_, way):
        """way: "link" shares it from where it is, "copy" copies it to Lastcopy's disk."""
        f = next((f for f in (self.search or {"found": []})["found"] if f["id"] == hash_), None)
        if not f or way not in ("link", "copy"):
            raise MineError("Search again: that result is no longer here")
        self._begin(self._torrent(hash_), way, "files", f["path"])
        self._wake.set()

    def dismiss(self, hash_):
        """Clears a finished job from the page, or cancels an upload."""
        job = self.jobs().get(hash_)
        if not job or job["step"] in WORKING:
            raise MineError("It cannot be cancelled now")
        if job["step"] == "upload":
            self._clean(hash_)
        with self.brain.lock:
            self.brain.store.write("DELETE FROM notes WHERE key=?", "job:" + hash_)

    # ---------- files sent by the browser ----------
    def expect(self, hash_):
        """The files to send, in order. The browser sends a position, never a path."""
        t = self._torrent(hash_)
        try:
            layout = self._layout(t)
        except NOT_READ as e:
            raise MineError("The site does not give the list of files now") from e
        self._layouts = {hash_: layout}  # only the last one: a listing can be long
        return [{"n": n, "path": "/".join(p if layout.single else p[1:]), "size": size, "here": self._has(hash_, n)}
                for n, (p, size, padding) in enumerate(layout.files) if not padding]

    def _has(self, hash_, n):
        path, size, _ = self._layouts[hash_].files[n]
        return _size(self._place(hash_, path)) == size

    def start_upload(self, hash_):
        if self.jobs().get(hash_, {}).get("step") != "upload":  # interrupted before: it goes on from there
            self._begin(self._torrent(hash_), "upload", "upload", "")

    def receive(self, hash_, n, length, read):
        if self.jobs().get(hash_, {}).get("step") != "upload":
            raise MineError("This archive is not expected")
        if hash_ not in self._layouts:
            self.expect(hash_)
        files = self._layouts[hash_].files
        if not 0 <= n < len(files) or files[n][2] or files[n][1] != length:
            raise MineError("This file is not the expected one")
        self._write(self._place(hash_, files[n][0]), length, read)

    def sent(self, hash_):
        job = self.jobs().get(hash_)
        if not job or job["step"] != "upload":
            raise MineError("This archive is not expected")
        self._save(hash_, {**job, "step": "files"})
        self._wake.set()

    # ---------- the work, one archive at a time ----------
    def run(self):
        while True:
            again = False
            for hash_, job in self.jobs().items():
                if job["step"] in WORKING:
                    try:
                        again |= not self.work(hash_, job)
                    except Exception:  # one bad archive must not stop the others
                        log.exception("archive not handled")
                        again = True
            self._wake.wait(RETRY if again else None)
            self._wake.clear()

    def work(self, hash_, job, pause=2):
        """True if it is over, False to try again later."""
        try:
            t = self._torrent(hash_)
            data = self._data(t)
            if job["step"] == "files":
                self._files(hash_, job, Layout(data))
                job = {**job, "step": "check"}
                self._save(hash_, job)
            missing = self._check(t, data, pause)
        except (MineError, ValueError, FileNotFoundError, PermissionError) as e:
            log.warning("files not used: %s", e)
            missing = None
        except (EngineError, OSError, http.client.HTTPException) as e:
            log.warning("files not ready, trying again: %s", e)
            return False
        if missing == 0:
            self._keep(hash_, job)
        else:
            self._clean(hash_)
        self._progress.pop(hash_, None)
        self._save(hash_, {**job, "step": "ok" if missing == 0 else "bad"})
        return True

    def _files(self, hash_, job, layout):
        found = {} if job["way"] == "upload" else layout.pair(job["from"])
        if found is None:
            raise MineError("the files have changed since the search")
        done = 0
        for n, (path, size, padding) in enumerate(layout.files):
            to = self._place(hash_, path)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            if padding:
                with open(to, "wb") as f:
                    f.truncate(size)  # zeros that take no space
            elif job["way"] == "link":
                if not os.path.islink(to):
                    os.symlink(found[n], to)
            elif job["way"] == "copy" and _size(to) != size:
                with open(found[n], "rb") as source:
                    self._write(to, size, source.read, hash_)
                    continue
            done += size
            self._progress[hash_] = max(done, self._progress.get(hash_, 0))

    def _write(self, to, size, read, progress=None):
        """It has its real name only when it is whole and safely on the disk."""
        os.makedirs(os.path.dirname(to), exist_ok=True)
        with open(to + ".part", "wb") as f:
            left = size
            while left:
                piece = read(min(CHUNK, left))
                if not piece:
                    raise ConnectionError("the file ended early")
                f.write(piece)
                left -= len(piece)
                if progress:
                    self._progress[progress] = self._progress.get(progress, 0) + len(piece)
            f.flush()
            os.fsync(f.fileno())
        os.replace(to + ".part", to)

    def _check(self, t, data, pause):
        """Transmission reads everything and compares it with the torrent. It stays stopped: nothing is downloaded or shared."""
        engine = self.brain.engine
        engine.add(t, paused=True, data=data)
        engine.verify(t["hash"])
        while True:
            time.sleep(pause)
            now = engine.state().get(t["hash"])
            if not now:
                raise EngineError("torrent gone")
            if not now["verifying"]:
                return now["missing"]

    def _keep(self, hash_, job):
        now, a = time.time(), self.brain.store
        with self.brain.lock:
            if job["way"] == "link":
                a.set_note("link:" + hash_, job["from"])
            a.write("INSERT OR REPLACE INTO choices(hash,state,position,reason,proposed_at,since,completed,missing,verified_at,notified) "
                    "VALUES(?,'kept',0,'',?,?,?,0,?,1)", hash_, now, now, now, now)

    def _clean(self, hash_):
        """Only links and copies made by Lastcopy, in the folder of this archive. rmtree does not follow links."""
        try:
            place = self._place(hash_)
        except MineError:  # nothing was ever made there
            return
        try:
            if hash_ in self.brain.engine.state():
                self.brain.engine.remove(hash_)
        except (EngineError, OSError) as e:
            log.warning("not removed: %s", e)
        shutil.rmtree(place, ignore_errors=True)

    # ---------- page ----------
    def state(self):
        s, jobs = self.search, self.jobs()
        return {"disks": [{"path": p, "size": b} for p, b in self.places()],
                "search": s and {**s, "nothing": not s["found"], "found": [{**f, "people": self._notice(f["id"])} for f in s["found"] if f["id"] not in jobs]},
                "jobs": [{"id": h, **j, "done": self._progress.get(h, 0)} for h, j in jobs.items()]}
