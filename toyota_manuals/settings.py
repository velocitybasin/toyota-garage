"""The app's settings (settings.json in %APPDATA%\\Toyota Manuals) and the saved TIS password"""

import json
import os
import time
import sys
import random
import threading

APP_NAME = "Toyota Garage"
OLD_APP_NAME = "Toyota Manuals"             # before the rename: its folder is moved over once
KEYRING_SERVICE = "Toyota Manuals (TIS)"    # kept, so a saved password still works


def portable_dir():
    """A folder named "data" next to Toyota Garage.exe makes the app keep everything there (portable mode)"""
    here = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0] or "."))
    d = os.path.join(here, "data")
    return d if os.path.isdir(d) else None


_APP_DIR = None


def app_dir():
    global _APP_DIR
    if _APP_DIR and os.path.isdir(_APP_DIR):
        return _APP_DIR
    d = portable_dir()
    if not d:
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
        d = os.path.join(base, APP_NAME)
        if not os.path.isdir(d):
            old = os.path.join(base, OLD_APP_NAME)
            if os.path.isdir(old):
                try:
                    os.replace(old, d)
                except OSError:
                    import shutil
                    shutil.copytree(old, d, dirs_exist_ok=True)
    os.makedirs(d, exist_ok=True)
    apply_pending_restore(d)
    _APP_DIR = d
    return d


# ---- backup and restore: your garage, jobs, parts, bookmarks, notes and photos (never the TIS login) ----
BACKUP_FILES = ("settings.json", "garage.json", "userdata.json")
BACKUP_DIRS = ("photos", "carphotos")
SETTINGS_SKIP = ("siid",)


def make_backup(dest, folder=None):
    import json as _json
    import zipfile
    folder = folder or app_dir()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Toyota Garage backup.txt", "Toyota Garage backup made %s.  Restore it in Settings > Your data.\n"
                   "It has your garage, jobs, parts, bookmarks, notes and photos.  It doesn't have your TIS login "
                   "or the downloaded manuals.\n" % time.strftime("%Y-%m-%d %H:%M"))
        for name in BACKUP_FILES:
            p = os.path.join(folder, name)
            if not os.path.isfile(p):
                continue
            if name == "settings.json":
                try:
                    with open(p, encoding="utf-8") as fh:
                        data = _json.load(fh)
                    for k in SETTINGS_SKIP:
                        data.pop(k, None)
                    z.writestr(name, _json.dumps(data, indent=1))
                except (OSError, ValueError):
                    pass
            else:
                z.write(p, name)
        for sub in BACKUP_DIRS:
            root = os.path.join(folder, sub)
            for dirpath, _dirs, files in os.walk(root):
                for f in files:
                    full = os.path.join(dirpath, f)
                    z.write(full, sub + "/" + os.path.relpath(full, root).replace(os.sep, "/"))
    return dest


def check_backup(path):
    """Raises ValueError unless it's a Toyota Garage backup"""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (OSError, zipfile.BadZipFile):
        raise ValueError("That file isn't a zip.")
    if not any(n in names for n in ("garage.json", "userdata.json")):
        raise ValueError("That zip isn't a Toyota Garage backup.")
    return names


def stage_restore(path):
    """Copy the backup in; it's applied the next time the app starts (so nothing running overwrites it)"""
    import shutil
    check_backup(path)
    shutil.copyfile(path, os.path.join(app_dir(), "restore-pending.zip"))


def apply_pending_restore(folder):
    import json as _json
    import shutil
    import zipfile
    pending = os.path.join(folder, "restore-pending.zip")
    if not os.path.isfile(pending):
        return
    try:
        check_backup(pending)
        make_backup(os.path.join(folder, "before-restore %s.zip" % time.strftime("%Y-%m-%d %H%M%S")), folder)
        keep = {}
        try:
            with open(os.path.join(folder, "settings.json"), encoding="utf-8") as fh:
                keep = {k: v for k, v in _json.load(fh).items() if k in SETTINGS_SKIP}
        except (OSError, ValueError):
            pass
        for sub in BACKUP_DIRS:
            shutil.rmtree(os.path.join(folder, sub), ignore_errors=True)
        with zipfile.ZipFile(pending) as z:
            for n in z.namelist():
                top = n.split("/")[0]
                if n.endswith("/") or ".." in n.split("/") or (n not in BACKUP_FILES and top not in BACKUP_DIRS):
                    continue
                dst = os.path.join(folder, *n.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(n) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
        if keep:
            p = os.path.join(folder, "settings.json")
            try:
                with open(p, encoding="utf-8") as fh:
                    data = _json.load(fh)
                data.update(keep)
                with open(p, "w", encoding="utf-8") as fh:
                    _json.dump(data, fh, indent=1)
            except (OSError, ValueError):
                pass
    finally:
        try:
            os.remove(pending)
        except OSError:
            pass


def documents_dir():
    """The user's Documents folder (it can be moved, ie: into OneDrive)"""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


DEFAULTS = {
    "library_dir": None,            # filled in on first run: Documents\Toyota Manuals
    "linked_folders": [],           # car folders kept somewhere else (ie: D:\Manuals\2016 RAV4)
    "username": "",
    "remember_password": True,
    "mfa_choice": 0,
    "wait": 0.5,                    # seconds between TIS requests (tis-clone's TIS_WAIT)
    "siid": None,
    "close_to_tray": False,
    "manuals_in_window": False,     # True: each car's manuals in a window of its own instead of a tab
    "queue": [],
    "hidden_cars": [],
    "logged_in_at": None,           # when the app last logged in to TIS
    "session_hours": 5,             # how long TIS keeps a login (about 5 hours, per tis-clone)
    "theme": "system",              # system, light or dark
    "parts_lookup_url": "https://autoparts.keatingtoyota.com/search?search_query={part}",
    "garage_view": "grid",
}


class Settings:
    def __init__(self):
        self.path = os.path.join(app_dir(), "settings.json")
        self.lock = threading.RLock()
        self.data = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.data.update(json.load(fh))
        except (OSError, ValueError):
            pass
        if not self.data["library_dir"]:
            self.data["library_dir"] = os.path.join(documents_dir(), APP_NAME)
        if not self.data.get("close_default_v2"):
            # Toyota Garage: closing the window quits unless something is running (was: always to the tray)
            self.data["close_to_tray"] = False
            self.data["close_default_v2"] = True
        if not self.data["siid"]:
            self.data["siid"] = str(random.randint(10 ** 12, 10 ** 13 - 1))
        self.save()

    def __getitem__(self, key):
        with self.lock:
            return self.data[key]

    def __setitem__(self, key, value):
        with self.lock:
            self.data[key] = value
            self.save()

    def update(self, values):
        with self.lock:
            self.data.update(values)
            self.save()

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2)
            os.replace(tmp, self.path)

    @property
    def cookies(self):
        return os.path.join(app_dir(), "cookies.txt")


def get_password(username):
    if not username:
        return ""
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, username) or ""
    except Exception:
        return ""


def set_password(username, password):
    try:
        import keyring
        if password:
            keyring.set_password(KEYRING_SERVICE, username, password)
        else:
            try:
                keyring.delete_password(KEYRING_SERVICE, username)
            except Exception:
                pass
        return True
    except Exception:
        return False
