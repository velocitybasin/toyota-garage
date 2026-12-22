# Toyota Garage (Windows app)

A garage for your Toyota and Lexus cars: repair jobs, a parts inventory, and the factory service manuals.
It downloads Toyota/Lexus/Scion factory service manuals from TIS (with your own subscription) and keeps them
in a library you can browse offline.  It's tis-clone (https://github.com/rootflags/tis-clone, GPL-3.0)
packaged as a Windows program: no WSL, Ubuntu or tmux needed.

## Build

Double-click `build.bat` (needs Python 3.11+ from python.org, used through the `py` launcher).
It makes `dist\Toyota Garage.exe`, a single file you can put anywhere.

## Run from source

    py -3 -m venv .venv && .venv\Scripts\pip install -r requirements.txt
    .venv\Scripts\python -X utf8 run.py

## Where things go

- Settings, the TIS session cookies and app.log: `%APPDATA%\Toyota Garage\` (moved from
  `%APPDATA%\Toyota Manuals\` on first start)
- Your garage (cars, photos, owners): `garage.json` there; jobs, parts, bookmarks and notes: `userdata.json`
- The saved TIS password: Windows Credential Manager, "Toyota Manuals (TIS)"
- Downloaded manuals: `Documents\Toyota Garage\<car>\` (existing installs keep their folder) (changeable in Settings), each a tis-clone download folder
  (MANIFEST, tis-clone.resume, tis-clone.log, techinfo.toyota.com\...), so tis-clone and the app can
  each carry on a download the other started.

## Code

- `toyota_manuals/engine.py`  loads tis-clone's Python scripts and adapts them (settings, output, re-login)
- `toyota_manuals/job.py`     tis-clone's main script and dl-*.sh downloaders, in Python
- `toyota_manuals/login.py`   tis-login.sh in Python, in steps for the login window
- `toyota_manuals/core.py`    download queue, login state, car lookup, local web servers for the viewer
- `toyota_manuals/library.py` downloaded manuals (single cars and combined sites), importing earlier downloads
- `toyota_manuals/garage.py`  the garage: cars with or without manuals
- `toyota_manuals/userdata.py` bookmarks, notes, jobs, parts inventory
- `toyota_manuals/prices.py`  dealer prices from the parts site in Settings
- `toyota_manuals/parts_io.py` spreadsheet import/export of the parts list
- `toyota_manuals/search.py`  full-text search (SQLite FTS5), including PDF-only pages
- `toyota_manuals/main.py`    window (pywebview / WebView2), tray icon, the page's API
- `toyota_manuals/ui/`        the page
- `toyota_manuals/tisclone/`  tis-clone's scripts and website files (see PATCHES.md)

## Releases and updates

GitHub Actions (`.github/workflows/build.yml`) builds the exe on every push to `main` (download it from the
run's Artifacts). Publishing a Release on GitHub with a version tag such as `v1.2.0` builds that
version and attaches `Toyota Garage (portable).zip` to it. The app's Settings > Updates checks the latest Release (no sign-in needed) and can install it: it
backs up your data, swaps the app's files and keeps the previous ones in `Previous version`.
The app ships as a folder (`Toyota Garage.exe` plus `app files`), which starts much faster than a single exe.
