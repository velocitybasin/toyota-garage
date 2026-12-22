"""My Cars: the car folders in the library folder, plus any linked from elsewhere (another drive, a NAS)

A car folder is what tis-clone makes with --download-to: MANIFEST, tis-clone.resume, tis-clone.log and the
website in techinfo.toyota.com\\.  The app adds car.json with the name, date added and size.
"""

import datetime
import glob
import json
import os
import re
import shutil

from . import job

SITE = "techinfo.toyota.com"


# ---- what's slow to work out about a car, kept between runs (app data\carcache.json) ----
# A combined site's records are read-only, and reading a MANIFEST or walking a site on another drive takes
# seconds, so each answer is kept with the MANIFEST's (or the resume file's) time and size it came from.
_disk = None


def _cache_file():
    from . import settings as settings_mod
    return os.path.join(settings_mod.app_dir(), "carcache.json")


def _cache():
    global _disk
    if _disk is None:
        try:
            with open(_cache_file(), encoding="utf-8") as fh:
                _disk = json.load(fh)
        except (OSError, ValueError):
            _disk = {}
    return _disk


def cache_get(path, what, stamp):
    hit = _cache().get(os.path.normcase(path), {}).get(what)
    return hit["v"] if hit and hit.get("k") == stamp else None


def cache_put(path, what, stamp, value):
    _cache().setdefault(os.path.normcase(path), {})[what] = {"k": stamp, "v": value}
    try:
        tmp = _cache_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_disk, fh)
        os.replace(tmp, _cache_file())
    except OSError:
        pass


def _stamp(*paths):
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append("%d:%d" % (st.st_mtime, st.st_size))
        except OSError:
            out.append("-")
    return "|".join(out)
RECORDS = "Download records"


def is_combined_site(path):
    """Several cars merged into one website: <path>\\techinfo.toyota.com plus <path>\\Download records\\<car>\\
    with each car's MANIFEST and tis-clone.resume"""
    return bool(combined_members(path))


def combined_members(path):
    rec = os.path.join(path, RECORDS)
    if not os.path.isdir(os.path.join(path, SITE)):
        return []
    try:
        names = sorted(os.listdir(rec))
    except OSError:
        return []
    return [os.path.join(rec, n) for n in names
            if os.path.isfile(os.path.join(rec, n, "MANIFEST")) or os.path.isfile(os.path.join(rec, n, "tis-clone.resume"))]


def manuals_root(path):
    """The folder to import when someone picks a folder inside it: techinfo.toyota.com, Download records, or one
    car's record in Download records all mean the site around them"""
    path = os.path.normpath(path)
    parent = os.path.dirname(path)
    for cand in (path, parent, os.path.dirname(parent)):
        if combined_members(cand):
            return cand
    if os.path.basename(path).lower() == SITE.lower():
        return parent
    return path


def is_car_folder(path):
    return os.path.isdir(os.path.join(path, SITE)) or os.path.isfile(os.path.join(path, "tis-clone.resume"))


def ref_key(ref):
    """TOYOTA:Land_Cruiser:2001 -> TOYOTA_LAND_CRUISER_2001 (tis-refsearch's folder name; a year list
    2022,2024 is 2022+2024 there)"""
    parts = (ref or "").split(":")
    if len(parts) == 3:
        parts[2] = parts[2].replace(",", "+")
    return "_".join(re.sub(r"[^A-Z0-9+-]+", "_", p.upper()).strip("_") for p in parts if p)


def nice_model(model):
    model = model.replace("_", " ")
    return model if any(c.islower() for c in model) or re.search(r"\d", model) else model.title()


def name_from_ref(ref):
    """TOYOTA:Land_Cruiser:2001 -> 2001 Toyota Land Cruiser"""
    try:
        div, model, years = ref.split(":", 2)
    except ValueError:
        return None
    return "%s %s %s" % (years.replace(",", ", "), div.title(), nice_model(model))


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*]', "-", name).strip(" .") or "Car"



_wsl_cache = [0.0, []]


