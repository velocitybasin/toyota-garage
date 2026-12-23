"""The app's moving parts, without any window: the download queue, logging in, looking cars up on TIS, and
the local web servers the viewer reads each car's manuals from."""

import collections
import datetime
import functools
import http.server
import os
import re
import threading
import time
import traceback

from . import datafile, engine, garage as garage_mod, history, job, library, login, pdfs, schedule, search as search_mod, settings as settings_mod, userdata

LOOKUP_SECTIONS = [
    ("rm", "Repair manual"), ("ewd", "Wiring diagrams"), ("bm", "Body/collision repair"), ("nm", "New car features"),
]


class Notifier:
    """Set by the window code: notify(title, message) shows a Windows notification"""
    notify = staticmethod(lambda title, message: None)
    show_window = staticmethod(lambda: None)


class AppLog:
    """The last lines of output, for the activity panel, and the app's own log file"""

    def __init__(self):
        self.lines = collections.deque(maxlen=400)
        self.lock = threading.Lock()
        self.partial = ""
        try:
            self.fh = open(os.path.join(settings_mod.app_dir(), "app.log"), "a", encoding="utf-8")
        except OSError:
            self.fh = None

    def write(self, text):
        with self.lock:
            if self.fh:
                try:
                    self.fh.write(text)
                    self.fh.flush()
                except OSError:
                    pass
            text = self.partial + text
            parts = text.split("\n")
            self.partial = parts.pop()
            for p in parts:
                p = p.strip("\a\r")
                if p.strip():
                    self.lines.append(p)

    def tail(self, n=60):
        with self.lock:
            return list(self.lines)[-n:]


