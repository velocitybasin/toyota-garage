"""Diagnosis: the v1.1.1 swap script, started the way the app starts it (no console)"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "old_updater.py")).read().replace("from . import VERSION", 'VERSION = "0"')
g = {"__name__": "old"}
exec(src, g)
folder = os.path.abspath(sys.argv[1])
g["running_exe"] = lambda: os.path.join(folder, "Toyota Garage.exe")
real = subprocess.Popen


def popen(args, **kw):
    if sys.argv[2] == "log":
        s = open(args[2]).read().replace("@echo off", "@echo on")
        open(args[2], "w").write(s)
        args = 'cmd.exe /c ""%s" > "%s" 2>&1"' % (args[2], os.path.abspath("log.txt"))
    p = real(args, **kw)
    time.sleep(1)
    open("rc.txt", "w").write("%s -> after 1 s: %s" % (args, p.poll()))
    return p


g["subprocess"] = type("S", (), {"Popen": staticmethod(popen), "CREATE_NO_WINDOW": 0x08000000, "DETACHED_PROCESS": 8})
g["install_on_exit"](os.path.join(folder, g["STAGE"]))
