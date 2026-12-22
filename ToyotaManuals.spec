# PyInstaller spec: build.bat runs "pyinstaller ToyotaManuals.spec" and makes the folder dist\Toyota Garage
# (Toyota Garage.exe plus its "app files").  A folder starts much faster than one big exe, which Windows has
# to unpack to a temp folder on every start.
import os

block_cipher = None
here = os.path.abspath(".")

# tis-clone's scripts are loaded at run time from files, so PyInstaller can't see what they import
hidden = ["argparse", "collections", "concurrent.futures", "glob", "hashlib", "html", "html.parser",
          "importlib.util", "io", "json", "shlex", "signal", "xml.etree.ElementTree", "xml.sax.saxutils",
          "http.server", "gzip", "urllib.parse", "requests", "pystray._win32", "keyring.backends.Windows",
          "win32ctypes.core", "pikepdf", "sqlite3", "openpyxl", "pypdf", "csv"]

a = Analysis(
    ["run.py"],
    pathex=[here],
    datas=[("toyota_manuals/ui", "toyota_manuals/ui"), ("toyota_manuals/tisclone", "toyota_manuals/tisclone")],
    hiddenimports=hidden,
    excludes=["tkinter", "numpy", "pandas", "matplotlib"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [],
    [("X utf8_mode=1", None, "OPTION")],
    exclude_binaries=True,
    name="Toyota Garage",
    icon="icon.ico",
    console=False,
    upx=False,
    contents_directory="app files",
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name="Toyota Garage", upx=False)
