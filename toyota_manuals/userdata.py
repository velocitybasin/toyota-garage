"""Favorites, recently viewed pages, jobs and page notes: %APPDATA%\\Toyota Manuals\\userdata.json, with
note photos in %APPDATA%\\Toyota Manuals\\photos\\"""

import json
import os
import shutil
import threading
import time
import uuid

from . import datafile
from . import settings as settings_mod

RECENT_MAX = 60


def norm_part(num):
    """Part numbers compare without dashes, spaces or case: 04465-60320 = 0446560320"""
    return "".join(ch for ch in (num or "").upper() if ch.isalnum())


def page_key(car, page):
    return os.path.normcase(car) + "|" + page.split("#")[0]


class UserData:
    def __init__(self):
        self.dir = settings_mod.app_dir()
        self.path = os.path.join(self.dir, "userdata.json")
        self.photos = os.path.join(self.dir, "photos")
        self.lock = threading.RLock()
        self.data = {"favorites": [], "recent": [], "jobs": [], "notes": {}}
        self.data.update(datafile.load(self.path) or {})
        self._undo = None       # the last change that can be undone: (token, function, photo files to delete after)

    def save(self):
        with self.lock:
            datafile.save(self.path, self.data)

    @staticmethod
    def _page(car, car_name, page, title, manual=""):
        return {"car": car, "car_name": car_name, "page": page, "title": (title or page).strip()[:200],
                "manual": (manual or "")[:200], "time": time.time()}

    # ---- undo ----
    # Only the last change, and only until the app closes.  Photos of something deleted stay on the disk until
    # then, so that undoing brings them back.
    def _undoable(self, fn, photos=()):
        self.forget_undo()
        token = uuid.uuid4().hex[:10]
        self._undo = (token, fn, list(photos))
        return token

    def undo(self, token):
        """Take back the change `token` stands for.  False when a later one took its place"""
        with self.lock:
            if not self._undo or self._undo[0] != token:
                return False
            fn, self._undo = self._undo[1], None
            fn()
            self.save()
            return True

    def also_undo(self, token, fn):
        """Undoing `token` runs fn too"""
        with self.lock:
            if self._undo and self._undo[0] == token:
                first = self._undo[1]
                self._undo = (token, lambda: (first(), fn()), self._undo[2])

    def forget_undo(self):
        with self.lock:
            if self._undo:
                for name in self._undo[2]:
                    try:
                        os.remove(os.path.join(self.photos, os.path.basename(name)))
                    except OSError:
                        pass
            self._undo = None

    @staticmethod
    def _put_back(items, removed):
        """removed: [(index, item)] in the order they were in the list"""
        for i, item in removed:
            items.insert(min(i, len(items)), item)

    # ---- recent and favorites ----
    def visit(self, car, car_name, page, title, manual=""):
        with self.lock:
            k = page_key(car, page)
            rec = [r for r in self.data["recent"] if page_key(r["car"], r["page"]) != k]
            rec.insert(0, self._page(car, car_name, page, title, manual))
            self.data["recent"] = rec[:RECENT_MAX]
            self.save()

    def is_favorite(self, car, page):
        k = page_key(car, page)
        return any(page_key(f["car"], f["page"]) == k for f in self.data["favorites"])

    def toggle_favorite(self, car, car_name, page, title, manual=""):
        with self.lock:
            k = page_key(car, page)
            if self.is_favorite(car, page):
                self.data["favorites"] = [f for f in self.data["favorites"] if page_key(f["car"], f["page"]) != k]
                on = False
            else:
                self.data["favorites"].insert(0, self._page(car, car_name, page, title, manual))
                on = True
            self.save()
            return on

    def remove(self, kind, car, page):
        with self.lock:
            k = page_key(car, page)
            self.data[kind] = [f for f in self.data[kind] if page_key(f["car"], f["page"]) != k]
            self.save()

    # ---- jobs ----
    def jobs(self):
        return self.data["jobs"]

    JOB_DEFAULTS = {"status": "planned", "checklist": [], "parts": [], "photos": [], "notes": "", "pages": [],
                    "mileage": "", "planned_for": "", "completed": "", "category": ""}

    JOB_CATEGORIES = ("Maintenance", "Repair", "Diagnosis", "Upgrade", "Inspection", "Other")

    def new_job(self, name, car=None, car_name=None, **kw):
        with self.lock:
            j = {"id": uuid.uuid4().hex[:10], "name": name.strip() or "New job", "car": car, "car_name": car_name,
                 "created": time.time(), "updated": time.time()}
            j.update({k: (list(v) if isinstance(v, list) else v) for k, v in self.JOB_DEFAULTS.items()})
            for k in ("status", "notes", "mileage", "planned_for", "category", "items", "inspection"):
                if kw.get(k):
                    j[k] = kw[k]
            self.data["jobs"].insert(0, j)
            self.save()
            return j

    def job(self, job_id):
        return next((j for j in self.data["jobs"] if j["id"] == job_id), None)

    def update_job(self, job_id, **kw):
        with self.lock:
            j = self.job(job_id)
            if j:
                for k in ("name", "notes", "done", "car", "car_name", "status", "mileage", "planned_for", "completed", "category", "items"):
                    if k in kw:
                        j[k] = kw[k]
                if "checklist" in kw:
                    # hint: what to look for; found: the job made for a problem this step turned up
                    j["checklist"] = [dict({k: str(t[k])[:300] for k in ("hint", "found") if t.get(k)},
                                           text=str(t.get("text", "")).strip()[:300], done=bool(t.get("done")))
                                      for t in kw["checklist"] or [] if str(t.get("text", "")).strip()]
                if kw.get("status") == "done" and not j.get("completed"):
                    j["completed"] = time.strftime("%Y-%m-%d")
                if kw.get("status") and kw["status"] != "done":
                    j["completed"] = ""
                    j["done"] = False       # how old versions marked a job done; it would win over "planned"
                j["updated"] = time.time()
                self.save()
            return j

    def job_view(self, j):
        """A job with the defaults of newer versions filled in"""
        out = dict(self.JOB_DEFAULTS)
        out.update(j)
        if j.get("done") and out["status"] == "planned":
            out["status"] = "done"
        return out

    # ---- job parts and the parts inventory ----
    PART_STATUSES = ("needed", "ordered", "received", "stock", "installed")

    def inventory(self):
        return self.data.setdefault("inventory", [])

    def inv_item(self, inv_id):
        return next((p for p in self.inventory() if p["id"] == inv_id), None)

    def inv_find(self, num="", name=""):
        n = norm_part(num)
        if n:
            hit = next((p for p in self.inventory() if norm_part(p.get("num")) == n), None)
            if hit:
                return hit
        if name and not n:
            return next((p for p in self.inventory() if p.get("name", "").strip().lower() == name.strip().lower()), None)
        return None

    INV_FIELDS = ("name", "num", "desc", "category", "fits", "qty", "min", "cost", "price", "price_checked", "vendor",
                  "link", "notes")

    def save_inv(self, values, inv_id=None):
        with self.lock:
            item = self.inv_item(inv_id) if inv_id else None
            if item is None:
                item = {"id": uuid.uuid4().hex[:10], "qty": 0, "min": 0, "fits": [], "added": time.time()}
                self.inventory().append(item)
            for k in self.INV_FIELDS:
                if k in values:
                    v = values[k]
                    if k in ("qty", "min"):
                        try:
                            v = max(0, int(float(v or 0)))
                        except (TypeError, ValueError):
                            v = 0
                    elif k == "fits":
                        v = [str(x) for x in (v or [])]
                    else:
                        v = str(v if v is not None else "").strip()[:2000]
                    item[k] = v
            if item.get("num"):
                # job parts with this number that aren't linked to the inventory yet
                n = norm_part(item["num"])
                for j in self.data["jobs"]:
                    for p in j.get("parts", []):
                        if not p.get("inv") and p.get("num") and norm_part(p["num"]) == n:
                            p["inv"] = item["id"]
            self.save()
            return item

    def delete_invs(self, inv_ids):
        """Delete parts from the inventory; jobs keep their part lines.  Returns an undo token"""
        with self.lock:
            removed = [(i, p) for i, p in enumerate(self.inventory()) if p["id"] in inv_ids]
            links = [(jp, jp["inv"]) for j in self.data["jobs"] for jp in j.get("parts", []) if jp.get("inv") in inv_ids]
            self.data["inventory"] = [p for p in self.inventory() if p["id"] not in inv_ids]
            for jp, _ in links:
                jp["inv"] = ""
            self.save()

            def back():
                self._put_back(self.inventory(), removed)
                for jp, inv in links:
                    jp["inv"] = jp.get("inv") or inv
            return self._undoable(back)

    def held(self):
        """{inventory id: quantity held for open jobs}"""
        out = {}
        for j in self.data["jobs"]:
            if self.job_view(j)["status"] == "done":
                continue
            for jp in j.get("parts", []):
                if jp.get("status") == "stock" and jp.get("inv"):
                    out[jp["inv"]] = out.get(jp["inv"], 0) + int(jp.get("qty") or 0)
        return out

    def add_job_part(self, job_id, values):
        """Add a part to a job, taking it from the inventory when enough is there"""
        with self.lock:
            j = self.job(job_id)
            if not j:
                return None
            qty = max(1, int(float(values.get("qty") or 1)))
            inv = self.inv_find(values.get("num", ""), values.get("name", ""))
            part = {"id": uuid.uuid4().hex[:10], "name": str(values.get("name", "")).strip()[:300],
                    "num": str(values.get("num", "")).strip()[:60], "qty": qty, "cost": str(values.get("cost", "")).strip()[:30],
                    "price": str(values.get("price", "")).strip()[:30],
                    "link": str(values.get("link", "")).strip()[:1000], "where": str(values.get("where", "")).strip()[:200],
                    "status": "needed", "inv": inv["id"] if inv else "", "ordered_on": "", "received_on": ""}
            if inv:
                part["name"] = part["name"] or inv.get("name", "")
                part["price"] = part["price"] or inv.get("price", "")
                part["link"] = part["link"] or inv.get("link", "")
                free = int(inv.get("qty") or 0) - self.held().get(inv["id"], 0)
                if free >= qty:
                    part["status"] = "stock"
            j.setdefault("parts", []).append(part)
            j["updated"] = time.time()
            self.save()
            return part

    def set_job_part(self, job_id, part_id, values):
        """Edit a job's part; moving it along Needed > Ordered > Received > Installed updates the inventory"""
        with self.lock:
            j = self.job(job_id)
            part = next((p for p in (j or {}).get("parts", []) if p["id"] == part_id), None)
            if not part:
                return None
            for k in ("name", "num", "cost", "price", "link", "where", "ordered_on"):
                if k in values:
                    part[k] = str(values[k] or "").strip()[:1000]
            if "qty" in values:
                part["qty"] = max(1, int(float(values["qty"] or 1)))
            new = values.get("status")
            if new and new in self.PART_STATUSES and new != part["status"]:
                old = part["status"]
                inv = self.inv_item(part.get("inv")) if part.get("inv") else None
                if new == "ordered" and not part.get("ordered_on"):
                    part["ordered_on"] = time.strftime("%Y-%m-%d")
                if new in ("received", "stock") and old in ("needed", "ordered"):
                    # it arrived: into the inventory, held for this job
                    if inv is None:
                        inv = self.save_inv({"name": part["name"], "num": part["num"], "cost": part.get("cost", ""),
                                             "price": part.get("price", ""),
                                             "link": part.get("link", ""), "qty": 0,
                                             "fits": [j["car"]] if j.get("car") else []})
                        part["inv"] = inv["id"]
                    inv["qty"] = int(inv.get("qty") or 0) + part["qty"]
                    part["received_on"] = time.strftime("%Y-%m-%d")
                    new = "stock"
                if new == "installed" and old in ("stock", "received") and inv is not None:
                    inv["qty"] = max(0, int(inv.get("qty") or 0) - part["qty"])
                if old == "installed" and new in ("stock", "received") and inv is not None:
                    inv["qty"] = int(inv.get("qty") or 0) + part["qty"]
                part["status"] = new
            j["updated"] = time.time()
            self.save()
            return part

    def finish_jobs(self, used, details=None):
        """Mark jobs done.  used: {job id: ids of its parts that went into the car}; those come out of the
        inventory.  Parts on hand that weren't used are free for other jobs again.  details: {job id: {"completed", "mileage"}}.
        Returns an undo token"""
        with self.lock:
            before, taken = [], []
            for job_id, part_ids in used.items():
                j = self.job(job_id)
                if not j:
                    continue
                before.append((j, {k: j.get(k) for k in ("status", "done", "completed", "mileage", "items")}))
                j["parts_asked"] = True         # which parts were used is known: those installed (history.py)
                for k, v in ((details or {}).get(job_id) or {}).items():
                    if k in ("completed", "mileage") and str(v or "").strip():
                        j[k] = str(v).strip()[:20]
                    if k == "items" and v is not None:
                        j[k] = [str(x) for x in v]
                for p in j.get("parts", []):
                    if p["id"] in (part_ids or []) and p.get("status") != "installed":
                        inv = self.inv_item(p.get("inv")) if p.get("inv") else None
                        had, old = int(inv.get("qty") or 0) if inv else 0, p["status"]
                        self.set_job_part(job_id, p["id"], {"status": "installed"})
                        taken.append((p, old, had - int(inv.get("qty") or 0) if inv else 0))
                if self.job_view(j)["status"] != "done":
                    self.update_job(job_id, status="done")

            def back():
                for j, was in before:
                    j.update(was)
                for p, old, n in taken:
                    if p["status"] == "installed":
                        p["status"] = old
                        inv = self.inv_item(p.get("inv")) if p.get("inv") else None
                        if inv:
                            inv["qty"] = int(inv.get("qty") or 0) + n
            return self._undoable(back)

    def reopen_job(self, job_id):
        """A finished job is in progress again.  Its installed parts stay installed.  Returns an undo token"""
        with self.lock:
            j = self.job(job_id)
            if not j:
                return None
            was = {k: j.get(k) for k in ("status", "done", "completed")}
            self.update_job(job_id, status="in_progress")
            return self._undoable(lambda: j.update(was))

    def remove_job_part(self, job_id, part_id):
        """Returns an undo token"""
        with self.lock:
            j = self.job(job_id)
            if not j:
                return None
            removed = [(i, p) for i, p in enumerate(j.get("parts", [])) if p["id"] == part_id]
            j["parts"] = [p for p in j.get("parts", []) if p["id"] != part_id]
            j["updated"] = time.time()
            self.save()
            return self._undoable(lambda: self._put_back(j["parts"], removed))

    def to_order(self):
        """Parts that jobs still need, and inventory at or below its reorder level"""
        out = []
        held = self.held()
        for j in self.data["jobs"]:
            if self.job_view(j)["status"] == "done":
                continue
            for p in j.get("parts", []):
                if p.get("status") in ("needed", "ordered"):
                    out.append({"kind": "job", "job": j["id"], "job_name": j["name"], "car": j.get("car"),
                                "car_name": j.get("car_name"), **p})
        for inv in self.inventory():
            free = int(inv.get("qty") or 0) - held.get(inv["id"], 0)
            if inv.get("min") and free <= int(inv.get("min") or 0):
                out.append({"kind": "stock", "inv": inv["id"], "name": inv.get("name"), "num": inv.get("num"),
                            "qty": max(1, int(inv.get("min") or 0) + 1 - free), "status": "low", "link": inv.get("link", ""),
                            "price": inv.get("price", ""), "cost": inv.get("cost", ""), "on_hand": inv.get("qty"), "free": free})
        return out

    def add_job_photo(self, job_id, src):
        name = uuid.uuid4().hex[:12] + os.path.splitext(src)[1].lower()
        os.makedirs(self.photos, exist_ok=True)
        shutil.copyfile(src, os.path.join(self.photos, name))
        with self.lock:
            j = self.job(job_id)
            if j:
                j.setdefault("photos", []).append(name)
                self.save()
        return name

    def remove_job_photo(self, job_id, name):
        """Returns an undo token; the file is deleted once it can't be undone any more"""
        with self.lock:
            j = self.job(job_id)
            if not j or name not in j.get("photos", []):
                return None
            removed = [(j["photos"].index(name), name)]
            j["photos"].remove(name)
            self.save()
            return self._undoable(lambda: self._put_back(j["photos"], removed), [name])

    def delete_jobs(self, job_ids):
        """Delete jobs with their photos.  Returns an undo token"""
        with self.lock:
            removed = [(i, j) for i, j in enumerate(self.data["jobs"]) if j["id"] in job_ids]
            self.data["jobs"] = [j for j in self.data["jobs"] if j["id"] not in job_ids]
            self.save()
            return self._undoable(lambda: self._put_back(self.data["jobs"], removed),
                                  [n for _, j in removed for n in j.get("photos", [])])

    # ---- maintenance schedules (schedule.py) ----
    def schedules(self):
        return self.data.setdefault("schedules", {})

    # ---- services logged by hand (history.py) ----
    def services(self):
        return self.data.setdefault("services", [])

    def service(self, service_id):
        return next((s for s in self.services() if s["id"] == service_id), None)

    def save_service(self, values, service_id=None):
        from .history import FIELDS
        with self.lock:
            s = self.service(service_id) if service_id else None
            if s is None:
                s = {"id": uuid.uuid4().hex[:10], "photos": [], "created": time.time()}
                self.services().append(s)
            for k in FIELDS:
                if k in values:
                    s[k] = str(values[k] if values[k] is not None else "").strip()[:4000]
            if values.get("items") is not None:
                s["items"] = [str(x) for x in values["items"]]
            self.save()
            return s

    def delete_service(self, service_id):
        """Returns an undo token"""
        with self.lock:
            removed = [(i, s) for i, s in enumerate(self.services()) if s["id"] == service_id]
            self.data["services"] = [s for s in self.services() if s["id"] != service_id]
            self.save()
            return self._undoable(lambda: self._put_back(self.services(), removed),
                                  [n for _, s in removed for n in s.get("photos", [])])

    def add_service_photo(self, service_id, src):
        s = self.service(service_id)
        if s is None:
            return None
        name = uuid.uuid4().hex[:12] + os.path.splitext(src)[1].lower()
        os.makedirs(self.photos, exist_ok=True)
        shutil.copyfile(src, os.path.join(self.photos, name))
        with self.lock:
            s.setdefault("photos", []).append(name)
            self.save()
        return name

    def remove_service_photo(self, service_id, name):
        """Returns an undo token"""
        with self.lock:
            s = self.service(service_id)
            if not s or name not in s.get("photos", []):
                return None
            removed = [(s["photos"].index(name), name)]
            s["photos"].remove(name)
            self.save()
            return self._undoable(lambda: self._put_back(s["photos"], removed), [name])

    def pin(self, job_id, car, car_name, page, title, manual=""):
        with self.lock:
            j = self.job(job_id)
            if not j:
                return None
            k = page_key(car, page)
            if not any(page_key(p["car"], p["page"]) == k for p in j["pages"]):
                j["pages"].append(self._page(car, car_name, page, title, manual))
            self.save()
            return j

    def unpin(self, job_id, car, page):
        with self.lock:
            j = self.job(job_id)
            if not j:
                return None
            k = page_key(car, page)
            removed = [(i, p) for i, p in enumerate(j["pages"]) if page_key(p["car"], p["page"]) == k]
            j["pages"] = [p for p in j["pages"] if page_key(p["car"], p["page"]) != k]
            self.save()
            return self._undoable(lambda: self._put_back(j["pages"], removed))

    def move_pin(self, job_id, index, delta):
        with self.lock:
            j = self.job(job_id)
            if j and 0 <= index < len(j["pages"]) and 0 <= index + delta < len(j["pages"]):
                p = j["pages"]
                p[index], p[index + delta] = p[index + delta], p[index]
                self.save()
            return j

    # ---- notes ----
    def note(self, car, page):
        return self.data["notes"].get(page_key(car, page)) or {"text": "", "photos": []}

    def notes_for_car(self, car):
        prefix = os.path.normcase(car) + "|"
        return {k[len(prefix):]: v for k, v in self.data["notes"].items() if k.startswith(prefix)}

    def all_notes(self):
        out = []
        for k, v in self.data["notes"].items():
            car, page = k.split("|", 1)
            out.append(dict(v, car=car, page=page))
        return sorted(out, key=lambda n: -n.get("time", 0))

    def set_note(self, car, car_name, page, title, text):
        with self.lock:
            k = page_key(car, page)
            n = self.data["notes"].get(k) or {"text": "", "photos": []}
            n.update(text=text, title=title, car_name=car_name, time=time.time())
            if not n["text"].strip() and not n["photos"]:
                self.data["notes"].pop(k, None)
            else:
                self.data["notes"][k] = n
            self.save()
            return n

    def add_photo(self, car, car_name, page, title, src):
        with self.lock:
            os.makedirs(self.photos, exist_ok=True)
            name = uuid.uuid4().hex[:12] + os.path.splitext(src)[1].lower()
            shutil.copy2(src, os.path.join(self.photos, name))
            k = page_key(car, page)
            n = self.data["notes"].get(k) or {"text": "", "photos": []}
            n["photos"].append(name)
            n.update(title=title, car_name=car_name, time=time.time())
            self.data["notes"][k] = n
            self.save()
            return n

    def remove_photo(self, car, page, name):
        with self.lock:
            k = page_key(car, page)
            n = self.data["notes"].get(k)
            if n and name in n["photos"]:
                n["photos"].remove(name)
                try:
                    os.remove(os.path.join(self.photos, os.path.basename(name)))
                except OSError:
                    pass
                if not n["text"].strip() and not n["photos"]:
                    self.data["notes"].pop(k, None)
                self.save()
            return n

    # ---- car details: photo or icon, VIN, owners ----
    DETAIL_FIELDS = ("nickname", "vin", "plate", "color", "mileage", "engine", "purchased", "notes", "icon", "hue")

    def car_details(self, car):
        d = dict(self.data.get("cars", {}).get(os.path.normcase(car), {}))
        d.setdefault("owners", [])
        return d

    def set_car_details(self, car, values):
        with self.lock:
            cars = self.data.setdefault("cars", {})
            d = cars.setdefault(os.path.normcase(car), {})
            for k in self.DETAIL_FIELDS:
                if k in values:
                    v = values[k]
                    d[k] = (str(v).strip()[:4000] if v is not None else "")
            if "owners" in values:
                d["owners"] = [{"name": str(o.get("name", "")).strip()[:200], "from": str(o.get("from", "")).strip()[:40],
                                "to": str(o.get("to", "")).strip()[:40], "mileage": str(o.get("mileage", "")).strip()[:40],
                                "notes": str(o.get("notes", "")).strip()[:1000]}
                               for o in values["owners"] or [] if any(str(x).strip() for x in o.values())]
            self.save()
            return self.car_details(car)

    def car_photo_dir(self):
        p = os.path.join(self.dir, "carphotos")
        os.makedirs(p, exist_ok=True)
        return p

    def set_car_photo(self, car, src):
        """Store a small copy of the picture (the original stays where it is)"""
        name = uuid.uuid4().hex[:12] + ".jpg"
        dst = os.path.join(self.car_photo_dir(), name)
        try:
            from PIL import Image, ImageOps
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((900, 600))
                im.save(dst, "JPEG", quality=85)
        except ImportError:
            shutil.copyfile(src, dst)
        self.remove_car_photo(car)
        with self.lock:
            self.data.setdefault("cars", {}).setdefault(os.path.normcase(car), {})["photo"] = name
            self.save()
        return name

    def remove_car_photo(self, car):
        with self.lock:
            d = self.data.get("cars", {}).get(os.path.normcase(car))
            if d and d.get("photo"):
                try:
                    os.remove(os.path.join(self.car_photo_dir(), os.path.basename(d.pop("photo"))))
                except OSError:
                    pass
                self.save()

    def car_photo_data(self, car):
        """The photo as a data: URL for the car card, or None"""
        name = self.car_details(car).get("photo")
        if not name:
            return None
        import base64
        try:
            with open(os.path.join(self.car_photo_dir(), os.path.basename(name)), "rb") as fh:
                return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")
        except OSError:
            return None

    # ---- car photos by file name (the garage keeps the name) ----
    def store_photo(self, src):
        name = uuid.uuid4().hex[:12] + ".jpg"
        dst = os.path.join(self.car_photo_dir(), name)
        try:
            from PIL import Image, ImageOps
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((900, 600))
                im.save(dst, "JPEG", quality=85)
        except ImportError:
            shutil.copyfile(src, dst)
        return name

    def drop_photo(self, name):
        if name:
            try:
                os.remove(os.path.join(self.car_photo_dir(), os.path.basename(name)))
            except OSError:
                pass

    def job_photo_data(self, name, size=360):
        """A small JPEG of a job photo as a data: URL"""
        import base64, io
        path = os.path.join(self.photos, os.path.basename(name))
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((size, size))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
                return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except ImportError:
            try:
                with open(path, "rb") as fh:
                    return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")
            except OSError:
                return None
        except Exception:
            return None

    def photo_data(self, name):
        if not name:
            return None
        import base64
        try:
            with open(os.path.join(self.car_photo_dir(), os.path.basename(name)), "rb") as fh:
                return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode("ascii")
        except OSError:
            return None
