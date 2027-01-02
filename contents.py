"""What is inside an archive: how many files, of which kind, and the biggest ones.
Some archives list tens of thousands of files: here they pass one at a time, because the service has little memory."""
import heapq
import re
from collections import Counter

KINDS, BIGGEST = 3, 5
DEEPEST = 200  # lists inside lists: a real .torrent file has a few, and without a limit Python gives up with another error
PADDING = re.compile(r"(^|/)\.pad/|_____padding_file_")  # some programs put it between files: it does not count
KIND = re.compile(r"[^/]\.([A-Za-z0-9]{1,8})$")


def skip(data, i, depth=0):
    """Where the bencoded value that starts at i ends."""
    if depth > DEEPEST:
        raise ValueError("nested too deep")
    c = data[i:i + 1]
    if c == b"i":
        return data.index(b"e", i) + 1
    if c in (b"l", b"d"):
        i += 1
        while data[i:i + 1] != b"e":
            i = skip(data, i, depth + 1)
        return i + 1
    colon = data.index(b":", i)
    end = colon + 1 + int(data[i:colon])
    if not colon < end <= len(data):
        raise ValueError("cut short")
    return end


def _text(data, i):
    end = skip(data, i)
    return data[data.index(b":", i) + 1:end], end


def pairs(data, i):
    """(key, where its value starts) of the dictionary that starts at i."""
    if data[i:i + 1] != b"d":
        raise ValueError("not a dictionary")
    i += 1
    while data[i:i + 1] != b"e":
        key, i = _text(data, i)
        yield key, i
        i = skip(data, i)


def _number(data, i):
    return int(data[i + 1:data.index(b"e", i)])


def _items(data, i):
    if data[i:i + 1] != b"l":
        raise ValueError("not a list")
    i += 1
    while data[i:i + 1] != b"e":
        yield i
        i = skip(data, i)


def _tree(data, i, path=()):
    """The files of a v2 torrent: folders inside folders, and "" where a file is."""
    for name, below in pairs(data, i):
        if name:
            yield from _tree(data, below, (*path, name))
        else:
            yield path, _number(data, dict(pairs(data, below))[b"length"])


def _found(data):
    info = dict(pairs(data, next(i for k, i in pairs(data, 0) if k == b"info")))
    if b"file tree" in info:
        yield from _tree(data, info[b"file tree"])
    elif b"files" in info:
        for i in _items(data, info[b"files"]):
            f = dict(pairs(data, i))
            yield [_text(data, p)[0] for p in _items(data, f[b"path"])], _number(data, f[b"length"])
    else:
        yield [_text(data, info[b"name"])[0]], _number(data, info[b"length"])


def files(data):
    """(path, bytes) one at a time from a .torrent file, v1 or v2. ValueError if it is not one."""
    try:
        for path, size in _found(data):
            yield b"/".join(path).decode("utf-8", "replace"), size
    except (KeyError, StopIteration, RuntimeError) as e:  # RuntimeError: folders nested without end
        raise ValueError(f"unexpected .torrent file, {type(e).__name__}") from e


def names(data):
    """The name of the torrent and those of its files."""
    found = [path for path, _ in files(data)]
    info = dict(pairs(data, next(i for k, i in pairs(data, 0) if k == b"info")))
    return [_text(data, info[b"name"])[0].decode("utf-8", "replace"), *found] if b"name" in info else found


def summary(found):
    """What the page shows, None if there are no files."""
    kinds, n = Counter(), 0

    def counted():
        nonlocal n
        for path, size in found:
            if not PADDING.search(path):
                n += 1
                if m := KIND.search(path):
                    kinds[m[1].upper()] += 1
                yield path, size
    biggest = heapq.nlargest(BIGGEST, counted(), key=lambda f: f[1])
    top = kinds.most_common(KINDS)
    return {"files": n, "kinds": top, "others": n - sum(x for _, x in top), "biggest": biggest} if n else None
