"""Start Toyota Garage (python run.py, or the .exe PyInstaller makes from this file)"""
import os
import sys


def unblock_app_files():
    """Windows marks files unzipped from a download as "from the internet" (a Zone.Identifier stream), and .NET
    then refuses to load the window's DLL (Python.Runtime.dll).  Remove that mark from the app's own files
    before anything loads them; a file that can't be changed is left as it is."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    here = os.path.dirname(os.path.abspath(sys.executable))
    folder = getattr(sys, "_MEIPASS", None) or os.path.join(here, "app files")
    for dirpath, _, filenames in os.walk(folder):
        for f in filenames:
            if f.lower().endswith((".dll", ".pyd", ".exe")):
                try:
                    os.remove(os.path.join(dirpath, f) + ":Zone.Identifier")
                except OSError:
                    pass


if __name__ == "__main__":
    unblock_app_files()
    from toyota_manuals.main import main
    main()
