"""Toyota Garage: the window, the tray icon and the calls the page makes (window.pywebview.api.*)"""

import functools
import json
import os
import re
import sys
import threading
import time
import traceback
import webbrowser

import webview

from . import core as core_mod, history, library, login, schedule
from . import settings as settings_mod
from .userdata import norm_part

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.join(HERE, "ui", "index.html")


def result(fn):
    """Every API call answers {"ok": true, "result": ...} or {"ok": false, "error": "what to tell the user"}"""
    @functools.wraps(fn)
    def wrapper(self, *a):
        try:
            return {"ok": True, "result": fn(self, *a)}
        except login.LoginError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            traceback.print_exc()
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    return wrapper


def _money(s):
    try:
        return float(str(s or 0).replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def job_cost(parts):
    """What a job's parts cost: what was paid, or the dealer price where nothing was paid yet"""
    total = sum(_money(p.get("cost") or p.get("price")) * int(p.get("qty") or 1) for p in parts)
    return "%.2f" % total if total else ""


class Api:
    def __init__(self, core):
        self._core = core
        self._window = None
        self._viewers = {}

    # ---- state ----
    @result
    def status(self):
        return self._core.status()

    def _garage(self):
        """Bring the garage up to date with the library, then [(garage car, library car or None)]"""
        core = self._core
        lib = core.library.cars()
        core.garage.sync(lib, details=lambda p: dict(core.userdata.car_details(p),
                                                       photo=core.userdata.car_details(p).get("photo")))
        by_path = {os.path.normcase(c.path): c for c in lib}
        return [(g, by_path.get(os.path.normcase(g["manuals"])) if g.get("manuals") else None) for g in core.garage.cars]

    def _gcar(self, car_id):
        """The garage car for a garage id or a manuals path"""
        self._garage()
        g = self._core.garage.get(car_id)
        if g is None:
            raise login.LoginError("That car isn't in the garage any more.")
        return g

    def _path(self, car_id):
        """The manuals path for a car's id: its own, or the one it shares with another car"""
        g = self._core.garage.get(car_id) if car_id else None
        return g["manuals"] if g and g.get("manuals") else car_id

    def _used(self, g):
        """Has anything been recorded for this garage car?"""
        ud = self._core.userdata
        return (any(g.get(k) for k in ("vin", "plate", "mileage", "notes", "purchased"))
                or any(j.get("car") in (g["id"], g.get("manuals")) for j in ud.data["jobs"])
                or any(g["id"] in (p.get("fits") or []) for p in ud.inventory()))

    def _car_out(self, g, lc):
        ud = self._core.userdata
        # what its recent pages, bookmarks and notes are kept under
        key = g["id"] if g.get("shares") else g.get("manuals")
        owners = g.get("owners") or []
        out = {"gid": g["id"], "name": g.get("name") or (lc.name if lc else "Car"), "make": g.get("make", ""),
               "model": g.get("model", ""), "year": g.get("year", ""), "icon": g.get("icon", ""), "hue": g.get("hue", ""),
               "photo": ud.photo_data(g.get("photo")), "vin": g.get("vin", ""), "mileage": g.get("mileage", ""),
               "owner": owners[-1].get("name") if owners else "", "owners": len(owners), "added_car": g.get("added", ""),
               "has_manuals": lc is not None, "manuals_path": g.get("manuals", ""),
               "shared_with": [c.get("name", "Car") for c in self._core.garage.all_by_manuals(g["manuals"]) if c is not g]
               if g.get("manuals") else []}
        jobs = [j for j in ud.data["jobs"] if j.get("car") in (g["id"], key) and j.get("car") and not j.get("inspection")]
        out["jobs_open"] = sum(1 for j in jobs if ud.job_view(j)["status"] != "done")
        out["jobs_total"] = len(jobs)
        last = next((r for r in ud.data["recent"] if key and os.path.normcase(r["car"]) == os.path.normcase(key)), None)
        out["last_opened"] = last["time"] if last else None
        if lc is not None:
            try:
                info = lc.info()
                info.pop("name", None)
                info["manual_titles"] = lc.manuals()
                out.update(info)
            except Exception as e:
                out.update(status="error", error=str(e), kinds=[])
            out["id"] = g["id"] if g.get("shares") else lc.path
        else:
            out.update(id=g["id"], status="nomanuals", kinds=[], manual_titles=[])
            if g.get("manuals"):
                out["manuals_missing"] = g["manuals"]
        if not out.get("year"):
            y = re.search(r"\b(19|20)\d\d\b", out["name"])
            out["year"] = y.group(0) if y else ""
        return out

    @result
    def cars(self):
        out = []
        rows = self._garage()
        lines = history.lines(self._core.userdata, self._core.garage)
        for g, lc in rows:
            try:
                out.append(self._car_out(g, lc))
                need = schedule.needed(self._due(g, lines) or [])
                out[-1]["due"] = need[:2]
                out[-1]["due_count"] = len(need)
            except Exception as e:
                out.append({"id": g["id"], "gid": g["id"], "name": g.get("name", "Car"), "status": "error", "error": str(e), "kinds": []})
        return out

    @result
    def garage_add(self, values):
        g = self._core.garage.add(values or {})
        return g["id"]

    @result
    def detach_manuals(self, car_id):
        g = self._gcar(car_id)
        if g.get("manuals") and len(self._core.garage.all_by_manuals(g["manuals"])) < 2:
            self._core.remove_car(g["manuals"], False)
        self._core.garage.detach(g["id"])
        return True

    @result
    def attach_manuals(self, gid, path):
        """After Get manuals: link the car just downloaded or imported to this garage car"""
        self._garage()
        self._core.library.unhide(path)
        self._core.garage.attach(gid, path, self._used)
        return True

    @result
    def share_manuals(self, car_id, with_id):
        """Two of the same car: this one opens the manuals the other already has"""
        g, other = self._gcar(car_id), self._gcar(with_id)
        if self._core.garage.share(g["id"], other["id"]) is None:
            raise login.LoginError("Those manuals can't be shared with this car.")
        return True

    @result
    def add_same_car(self, car_id, name):
        """Another car just like this one: its own garage entry, on the same manuals"""
        g = self._gcar(car_id)
        name = (name or "").strip()
        if not name:
            raise login.LoginError("Type a name for the other car.")
        new = self._core.garage.add(dict({k: g.get(k) for k in ("make", "model", "year", "engine", "icon")}, name=name))
        if g.get("manuals"):
            self._core.garage.share(new["id"], g["id"])
        return new["id"]

    @result
    def settings(self):
        s = self._core.settings
        from . import pdfs, VERSION
        return {"library_dir": s["library_dir"], "wait": s["wait"], "close_to_tray": s["close_to_tray"],
                "username": s["username"], "remember_password": s["remember_password"], "theme": s["theme"], "text_size": s["text_size"],
                "session_hours": s["session_hours"], "linked_folders": s["linked_folders"], "version": VERSION,
                "wkhtmltopdf": pdfs.find_wkhtmltopdf(), "parts_lookup_url": s["parts_lookup_url"],
                "garage_view": s["garage_view"], "manuals_in_window": s["manuals_in_window"]}

    @result
    def save_settings(self, values):
        s = self._core.settings
        keep = {}
        if "wait" in values:
            keep["wait"] = max(0.5, float(values["wait"]))
        if values.get("session_hours"):
            keep["session_hours"] = min(24.0, max(1.0, float(values["session_hours"])))
        if values.get("text_size") in ("normal", "large", "larger"):
            keep["text_size"] = values["text_size"]
        if values.get("theme") in ("system", "light", "dark"):
            keep["theme"] = values["theme"]
        if "close_to_tray" in values:
            keep["close_to_tray"] = bool(values["close_to_tray"])
        if "manuals_in_window" in values:
            keep["manuals_in_window"] = bool(values["manuals_in_window"])
        if values.get("library_dir"):
            os.makedirs(values["library_dir"], exist_ok=True)
            keep["library_dir"] = values["library_dir"]
        if "parts_lookup_url" in values:
            url = str(values["parts_lookup_url"] or "").strip() or settings_mod.DEFAULTS["parts_lookup_url"]
            if not re.match(r"^https?://[^\s/]+\.[^\s/]+(/\S*)?$", url):
                raise login.LoginError("Not saved: the address must start with https:// (or http://).")
            if "{part}" not in url:
                raise login.LoginError("Not saved: put {part} in the address where the part number goes.")
            keep["parts_lookup_url"] = url
        if values.get("garage_view") in ("grid", "list"):
            keep["garage_view"] = values["garage_view"]
        if values.get("forget_password"):
            settings_mod.set_password(s["username"], "")
        s.update(keep)
        return True

    @result
    def choose_folder(self):
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        picked = self._window.create_file_dialog(kind)
        return picked[0] if picked else None

    # ---- login ----
    @result
    def login_defaults(self):
        return self._core.login_defaults()

    @result
    def login_start(self, username, password, remember):
        return self._core.login_start(username, password, remember)

    @result
    def login_choose(self, index):
        return self._core.login_choose(index)

    @result
    def login_finish(self, code):
        return self._core.login_finish(code)

    @result
    def login_cancel(self):
        return self._core.login_cancel()

    # ---- adding a car ----
    @result
    def models(self, make):
        return self._core.models(make)

    @result
    def years(self, make, model):
        return self._core.years(make, model)

    @result
    def find_manuals(self, make, model, year):
        return self._core.find_manuals(make, model, year)

    @result
    def add_car(self, name, make, model, year, sections, docs, extras, gid=None):
        path = self._core.add_car(name, make, model, year, sections, docs, extras)
        self._garage()
        if gid:
            self._core.garage.attach(gid, path, self._used)
        else:
            g = self._core.garage.by_manuals(path)
            if g is not None:
                self._core.garage.update(g["id"], {"make": make, "model": model, "year": year})
        return path

    # ---- queue ----
    @result
    def resume_car(self, car_id):
        self._core.paused = False
        self._core.enqueue(self._path(car_id))
        return True

    @result
    def refresh_car(self, car_id):
        self._core.paused = False
        self._core.enqueue(self._path(car_id), refresh=True)
        return True

    @result
    def remove_from_queue(self, car_id):
        self._core.dequeue(self._path(car_id))
        return True

    @result
    def move_up(self, car_id):
        self._core.move_up(self._path(car_id))
        return True

    @result
    def pause(self):
        self._core.pause()
        return True

    @result
    def resume(self):
        self._core.resume()
        return True

    # ---- importing ----
    @result
    def find_imports(self):
        return self._core.library.find_imports()

    @result
    def import_car(self, path, copy, gid=None):
        dst = self._core.import_car(path, copy)
        if gid and not library.is_combined_site(path):
            self._garage()
            self._core.garage.attach(gid, dst, self._used)
        return dst

    @result
    def add_folder(self):
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        picked = self._window.create_file_dialog(kind)
        if not picked:
            return None
        path = library.manuals_root(picked[0])
        members = library.combined_members(path)
        if members:
            names = [library.Car(p, root=path).name for p in members]
            return {"path": path, "name": "%d cars in one site: %s" % (len(names), ", ".join(names)), "combined": True}
        if not library.is_car_folder(path):
            sub = os.path.join(path, library.SITE)
            raise login.LoginError(("No manuals found in %s. Pick the folder that has %s in it (and, for several "
                                    "cars in one site, a %s folder)." % (path, library.SITE, library.RECORDS))
                                   if not os.path.isdir(sub) else "That folder can't be read.")
        return {"path": path, "name": library.Car(path).name}

    @result
    def remove_car(self, car_id, delete_files=False):
        g = self._gcar(car_id)
        # the manuals stay when another car still uses them
        if g.get("manuals") and len(self._core.garage.all_by_manuals(g["manuals"])) < 2 \
                and self._core.library.get(g["manuals"]) is not None:
            self._core.remove_car(g["manuals"], bool(delete_files))
        self._core.garage.remove(g["id"])
        return True

    @result
    def car_details(self, car_id):
        g = dict(self._gcar(car_id))
        g["photo_url"] = self._core.userdata.photo_data(g.get("photo"))
        return g

    @result
    def save_car_details(self, car_id, values):
        g = self._gcar(car_id)
        values = dict(values or {})
        values.pop("photo", None)
        return self._core.garage.update(g["id"], values)

    @result
    def choose_car_photo(self, car_id):
        g = self._gcar(car_id)
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, file_types=("Pictures (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif)",))
        if not picked:
            return None
        name = self._core.userdata.store_photo(picked[0] if isinstance(picked, (list, tuple)) else picked)
        self._core.userdata.drop_photo(g.get("photo"))
        self._core.garage.update(g["id"], {"photo": name})
        return self._core.userdata.photo_data(name)

    @result
    def remove_car_photo(self, car_id):
        g = self._gcar(car_id)
        self._core.userdata.drop_photo(g.get("photo"))
        self._core.garage.update(g["id"], {"photo": ""})
        return True

    @result
    def unlink_car(self, car_id):
        self._core.library.unlink(self._path(car_id))
        return True

    @result
    def rename_car(self, car_id, name):
        g = self._gcar(car_id)
        self._core.garage.update(g["id"], {"name": name.strip()})
        return True

    # ---- viewing ----
    @result
    def open_car(self, car_id):
        return self.open_page.__wrapped__(self, car_id, "")

    def _viewer_url(self, car, page, car_id):
        import urllib.parse
        g = self._core.garage.get(car_id) or {}
        key = g["id"] if g.get("shares") else car.path          # what its bookmarks, notes and jobs go by
        port = self._core.serve(car.site)
        home = self._core.car_home(car, g)
        q = urllib.parse.urlencode({"car": key, "name": g.get("name") or car.name, "page": page or home, "home": home})
        return "http://127.0.0.1:%d/__app/viewer.html?%s" % (port, q)

    @result
    def viewer_url(self, car_id, page=""):
        """The manual viewer's address for a car, for a tab in the main window"""
        car = self._viewer_car(car_id)
        return {"url": self._viewer_url(car, page, car_id), "name": self._car_name(car_id), "id": car_id}

    def _viewer_car(self, car_id):
        car = self._core.library.get(self._path(car_id))
        if car is None:
            raise login.LoginError("That car isn't in My cars any more.")
        if not car.has_manuals():
            raise login.LoginError("There are no downloaded manuals in %s any more. It may have been moved or "
                                   "deleted; remove it from My cars, or add its new place with Import." % car.site)
        if not os.path.isfile(os.path.join(car.site, "index.html")) and not car.combined:
            self._core.build_website(car.path)
        return car

    @result
    def open_page(self, car_id, page):
        """The manual viewer for a car in a window of its own, at page (a /t3Portal/... path) or at its front page"""
        car = self._viewer_car(car_id)
        url = self._viewer_url(car, page, car_id)
        g = self._core.garage.get(car_id) or {}
        key = os.path.normcase(g["id"] if g.get("shares") else car.path)
        w = self._viewers.get(key)
        if w is not None:
            try:
                if page:
                    w.evaluate_js("goTo(%s)" % json.dumps(page))
                w.show()
                w.restore()
                return url
            except Exception:
                self._viewers.pop(key, None)
        w = webview.create_window(self._car_name(car_id), url, js_api=self, width=1320, height=900, min_size=(700, 500), text_select=True)
        w.events.closed += lambda: self._viewers.pop(key, None)
        self._viewers[key] = w
        return url

    # ---- viewer toolbar ----
    def _car_name(self, car_id):
        g = self._core.garage.get(car_id)
        if g and g.get("name"):
            return g["name"]
        car = self._core.library.get(self._path(car_id))
        return car.name if car else ""

    @result
    def viewer_info(self, car_id, page):
        ud = self._core.userdata
        g = self._core.garage.get(car_id) or {}
        return {"gid": g.get("id"), "favorite": ud.is_favorite(car_id, page), "note": ud.note(car_id, page), "car_name": self._car_name(car_id)}

    @result
    def visit(self, car_id, page, title, manual):
        if (page or "").startswith("/__carhome/") or (page or "") in ("/", "/index.html"):
            return True              # the car's front page isn't worth a place in Recent
        self._core.userdata.visit(car_id, self._car_name(car_id), page, title, manual)
        return True

    @result
    def toggle_favorite(self, car_id, page, title, manual):
        return self._core.userdata.toggle_favorite(car_id, self._car_name(car_id), page, title, manual)

    @result
    def set_note(self, car_id, page, title, text):
        return self._core.userdata.set_note(car_id, self._car_name(car_id), page, title, text)

    @result
    def add_photo(self, car_id, page, title):
        w = self._viewers.get(os.path.normcase(car_id)) or self._window
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = w.create_file_dialog(kind, allow_multiple=True,
                                      file_types=("Photos (*.jpg;*.jpeg;*.png;*.heic;*.webp;*.gif)", "All files (*.*)"))
        if not picked:
            return None
        n = None
        for f in picked:
            n = self._core.userdata.add_photo(car_id, self._car_name(car_id), page, title, f)
        return n

    @result
    def remove_photo(self, car_id, page, name):
        return self._core.userdata.remove_photo(car_id, page, name)

    # ---- saved pages and jobs ----
    @result
    def saved(self):
        ud = self._core.userdata
        notes = [dict(n, car_name=n.get("car_name", "")) for n in ud.all_notes()]
        return {"favorites": ud.data["favorites"], "recent": ud.data["recent"], "notes": notes}

    @result
    def remove_saved(self, kind, car_id, page):
        if kind in ("favorites", "recent"):
            self._core.userdata.remove(kind, car_id, page)
        return True

    def _job_out(self, j):
        ud = self._core.userdata
        v = ud.job_view(j)
        g = self._core.garage.get(v.get("car")) if v.get("car") else None
        if g is not None:
            v["car_name"] = g.get("name") or v.get("car_name")
            v["gid"] = g["id"]
        parts = v.get("parts", [])
        counts = {}
        for p in parts:
            counts[p.get("status")] = counts.get(p.get("status"), 0) + 1
        v["part_counts"] = counts
        st = v["status"]
        if st in ("planned", "in_progress") and counts.get("ordered"):
            st = "waiting"
        v["shown_status"] = st
        cl = v.get("checklist", [])
        v["tasks_done"] = sum(1 for t in cl if t.get("done"))
        v["tasks_total"] = len(cl)
        held = ud.held()
        for p in parts:
            inv = ud.inv_item(p.get("inv")) if p.get("inv") else None
            p["on_hand"] = int(inv.get("qty") or 0) if inv else None
            p["free"] = (int(inv.get("qty") or 0) - held.get(inv["id"], 0)) if inv else None
        v["total_cost"] = job_cost(parts)
        return v

    @result
    def jobs(self):
        """The Jobs list.  Inspections aren't in it: they're started, continued and finished on the Maintenance page"""
        self._garage()
        return [self._job_out(j) for j in self._core.userdata.jobs() if not j.get("inspection")]

    @result
    def job(self, job_id):
        self._garage()
        ud = self._core.userdata
        j = ud.job(job_id)
        if not j:
            return None
        out = self._job_out(j)
        out["photo_urls"] = [{"name": p, "url": ud.job_photo_data(p)} for p in out.get("photos", [])]
        return out

    @result
    def open_job_photo(self, name):
        path = os.path.join(self._core.userdata.photos, os.path.basename(name))
        if os.path.isfile(path):
            os.startfile(path)
        return True

    @result
    def new_job(self, name, car_id=None, values=None):
        gid, cname = None, None
        if car_id:
            g = self._gcar(car_id)
            gid, cname = g["id"], g.get("name")
        return self._core.userdata.new_job(name, gid or car_id, cname, **(values or {}))

    @result
    def update_job(self, job_id, values):
        values = dict(values or {})
        if values.get("car"):
            g = self._gcar(values["car"])
            values["car"], values["car_name"] = g["id"], g.get("name")
        return self._core.userdata.update_job(job_id, **values)

    @result
    def delete_jobs(self, job_ids):
        return self._core.userdata.delete_jobs(job_ids or [])

    @result
    def finish_jobs(self, used, details=None):
        ud = self._core.userdata
        details = {k: v for k, v in (details or {}).items() if isinstance(v, dict)}
        for v in details.values():
            self._check_date(v.get("completed"))
        token = ud.finish_jobs(used or {}, details)
        for job_id, v in details.items():
            j = ud.job(job_id)
            back = self._drove(j.get("car"), v.get("mileage"), v.get("completed")) if j else None
            if back:
                ud.also_undo(token, back)
        return token

    @staticmethod
    def _check_date(text):
        if text and not re.match(r"^\d{4}-\d\d-\d\d$", str(text)):
            raise login.LoginError("Pick the date from the calendar, or type it as 2026-05-31.")

    def _drove(self, car_id, mileage, date=""):
        """The car has at least these miles: keep its mileage up to date.  Returns what undoes it, or None"""
        g = self._core.garage.get(car_id) if car_id else None
        n = history.miles(mileage)
        if not g or n <= history.miles(g.get("mileage")):
            return None
        was = {"mileage": g.get("mileage", ""), "mileage_on": g.get("mileage_on", "")}
        self._core.garage.update(g["id"], {"mileage": str(n), "mileage_on": date or time.strftime("%Y-%m-%d")})
        return lambda: self._core.garage.update(g["id"], was)

    # ---- service history (history.py) ----
    def _history(self, gid=None):
        self._garage()
        return history.lines(self._core.userdata, self._core.garage, gid)

    @result
    def history(self, gid=None):
        out = self._history(gid)
        plans = self._core.userdata.schedules()
        items = {k: schedule.items_of(v) for k, v in plans.items()}
        for x in out:            # the maintenance items it counts toward, by name
            mine = items.get(x["gid"]) or []
            keys = x["items"] if x["items"] is not None else schedule.matches(mine, x["name"])
            x["counts"] = [i["name"] for i in mine if i["key"] in keys]
        return out

    # ---- maintenance schedule (schedule.py) ----
    def _due(self, g, lines=None):
        plan = self._core.userdata.schedules().get(g["id"])
        if plan is None:
            return None
        lines = history.lines(self._core.userdata, self._core.garage, g["id"]) if lines is None else [x for x in lines if x["gid"] == g["id"]]
        out = schedule.due(plan, lines, schedule.odometer(g, lines)["now"])
        for i in out:
            i["text"] = schedule.due_text(i) if i["state"] in ("overdue", "soon", "ok") else ""
        return out

    @result
    def maintenance(self, gid=None):
        """What's due, for one car or all of them"""
        self._garage()
        ud, out = self._core.userdata, []
        lines = history.lines(ud, self._core.garage)
        for g in self._core.garage.cars:
            if gid and g["id"] != gid:
                continue
            plan = ud.schedules().get(g["id"])
            key = plan["template"] if plan else schedule.template_for(g)
            t = schedule.TEMPLATES.get(key) or schedule.TEMPLATES["general"]
            better = self._better(g, plan)
            items = self._due(g, lines) or []
            j = self._open_inspection(g["id"])
            steps = j.get("checklist", []) if j else []
            path = g.get("manuals") or ""
            lc = self._core.library.get(path) if path else None
            page = t["page"] if t["page"] and lc is not None and os.path.isfile(
                os.path.join(lc.site, t["page"].lstrip("/").replace("/", os.sep))) else ""
            out.append({"gid": g["id"], "id": g["id"] if g.get("shares") else path or g["id"], "name": g.get("name", "Car"),
                        "odometer": schedule.odometer(g, [x for x in lines if x["gid"] == g["id"]]), "set": plan is not None, "use": schedule.mode(plan)[0] if plan else "", "base": schedule.mode(plan)[1] if plan else "",
                        "title": t["title"], "source": t["source"], "page": page, "normal": t["normal"], "heavy": t["heavy"],
                        "exact": key != "general", "guide": schedule.TEMPLATES[better]["title"] if better else "", "items": items, "inspection": schedule.inspection(items),
                        "started": {"id": j["id"], "done": sum(1 for t in steps if t.get("done")), "steps": len(steps)} if j else None})
        return out

    @staticmethod
    def _better(g, plan):
        """The template of the car's own guide, when its schedule was set up from the general list"""
        key = schedule.template_for(g)
        return key if plan and plan["template"] == "general" and key != "general" else ""

    def _open_inspection(self, gid):
        ud = self._core.userdata
        return next((j for j in ud.jobs() if j.get("car") == gid and j.get("inspection") and ud.job_view(j)["status"] != "done"), None)

    @result
    def start_inspection(self, gid):
        """A job with a step for each thing to look at, from the inspections that are due.  One that's already open is
        used again"""
        g, ud = self._gcar(gid), self._core.userdata
        self._plan(g["id"])
        insp = schedule.inspection(self._due(g))
        if not insp:
            raise login.LoginError("All of this car's inspections are turned off.")
        j = self._open_inspection(g["id"])
        if j:
            return j["id"]
        j = ud.new_job("Inspection", g["id"], g.get("name"), category="Inspection", items=insp["keys"], inspection=True)
        ud.update_job(j["id"], checklist=insp["steps"])
        return j["id"]

    @result
    def schedule_guide(self, gid):
        """Use the car's own guide in place of the general list"""
        plan = self._plan(gid)
        key = self._better(self._gcar(gid), plan)
        if key:
            schedule.use_guide(plan, key)
            self._core.userdata.save()
        return True

    def _plan(self, gid):
        plan = self._core.userdata.schedules().get(gid)
        if plan is None:
            raise login.LoginError("Set up this car's maintenance schedule first.")
        return plan

    @result
    def schedule_use(self, gid, use):
        """Set up a car's schedule, or change how it's used.  use: normal, heavy or custom"""
        ud, g = self._core.userdata, self._gcar(gid)
        plan = ud.schedules().get(g["id"])
        if plan is None:
            ud.schedules()[g["id"]] = schedule.new(schedule.template_for(g), use)
        else:
            schedule.set_use(plan, use)
        ud.save()
        return True

    @result
    def schedule_save(self, gid, key, values):
        values = dict(values or {})
        plan = self._plan(gid)
        if "name" in values and not str(values["name"] or "").strip():
            raise login.LoginError("Type what needs doing.")
        if ("miles" in values or "months" in values) and not history.miles(values.get("miles")) and not history.miles(values.get("months")):
            raise login.LoginError("Type the miles, the months or both.")
        last = values.get("last") or {}
        self._check_date(last.get("date"))
        key = schedule.save_item(plan, key or None, values)
        self._core.userdata.save()
        self._drove(gid, last.get("mileage"), last.get("date"))
        return key

    @result
    def schedule_delete(self, gid, key):
        """Take one of your own items off the schedule, or put a changed one back to the template's.  Returns an undo token"""
        ud, plan = self._core.userdata, self._plan(gid)
        was = json.loads(json.dumps(plan))
        plan["custom"] = [c for c in plan["custom"] if c["key"] != key]
        e = plan["edits"].pop(key, None)
        if e and e.get("last"):
            plan["edits"][key] = {"last": e["last"]}
        ud.save()
        return ud._undoable(lambda: (plan.clear(), plan.update(was)))

    @result
    def schedule_match(self, gid, name, kind="", ref=""):
        """A car's maintenance items to pick from for a job or service: [{key, name, on}]"""
        ud = self._core.userdata
        plan = ud.schedules().get(gid or "")
        if plan is None:
            return []
        items = schedule.items_of(plan)
        rec = ud.job(ref) if kind == "job" else ud.service(ref) if kind == "service" else None
        keys = (rec or {}).get("items")
        if keys is None:
            keys = schedule.matches(items, name)
        return [{"key": i["key"], "name": i["name"], "on": i["key"] in keys} for i in items if not i["off"] or i["key"] in keys]

    @result
    def service(self, service_id):
        s = self._core.userdata.service(service_id)
        if s is None:
            raise login.LoginError("That service isn't in the history any more.")
        ud = self._core.userdata
        g = self._core.garage.get(s.get("car")) if s.get("car") else None
        return dict(s, gid=g["id"] if g else "", photo_urls=[{"name": p, "url": ud.job_photo_data(p)} for p in s.get("photos", [])])

    @result
    def save_service(self, values, service_id=None):
        values = dict(values or {})
        g = self._gcar(values.get("car"))
        values["car"], values["car_name"] = g["id"], g.get("name", "")
        if not str(values.get("name") or "").strip():
            raise login.LoginError("Type what was done.")
        if not values.get("date"):
            raise login.LoginError("Pick the date it was done.")
        self._check_date(values["date"])
        s = self._core.userdata.save_service(values, service_id or None)
        self._drove(g["id"], values.get("mileage"), values["date"])
        return s["id"]

    @result
    def delete_service(self, service_id):
        return self._core.userdata.delete_service(service_id)

    @result
    def add_service_photo(self, service_id):
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, allow_multiple=True,
                                                 file_types=("Pictures (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif)",))
        for p in picked or []:
            self._core.userdata.add_service_photo(service_id, p)
        return len(picked or [])

    @result
    def remove_service_photo(self, service_id, name):
        return self._core.userdata.remove_service_photo(service_id, name)

    @result
    def export_history(self, gid, how):
        """how: "csv" asks where to save a spreadsheet; "print" opens a page to print or save as a PDF"""
        lines = self._history(gid)
        g = self._core.garage.get(gid) if gid else None
        name = "%s service history" % (g["name"] if g else "Garage")
        if how == "csv":
            kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
            picked = self._window.create_file_dialog(kind, save_filename=re.sub(r'[\\/:*?"<>|]', "", name) + ".csv",
                                                     file_types=("CSV (*.csv)",))
            if not picked:
                return None
            path = picked[0] if isinstance(picked, (list, tuple)) else picked
            history.export_csv(path, lines)
            return path
        facts = [" ".join(x for x in (g.get("year"), (g.get("make") or "").title(), g.get("model")) if x),
                 g.get("vin") and "VIN " + g["vin"],
                 history.miles(g.get("mileage")) and "{:,} mi".format(history.miles(g["mileage"]))] if g else []
        path = os.path.join(settings_mod.app_dir(), "service history.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(history.page(name, [f for f in facts if f] + [time.strftime("Printed %Y-%m-%d")], lines, not g))
        self.open_folder.__wrapped__(self, path)
        return path

    @result
    def reopen_job(self, job_id):
        return self._core.userdata.reopen_job(job_id)

    @result
    def show_job(self, job_id):
        """From a manuals window: bring the main window forward with this job open"""
        self._window.evaluate_js("openJobPage(%s)" % json.dumps(str(job_id)))
        App.instance.show()
        return True

    @result
    def undo(self, token):
        """Take back a delete, a finished job...: the calls that can be undone return a token for this"""
        return self._core.userdata.undo(token)

    @result
    def add_job_part(self, job_id, values):
        part = self._core.userdata.add_job_part(job_id, values or {})
        if part is not None and part.get("num") and (not part.get("price") or not part.get("name")):
            self._price_later(part["num"], job_id=job_id, part_id=part["id"])
        return part

    @result
    def set_job_part(self, job_id, part_id, values):
        return self._core.userdata.set_job_part(job_id, part_id, values or {})

    @result
    def remove_job_part(self, job_id, part_id):
        return self._core.userdata.remove_job_part(job_id, part_id)

    @result
    def add_job_photo(self, job_id):
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, allow_multiple=True,
                                                 file_types=("Pictures (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif)",))
        for p in picked or []:
            self._core.userdata.add_job_photo(job_id, p)
        return len(picked or [])

    @result
    def remove_job_photo(self, job_id, name):
        return self._core.userdata.remove_job_photo(job_id, name)

    # ---- parts inventory ----
    @result
    def inventory(self):
        ud = self._core.userdata
        held = ud.held()
        out = []
        for p in ud.inventory():
            q = dict(p)
            q["held"] = held.get(p["id"], 0)
            q["free"] = int(p.get("qty") or 0) - q["held"]
            q["low"] = bool(p.get("min")) and q["free"] <= int(p.get("min") or 0)
            q["jobs"] = [j["name"] for j in ud.data["jobs"] if ud.job_view(j)["status"] != "done"
                         and any(jp.get("inv") == p["id"] and jp.get("status") == "stock" for jp in j.get("parts", []))]
            out.append(q)
        return out

    @result
    def save_part(self, values, inv_id=None):
        item = self._core.userdata.save_inv(values or {}, inv_id)
        if item.get("num") and (not item.get("price") or not item.get("name") or item.get("name") == item.get("num")) \
                and (values or {}).get("fetch_price", True):
            self._price_later(item["num"], inv_id=item["id"])
        return item

    @result
    def delete_parts(self, inv_ids):
        return self._core.userdata.delete_invs(inv_ids or [])

    @result
    def to_order(self):
        self._garage()
        return self._core.userdata.to_order()

    def _price_later(self, num, inv_id=None, job_id=None, part_id=None):
        def run():
            r = self.part_price.__wrapped__(self, num)
            ud = self._core.userdata
            title = r.get("title") or ""
            if inv_id:
                item = ud.inv_item(inv_id) or {}
                v = {}
                if r.get("price"):
                    v.update(price=r["price"], price_checked=time.strftime("%Y-%m-%d"))
                if r.get("url") and r.get("title") and not item.get("link"):
                    v["link"] = r["url"]
                if title and (not item.get("name") or norm_part(item.get("name")) == norm_part(num)):
                    v["name"] = title
                if v:
                    ud.save_inv(v, inv_id)
            if job_id and part_id:
                j = ud.job(job_id) or {}
                part = next((p for p in j.get("parts", []) if p["id"] == part_id), {})
                v = {}
                if r.get("price"):
                    v["price"] = r["price"]
                if title and (not part.get("name") or norm_part(part.get("name")) == norm_part(num)):
                    v["name"] = title
                if r.get("url") and r.get("title") and not part.get("link"):
                    v["link"] = r["url"]
                if v:
                    ud.set_job_part(job_id, part_id, v)
        threading.Thread(target=run, daemon=True, name="price").start()

    @result
    def part_price(self, num):
        from . import prices
        return prices.fetch(num, self._core.settings["parts_lookup_url"])

    @result
    def refresh_price(self, inv_id):
        ud = self._core.userdata
        item = ud.inv_item(inv_id)
        if not item or not item.get("num"):
            raise login.LoginError("This part has no part number to look up.")
        r = self.part_price.__wrapped__(self, item["num"])
        if r.get("price"):
            ud.save_inv({"price": r["price"], "price_checked": time.strftime("%Y-%m-%d"),
                         **({"link": r["url"]} if r.get("url") and not item.get("link") else {})}, inv_id)
        return r

    @result
    def lookup_part(self, num):
        from . import prices
        webbrowser.open(prices.lookup_url(self._core.settings["parts_lookup_url"], num))
        return True

    @result
    def open_url(self, url):
        if not re.match(r"^https?://", url or ""):
            raise login.LoginError("Only web links can be opened.")
        webbrowser.open(url)
        return True

    @result
    def import_parts(self):
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, file_types=("Spreadsheets (*.csv;*.xlsx)",))
        if not picked:
            return None
        from . import parts_io
        self._garage()
        return parts_io.import_file(picked[0] if isinstance(picked, (list, tuple)) else picked, self._core.userdata,
                                    self._core.garage.cars)

    @result
    def export_parts(self):
        kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        picked = self._window.create_file_dialog(kind, save_filename="Toyota Garage parts.csv",
                                                 file_types=("CSV (*.csv)",))
        if not picked:
            return None
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        from . import parts_io
        parts_io.export_csv(path, self._core.userdata, self._core.garage.cars)
        return path

    @result
    def export_jobs(self, ids=None):
        kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        picked = self._window.create_file_dialog(kind, save_filename="Toyota Garage jobs.csv",
                                                 file_types=("CSV (*.csv)",))
        if not picked:
            return None
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        from . import parts_io
        ud = self._core.userdata
        jobs = [self._job_out(j) for j in ud.jobs() if (j["id"] in ids if ids else not j.get("inspection"))]
        parts_io.export_jobs_csv(path, jobs)
        return path

    @result
    def pin(self, job_id, car_id, page, title, manual):
        return self._core.userdata.pin(job_id, car_id, self._car_name(car_id), page, title, manual)

    @result
    def unpin(self, job_id, car_id, page):
        return self._core.userdata.unpin(job_id, car_id, page)

    @result
    def move_pin(self, job_id, index, delta):
        return self._core.userdata.move_pin(job_id, int(index), int(delta))

    # ---- search ----
    @result
    def search_manual(self, car_id, nav, q, apart=False, offset=0):
        return self._core.search.manual(q, self._path(car_id), nav, apart=bool(apart), offset=int(offset or 0))

    @result
    def search(self, q, car_id, kind, offset, system=None):
        path = self._path(car_id)
        r = self._core.search.query(q, path or None, kind or None, offset=int(offset or 0), system=system or None)
        r["indexing"] = bool(self._core.search.progress)
        if path != car_id:
            for x in r["results"]:           # a car on shared manuals: its results open as that car
                x["car"], x["car_name"] = car_id, self._car_name(car_id)
        if not int(offset or 0):
            # your own parts and jobs that match too
            from .userdata import norm_part
            words = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", q.replace('"', " ")) if not w.startswith("-")]
            pn = norm_part(q)
            ud = self._core.userdata

            def hit(*fields):
                text = " ".join(str(f or "") for f in fields).lower()
                return words and all(w in text for w in words)
            r["parts"] = [p for p in ud.inventory() if hit(p.get("name"), p.get("num"), p.get("desc"), p.get("category"))
                          or (len(pn) >= 5 and pn in norm_part(p.get("num")))][:20]
            r["jobs"] = [{"id": j["id"], "name": j["name"], "car_name": j.get("car_name")} for j in ud.jobs()
                         if hit(j.get("name"), j.get("notes"), " ".join(t.get("text", "") for t in j.get("checklist", [])),
                                " ".join((p.get("name") or "") + " " + (p.get("num") or "") for p in j.get("parts", [])))][:20]
        return r

    # ---- downloads ----
    @result
    def hold(self, car_id):
        self._core.hold(self._path(car_id))
        return True

    @result
    def fix_car(self, car_id):
        self._core.fix_car(self._path(car_id))
        return True

    @result
    def make_pdfs(self, car_id):
        return self._core.make_pdfs(self._path(car_id))

    @result
    def open_in_browser(self, car_id):
        car = self._core.library.get(self._path(car_id))
        port = self._core.serve(car.site)
        webbrowser.open("http://127.0.0.1:%d%s" % (port, self._core.car_home(car, self._core.garage.get(car_id))))
        return True

    @result
    def open_folder(self, path):
        if os.name == "nt":
            os.startfile(path)
        else:
            webbrowser.open("file://" + path)
        return True

    @result
    def rebuild_site(self, car_id):
        self._core.build_website(self._path(car_id))
        return True

    @result
    def quit(self):
        threading.Thread(target=App.instance.quit, daemon=True).start()
        return True

    @result
    def close_choice(self, choice):
        App.instance.close_choice(choice)
        return True

    # ---- updates from GitHub ----
    @result
    def update_info(self):
        from . import updater, VERSION
        return {"version": VERSION, "has_token": bool(updater.get_token()), "repo": updater.REPO,
                "installable": bool(updater.running_exe())}

    @result
    def set_github_token(self, token):
        from . import updater
        token = (token or "").strip()
        if token:
            updater.check(token)          # raises with a clear message if it can't read the repository
        updater.set_token(token)
        return True

    @result
    def check_update(self):
        from . import updater
        try:
            return updater.check()
        except updater.UpdateError as e:
            raise login.LoginError(str(e))

    @result
    def install_update(self):
        from . import updater
        try:
            info = updater.check()
            if not info["newer"]:
                return {"installed": False, "info": info}
            folder = os.path.join(settings_mod.app_dir(), "backups")
            os.makedirs(folder, exist_ok=True)
            self._core.userdata.save()
            self._core.garage.save()
            settings_mod.make_backup(os.path.join(folder, "before %s.zip" % info["latest"]))
            new = updater.download(info)
            updater.install_on_exit(new)
        except updater.UpdateError as e:
            raise login.LoginError(str(e))
        threading.Timer(1.0, App.instance.quit).start()
        return {"installed": True, "info": info}

    # ---- your data: where it is, backup and restore ----
    @result
    def data_info(self):
        from . import datafile
        days = datafile.copies(settings_mod.app_dir())
        return {"folder": settings_mod.app_dir(), "portable": bool(settings_mod.portable_dir()),
                "last_copy": os.path.basename(days[0])[:-4] if days else "", "issues": datafile.issues}

    @result
    def open_data_folder(self):
        os.startfile(settings_mod.app_dir())
        return True

    @result
    def backup_data(self):
        kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        picked = self._window.create_file_dialog(kind, save_filename="Toyota Garage backup %s.zip" % time.strftime("%Y-%m-%d"),
                                                 file_types=("Zip (*.zip)",))
        if not picked:
            return None
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        if not path.lower().endswith(".zip"):
            path += ".zip"
        self._core.userdata.save()
        self._core.garage.save()
        settings_mod.make_backup(path)
        return path

    @result
    def restore_data(self):
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        picked = self._window.create_file_dialog(kind, file_types=("Toyota Garage backup (*.zip)",))
        if not picked:
            return None
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        try:
            settings_mod.stage_restore(path)
        except ValueError as e:
            raise login.LoginError(str(e))
        return path


