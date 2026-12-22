"""Updates from the app's GitHub releases.

A release is made by GitHub Actions when one is published on GitHub (v1.2.0) and carries the portable zip.  The
repository is public, so no sign-in is needed; a GitHub token (kept in Windows Credential Manager) is only used
when one is saved, for a private copy of the repository.  Installing: the new exe is unpacked next to the running one, then a small script
waits for the app to quit, swaps the files (the old exe is kept as "Toyota Garage (previous).exe") and starts it.
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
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


def download(info, token=None, timeout=60):
    """Fetch the release zip and unpack the exe next to the running one as 'Toyota Garage (new).exe'"""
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
    name = next((n for n in z.namelist() if n.replace("\\", "/").split("/")[-1] == EXE), None)
    if not name:
        raise UpdateError("The release zip has no %s." % EXE)
    new = os.path.join(os.path.dirname(exe), "Toyota Garage (new).exe")
    try:
        with z.open(name) as src, open(new, "wb") as out:
            out.write(src.read())
    except OSError as e:
        raise UpdateError("Couldn't save the new version next to the app (%s). Is the folder read-only?" % e.strerror)
    return new


def install_on_exit(new_exe):
    """Start a hidden helper that swaps the exe once this process has ended, then starts the new one"""
    exe = running_exe()
    if not exe or not os.path.isfile(new_exe):
        raise UpdateError("Nothing to install.")
    folder = os.path.dirname(exe)
    old = os.path.join(folder, "Toyota Garage (previous).exe")
    script = os.path.join(tempfile.gettempdir(), "toyota-garage-update.cmd")
    lines = [
        "@echo off",
        "rem Toyota Garage update: wait for the app to quit, swap the exe, start the new one",
        ":wait",
        'tasklist /FI "PID eq %d" 2>nul | find "%d" >nul && (timeout /t 1 /nobreak >nul & goto wait)' % (os.getpid(), os.getpid()),
        'del /f /q "%s" 2>nul' % old,
        'move /y "%s" "%s" >nul' % (exe, old),
        'move /y "%s" "%s" >nul || move /y "%s" "%s" >nul' % (new_exe, exe, old, exe),
        'start "" "%s"' % exe,
        'del "%~f0"',
    ]
    with open(script, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as fh:
        fh.write("\r\n".join(lines) + "\r\n")
    subprocess.Popen(["cmd.exe", "/c", script], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     | getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
    return True
