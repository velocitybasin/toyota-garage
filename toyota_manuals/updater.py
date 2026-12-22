"""Updates from the app's GitHub releases.

A release is made by GitHub Actions when one is published on GitHub (v1.2.0) and carries the portable zip.  The
repository is public, so no sign-in is needed; a GitHub token (kept in Windows Credential Manager) is only used
when one is saved, for a private copy of the repository.

Installing: the new app folder is unpacked next to the running exe, in STAGE.  The new version is started from there;
it waits for the old one to quit, swaps the files (the old ones are kept in PREVIOUS) and starts the app, which
removes STAGE.
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

import requests

from . import VERSION

REPO = "velocitybasin/toyota-garage"
KEYRING_SERVICE = "Toyota Garage (GitHub)"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
EXE = "Toyota Garage.exe"


def get_token():
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, "token") or ""
    except Exception:
        return ""


def set_token(token):
    try:
        import keyring
        if token:
            keyring.set_password(KEYRING_SERVICE, "token", token.strip())
        else:
            try:
                keyring.delete_password(KEYRING_SERVICE, "token")
            except Exception:
                pass
        return True
    except Exception:
        return False


def _ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


class UpdateError(Exception):
    pass


def _headers(token, accept="application/vnd.github+json"):
    h = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ToyotaGarage/" + VERSION}
    if token:
        h["Authorization"] = "Bearer " + token
    return h


def check(token=None, timeout=20):
    """{"current", "latest", "newer", "notes", "asset_url", "published"}; raises UpdateError"""
    token = token or get_token()
    try:
        r = requests.get(API, headers=_headers(token), timeout=timeout)
    except requests.RequestException as e:
        raise UpdateError("GitHub didn't answer (%s)." % e.__class__.__name__)
    if r.status_code in (401, 403):
        raise UpdateError("GitHub refused the request." + (" Check the saved token, or remove it." if token else
                                                           " Try again in an hour (GitHub limits checks)."))
    if r.status_code == 404:
        raise UpdateError("No release yet.")
    if not r.ok:
        raise UpdateError("GitHub answered with error %d." % r.status_code)
    rel = r.json()
    asset = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")), None)
    latest = rel.get("tag_name", "")
    return {"current": VERSION, "latest": latest.lstrip("v"), "newer": _ver(latest) > _ver(VERSION),
            "notes": (rel.get("body") or "")[:4000], "published": (rel.get("published_at") or "")[:10],
            "asset_url": asset["url"] if asset else None, "asset_size": asset.get("size") if asset else None}


def running_exe():
    """The exe this app runs from, or None when run from source"""
    return os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else None


STAGE = "Update (unpacking)"          # next to the exe: the new version, until the app has quit
PREVIOUS = "Previous version"          # next to the exe: the version before the last update


def download(info, token=None, timeout=60):
    """Fetch the release zip and unpack the app folder's files next to the running exe, in STAGE"""
    token = token or get_token()
    exe = running_exe()
    if not exe:
        raise UpdateError("Updates install only into the built app (Toyota Garage.exe).")
    if not info.get("asset_url"):
        raise UpdateError("That release has no zip to install.")
    try:
        r = requests.get(info["asset_url"], headers=_headers(token, "application/octet-stream"), timeout=timeout)
        r.raise_for_status()
    except requests.RequestException as e:
        raise UpdateError("The download failed (%s)." % e.__class__.__name__)
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
    except zipfile.BadZipFile:
        raise UpdateError("The download isn't a zip.")
    names = [n.replace("\\", "/") for n in z.namelist()]
    top = next((n[:-len(EXE)] for n in names if n == EXE or n.endswith("/" + EXE)), None)
    if top is None:
        raise UpdateError("The release zip has no %s." % EXE)
    folder = os.path.dirname(exe)
    stage = os.path.join(folder, STAGE)
    try:
        if os.path.isdir(stage):
            shutil.rmtree(stage)
        for info_, n in zip(z.infolist(), names):
            if not n.startswith(top) or n.endswith("/"):
                continue
            rel = n[len(top):]
            if not rel or rel.split("/")[0] in ("data", STAGE, PREVIOUS):
                continue
            dst = os.path.join(stage, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(info_) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
    except OSError as e:
        raise UpdateError("Couldn't save the new version next to the app (%s). Is the folder read-only?" % e.strerror)
    return stage


INSTALL = "--install-update"           # Toyota Garage.exe --install-update <process id to wait for> <app folder>
LOG = os.path.join(tempfile.gettempdir(), "toyota-garage-update.log")


def _start(exe, *args):
    """Start a built app that outlives this one.  PyInstaller must not take it for a part of this process"""
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([exe, *args], cwd=os.path.dirname(exe), env=env, close_fds=True)


def install_on_exit(stage):
    """Start the new version, from STAGE, to put itself in place once this process has ended (finish_install)"""
    exe = running_exe()
    new = os.path.join(stage, EXE)
    if not exe or not os.path.isfile(new):
        raise UpdateError("Nothing to install.")
    try:
        _start(new, INSTALL, str(os.getpid()), os.path.dirname(exe))
    except OSError as e:
        raise UpdateError("Windows didn't let the new version start (%s)." % (e.strerror or e))
    return True


def _wait_for_exit(pid, seconds):
    """True once the process has ended"""
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, pid)           # SYNCHRONIZE
    if not h:
        return True
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000)) == 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def _retry(fn, seconds=20):
    """Files can stay locked for a moment after a program ends (a virus scanner looks at them too)"""
    end = time.time() + seconds
    while True:
        try:
            return fn()
        except OSError:
            if time.time() > end:
                raise
            time.sleep(0.5)