class App:
    instance = None

    def __init__(self):
        App.instance = self
        self.core = core_mod.Core()
        self.api = Api(self.core)
        self.quitting = False
        self.tray = None

    def run(self):
        self.window = webview.create_window("Toyota Garage", UI, js_api=self.api, width=1220, height=820,
                                            min_size=(900, 600), text_select=True)
        self.api._window = self.window
        self.window.events.closing += self.on_closing
        self.start_tray()
        webview.start(debug=bool(os.environ.get("TM_DEBUG")), private_mode=False,
                      storage_path=os.path.join(core_mod.settings_mod.app_dir(), "webview"))
        self.quitting = True
        self.core.userdata.forget_undo()
        if self.tray:
            self.tray.stop()

    def running_work(self):
        """What would stop if the app quit now, for the close question"""
        c = self.core
        out = []
        if c.current or c.queue():
            out.append("downloading")
        if c.imports_running():
            out.append("copying")
        if c.pdf_task and not c.pdf_task.get("done"):
            out.append("making PDFs")
        return out

    def on_closing(self):
        if self.quitting:
            return True
        if self.core.settings["close_to_tray"] and self.tray:
            self.window.hide()
            if self.running_work():
                core_mod.Notifier.notify("Still working", "Toyota Garage carries on in the background. "
                                         "Click the tray icon to open it.")
            return False
        work = self.running_work()
        if work:
            # ask in the page (from another thread: evaluate_js waits for this UI thread)
            threading.Thread(target=self.ask_close, args=(work,), daemon=True, name="ask close").start()
            return False
        self.quitting = True
        self.close_viewers()
        return True

    def ask_close(self, work):
        try:
            self.window.evaluate_js("askClose(%s)" % json.dumps(work))
        except Exception:
            if self.window.create_confirmation_dialog(
                    "Quit Toyota Garage?", "It's %s.  A download carries on from where it stopped next time."
                    % " and ".join(work)):
                self.quit()

    def close_choice(self, choice):
        if choice == "tray" and self.tray:
            self.window.hide()
        elif choice in ("quit", "tray"):
            threading.Thread(target=self.quit, daemon=True).start()

    def close_viewers(self):
        for w in list(self.api._viewers.values()):
            try:
                w.destroy()
            except Exception:
                pass

    def show(self):
        try:
            self.window.show()
            self.window.restore()
        except Exception:
            pass

    def quit(self):
        self.quitting = True
        self.core.pause()
        self.close_viewers()
        try:
            self.window.destroy()
        except Exception:
            pass
        if self.tray:
            self.tray.stop()

    def start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(204, 0, 0, 255))
        d.rectangle((14, 16, 50, 48), fill=(255, 255, 255, 255))
        d.line((32, 16, 32, 48), fill=(204, 0, 0, 255), width=3)
        for y in (24, 32, 40):
            d.line((18, y, 28, y), fill=(204, 0, 0, 255), width=2)
            d.line((36, y, 46, y), fill=(204, 0, 0, 255), width=2)

        def toggle_pause(icon, item):
            if self.core.paused:
                self.core.resume()
            else:
                self.core.pause()

        menu = pystray.Menu(
            pystray.MenuItem("Open Toyota Garage", lambda icon, item: self.show(), default=True),
            pystray.MenuItem(lambda item: "Resume downloads" if self.core.paused else "Pause downloads", toggle_pause),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda icon, item: self.quit()),
        )
        self.tray = pystray.Icon("ToyotaGarage", img, "Toyota Garage", menu)
        core_mod.Notifier.notify = lambda title, message: self._notify(title, message)
        core_mod.Notifier.show_window = self.show
        threading.Thread(target=self.tray.run, daemon=True, name="tray").start()

    def _notify(self, title, message):
        try:
            self.tray.notify(message, title)
        except Exception:
            pass


