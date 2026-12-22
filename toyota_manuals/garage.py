"""The garage: every car you keep track of, with or without manuals.

%APPDATA%\\Toyota Garage\\garage.json.  A car's manuals are optional: `manuals` is the path of a car in the
library (a downloaded car folder, or a car's records folder in a combined site), or "" when it has none yet.
Library cars that no garage car points at get a garage car of their own (so downloads and imports just
appear), unless a car without manuals has the same year and model: then they attach to it.
"""

import json
import os
import re
import threading
import time
import uuid

from . import settings as settings_mod

FIELDS = ("name", "make", "model", "year", "nickname", "vin", "plate", "color", "mileage", "engine",
          "purchased", "notes", "icon", "hue")


def year_model(name):
    """("2016", "rav4") from "2016 Toyota RAV4", for matching manuals to a car"""
    m = re.search(r"\b(19|20)\d\d\b", name or "")
    if not m:
        return None
    rest = (name[:m.start()] + " " + name[m.end():]).lower()
    rest = re.sub(r"\b(toyota|lexus|scion)\b", " ", rest)
    rest = re.sub(r"[^a-z0-9]+", "", rest)
    return (m.group(0), rest) if rest else None


class Garage:
    def __init__(self):
        self.path = os.path.join(settings_mod.app_dir(), "garage.json")
        self.lock = threading.RLock()
        self.cars = []
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.cars = json.load(fh).get("cars", [])
        except (OSError, ValueError):
            pass

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"cars": self.cars}, fh, indent=1)
            os.replace(tmp, self.path)

    def get(self, car_id):
        """By garage id, or by the path of its manuals"""
        if not car_id:
            return None
        k = os.path.normcase(car_id)
        for c in self.cars:
            if c["id"] == car_id or (c.get("manuals") and os.path.normcase(c["manuals"]) == k):
                return c
        return None

    def by_manuals(self, path):
        k = os.path.normcase(path)
        return next((c for c in self.cars if c.get("manuals") and os.path.normcase(c["manuals"]) == k), None)

    def add(self, values, manuals=""):
        with self.lock:
            car = {"id": "car-" + uuid.uuid4().hex[:10], "manuals": manuals or "", "owners": [],
                   "added": time.strftime("%Y-%m-%d")}
            for k in FIELDS:
                if values.get(k) is not None:
                    car[k] = str(values[k]).strip()[:4000]
            if not car.get("name"):
                car["name"] = " ".join(x for x in (car.get("year"), car.get("make", "").title(), car.get("model")) if x) or "My car"
            self.cars.append(car)
            self.save()
            return car

    def update(self, car_id, values):
        with self.lock:
            car = self.get(car_id)
            if car is None:
                return None
            for k in FIELDS:
                if k in values:
                    v = values[k]
                    car[k] = str(v).strip()[:4000] if v is not None else ""
            if "owners" in values:
                car["owners"] = [{"name": str(o.get("name", "")).strip()[:200], "from": str(o.get("from", "")).strip()[:40],
                                  "to": str(o.get("to", "")).strip()[:40], "mileage": str(o.get("mileage", "")).strip()[:40],
                                  "notes": str(o.get("notes", "")).strip()[:1000]}
                                 for o in values["owners"] or [] if any(str(x).strip() for x in o.values())]
            if "photo" in values:
                car["photo"] = values["photo"] or ""
            self.save()
            return car

    def remove(self, car_id):
        with self.lock:
            car = self.get(car_id)
            if car:
                self.cars.remove(car)
                self.save()
            return car

    def attach(self, car_id, manuals):
        """Give a car its manuals (moving any other garage car off them)"""
        with self.lock:
            other = self.by_manuals(manuals)
            car = self.get(car_id)
            if car is None:
                return None
            if other is not None and other is not car:
                other["manuals"] = ""
                if other.get("auto") and not other.get("owners") and not other.get("photo"):
                    self.cars.remove(other)         # made only to hold those manuals: no longer needed
            car["manuals"] = manuals
            car.pop("auto", None)
            self.save()
            return car

    def detach(self, car_id):
        with self.lock:
            car = self.get(car_id)
            if car is not None:
                car["manuals"] = ""
                self.save()
            return car

    def sync(self, library_cars, details=None):
        """Garage cars for library cars nothing points at yet.  details(path) -> the old per-folder details
        (photo, owners...) to carry over"""
        changed = False
        with self.lock:
            for lc in library_cars:
                if self.by_manuals(lc.path):
                    continue
                ym = year_model(lc.name)
                match = None
                if ym:
                    match = next((c for c in self.cars if not c.get("manuals") and year_model(c.get("name", "")) == ym), None)
                if match is not None:
                    match["manuals"] = lc.path
                else:
                    car = {"id": "car-" + uuid.uuid4().hex[:10], "manuals": lc.path, "name": lc.name, "owners": [],
                           "added": lc.added() or time.strftime("%Y-%m-%d"), "auto": True}
                    m = re.search(r"\b(19|20)\d\d\b", lc.name)
                    if m:
                        car["year"] = m.group(0)
                    old = details(lc.path) if details else None
                    if old:
                        for k in FIELDS + ("owners", "photo"):
                            if old.get(k):
                                car[k] = old[k]
                        if old.get("nickname"):
                            car["name"] = old["nickname"]
                    self.cars.append(car)
                changed = True
            if changed:
                self.save()
        return changed
