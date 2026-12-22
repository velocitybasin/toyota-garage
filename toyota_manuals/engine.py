"""Runs tis-clone's Python scripts inside the app.

tis-clone's scripts expect a Linux shell: they read ~/.tis/tis-clone.cfg through `sh`, log through `tee`, ask
for the 2FA code on /dev/tty and call each other as programs.  This module loads them as ordinary Python
modules and swaps those pieces out:

- the settings come from the job that's running (a thread-local cfg dict), not from tis-clone.cfg
- print() output from a job goes to that job's log and progress display (a thread-routed sys.stdout)
- an expired TIS session asks the app's login window for a new 2FA code instead of /dev/tty
- calls to other scripts run them in-process
"""

import argparse
import importlib.util
import io
import os
import shutil
import subprocess as real_subprocess
import sys
import threading
import types

HERE = os.path.dirname(os.path.abspath(__file__))
TISCLONE = os.path.join(HERE, "tisclone")
SCRIPTS = os.path.join(TISCLONE, "scripts")
FRAMEWORK = os.path.join(TISCLONE, "website-framework")
WEBSITE = os.environ.get("TM_TIS_URL") or "https://techinfo.toyota.com"    # TM_TIS_URL: for testing only

_local = threading.local()
_argv_lock = threading.RLock()


# ---- output routing ---------------------------------------------------------------------------------

class _Router(io.TextIOBase):
    """sys.stdout/sys.stderr: each thread's writes go to the sink it set with output_to(), else to the app log"""

    def __init__(self, fallback):
        self.fallback = fallback

    def write(self, s):
        sink = getattr(_local, "sink", None)
        try:
            (sink or self.fallback)(s)
        except Exception:
            pass
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False

    @property
    def buffer(self):
        router = self

        class _Bytes:
            def write(self, b):
                router.write(b.decode("utf-8", "replace"))
                return len(b)

            def flush(self):
                pass
        return _Bytes()

    @property
    def encoding(self):
        return "utf-8"


def install_output(fallback):
    """Route print() output by thread from now on.  fallback(text) gets output no thread claimed"""
    router = _Router(fallback)
    sys.stdout = router
    sys.stderr = router


class output_to:
    """with output_to(fn): print() in this thread calls fn(text)"""

    def __init__(self, sink):
        self.sink = sink

    def __enter__(self):
        self.old = getattr(_local, "sink", None)
        _local.sink = self.sink

    def __exit__(self, *exc):
        _local.sink = self.old


def current_cfg():
    cfg = getattr(_local, "cfg", None)
    if cfg is None:
        raise RuntimeError("no car folder selected for this TIS request")
    return dict(cfg)


class using_cfg:
    """with using_cfg(cfg): the scripts in this thread use cfg as their tis-clone.cfg"""

    def __init__(self, cfg):
        self.cfg = cfg

    def __enter__(self):
        self.old = getattr(_local, "cfg", None)
        _local.cfg = self.cfg

    def __exit__(self, *exc):
        _local.cfg = self.old


def make_cfg(download_to, cookies, wait):
    """The tis-clone.cfg settings for one car folder"""
    return {
        "COOKIES": cookies,
        "DOWNLOAD_TO": download_to,
        "FSM_URLBASE": os.path.join(download_to, "techinfo.toyota.com"),
        "WEBSITE": WEBSITE,
        "SCRIPT_BASE": SCRIPTS,
        "TIS_LOG": os.path.join(download_to, "tis-clone.log"),
        "TIS_WAIT": str(wait),
        "BASE": TISCLONE,
    }


# ---- login hook ---------------------------------------------------------------------------------------

class Hooks:
    """Set by the app.  request_login(reason) blocks until the user has logged in again (True) or given up"""
    request_login = staticmethod(lambda reason: False)
    on_record = staticmethod(lambda status, path, size, note: None)
    cancelled = staticmethod(lambda: False)


class Cancelled(Exception):
    """The user stopped the download"""


# ---- loading the scripts ------------------------------------------------------------------------------

_modules = {}
_load_lock = threading.Lock()


