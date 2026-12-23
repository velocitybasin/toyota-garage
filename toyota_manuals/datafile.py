"""The app's own data files (settings.json, garage.json, userdata.json): saved safely, copied once a day, and
recovered from the newest good copy when one is damaged or gone.

Daily copies are zips in the data folder's "auto-backups" (the data files only; photos are never rewritten, so
they aren't in there).  A damaged file is never overwritten: it's renamed "userdata (damaged ...).json" first.
"""

import json
import os
import re
import time
import zipfile
import zlib

FOLDER = "auto-backups"
KEEP = 14
FILES = ("settings.json", "garage.json", "userdata.json")
DAILY_RE = re.compile(r"^\d{4}-\d\d-\d\d\.zip$")

# What each file must hold.  Valid JSON of another shape counts as damaged.
SHAPES = {
    "settings.json": {},
    "garage.json": {"cars": list},
    "userdata.json": {"jobs": list, "favorites": list, "recent": list, "notes": dict, "inventory": list, "services": list, "schedules": dict},
}

issues = []         # what was recovered at this start, for the window: {"file", "kept_as", "restored_from"}


def _retry(fn):
    """Windows refuses for a moment while a virus scanner or a sync program has the file open"""
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, None):
        try:
            return fn()
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def good(name, data):
    return isinstance(data, dict) and all(isinstance(data[k], t) for k, t in SHAPES.get(name, {}).items() if k in data)


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def _parse(name, raw):
    """The file's contents, or None when it's damaged"""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return data if good(name, data) else None


def save(path, data, indent=1):
    """Write next to the file, make sure it's on the disk, then swap it in: a crash leaves the old or the new
    file, never half of one"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent)
        fh.flush()
        os.fsync(fh.fileno())
    _retry(lambda: os.replace(tmp, path))


def copies(folder):
    """The daily copies, newest first"""
    d = os.path.join(folder, FOLDER)
    try:
        return [os.path.join(d, n) for n in sorted(os.listdir(d), reverse=True) if DAILY_RE.match(n)]
    except OSError:
        return []


def from_copies(folder, name):
    """(contents, date) of a file from the newest daily copy where it's good, or (None, None)"""
    for p in copies(folder):
        try:
            with zipfile.ZipFile(p) as z:
                data = _parse(name, z.read(name))
        except (OSError, KeyError, zipfile.BadZipFile, zlib.error):
            continue
        if data is not None:
            return data, os.path.basename(p)[:-4]
    return None, None


def load(path):
    """The file's contents, or None on a first run.  A damaged or missing file comes back from the newest daily
    copy.  A file that can't be read right now raises: starting empty would overwrite it."""
    folder, name = os.path.split(path)
    kept = ""
    if os.path.exists(path):
        data = _parse(name, _retry(lambda: _read(path)))
        if data is not None:
            return data
        base, ext = os.path.splitext(name)
        stamp = time.strftime("%Y-%m-%d %H%M%S")
        n = 1
        while True:
            kept = "%s (damaged %s%s)%s" % (base, stamp, "" if n == 1 else " %d" % n, ext)
            if not os.path.exists(os.path.join(folder, kept)):
                break
            n += 1
        _retry(lambda: os.rename(path, os.path.join(folder, kept)))
    data, date = from_copies(folder, name)
    if data is None and not kept:
        return None
    issues.append({"file": name, "kept_as": kept, "restored_from": date or ""})
    if data is not None:
        save(path, data)
    return data


def daily_copy(folder, today=None):
    """Today's copy of the data files, once a day; the newest KEEP are kept.  A file that isn't good is left
    out.  Returns the new zip's path, or None when there was nothing to do"""
    d = os.path.join(folder, FOLDER)
    dest = os.path.join(d, (today or time.strftime("%Y-%m-%d")) + ".zip")
    if os.path.exists(dest):
        return None
    found = {}
    for name in FILES:
        try:
            data = _parse(name, _read(os.path.join(folder, name)))
        except OSError:
            continue
        if data is not None:
            if name == "settings.json":
                data.pop("siid", None)
            found[name] = data
    if not found:
        return None
    os.makedirs(d, exist_ok=True)
    tmp = dest + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in found.items():
            z.writestr(name, json.dumps(data, indent=1))
    _retry(lambda: os.replace(tmp, dest))
    for old in copies(folder)[KEEP:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return dest
