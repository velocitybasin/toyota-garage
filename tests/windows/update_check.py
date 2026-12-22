"""Windows only, on a build machine: start a built app, press the update bar's "Install and restart" and see that the
new version ends up running.  WebView2's debugging port must be on (see .github/workflows/build.yml).

python update_check.py <app folder> <new version's zip> <its version>

The app must be built with its GitHub address pointing at http://127.0.0.1:8099, which this script answers."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import psutil
from playwright.sync_api import sync_playwright

folder, new_zip, version = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
exe = os.path.join(folder, "Toyota Garage.exe")
mine = os.path.join(folder, "my own file.txt")
READY = "window.pywebview && window.pywebview.api && window.pywebview.api.update_info"


class GitHub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        if self.path == "/zip":
            with open(new_zip, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile)
        else:
            self.wfile.write(json.dumps({"tag_name": "v" + version, "assets": [
                {"name": "app.zip", "url": "http://127.0.0.1:8099/zip"}]}).encode())

    def log_message(self, *a):
        pass


def apps():
    return [p for p in psutil.process_iter(["name", "exe"]) if p.info["name"] == "Toyota Garage.exe"]


def window(pw, seconds=45):
    end = time.time() + seconds
    while True:
        try:
            b = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
            page = b.contexts[0].pages[0]
            page.wait_for_function(READY, timeout=15000)
            return page
        except Exception:
            if time.time() > end:
                raise
            time.sleep(1)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8099), GitHub).serve_forever, daemon=True).start()
with open(mine, "w") as fh:
    fh.write("mine")
old = subprocess.Popen([exe])
with sync_playwright() as pw:
    page = window(pw)
    print("started:", page.evaluate("pywebview.api.update_info()")["result"]["version"], flush=True)
    page.click("#update-bar-install", timeout=20000)
print("old one ended with", old.wait(60), flush=True)
with sync_playwright() as pw:
    got = window(pw).evaluate("pywebview.api.update_info()")["result"]["version"]
print("now running:", got)
time.sleep(5)
left = sorted(os.listdir(folder))
print("folder:", left)
print("programs:", [p.info["exe"] for p in apps()])
ok = (got == version and "Update (unpacking)" not in left and "Previous version" in left and os.path.isfile(mine)
      and [os.path.normcase(p.info["exe"]) for p in apps()] == [os.path.normcase(exe)])
for p in apps():
    p.kill()
sys.exit(0 if ok else "The update didn't end as it should.")
