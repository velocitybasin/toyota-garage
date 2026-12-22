"""Windows only: start a built app, press "Install and restart" through WebView2's debugging port, and see that the
new version ends up running.  python update_check.py <folder with Toyota Garage.exe>"""
import os
import subprocess
import sys
import time

import psutil
from playwright.sync_api import sync_playwright

folder = os.path.abspath(sys.argv[1])
exe = os.path.join(folder, "Toyota Garage.exe")
os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--remote-debugging-port=9222"


def show(when):
    print("----", when, time.strftime("%H:%M:%S"))
    print("folder:", sorted(os.listdir(folder)))
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        if (p.info["name"] or "").lower() in ("toyota garage.exe", "cmd.exe", "tasklist.exe", "find.exe", "timeout.exe", "robocopy.exe"):
            print("  ", p.info["pid"], p.info["ppid"], p.info["name"], " ".join(p.info["cmdline"] or [])[:160])
    sys.stdout.flush()


def page_of(pw):
    for _ in range(25):
        try:
            b = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
            pages = [p for c in b.contexts for p in c.pages]
            if pages:
                pages[0].wait_for_function("window.pywebview && window.pywebview.api && window.pywebview.api.update_info", timeout=20000)
                return pages[0]
        except Exception as e:
            last = e
        time.sleep(1)
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        if (p.info["name"] or "").lower() in ("msedgewebview2.exe", "toyota garage.exe"):
            print(p.info["pid"], " ".join(p.info["cmdline"] or [])[:1200])
    from PIL import ImageGrab
    ImageGrab.grab().save("screen.png")
    raise SystemExit("no window: %s" % last)


size = os.path.getsize(exe)
old = subprocess.Popen([exe])
with sync_playwright() as pw:
    page = page_of(pw)
    print("running:", page.evaluate("pywebview.api.update_info()"))
    try:
        print("install:", page.evaluate("pywebview.api.install_update()"))
    except Exception as e:
        print("install ended with", str(e)[:200])
for s in (2, 5, 10, 20, 20):
    time.sleep(s)
    show("%d s later" % s)
    print("   old process:", "ended with %s" % old.returncode if old.poll() is not None else "STILL RUNNING")
with sync_playwright() as pw:
    print("now running:", page_of(pw).evaluate("pywebview.api.update_info()"))
ok = os.path.getsize(exe) != size and not os.path.isdir(os.path.join(folder, "Update (unpacking)"))
print("UPDATED" if ok else "NOT UPDATED")
sys.exit(not ok)