class Core:
    def __init__(self):
        self.settings = settings_mod.Settings()
        self.library = library.Library(self.settings)
        self.log = AppLog()
        engine.install_output(self.log.write)
        engine.Hooks.request_login = self._request_login
        engine.Hooks.on_record = self._on_record
        engine.Hooks.cancelled = lambda: self.stop_flag.is_set()

        # login
        self.login_lock = threading.Lock()
        self.login_needed = None            # reason text while something waits for a login
        self.login_waiters = 0
        self.login_done = threading.Condition()
        self.login_result = None
        self.login_session = None
        self.logged_in_at = None

        # download queue
        self.queue_lock = threading.RLock()
        self.stop_flag = threading.Event()
        self.wake = threading.Event()
        self.paused = False
        self.paused_for_login = False
        self.current = None                 # {"car": path, "job": Job, ...progress}
        self.job_log = collections.deque(maxlen=300)
        self.last_results = {}              # car path -> (rc, message, time)
        self.imports = {}                   # import progress by destination
        self.worker = threading.Thread(target=self._worker, daemon=True, name="downloads")
        self.worker.start()

        self.garage = garage_mod.Garage()
        self.servers = {}                   # car path -> (server, port)
        self.lookup_rs = None
        self.logged_in = None               # None: don't know yet
        self.renew_warned = False
        self.userdata = userdata.UserData()
        self.daily_copy()
        self.search = search_mod.Search()
        self.index_wake = threading.Event()
        self.pdf_task = None
        threading.Thread(target=self.check_session, daemon=True, name="session check").start()
        threading.Thread(target=self._indexer, daemon=True, name="search index").start()
        threading.Thread(target=self._session_timer, daemon=True, name="session timer").start()
        threading.Thread(target=self._copy_timer, daemon=True, name="daily copy").start()

    # ---- the daily copy of your data ------------------------------------------------------------------

    def daily_copy(self):
        """Copy the data files if today's copy isn't there yet (see datafile.py)"""
        try:
            datafile.daily_copy(settings_mod.app_dir())
        except Exception:
            self.log.write("The daily copy of your data failed:\n" + traceback.format_exc())

    def _copy_timer(self):
        while True:
            time.sleep(3600)
            self.daily_copy()

    # ---- search index ---------------------------------------------------------------------------------

    def _indexer(self):
        time.sleep(3)
        while True:
            for car in self.library.cars():
                if self.current and os.path.normcase(self.current["car"]) == os.path.normcase(car.path):
                    continue            # indexed when its download finishes
                try:
                    with engine.output_to(self.log.write):
                        n = self.search.index_car(car)
                    if n:
                        self.log.write("Search: indexed %d pages of %s\n" % (n, car.name))
                except Exception:
                    self.log.write(traceback.format_exc())
            self.index_wake.wait(600)
            self.index_wake.clear()

    # ---- the TIS session clock ------------------------------------------------------------------------

    def session_age(self):
        t = self.settings["logged_in_at"]
        return time.time() - t if t and self.logged_in else None

    def _session_timer(self):
        """Warn before TIS's session limit, while something is downloading, so the login can be renewed at a
        good moment instead of the download stopping later"""
        while True:
            time.sleep(60)
            age = self.session_age()
            limit = float(self.settings["session_hours"]) * 3600
            if age and age > limit - 30 * 60 and self.current and not self.renew_warned and not self.login_needed:
                self.renew_warned = True
                Notifier.notify("TIS login ends soon", "Your TIS login is %.1f hours old and TIS ends it at about %g "
                                "hours. Open Toyota Garage and click Renew to keep downloading without a stop."
                                % (age / 3600, float(self.settings["session_hours"])))

    def other_sessions(self):
        """Downloads elsewhere using TIS right now (tis-clone in Ubuntu): logging in here would end their session"""
        found = []
        for it in self.library.find_imports() if os.name == "nt" else []:
            if not it.get("wsl"):
                continue
            for f in ("MANIFEST", "tis-clone.log"):
                try:
                    if time.time() - os.path.getmtime(os.path.join(it["path"], f)) < 20 * 60:
                        found.append(it["name"])
                        break
                except OSError:
                    pass
        return found

    def check_session(self):
        """Does the saved TIS session still work?  (One small request; it doesn't log in)"""
        if not os.path.isfile(self.settings.cookies):
            self.logged_in = False
            return False
        try:
            rs, cfg = self._rs()
            with engine.using_cfg(cfg), engine.output_to(self.log.write):
                self.logged_in = rs.fetcher.session_problem() is None
        except Exception:
            self.logged_in = False
        return self.logged_in

    def _on_record(self, status, path, size, note):
        cur = self.current
        j = cur.get("job") if cur else None
        if j is not None:
            j.on_record(status, path, size, note)

    # ---- settings -------------------------------------------------------------------------------------

    def cfg_for(self, folder):
        cfg = engine.make_cfg(folder, self.settings.cookies, self.settings["wait"])
        cfg["SIID"] = self.settings["siid"]
        return cfg

    # ---- login ----------------------------------------------------------------------------------------

    def _request_login(self, reason):
        """Called from a download or lookup thread when TIS has logged us out: wait for the user to log in"""
        self.logged_in = False
        with self.login_done:
            self.login_needed = reason
            self.login_waiters += 1
            self.login_result = None
        Notifier.notify("TIS login needed", "TIS logged you out. Open Toyota Garage and enter a new 2FA code "
                        "to carry on downloading.")
        with self.login_done:
            while self.login_result is None:
                self.login_done.wait(1)
                if self.stop_flag.is_set() and threading.current_thread() is self.worker:
                    self.login_waiters -= 1
                    if not self.login_waiters:
                        self.login_needed = None
                    return False
            ok = self.login_result
            self.login_waiters -= 1
            if not self.login_waiters:
                self.login_needed = None
                self.login_result = None
            return ok

    def _login_finished(self, ok):
        with self.login_done:
            if self.login_waiters:
                self.login_result = ok
                self.login_done.notify_all()

    def login_defaults(self):
        u = self.settings["username"]
        return {"username": u, "has_password": bool(settings_mod.get_password(u)), "mfa_choice": self.settings["mfa_choice"],
                "remember": self.settings["remember_password"], "reason": self.login_needed,
                "other_sessions": self.other_sessions(), "logged_in": self.logged_in}

    def login_start(self, username, password, remember):
        username = username.strip()
        if not password:
            password = settings_mod.get_password(username)
        if not username or not password:
            raise login.LoginError("Please type your TIS username and password.")
        s = login.LoginSession(self.settings.cookies)
        choices = s.start(username, password)
        self.login_session = s
        self.settings.update({"username": username, "remember_password": bool(remember)})
        if remember:
            settings_mod.set_password(username, password)
        else:
            settings_mod.set_password(username, "")
        if choices == []:               # no code needed
            s.finish("")
            self._logged_in()
            return {"done": True}
        return {"choices": choices or [], "default": min(self.settings["mfa_choice"], max(0, len(choices or [1]) - 1))}

    def login_choose(self, index):
        if not self.login_session:
            raise login.LoginError("Start the login again.")
        self.login_session.choose(int(index))
        self.settings["mfa_choice"] = int(index)
        return True

    def login_finish(self, code):
        if not self.login_session:
            raise login.LoginError("Start the login again.")
        self.login_session.finish(code)
        self._logged_in()
        return True

    def _logged_in(self):
        self.login_session = None
        self.logged_in_at = time.time()
        self.settings["logged_in_at"] = self.logged_in_at
        self.renew_warned = False
        self.logged_in = True
        self.lookup_rs = None
        self._login_finished(True)
        self.paused_for_login = False
        self.wake.set()

    def login_cancel(self):
        self.login_session = None
        self._login_finished(False)

    # ---- looking a car up on TIS --------------------------------------------------------------------

    def _rs(self):
        if self.lookup_rs is None:
            folder = os.path.join(settings_mod.app_dir(), "lookup")
            os.makedirs(folder, exist_ok=True)
            cfg = self.cfg_for(folder)
            with engine.using_cfg(cfg):
                rs_mod = engine.script("tis-refsearch")
                self.lookup_rs = (rs_mod.RefSearch(cfg, float(self.settings["wait"])), cfg)
        return self.lookup_rs

    def _with_rs(self, fn):
        rs, cfg = self._rs()
        with engine.using_cfg(cfg), engine.output_to(self.log.write):
            try:
                return fn(rs)
            except SystemExit:
                raise login.LoginError("You need to log in to TIS first.")
            finally:
                try:
                    rs.fetcher.save_cookies()
                except Exception:
                    pass

    def models(self, make):
        return self._with_rs(lambda rs: rs.vehicles("model", make))

    def years(self, make, model):
        return sorted(self._with_rs(lambda rs: rs.vehicles("year", model, make)), reverse=True)

    def find_manuals(self, make, model, year):
        lookup = engine.script("tis-lookup")
        rs_mod = engine.script("tis-refsearch")

        def run(rs):
            try:
                return rs.retrying(lookup.codes, rs, make, model, year)
            except rs_mod.SearchFailed as e:
                raise login.LoginError(str(e))
        found, others = self._with_rs(run)
        sections = []
        for key, title in LOOKUP_SECTIONS:
            c = found.get(key)
            if not c:
                continue
            best = c.most_common(1)[0][0]
            also = [p + code for (p, code), n in c.most_common() if code != best[1]]
            sections.append({"key": key, "title": title, "code": best[1], "pub": best[0] + best[1], "also": also})
        docs = []
        for key in ("rm", "nm", "bm"):
            c = found.get(key)
            if c:
                best = c.most_common(1)[0][0][1]
                docs += [p + code for (p, code), n in c.most_common() if code != best]
        docs += [o for o in others if o not in docs]
        return {"sections": sections, "docs": docs, "ref": "%s:%s:%s" % (make, model.replace(" ", "_"), year),
                "name": "%s %s %s" % (year, make.title(), library.nice_model(model))}

    def add_car(self, name, make, model, year, sections, docs, extras):
        """Make the car's folder and queue it.  sections: {"rm": code, ...} of the ones ticked"""
        options = {"code": "", "rm": "", "ewd": "", "bm": "", "nm": "", "docs": list(docs),
                   "ref": "%s:%s:%s" % (make, model.replace(" ", "_"), year),
                   "no_ref": not extras.get("ref"), "no_sb": not extras.get("sb"), "no_frm": not extras.get("frm")}
        for k, code in sections.items():
            options[k] = code
        if options["no_ref"] and (extras.get("sb") or extras.get("frm")):
            # tis-clone ties bulletins and labor times to --ref; ask for it and leave out the reference documents
            options["no_ref"] = False
            options["no_refdocs"] = True
        car = self.library.new_car_folder(name)
        car.save_meta(name=name, make=make, model=model, year=year,
                      added=datetime.date.today().isoformat(), options=options)
        job.State(car.path).start(job.format_args(options))
        self.enqueue(car.path)
        return car.path

    # ---- the download queue ----------------------------------------------------------------------------

    def queue(self):
        return list(self.settings["queue"])

    def enqueue(self, path, refresh=False):
        with self.queue_lock:
            q = [p for p in self.settings["queue"] if os.path.normcase(p) != os.path.normcase(path)]
            q.append(path)
            self.settings["queue"] = q
            if refresh:
                car = library.Car(path)
                car.save_meta(refresh=True)
        self.wake.set()

    def dequeue(self, path):
        with self.queue_lock:
            if self.current and os.path.normcase(self.current["car"]) == os.path.normcase(path):
                self.stop_flag.set()
            self.settings["queue"] = [p for p in self.settings["queue"] if os.path.normcase(p) != os.path.normcase(path)]

    def move_up(self, path):
        with self.queue_lock:
            q = self.settings["queue"]
            i = next((i for i, p in enumerate(q) if p == path), None)
            if i:
                q[i - 1], q[i] = q[i], q[i - 1]
                self.settings["queue"] = q

    def hold(self, path):
        """Pause one car: take it out of the queue (stopping it if it's the one downloading).  Resume puts it back"""
        self.dequeue(path)

    def fix_car(self, path):
        """Try the pages that failed again: every step runs again, skipping what's already there"""
        job.State(path).unfinish()
        self.paused = False
        self.enqueue(path)

    def make_pdfs(self, path):
        if self.pdf_task and not self.pdf_task.get("done"):
            raise login.LoginError("PDFs are already being made for %s." % self.pdf_task["name"])
        if not pdfs.find_wkhtmltopdf():
            raise login.LoginError("Making PDFs needs wkhtmltopdf, a free program.  Install it from "
                                   "wkhtmltopdf.org/downloads.html (the Windows 64-bit installer), then try again.")
        car = library.Car(path)
        task = {"car": path, "name": car.name, "done": False, "step_label": "Making PDFs", "item_label": "",
                "item_done": 0, "item_total": 0, "rc": None}
        self.pdf_task = task

        def run():
            with engine.output_to(self.log.write):
                try:
                    task["rc"] = pdfs.make_pdfs(self.cfg_for(path), lambda t: self.log.write(t + "\n"),
                                                progress=lambda **kw: task.update(kw))
                    j = job.Job(path, self.cfg_for(path), log=lambda t: self.log.write(t + "\n"))
                    with engine.using_cfg(j.cfg):
                        j.build_index()
                except Exception:
                    self.log.write(traceback.format_exc())
                    task["rc"] = 1
            task["done"] = True
            Notifier.notify("PDFs ready" if task["rc"] == 0 else "PDFs finished with problems",
                            "%s: the PDFs are in its PDFs folder." % car.name)
        threading.Thread(target=run, daemon=True, name="pdfs").start()
        return True

    def pause(self):
        self.paused = True
        self.stop_flag.set()

    def resume(self):
        self.paused = False
        self.wake.set()

    def busy(self):
        return bool(self.current) or bool(self.imports_running())

    def _worker(self):
        while True:
            self.wake.wait(5)
            self.wake.clear()
            if self.paused or self.paused_for_login:
                continue
            q = self.queue()
            if not q:
                continue
            path = q[0]
            if not os.path.isdir(path):
                self.dequeue(path)
                continue
            self.stop_flag.clear()
            rc = self._run_car(path)
            if rc == job.EXIT_STOPPED or rc == job.EXIT_SESSION:
                # Stopped by the user (pause / remove), or logged out with the login cancelled: wait for them
                if rc == job.EXIT_SESSION:
                    self.paused_for_login = True
                continue
            self.dequeue(path)
            self.wake.set()

    def _run_car(self, path):
        car = library.Car(path)
        cur = {"car": path, "name": car.name, "steps": [], "step_index": 0, "step_label": "Starting",
               "item_done": 0, "item_total": 0, "item_label": "", "bytes": 0, "started": time.time()}
        self.current = cur
        self.job_log.clear()

        history = collections.deque(maxlen=400)

        def progress(**kw):
            if "bytes_added" in kw:
                cur["bytes"] += kw.pop("bytes_added")
            if "step_index" in kw and kw["step_index"] != cur.get("step_index"):
                history.clear()
            cur.update(kw)
            if "item_done" in kw and cur.get("item_total"):
                now = time.time()
                history.append((now, cur["item_done"]))
                while len(history) > 2 and now - history[0][0] > 300:
                    history.popleft()
                t0, d0 = history[0]
                rate = (cur["item_done"] - d0) / (now - t0) if now - t0 > 20 else 0
                cur["eta"] = (cur["item_total"] - cur["item_done"]) / rate if rate > 0 else None

        def log(text):
            self.log.write(text + "\n")

        def sink(text):
            self.log.write(text)
            try:
                with open(os.path.join(path, "tis-clone.log"), "a", encoding="utf-8") as fh:
                    fh.write(text)
            except OSError:
                pass

        refresh = bool(car.meta.get("refresh"))
        options = car.meta.get("options")
        j = job.Job(path, self.cfg_for(path), None, log=log, progress=progress,
                    cancelled=lambda: self.stop_flag.is_set())
        cur["job"] = j
        rc = 1
        with engine.output_to(sink):
            print("===== %s start: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), "Toyota Manuals app" + (" (check for updates)" if refresh else "")))
            try:
                rc = j.run(refresh=refresh)
            except Exception:
                print(traceback.format_exc())
                rc = 1
            print("===== %s exit %d" % (time.strftime("%Y-%m-%d %H:%M:%S"), rc))
        self.current = None
        messages = {0: "Finished", 1: "Finished, but some files didn't download (Resume retries them)",
                    job.EXIT_SESSION: "Paused: log in to TIS to carry on", job.EXIT_STOPPED: "Paused"}
        self.last_results[path] = (rc, messages.get(rc, "Stopped (error %s)" % rc), time.time())
        if rc in (0, 1):
            car = library.Car(path)
            kw = {"updated": datetime.date.today().isoformat()}
            if refresh:
                kw["refresh"] = False
            car.save_meta(**kw)
            car.size(refresh=True)
            car.kinds(refresh=True)
            self.index_wake.set()
            Notifier.notify("Download finished" if rc == 0 else "Download finished with gaps",
                            "%s: %s" % (car.name, messages[rc]))
        return rc

    def status(self):
        cur = self.current
        if cur:
            cur = {k: v for k, v in cur.items() if k != "job"}
        return {"current": cur, "queue": self.queue(), "paused": self.paused, "paused_for_login": self.paused_for_login, "logged_in": self.logged_in,
                "session_age": self.session_age(), "session_hours": self.settings["session_hours"],
                "indexing": dict(self.search.progress), "pdf": self.pdf_task, "login_needed": self.login_needed,
                "results": {k: {"rc": v[0], "message": v[1], "time": v[2]} for k, v in self.last_results.items()},
                "imports": dict(self.imports), "log": self.log.tail(40)}

    # ---- import ---------------------------------------------------------------------------------------

    def imports_running(self):
        return [k for k, v in self.imports.items() if not v.get("done")]

    def import_car(self, src, copy=True):
        self.library.unhide(src)
        if not copy or library.is_combined_site(src):
            self.library.link(src)
            self.index_wake.set()
            return src
        car = library.Car(src)
        name = car.name
        dst = self.library.new_car_folder(name).path
        state = {"name": name, "src": src, "done": False, "files": 0, "total": 0, "error": None}
        self.imports[dst] = state

        def run():
            def progress(done, total):
                state.update(files=done, total=total)
            try:
                library.copy_car(src, dst, progress)
                c = library.Car(dst)
                c.save_meta(name=name, imported_from=src)
                c.size(refresh=True)
                c.kinds(refresh=True)
                self.index_wake.set()
                # tis-clone's files name WSL paths in places only it reads; the website itself is relative.
                # Unfinished downloads carry on here.
                # An unfinished download isn't started here: WSL may still be using the TIS session.  The
                # library shows it with a Resume button.
            except Exception as e:
                state["error"] = str(e)
            state["done"] = True
            Notifier.notify("Import finished", "%s is in your library." % name)
        threading.Thread(target=run, daemon=True, name="import").start()
        return dst

    # ---- viewer servers -------------------------------------------------------------------------------

    def serve(self, site):
        """http://127.0.0.1:PORT/ for a website (a car's techinfo.toyota.com, shared by the cars of a combined
        site).  The manuals need a web server: they load pages with JavaScript, and the wiring diagram viewer
        is a .jsp page"""
        key = os.path.normcase(site)
        if key in self.servers:
            return self.servers[key][1]
        path = site
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(ManualHandler, directory=site))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True, name="serve " + path).start()
        self.servers[key] = (server, port)
        return port

    def remove_car(self, car_id, delete_files=False):
        """Take a car out of My cars.  Its files stay, unless delete_files and the car is one the app keeps
        in its library folder: then they go to the Recycle Bin"""
        car = self.library.get(car_id)
        if car is None:
            return False
        if self.current and os.path.normcase(self.current["car"]) == os.path.normcase(car.path):
            raise login.LoginError("That car is downloading. Stop it in Downloads first.")
        self.dequeue(car.path)
        try:
            self.search.forget_car(car.path)
        except Exception:
            self.log.write(traceback.format_exc())
        inside = os.path.normcase(os.path.dirname(car.path)) == os.path.normcase(self.library.root)
        if delete_files and not car.combined and not car.linked and inside:
            recycle(car.path)
            self.library.unhide(car.path)
        elif car.linked and not car.combined:
            self.library.unlink(car.path)
            self.library.unhide(car.path)
        else:
            self.library.hide(car.path)
        self.log.write("Removed %s from My cars%s\n" % (car.name, " and moved its files to the Recycle Bin"
                                                          if delete_files and inside and not car.linked else ""))
        return True

    # ---- the car's front page in the viewer ----
    HOME_KINDS = (  # (words in the title, icon path, short description)
        (("wiring", "ewd", "electrical"), "M13 2 4 14h7l-1 8 9-12h-7z", "Wiring diagrams, connectors and locations"),
        (("transmission", "transaxle"), "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1",
         "Overhaul and service of the transmission"),
        (("body", "collision"), "M5 17h14M6 17l1.5-5.5A2 2 0 0 1 9.4 10h5.2a2 2 0 0 1 1.9 1.5L18 17M7.5 14.5h.01M16.5 14.5h.01",
         "Body dimensions, panels and collision repair"),
        (("new car", "features"), "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z", "What's new and how systems work"),
        (("labor",), "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "Flat-rate times for each job"),
        (("owner", "reference"), "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 21V5", "Owner's manual and reference books"),
        (("bulletin", "recall"), "M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0", "Service bulletins and recalls"),
        (("obd", "diagnos"), "M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3M6 6h12v12H6zM10 10h4v4h-4z", "Trouble codes and diagnosis"),
        (("repair",), "M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
         "Procedures, specs, torque and removal steps"),
        (("pdf",), "M14 3H6v18h12V7zM14 3v4h4M9 13h6M9 17h6", "Whole manuals as PDF files"),
    )

    def _car_home_html(self, car, links, extra, g):
        import html as h
        esc = lambda t: h.escape(str(t or ""), True)
        ud = self.userdata
        name = g.get("name") or car.name
        photo = ud.photo_data(g.get("photo")) if g.get("photo") else None
        facts = [x for x in (g.get("vin") and "VIN " + g["vin"], g.get("engine"), g.get("color"),
                             g.get("mileage") and ("{:,} mi".format(history.miles(g["mileage"])) if history.miles(g["mileage"]) else "%s mi" % g["mileage"])) if x]
        owners = g.get("owners") or []
        if owners and owners[-1].get("name"):
            facts.append("Owner: " + owners[-1]["name"])

        def kind(title):
            t = title.lower()
            for words, icon, desc in self.HOME_KINDS:
                if any(w in t for w in words):
                    return icon, desc
            return "M14 3H6v18h12V7zM14 3v4h4", ""

        def card(href, title):
            icon, desc = kind(title)
            return ("<a class='card' href='%s'><svg viewBox='0 0 24 24'><path d='%s'/></svg><span><b>%s</b>%s</span></a>"
                    % (esc(href), icon, esc(title), "<small>%s</small>" % esc(desc) if desc else ""))
        cards = "".join(card(hr, t) for hr, t in links + extra) or "<p class='muted'>No manuals of this car were found.</p>"

        k = os.path.normcase(g["id"] if g.get("shares") else car.path)
        recent = [r for r in ud.data.get("recent", []) if os.path.normcase(r.get("car", "")) == k][:6]
        favs = [r for r in ud.data.get("favorites", []) if os.path.normcase(r.get("car", "")) == k][:6]
        jobs = [ud.job_view(j) for j in ud.data.get("jobs", []) if j.get("car") in (g.get("id"), None if g.get("shares") else car.path) and j.get("car")]
        jobs = [j for j in jobs if j["status"] != "done"][:5]

        def label(r):
            # a PDF page has no title of its own: its file name and folder say more than the whole path
            t = (r.get("title") or "").strip()
            if t and not t.startswith("/"):
                return t
            p = (r.get("page") or "").split("#")[0].rstrip("/")
            parts = [x for x in p.split("/") if x]
            name = os.path.splitext(parts[-1])[0].replace("_", " ").strip() if parts else p
            if p.lower().endswith(".pdf"):
                where = " / ".join(parts[-3:-1]) if len(parts) > 2 else ""
                return "PDF: %s%s" % (name, " (%s)" % where if where else "")
            return name or p

        def plist(rows):
            return "".join("<li><a href='%s' title='%s'>%s</a><small>%s</small></li>" % (
                esc(r["page"]), esc(r.get("title") or r["page"]), esc(label(r)), esc(r.get("manual", ""))) for r in rows)
        side = ""
        section = "<section><h2>%s</h2><ul>%s</ul></section>"
        plan = ud.schedules().get(g.get("id"))
        if plan:
            lines = history.lines(ud, self.garage, g["id"])
            need = [i for i in schedule.due(plan, lines, schedule.odometer(g, lines)["now"])
                    if i["state"] in ("overdue", "soon")][:5]
            if need:
                side += section % ("Maintenance due", "".join("<li>%s<small>%s</small></li>" % (
                    esc(i["name"]), esc(schedule.due_text(i).capitalize())) for i in need))
        if recent:
            side += section % ("Opened recently", plist(recent))
        if favs:
            side += section % ("Bookmarks", plist(favs))
        if jobs:
            # a click opens the job in the app: viewer.js gets the message.  In a normal browser they're plain text.
            side += section % ("Open jobs", "".join(
                "<li><button data-job='%s'>%s</button><small>%s</small></li>" % (esc(j["id"]), esc(j["name"]), "%d of %d steps done" % (
                    sum(1 for t in j.get("checklist", []) if t.get("done")), len(j.get("checklist", [])))
                    if j.get("checklist") else esc(j["status"].replace("_", " ")))
                for j in jobs))
        if not side:
            side = ("<section><h2>Tips</h2><ul class='tips'><li>Search every manual of this car from the box at the top.</li>"
                    "<li>Bookmark a page to find it again, or use Add to job to keep it with a repair.</li>"
                    "<li>Dark turns the pages dark; Bigger makes the text larger.</li></ul></section>")
        year = (re.search(r"\b(19|20)\d\d\b", name) or re.search(r"\b(19|20)\d\d\b", g.get("year") or "") or [None])[0]
        hero_art = ("<div class='art photo' style=\"background-image:url('%s')\"></div>" % photo if photo else
                    "<div class='art'><svg viewBox='0 0 150 64'><path d='M8 46 L14 34 Q18 28 28 27 L46 25 L60 12 Q64 9 72 9 L112 9 Q120 9 124 15 L134 27 Q142 29 143 36 L143 46 Z'/>"
                    "<circle cx='38' cy='47' r='9'/><circle cx='116' cy='47' r='9'/></svg></div>")
        shared = ""
        return """<!DOCTYPE html><html><head><meta charset='utf-8'><title>%(title)s</title><style>
:root{--bg:#f3f4f6;--card:#fff;--ink:#1f2328;--muted:#535a66;--line:#e5e7eb;--red:#d10a2c;--hover:#f9fafb;--art:#e9ebee;--sil:#a3a9b3}
@media (prefers-color-scheme:dark){:root{--bg:#15171a;--card:#1d2024;--ink:#e8eaed;--muted:#adb3bb;--line:#2c3037;--hover:#23262b;--art:#262a30;--sil:#5b616b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 'Segoe UI Variable Text','Segoe UI',system-ui,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:24px 28px 40px}
.hero{display:flex;gap:22px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:22px}
.art{width:220px;height:110px;border-radius:10px;background:var(--art);flex:none;display:flex;align-items:flex-end;justify-content:center;background-size:cover;background-position:center}
.art svg{width:170px;height:72px;fill:var(--sil)}.art svg circle{fill:var(--muted);stroke:var(--sil);stroke-width:3}
.year{font-size:14px;font-weight:600;color:var(--red);letter-spacing:.06em;text-transform:uppercase}
h1{font-size:26px;margin:2px 0 6px;line-height:1.15}.facts{color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 14px}
.cols{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:22px;align-items:start}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:0 0 10px;font-weight:600}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
.card{display:flex;gap:12px;align-items:flex-start;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:13px 14px;color:var(--ink);text-decoration:none;transition:border-color .12s,transform .12s}
.card:hover{border-color:var(--red);transform:translateY(-1px)}
.card svg{width:22px;height:22px;flex:none;fill:none;stroke:var(--red);stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;margin-top:1px}
.card b{display:block;font-weight:600}.card small{display:block;color:var(--muted);font-size:14px;margin-top:2px}
section{margin-bottom:20px}ul{list-style:none;margin:0;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:13px 16px}li{padding:6px 0;border-top:1px solid var(--line)}li:first-child{border-top:0;padding-top:0}li:last-child{padding-bottom:0}
li button{font:inherit;font-weight:500;color:inherit;background:none;border:0;padding:0;text-align:left;cursor:pointer}li button:hover{color:var(--red)}li button:disabled{color:inherit;cursor:default}
aside{min-width:0}li{overflow-wrap:anywhere}
li a{color:var(--ink);text-decoration:none;font-weight:500}li a:hover{color:var(--red)}li small{display:block;color:var(--muted);font-size:13px}
.tips li{color:var(--muted)}.quiet{display:inline-block;margin-top:16px;color:var(--muted);font-size:14px}.quiet:hover{color:var(--red)}
.muted{color:var(--muted)}@media (max-width:860px){.cols{grid-template-columns:1fr}.art{width:150px;height:80px}}
</style></head><body><div class='wrap'>
<div class='hero'>%(art)s<div><div class='year'>%(year)s</div><h1>%(name)s</h1><div class='facts'>%(facts)s</div></div></div>
<div class='cols'><div><h2>Manuals</h2><div class='cards'>%(cards)s</div>%(shared)s</div><aside>%(side)s</aside></div>
</div><script>
for (const b of document.querySelectorAll("[data-job]")) {
  if (parent === window) b.disabled = true;
  else b.addEventListener("click", () => parent.postMessage({ openJob: b.dataset.job }, location.origin));
}
</script></body></html>""" % {"title": esc(name), "art": hero_art, "year": esc(year or ""), "name": esc(name),
                           "facts": "".join("<span>%s</span>" % esc(f) for f in facts), "cards": cards, "shared": shared, "side": side}

    def car_home(self, car, gcar=None):
        """For a car in a combined site: a front page with only its manuals (the site's own index.html lists
        every car).  gcar: the garage car it's for, when two share these manuals.  Returns its path on the car's server"""
        import hashlib, html as html_mod, urllib.parse
        links, seen = [], set()
        try:
            with open(os.path.join(car.site, "index.html"), encoding="utf-8", errors="replace") as fh:
                front = fh.read()
        except OSError:
            front = ""
        for href, text in re.findall(r"<a [^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", front, re.S):
            raw = "/" + re.sub(r"^(\./|/)+", "", html_mod.unescape(href))     # the page may use relative links
            if not raw.startswith("/t3Portal/") or raw in seen:
                continue
            u = urllib.parse.urlsplit(raw)
            q = urllib.parse.parse_qs(u.query)
            rel = u.path.lstrip("/")
            if "ewdNo" in q:
                rel = "t3Portal/external/en/ewdappu/" + q["ewdNo"][0]
            if car.owns(rel):
                seen.add(raw)
                links.append((raw, re.sub(r"<[^>]+>|\s+", " ", html_mod.unescape(text)).strip()))
        if not links:
            # No usable front page: list the car's own manual folders
            for d in sorted((car.owned() or (set(), 0))[0]):
                code = d.rstrip("/").split("/")[-1]
                if "/ewdappu/" in d:
                    links.append(("/t3Portal/ewdappu/index.jsp?ewdNo=%s&locale=en&t3id=%s_INTRO01" % (code, code),
                                  "Electrical Wiring Diagram (%s)" % code))
                    continue
                title = code
                try:
                    with open(os.path.join(car.site, d.replace("/", os.sep), "toc.html"), encoding="utf-8", errors="replace") as fh:
                        m = re.search(r"<title>(.*?)</title>", fh.read(4096), re.S)
                    if m:
                        title = re.sub(r"\s+", " ", html_mod.unescape(m.group(1))).strip() or code
                except OSError:
                    pass
                links.append(("/" + d + "/index.html", title))
        extra = []
        if os.path.isfile(os.path.join(car.site, "PDFs", "index.html")):
            extra.append(("/PDFs/index.html", "PDFs"))
        gcar = gcar or self.garage.by_manuals(car.path) or {}
        page = self._car_home_html(car, links, extra, gcar)
        folder = os.path.join(settings_mod.app_dir(), "carhomes")
        os.makedirs(folder, exist_ok=True)
        name = hashlib.sha1((gcar["id"] if gcar.get("shares") else os.path.normcase(car.path)).encode("utf-8")).hexdigest()[:16] + ".html"
        with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
            fh.write(page)
        return "/__carhome/" + name

    def build_website(self, path):
        car = library.Car(path)
        if not car.has_manuals():
            raise login.LoginError("There are no downloaded manuals in %s, so there is nothing to build." % car.site)
        j = job.Job(path, self.cfg_for(path), log=lambda t: self.log.write(t + "\n"))
        with engine.output_to(self.log.write):
            j.build_website()


def recycle(path):
    """Move a folder to the Recycle Bin (Windows), or delete it elsewhere"""
    if os.name != "nt":
        import shutil
        shutil.rmtree(path)
        return
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.fAnyOperationsAborted:
        raise OSError("Windows couldn't move %s to the Recycle Bin (error %d)." % (path, rc))


UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")


class ManualHandler(http.server.SimpleHTTPRequestHandler):
    """tis-serve.py's handler: .jsp pages are HTML, .svgz is gzip'd SVG.  Also /__app/ (the viewer's own
    page) and /__photos/ (photos added to notes)"""

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        for prefix, folder in (("/__app/", UI_DIR), ("/__photos/", os.path.join(settings_mod.app_dir(), "photos")),
                               ("/__carhome/", os.path.join(settings_mod.app_dir(), "carhomes"))):
            if clean.startswith(prefix):
                import urllib.parse
                name = os.path.basename(urllib.parse.unquote(clean[len(prefix):]))
                return os.path.join(folder, name)
        return super().translate_path(path)
    extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map, **{
        ".jsp": "text/html", ".do": "text/html", ".xsl": "text/xml", ".svg": "image/svg+xml",
        ".svgz": "image/svg+xml", ".js": "text/javascript", ".xml": "text/xml", ".css": "text/css",
        ".html": "text/html", ".pdf": "application/pdf",
    })

    def end_headers(self):
        if self.path.split("?")[0].lower().endswith(".svgz"):
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):
        pass