def running_wsl_distros():
    """Linux distros (WSL) that are running right now.  Only those are looked in for tis-clone downloads, so the
    app never starts Ubuntu by itself (opening \\\\wsl.localhost would)."""
    import subprocess
    import time
    if os.name != "nt" or os.environ.get("TM_NO_WSL"):
        return []
    if time.time() - _wsl_cache[0] < 30:
        return _wsl_cache[1]
    names = []
    try:
        out = subprocess.run(["wsl.exe", "--list", "--running", "--quiet"], capture_output=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        text = out.decode("utf-16-le", "ignore") if b"\x00" in out else out.decode("utf-8", "ignore")
        names = [n.strip().strip("\x00") for n in text.splitlines() if n.strip().strip("\x00")]
    except (OSError, subprocess.SubprocessError):
        names = []
    _wsl_cache[0], _wsl_cache[1] = time.time(), names
    return names

class Car:
    def __init__(self, path, linked=False, root=None):
        """path: the car's folder (MANIFEST, tis-clone.resume).  root: for a car in a combined site, the folder
        whose techinfo.toyota.com it shares with other cars"""
        self.path = os.path.normpath(path)
        self.linked = linked
        self.root = os.path.normpath(root) if root else None
        self.meta = {}
        try:
            with open(self.meta_path, encoding="utf-8") as fh:
                self.meta = json.load(fh)
        except (OSError, ValueError):
            pass

    @property
    def meta_path(self):
        return os.path.join(self.path, "car.json")

    @property
    def id(self):
        return self.path

    @property
    def site(self):
        return os.path.join(self.root or self.path, SITE)

    @property
    def combined(self):
        return self.root is not None

    _owned_cache = {}

    def owned(self):
        """For a car in a combined site: the folders of its manuals, relative to the site with / (ie:
        t3Portal/external/en/rm/RM30B0U), from its MANIFEST and its --ref.  None for an ordinary car"""
        if not self.combined:
            return None
        mf = os.path.join(self.path, "MANIFEST")
        try:
            m = os.path.getmtime(mf)
        except OSError:
            m = 0
        hit = Car._owned_cache.get(mf)
        if hit and hit[0] == m:
            return hit[1:]
        stamp = _stamp(mf, os.path.join(self.path, "tis-clone.resume"))
        disk = cache_get(self.path, "owned", stamp)
        if disk:
            Car._owned_cache[mf] = (m, set(disk[0]), disk[1])
            return set(disk[0]), disk[1]
        dirs, size, last = set(), 0, {}
        if m:
            with open(mf, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    f = line.rstrip("\n").split("\t")
                    if len(f) > 2 and not line.startswith("#"):
                        last[f[1]] = (f[0], f[2])
        for p, (st, b) in last.items():
            if st != "OK":
                continue
            try:
                size += int(b)
            except ValueError:
                pass
            p = p.lstrip("/")
            if p.endswith("/toc.xml"):
                dirs.add(p[:-len("/toc.xml")])
            elif p.endswith("/xhtml/termdata.xml"):
                dirs.add(p[:-len("/xhtml/termdata.xml")])
        key = ref_key(job.parse_args(job.State(self.path).args() or "").get("ref"))
        if key:
            for kind in ("ref", "frmapp", "bulletins"):
                d = "t3Portal/external/en/%s/%s" % (kind, key)
                if os.path.isfile(os.path.join(self.site, d.replace("/", os.sep), "toc.xml")):
                    dirs.add(d)
        Car._owned_cache[mf] = (m, dirs, size)
        cache_put(self.path, "owned", stamp, [sorted(dirs), size])
        return dirs, size

    def owns(self, rel):
        """Is this site-relative path (with / or \\) part of this car?  Always for an ordinary car"""
        o = self.owned()
        if o is None:
            return True
        rel = rel.replace("\\", "/").lstrip("/")
        return any(rel == d or rel.startswith(d + "/") for d in o[0])

    def save_meta(self, **kw):
        self.meta.update(kw)
        if self.combined:
            return                  # a combined site's records are only read: details live in the app's own data
        try:
            with open(self.meta_path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.meta, fh, indent=2)
            os.replace(self.meta_path + ".tmp", self.meta_path)
        except OSError:
            pass                    # a read-only folder (ie: a NAS share) still works without car.json

    @property
    def name(self):
        if self.meta.get("name"):
            return self.meta["name"]
        args = job.State(self.path).args()
        if args:
            n = name_from_ref(job.parse_args(args).get("ref") or "")
            if n:
                return n
        base = os.path.basename(self.path)
        base = re.sub(r"^tis-download-", "", base)
        return base.replace("-", " ").title() if base.islower() else base

    def has_manuals(self):
        """Is anything downloaded here?  (Never build a front page for an empty or deleted folder)"""
        return os.path.isdir(os.path.join(self.site, "t3Portal", "external"))

    def status(self):
        st = job.State(self.path)
        if st.finished():
            return "finished"
        if st.args():
            return "incomplete"
        return "finished" if os.path.isfile(os.path.join(self.site, "index.html")) else "empty"

    def manuals(self):
        """The titles of its manuals (kept until the download changes)"""
        stamp = _stamp(os.path.join(self.path, "MANIFEST"), os.path.join(self.path, "tis-clone.resume"),
                       os.path.join(self.site, "index.html"))
        hit = cache_get(self.path, "titles", stamp)
        if hit is not None:
            return hit
        found = self._find_manuals()
        cache_put(self.path, "titles", stamp, found)
        return found

    def _find_manuals(self):
        found = []
        ext = os.path.join(self.site, "t3Portal", "external")
        for dirpath, dirnames, filenames in os.walk(ext):
            dirnames[:] = sorted(d for d in dirnames if d not in ("ewd", "search", "system"))
            if not self.owns(os.path.relpath(dirpath, self.site)) and any(f in filenames for f in ("toc.html", "termdata.xml")):
                dirnames[:] = []
                continue
            if "toc.html" in filenames:
                try:
                    with open(os.path.join(dirpath, "toc.html"), encoding="utf-8", errors="replace") as fh:
                        m = re.search(r"<title>(.*?)</title>", fh.read(4096), re.S)
                except OSError:
                    m = None
                if m:
                    found.append(re.sub(r"\s+", " ", m.group(1)).strip())
                dirnames[:] = []
            elif "termdata.xml" in filenames and dirpath.endswith("xhtml"):
                found.append("Electrical Wiring Diagrams")
        return found

    def kinds(self, refresh=False):
        """Short manual types for the library card"""
        if not refresh and self.meta.get("kinds"):
            return self.meta["kinds"]
        titles = " | ".join(self.manuals()).lower()
        kinds = []
        for word, label in (("repair manual", "Repair"), ("wiring", "Wiring"), ("collision", "Body"), ("body repair", "Body"),
                            ("new car features", "New car features"), ("transmission", "Transmission"),
                            ("flat rate", "Labor times"), ("reference", "Owner's & reference"),
                            ("bulletins", "Bulletins & recalls")):
            if word in titles and label not in kinds:
                kinds.append(label)
        if kinds:
            self.save_meta(kinds=kinds)
        return kinds

    def size(self, refresh=False):
        if self.combined:
            return self.owned()[1]
        if not refresh and self.meta.get("size_bytes") is not None:
            return self.meta["size_bytes"]
        total = 0
        for dirpath, _, filenames in os.walk(self.path):
            for f in filenames:
                try:
                    total += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
        self.save_meta(size_bytes=total)
        return total

    def added(self):
        if self.meta.get("added"):
            return self.meta["added"]
        for f in ("tis-clone.resume", "MANIFEST", SITE):
            p = os.path.join(self.path, f)
            if os.path.exists(p):
                d = datetime.datetime.fromtimestamp(os.path.getctime(p)).date().isoformat()
                self.save_meta(added=d)
                return d
        return None

    _failed_cache = {}

    def failed(self):
        """Files whose last MANIFEST line is FAILED (Fix missing pages retries them)"""
        mf = os.path.join(self.path, "MANIFEST")
        try:
            m = os.path.getmtime(mf)
        except OSError:
            return 0
        hit = Car._failed_cache.get(mf)
        if hit and hit[0] == m:
            return hit[1]
        stamp = _stamp(mf)
        disk = cache_get(self.path, "failed", stamp)
        if disk is not None:
            Car._failed_cache[mf] = (m, disk)
            return disk
        last = {}
        with open(mf, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                f = line.split("\t", 2)
                if len(f) > 1 and not line.startswith("#"):
                    last[f[1]] = f[0]
        n = sum(1 for v in last.values() if v == "FAILED")
        Car._failed_cache[mf] = (m, n)
        cache_put(self.path, "failed", stamp, n)
        return n

    def info(self):
        st = job.State(self.path)
        return {
            "id": self.id, "name": self.name, "path": self.path, "linked": self.linked, "status": self.status(),
            "kinds": self.kinds(), "size": self.size(), "added": self.added(), "updated": self.meta.get("updated"),
            "has_site": os.path.isfile(os.path.join(self.site, "index.html")), "args": st.args() or "", "failed": self.failed(),
            "steps_total": len(st.todo() or []) + 1 if st.todo() else 0,
            "steps_done": len([d for d in st.done() if not d.startswith("pdf:")]),
            "make": self.meta.get("make") or (job.parse_args(st.args() or "").get("ref") or "::").split(":")[0],
            "model": self.meta.get("model") or (job.parse_args(st.args() or "").get("ref") or "::").split(":")[1].replace("_", " "),
            "has_pdfs": os.path.isfile(os.path.join(self.site, "PDFs", "index.html")),
            "combined": self.combined, "root": self.root,
            "in_library": not self.linked and not self.combined,
        }


class Library:
    def __init__(self, settings):
        self.settings = settings

    @property
    def root(self):
        return self.settings["library_dir"]

    def cars(self, hidden=False):
        """The cars in My cars.  hidden=True also returns the ones removed from My cars (their files kept)"""
        found = []
        if os.path.isdir(self.root):
            if is_combined_site(self.root):
                found += [Car(m, root=self.root) for m in combined_members(self.root)]
            else:
                for name in sorted(os.listdir(self.root)):
                    p = os.path.join(self.root, name)
                    if is_combined_site(p):
                        found += [Car(m, linked=True, root=p) for m in combined_members(p)]
                    elif is_car_folder(p):
                        found.append(Car(p))
        have = {os.path.normcase(c.path) for c in found}
        for p in self.settings["linked_folders"]:
            if not os.path.isdir(p):
                continue
            if is_combined_site(p):
                new = [Car(m, linked=True, root=p) for m in combined_members(p)]
            elif is_car_folder(p):
                new = [Car(p, linked=True)]
            else:
                new = []
            for c in new:
                if os.path.normcase(c.path) not in have:
                    have.add(os.path.normcase(c.path))
                    found.append(c)
        if not hidden:
            gone = {os.path.normcase(p) for p in self.settings["hidden_cars"]}
            found = [c for c in found if os.path.normcase(c.path) not in gone]
        return sorted(found, key=lambda c: c.name.lower())

    def hide(self, car_id):
        hidden = [p for p in self.settings["hidden_cars"] if os.path.normcase(p) != os.path.normcase(car_id)]
        self.settings["hidden_cars"] = hidden + [car_id]

    def unhide(self, path):
        """Show again what was removed from My cars: the car itself, or every car of a combined site"""
        k = os.path.normcase(path)
        self.settings["hidden_cars"] = [p for p in self.settings["hidden_cars"]
                                        if os.path.normcase(p) != k and not os.path.normcase(p).startswith(k + os.sep)]

    def get(self, car_id):
        for c in self.cars(hidden=True):
            if os.path.normcase(c.path) == os.path.normcase(car_id):
                return c
        if os.path.isdir(car_id) and is_car_folder(car_id):
            return Car(car_id, linked=True)
        return None

    def new_car_folder(self, name):
        os.makedirs(self.root, exist_ok=True)
        base = os.path.join(self.root, safe_name(name))
        path, n = base, 2
        while os.path.exists(path) and not os.path.isfile(os.path.join(path, "car.json")):
            path = "%s (%d)" % (base, n)
            n += 1
        os.makedirs(path, exist_ok=True)
        return Car(path)

    def link(self, path):
        linked = list(self.settings["linked_folders"])
        if path not in linked:
            linked.append(path)
            self.settings["linked_folders"] = linked

    def unlink(self, path):
        self.settings["linked_folders"] = [p for p in self.settings["linked_folders"]
                                           if os.path.normcase(p) != os.path.normcase(path)]

    # ---- importing what tis-clone downloaded ----

    def find_imports(self):
        """Car folders tis-clone made under WSL (~/tis-download-*), and folders next to the cars kept somewhere
        else (D:\\Manuals\\2016 RAV4 next to a linked D:\\Manuals\\2001 Land Cruiser), that aren't in the
        library yet"""
        have = {os.path.normcase(c.path) for c in self.cars()}
        have |= {os.path.normcase(c.root) for c in self.cars() if c.combined and c.linked} - {None}
        names_have = {c.name.lower() for c in self.cars()}
        out = []
        patterns = []
        for d in running_wsl_distros():
            for host in ("\\\\wsl.localhost", "\\\\wsl$"):
                home = "%s\\%s\\home" % (host, d)
                try:
                    users = os.listdir(home)
                except OSError:
                    continue
                patterns += [os.path.join(home, u, "tis-download*") for u in users]
                break
        parents = {os.path.dirname(os.path.normpath(p)) for p in self.settings["linked_folders"]}
        patterns += [os.path.join(p, "*") for p in sorted(parents) if p and os.path.dirname(p) != p]
        seen = set()
        for pat in patterns if os.name == "nt" else []:
            try:
                paths = glob.glob(pat)
            except OSError:
                paths = []
            if pat.endswith("*") and is_combined_site(os.path.dirname(pat)):
                paths = [os.path.dirname(pat)] + paths
            for p in paths:
                key = os.path.normcase(p).replace("\\\\wsl$\\", "\\\\wsl.localhost\\")
                if os.path.basename(p) == RECORDS:
                    continue
                members = combined_members(p)
                if members:
                    names = [Car(m, root=p).name for m in members if os.path.normcase(m) not in have]
                    if names and key not in seen:
                        seen.add(key)
                        out.append({"path": p, "name": "%d cars in one site: %s" % (len(names), ", ".join(names)),
                                    "status": "finished", "wsl": p.startswith("\\\\wsl"), "finished": True,
                                    "combined": True, "count": len(names)})
                    continue
                if key in seen or os.path.normcase(p) in have or not is_car_folder(p):
                    continue
                seen.add(key)
                car = Car(p)
                if car.name.lower() in names_have:
                    continue            # the same car is already in My cars (ie: from a combined site)
                out.append({"path": p, "name": car.name, "status": car.status(), "wsl": p.startswith("\\\\wsl"),
                            "finished": car.status() == "finished"})
        return out


def copy_car(src, dst, progress=lambda done, total: None, cancelled=lambda: False):
    """Copy a car folder (tens of thousands of small files), skipping files already copied"""
    files = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in ("pdfwork",)]    # tis-pdfbook's page cache
        for f in filenames:
            files.append(os.path.join(dirpath, f))
    total = len(files)
    for i, s in enumerate(files):
        if cancelled():
            return False
        rel = os.path.relpath(s, src)
        d = os.path.join(dst, rel)
        try:
            st = os.stat(s)
            if os.path.exists(d) and os.path.getsize(d) == st.st_size:
                continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
        except OSError:
            pass
        if i % 200 == 0:
            progress(i, total)
    progress(total, total)
    return True