def swap(stage, folder):
    """Put the version in `stage` into `folder`; the old one goes to PREVIOUS.  Anything else in the folder (the
    data folder of portable mode, the user's own files) stays.  If it fails, the old version is put back and
    the error is raised.  `stage` is copied, not moved: the program doing this runs from it."""
    prev = os.path.join(folder, PREVIOUS)
    if os.path.isdir(prev):
        _retry(lambda: shutil.rmtree(prev))
    os.makedirs(prev)
    moved, added = [], []
    try:
        for name in (EXE, "app files"):
            src, dst = os.path.join(folder, name), os.path.join(prev, name)
            if os.path.exists(src):
                # os.rename, not shutil.move: all of it or nothing, never a half-copied folder
                _retry(lambda: os.rename(src, dst))
                moved.append(name)
        for name in sorted(os.listdir(stage), key=lambda n: n == EXE):         # the exe last
            if name in ("data", STAGE, PREVIOUS):
                continue
            src, dst = os.path.join(stage, name), os.path.join(folder, name)
            if name in moved:
                added.append(dst)
            if os.path.isdir(src):
                _retry(lambda: shutil.copytree(src, dst, dirs_exist_ok=True))
            else:
                _retry(lambda: shutil.copyfile(src, dst))
    except OSError:
        for dst in added:
            if os.path.isdir(dst):
                shutil.rmtree(dst, ignore_errors=True)
            elif os.path.exists(dst):
                os.remove(dst)
        for name in moved:
            _retry(lambda: os.rename(os.path.join(prev, name), os.path.join(folder, name)))
        try:
            os.rmdir(prev)
        except OSError:
            pass
        raise


def _note(text):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def finish_install(pid, folder):
    """Runs in the new version, from STAGE: wait for the old one to end, swap the files, start the app"""
    stage = os.path.dirname(running_exe())
    exe = os.path.join(folder, EXE)
    _note("installing %s into %s" % (VERSION, folder))
    try:
        if pid and not _wait_for_exit(pid, 60):
            raise OSError("Toyota Garage is still running.")
        swap(stage, folder)
        _note("installed")
    except OSError as e:
        _note("failed: %r" % e)
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "The update to %s wasn't installed, so you still have the version you had.\n\n%s\n\nClose Toyota Garage "
            "and any window that has its folder open, then try again." % (VERSION, e), "Toyota Garage", 0x30)
    if os.path.isfile(exe):
        _start(exe)


def install_args(argv):
    """(process id, app folder) when this start is for installing: started by install_on_exit, or by hand from a
    STAGE folder that an update left behind.  Otherwise None"""
    exe = running_exe()
    if not exe:
        return None
    if len(argv) == 4 and argv[1] == INSTALL and argv[2].isdigit():
        return int(argv[2]), argv[3]
    here = os.path.dirname(exe)
    if os.path.basename(here) == STAGE and os.path.isfile(os.path.join(os.path.dirname(here), EXE)):
        return 0, os.path.dirname(here)
    return None


def clean_up():
    """Remove the unpacked copy of an update once it's in place (its program may take a moment to end)"""
    exe = running_exe()
    stage = os.path.join(os.path.dirname(exe), STAGE) if exe else ""
    if os.path.isdir(stage):
        try:
            _retry(lambda: shutil.rmtree(stage), 30)
        except OSError as e:
            _note("couldn't remove %s: %r" % (stage, e))