def already_running():
    """One copy at a time: two would share one TIS login and log each other out"""
    if os.name != "nt":
        return False
    import ctypes
    kernel32 = ctypes.windll.kernel32
    App._mutex = kernel32.CreateMutexW(None, False, "Local\\ToyotaManualsApp")
    if kernel32.GetLastError() == 183:          # ERROR_ALREADY_EXISTS
        # Bring the running copy's window forward
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "Toyota Garage")
        if hwnd:
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        else:
            user32.MessageBoxW(None, "Toyota Garage is already running.  Look for its icon in the taskbar's "
                               "notification area.", "Toyota Garage", 0x40)
        return True
    return False


def main():
    from . import updater
    install = updater.install_args(sys.argv)
    if install:
        updater.finish_install(*install)
        return
    if already_running():
        return
    threading.Thread(target=updater.clean_up, daemon=True, name="update clean-up").start()
    try:
        app = App()
    except OSError as e:        # a data file is locked or unreadable: stop, rather than start empty over it
        if os.name != "nt":
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "Toyota Garage can't open its data, so it didn't start. Nothing was changed.\n\n%s\n\n"
                                         "Close any program using that file (or restart the PC), then try again." % e, "Toyota Garage", 0x10)
        return
    app.run()


if __name__ == "__main__":
    main()