def _load_file(name):
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)        # for "from tislog import tee_to_log"
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(SCRIPTS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if hasattr(mod, "tee_to_log"):
        mod.tee_to_log = lambda cfg: None
    return mod


def script(name):
    """tis-clone's scripts/<name>.py as a module, patched to run in the app"""
    with _load_lock:
        if not _modules:
            _load_all()
        return _modules[name]


def _load_all():
    fetch = _load_file("tis-fetch")
    _patch_fetch(fetch)
    _modules["tis-fetch"] = fetch

    refsearch = _load_file("tis-refsearch")
    refsearch.tis_fetch = fetch
    _modules["tis-refsearch"] = refsearch

    lookup = _load_file("tis-lookup")
    lookup.tis_refsearch = refsearch
    _modules["tis-lookup"] = lookup

    frm = _load_file("tis-frm")
    frm.tis_refsearch = refsearch
    frm.subprocess = _SubprocessShim()
    _modules["tis-frm"] = frm

    verify = _load_file("tis-verify")
    verify.load_cfg = current_cfg
    _modules["tis-verify"] = verify

    for name in ("toc2html", "toc2topic", "build-index", "build-search"):
        _modules[name] = _load_file(name)
    _modules["build-index"].fsm_urlbase = lambda: current_cfg()["FSM_URLBASE"]
    _modules["build-search"].fsm_urlbase = lambda: current_cfg()["FSM_URLBASE"]


def _patch_fetch(fetch):
    fetch.load_cfg = current_cfg
    Base = fetch.Fetcher

    class AppFetcher(Base):
        """tis-fetch's downloader, asking the app's login window for a new code when the session dies"""

        def new_session(self):
            super().new_session()
            self._cookie_mtime = _mtime(self.cfg["COOKIES"])

        def newer_login(self):
            """The app logged in again (ie: Renew) since this downloader read the cookies"""
            return _mtime(self.cfg["COOKIES"]) > getattr(self, "_cookie_mtime", 0) + 0.5

        def save_cookies(self):
            if self.newer_login():
                self.new_session()          # don't write the old session over the new login
                return
            super().save_cookies()
            self._cookie_mtime = _mtime(self.cfg["COOKIES"])

        def relogin(self):
            if self.args.no_relogin:
                return False
            if self.newer_login():
                self.new_session()
                if self.session_ok():
                    print("*** Using the new login ***", flush=True)
                    return True
            reason = "TIS ended the session, so the download is paused."
            while True:
                if not Hooks.request_login(reason):
                    return False
                self.new_session()
                if self.session_ok():
                    self.counts["relogin"] += 1
                    print("*** Logged in again, resuming ***", flush=True)
                    return True
                reason = "That login didn't work with TIS.  Please try again with a new code."

        def record(self, path, status, size=0, note=""):
            super().record(path, status, size, note)
            Hooks.on_record(status, path, size, note)

        def fetch(self, url, path):
            if Hooks.cancelled():
                raise Cancelled()
            return super().fetch(url, path)

    fetch.Fetcher = AppFetcher


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


class _SubprocessShim:
    """What tis-frm.py calls through `subprocess`: other scripts run in-process, cp is shutil"""

    def call(self, cmd, stdout=None, stdin=None):
        return self._run(cmd, stdout)

    def run(self, cmd, capture_output=False, text=False, **kw):
        buf = io.StringIO()
        rc = self._run(cmd, buf)
        out = buf.getvalue()
        return types.SimpleNamespace(returncode=rc, stdout=out if text else out.encode())

    def _run(self, cmd, stdout):
        prog = os.path.basename(cmd[0])
        if prog == "cp":
            src, dst = cmd[1], cmd[2]
            src = os.path.join(FRAMEWORK, "index.html") if src.endswith(os.path.join("website-framework", "index.html")) else src
            shutil.copy(src, dst)
            return 0
        if prog == "tis-fetch.py":
            return fetch_main(cmd[1:])
        if prog.endswith(".py"):
            return run_main(prog[:-3], cmd[1:], stdout)
        if prog == "build-pdfidx.sh" or prog == "tis-pdfbook.py":
            print("(skipping %s: the app doesn't make PDFs)" % prog)
            return 1
        return real_subprocess.call(cmd, stdout=stdout)


def script_extra(name):
    """A script that isn't loaded up front (the PDF ones need pikepdf)"""
    with _load_lock:
        if not _modules:
            _load_all()
        if name not in _modules:
            _modules[name] = _load_file(name)
        return _modules[name]


def run_main(name, argv, stdout=None):
    """Run a script's main() with argv, its output to the file object stdout if given.  Returns the exit status"""
    return run_main_mod(script(name), argv, stdout, name)


def run_main_mod(mod, argv, stdout=None, name="script"):
    with _argv_lock:
        old = sys.argv
        sys.argv = [name + ".py"] + list(argv)
        try:
            if stdout is not None:
                with output_to(stdout.write):
                    rc = mod.main()
            else:
                rc = mod.main()
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else (0 if e.code is None else (print(e.code) or 1))
        finally:
            sys.argv = old
    return rc or 0


def fetch_args(**kw):
    """The argparse result tis-fetch.py's Fetcher expects"""
    args = dict(manifest=None, wait=None, requisites=True, base=None, scope="/t3Portal/", no_relogin=False,
                insecure=False, quiet=True, check=False)
    args.update(kw)
    return argparse.Namespace(**args)


def fetch(items, **kw):
    """tis-fetch.py items: returns 0 (done), 1 (some FAILED), 75 (logged out), 130 (stopped)"""
    tf = script("tis-fetch")
    cfg = current_cfg()
    args = fetch_args(**kw)
    args.wait = tf.wait_of(cfg, args.wait)
    if args.base:
        args.base = tf.urllib.parse.urljoin(cfg["WEBSITE"] + "/", args.base)
    os.makedirs(cfg["FSM_URLBASE"], exist_ok=True)
    f = tf.Fetcher(cfg, args)
    try:
        rc = f.run(list(items))
    except Cancelled:
        f.save_cookies()
        rc = 130
    finally:
        f.manifest.close()
    f.summary()
    return rc


def fetch_main(argv):
    """tis-fetch.py's command line, as tis-frm.py uses it"""
    quiet = "-q" in argv
    items = [a for a in argv if not a.startswith("-")]
    return fetch(items, quiet=quiet)
