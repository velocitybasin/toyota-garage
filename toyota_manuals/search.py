"""Search across every car: an SQLite full-text index (%APPDATA%\\Toyota Manuals\\search.db) of each
manual's pages, built from the same toc.xml files and page text tis-clone's per-manual search uses."""

import os
import re
import sqlite3
import threading
import urllib.parse

from . import engine, settings as settings_mod

INDEX_VERSION = 5
SCHEMA = """
CREATE TABLE IF NOT EXISTS tocs (car TEXT, toc TEXT, mtime REAL, PRIMARY KEY (car, toc));
CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(
    title, section, text, car UNINDEXED, car_name UNINDEXED, manual UNINDEXED, kind UNINDEXED,
    page UNINDEXED, toc UNINDEXED, system UNINDEXED, prefix='2 3', tokenize='unicode61');
CREATE TABLE IF NOT EXISTS words (word TEXT PRIMARY KEY, n INTEGER) WITHOUT ROWID;
"""

# The car system a page is about, from its section (TIS sections are like "ENGINE MECHANICAL", "BRAKE") or
# title.  The first match wins, so the more specific come first.
SYSTEMS = [
    ("Safety (SRS)", ("srs", "airbag", "air bag", "seat belt", "pre-collision", "supplemental restraint")),
    ("Brakes", ("brake", "abs", "vsc", "trac", "skid control", "parking brake")),
    ("HVAC", ("air conditioning", "heater", "hvac", "a/c", "ventilation", "air conditioner")),
    ("Cooling", ("cooling", "radiator", "thermostat", "water pump")),
    ("Fuel & emissions", ("fuel", "sfi", "efi", "emission", "evap", "egr", "injector", "throttle", "intake air")),
    ("Ignition, starting & charging", ("ignition", "starting", "starter", "charging", "alternator", "generator", "battery")),
    ("Drivetrain", ("transmission", "transaxle", "clutch", "transfer", "propeller", "drive shaft", "differential",
                    "axle", "4wd", "a/t", "m/t", "driveline")),
    ("Suspension & steering", ("suspension", "steering", "alignment", "shock absorber", "tire", "wheel", "power steering")),
    ("Engine", ("engine mechanical", "engine", "cylinder head", "timing", "camshaft", "lubrication", "oil pump",
                "exhaust", "intake", "turbo", "supercharger", "2uz", "1gr", "2gr", "2az", "2ar", "1mz", "3ur", "1ur")),
    ("Lighting", ("lighting", "headlight", "headlamp", " lamp", "light")),
    ("Electrical", ("wiring", "electrical", "meter", "gauge", "wiper", "power window", "door lock", "audio",
                    "navigation", "network", "can communication", "multiplex", "horn", "sliding roof", "power source",
                    "ground", "relay", "fuse", "ecu", "immobiliser", "immobilizer", "entry", "theft", "cruise control")),
    ("Body & interior", ("body", "door", "seat", "interior", "exterior", "roof", "hood", "bumper", "glass", "mirror",
                         "collision", "panel", "frame", "windshield", "trim", "paint")),
    ("Maintenance", ("maintenance", "introduction", "general", "specifications", "how to", "lifting", "towing")),
]


def system_of(section, title):
    for text in (section or "", title or ""):
        t = " " + text.lower()
        for name, words in SYSTEMS:
            if any(w in t for w in words):
                return name
    return ""


KINDS = [("collision", "Body"), ("body repair", "Body"), ("wiring", "Wiring"), ("electrical", "Wiring"),
         ("transmission", "Repair"), ("repair manual", "Repair"), ("new car features", "New car features"),
         ("flat rate", "Labor times"), ("reference", "Reference"), ("bulletin", "Bulletins"), ("obd", "Repair")]
WORD_RE = re.compile(r"[A-Za-z0-9]+")
# "...; 2013 - 2014 MY RAV4 [12/2012 - 08/2014]": read_toc drops this, but it tells the versions apart
MODEL_YEAR_RE = re.compile(r";\s*(\d{4})(?:\s*-\s*(\d{4}))?\s+MY\b")


def kind_of(title):
    t = title.lower()
    return next((k for w, k in KINDS if w in t), "Other")


def model_years(root):
    """{href (as read_toc keys it): "2016 MY" or "2013-2014 MY"} for the toc entries that name model years"""
    out = {}
    for it in root.iter("item"):
        href = (it.get("href") or "").split("?")[0]
        m = MODEL_YEAR_RE.search(" ".join((it.findtext("name") or "").split()))
        if href and m and href not in out:
            out[href] = (m.group(1) + ("-" + m.group(2) if m.group(2) else "")) + " MY"
    return out



DTC_RE = re.compile(r"^[PBCU][0-9A-F]{4}$", re.I)
PDF_LINK_RE = re.compile(rb"""(?:href|location)\s*=\s*["']([^"'#?]+\.pdf)""", re.I)


def pdf_text_for(page_path, site, max_pages=40):
    """The file names and text of the PDFs a page opens (or that sit in its ../pdf/ folder)"""
    pdfs = []
    try:
        with open(page_path, "rb") as fh:
            raw = fh.read(200000)
    except OSError:
        return ""
    for m in PDF_LINK_RE.finditer(raw):
        link = urllib.parse.unquote(m.group(1).decode("utf-8", "replace"))
        # "/t3Portal/..." starts at the website's folder, not at the drive's
        base = site if link.startswith("/") else os.path.dirname(page_path)
        p = os.path.normpath(os.path.join(base, link.lstrip("/").replace("/", os.sep)))
        if p not in pdfs:
            pdfs.append(p)
    stem = os.path.splitext(os.path.basename(page_path))[0]
    guess = os.path.join(os.path.dirname(os.path.dirname(page_path)), "pdf", stem + ".pdf")
    if os.path.isfile(guess) and guess not in pdfs:
        pdfs.append(guess)
    out = []
    for p in pdfs[:5]:
        if not os.path.isfile(p):
            continue
        out.append(os.path.basename(p))
        try:
            from pypdf import PdfReader
            reader = PdfReader(p)
            for page in reader.pages[:max_pages]:
                out.append(page.extract_text() or "")
        except Exception:
            pass                    # a damaged or image-only PDF: its name is still searchable
    return " ".join(" ".join(out).split())


SUFFIXES = ("ations", "ation", "ments", "ment", "ings", "ing", "ers", "er", "ed", "es", "als", "al", "ly", "s", "e")


def stem(w):
    """The front of a word that its other forms share: removing, removal, remove -> remov (searched as
    remov*, so a half-typed word still works too)"""
    lw = w.lower()
    if not lw.isalpha():
        return w
    for suf in SUFFIXES:
        if lw.endswith(suf) and len(lw) - len(suf) >= 4:
            return w[:len(w) - len(suf)]
    return w


def _term(w):
    """One word for FTS5: a trouble code exactly, a short word exactly, others as the start of a word
    (and of its other forms)"""
    if DTC_RE.match(w):
        return '"%s"' % w.upper()
    return '"%s"' % w if len(w) < 3 else '"%s"*' % stem(w)


def build_match(text, expand=True):
    """The FTS5 query for what was typed: "exact phrase", -leave out, a DTC (P0171) exactly, other words
    as the start of a word (P04 finds P0420), and car words that mean the same (lean: fuel trim) too.
    Returns (match, dtc or None, [synonyms used])"""
    from . import synonyms
    pos, neg, dtc, used = [], [], None, []
    text = text.replace("\u2019", "'").replace("'", "")
    plain = []                  # runs of plain words, looked up as known car terms

    def flush():
        if not plain:
            return
        for words, alts in (synonyms.find(plain) if expand else [([w], []) for w in plain]):
            if len(words) == 1:
                main = _term(words[0])
            else:
                main = '"%s"' % " ".join(words)
            if alts:
                used.append((" ".join(words), alts))
                pos.append("(%s)" % " OR ".join([main] + ['"%s"' % " ".join(WORD_RE.findall(a)) for a in alts]))
            else:
                pos.append(main)
        plain.clear()

    for tok in re.findall(r'-?"[^"]*"|\S+', text):
        negative = tok.startswith("-") and len(tok) > 1
        if negative:
            tok = tok[1:]
        if tok.startswith('"'):
            flush()
            words = WORD_RE.findall(tok)
            if words:
                (neg if negative else pos).append('"%s"' % " ".join(words))
            continue
        ws = WORD_RE.findall(tok)
        if not ws:
            continue
        if negative:
            flush()
            neg.append('"%s"' % " ".join(ws) if len(ws) > 1 else _term(ws[0]))
            continue
        if len(ws) > 1 and any(c.isdigit() for c in tok) and "/" not in tok:
            # 04465-60320, P0171,P0172: keep the pieces together
            flush()
            pos.append('"%s"' % " ".join(ws))
            if DTC_RE.match(ws[0]):
                dtc = dtc or ws[0].upper()
            continue
        for w in ws:
            if DTC_RE.match(w):
                dtc = dtc or w.upper()
            plain.append(w)
    flush()
    if not pos:
        return None, None, []
    match = " AND ".join(pos)
    for n in neg:
        match = "(%s) NOT %s" % (match, n)
    return match, dtc, used


def phrase_match(text):
    """The FTS5 query for the words typed, side by side and in that order (the last may be half typed, or
    another form: drain plug finds drain plugs).  None when nothing was typed, or something is left out (-word)"""
    text = text.replace("\u2019", "'").replace("'", "")
    if re.search(r"(^|\s)-\w", text):
        return None
    words = WORD_RE.findall(text)
    if not words:
        return None
    if len(words) == 1:
        return _term(words[0])
    last = words[-1]
    end = '"' if text.rstrip().endswith('"') or len(last) < 2 else '"*'
    return '"%s%s' % (" ".join(words[:-1] + [last if end == '"' else stem(last)]), end)


class Search:
    def __init__(self):
        self.path = os.path.join(settings_mod.app_dir(), "search.db")
        self.lock = threading.Lock()
        self.progress = {}          # car -> {"done", "total", "name"} while indexing
        with self.connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] < INDEX_VERSION:
                # built by an older version (other columns or word rules): index again
                db.executescript("DROP TABLE IF EXISTS pages; DROP TABLE IF EXISTS tocs; DROP TABLE IF EXISTS words;")
                db.execute("PRAGMA user_version = %d" % INDEX_VERSION)
            db.executescript(SCHEMA)

    def connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def tocs_of(self, site):
        out = []
        for dirpath, dirnames, filenames in os.walk(os.path.join(site, "t3Portal", "external")):
            dirnames[:] = sorted(d for d in dirnames if d not in ("search", "ewd", "xhtml"))
            if "toc.xml" in filenames and "toc.html" in filenames:
                out.append(os.path.join(dirpath, "toc.xml"))
        return out

    def index_car(self, car, cancelled=lambda: False):
        """(Re)index a car's manuals whose toc.xml changed since the last time.  Returns pages added.
        A car in a combined site gets only its own manuals"""
        bs = engine.script("build-search")
        site = car.site
        car_name = car.name
        key = os.path.normcase(car.path)
        added = 0
        with self.lock:
            db = self.connect()
            try:
                known = dict(db.execute("SELECT toc, mtime FROM tocs WHERE car=?", (key,)).fetchall())
                tocs = [t for t in self.tocs_of(site) if car.owns(os.path.relpath(os.path.dirname(t), site))]
                todo = []
                for toc in tocs:
                    rel = os.path.relpath(toc, site)
                    m = max(os.path.getmtime(toc), os.path.getmtime(os.path.join(os.path.dirname(toc), "toc.html")))
                    if known.get(rel) != m:
                        todo.append((toc, rel, m))
                gone = set(known) - {os.path.relpath(t, site) for t in tocs}
                for rel in gone:
                    db.execute("DELETE FROM pages WHERE car=? AND toc=?", (key, rel))
                    db.execute("DELETE FROM tocs WHERE car=? AND toc=?", (key, rel))
                if not todo:
                    db.commit()
                    return 0
                import xml.etree.ElementTree as ET
                plan = []
                for toc, rel, m in todo:
                    try:
                        with open(toc, "rb") as fh:
                            raw = fh.read()
                        root = ET.fromstring(raw)
                    except (OSError, ET.ParseError):
                        continue
                    title = " ".join((root.findtext("name") or root.findtext("pubtitle") or rel).split())
                    plan.append((toc, rel, m, title, "frmapp" in rel,
                                 bs.read_toc(root), model_years(root)))
                total = sum(len(p[5]) for p in plan)
                self.progress[key] = {"name": car_name, "done": 0, "total": total}
                for toc, rel, m, title, titles_only, pages, years in plan:
                    db.execute("DELETE FROM pages WHERE car=? AND toc=?", (key, rel))
                    kind = kind_of(title)
                    rows = []
                    seen = {}
                    words = {}
                    for href, name, section in pages:
                        if cancelled():
                            return added
                        # The same page is often listed under several sections: index it once
                        base = href.split("#")[0]
                        if base in seen:
                            row = rows[seen[base]]
                            if section and section not in row[1].split(" · "):
                                rows[seen[base]] = (row[0], (row[1] + " · " + section) if row[1] else section) + row[2:]
                            self.progress[key]["done"] += 1
                            continue
                        seen[base] = len(rows)
                        # Each model-year range has its own page: say which one this is
                        my = years.get(href) or years.get(base)
                        if my and my not in name:
                            name = "%s — %s" % (name, my)
                        text = ""
                        if not titles_only:
                            fpath = os.path.join(site, href.split("#")[0].lstrip("/").replace("/", os.sep))
                            text = " ".join(bs.page_text(fpath).split())[:60000]
                            if len(text) < 600:
                                # A page that only opens a PDF (bulletins, reference, older manuals): its PDF's text
                                text = (text + " " + pdf_text_for(fpath, site)).strip()[:60000]
                        rows.append((name, section, text, key, car_name, title, kind, href, rel, system_of(section, name)))
                        for w in WORD_RE.findall((name + " " + (section or "") + " " + text[:20000]).lower()):
                            if len(w) >= 4 and w.isalpha():
                                words[w] = words.get(w, 0) + 1
                        self.progress[key]["done"] += 1
                    db.executemany("INSERT INTO pages (title, section, text, car, car_name, manual, kind, page, toc, system) "
                                   "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
                    db.executemany("INSERT INTO words VALUES (?, ?) ON CONFLICT(word) DO UPDATE SET n = n + excluded.n",
                                   words.items())
                    db.execute("INSERT OR REPLACE INTO tocs VALUES (?,?,?)", (key, rel, m))
                    db.commit()
                    added += len(rows)
            finally:
                self.progress.pop(key, None)
                db.close()
        return added

    def forget_car(self, car_path):
        key = os.path.normcase(car_path)
        with self.lock, self.connect() as db:
            db.execute("DELETE FROM pages WHERE car=?", (key,))
            db.execute("DELETE FROM tocs WHERE car=?", (key,))

    def query(self, text, car=None, kind=None, limit=60, offset=0, system=None, expand=True):
        match, dtc, used = build_match(text, expand)
        if not match:
            return {"results": [], "total": 0}
        where = ["pages MATCH ?"]
        args = [match]
        if car:
            where.append("car = ?")
            args.append(os.path.normcase(car))
        if kind:
            where.append("kind = ?")
            args.append(kind)
        base_where, base_args = list(where), list(args)
        if system:
            where.append("system = ?")
            args.append(system)
        sql_where = " AND ".join(where)
        # what was typed, as plain words: pages whose title has all of it come first
        phrase = " ".join(WORD_RE.findall(re.sub(r'(^|\s)-\S+', " ", text))).lower()
        order, order_args = [], []
        if dtc:
            order.append("(instr(upper(title), ?) > 0) DESC")
            order_args.append(dtc)
        if len(phrase) >= 4:
            order.append("(instr(lower(title), ?) > 0) DESC")
            order_args.append(phrase)
        together = phrase_match(text)
        if together and " " in together:
            # then pages that say it word for word, ahead of those with the words here and there
            order.append("(rowid IN (SELECT rowid FROM pages WHERE pages MATCH ?)) DESC")
            order_args.append(together)
        with self.connect() as db:
            total = db.execute("SELECT count(*) FROM pages WHERE " + sql_where, args).fetchone()[0]
            rows = db.execute(
                "SELECT title, section, car, car_name, manual, kind, page, system, "
                "snippet(pages, 2, '[[', ']]', ' … ', 18) FROM pages WHERE " + sql_where +
                " ORDER BY " + "".join(o + ", " for o in order) +
                "bm25(pages, 8.0, 2.0, 1.0) LIMIT ? OFFSET ?", args + order_args + [limit, offset]).fetchall()
            car_where = "pages MATCH ?" + (" AND car = ?" if car else "")
            car_args = [match] + ([os.path.normcase(car)] if car else [])
            facets = dict(db.execute("SELECT kind, count(*) FROM pages WHERE " + car_where + " GROUP BY kind", car_args).fetchall())
            systems = dict(db.execute("SELECT system, count(*) FROM pages WHERE " + " AND ".join(base_where) +
                                      " GROUP BY system", base_args).fetchall())
            systems.pop("", None)
            suggest = self.suggest(db, text) if total < 3 else None
        return {"total": total, "facets": facets, "systems": systems, "dtc": dtc, "suggest": suggest,
                "synonyms": [{"term": t, "also": a[:4]} for t, a in used],
                "results": [{"title": r[0], "section": r[1], "car": r[2], "car_name": r[3], "manual": r[4], "kind": r[5],
                             "page": r[6], "system": r[7], "snippet": r[8]} for r in rows]}

    def manual(self, text, car, nav, apart=False, limit=50, offset=0):
        """Search one manual, strictly: pages with the words side by side, and with apart=True the pages that
        have every word but only here and there.  nav: the web path of the manual's contents page.
        Returns {"indexed", "total", "apart" (how many of the others), "results"}"""
        toc = nav.strip("/").rsplit("/", 1)[0].lower() + "/toc.xml"
        scope = "car = ? AND replace(lower(toc), '\\', '/') = ?"
        where = [os.path.normcase(car), toc]
        out = {"indexed": False, "total": 0, "apart": 0, "results": []}
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM tocs WHERE " + scope, where).fetchone():
                return out
            out["indexed"] = True
            exact = phrase_match(text)
            every = build_match(text, expand=False)[0]
            if not every:
                return out
            exact = exact or every
            count = "SELECT count(*) FROM pages WHERE pages MATCH ? AND " + scope
            out["total"] = db.execute(count, [exact] + where).fetchone()[0]
            others = "rowid NOT IN (SELECT rowid FROM pages WHERE pages MATCH ?)"
            if exact != every:
                out["apart"] = db.execute(count + " AND " + others, [every] + where + [exact]).fetchone()[0]
            sql = ("SELECT title, section, page, snippet(pages, 2, '[[', ']]', ' … ', 16) FROM pages "
                   "WHERE pages MATCH ? AND " + scope)
            args = [every if apart else exact] + where
            if apart:
                sql += " AND " + others
                args.append(exact)
            title = "title : (%s)" % (every if apart else exact)
            sql += (" ORDER BY (rowid IN (SELECT rowid FROM pages WHERE pages MATCH ?)) DESC, "
                    "bm25(pages, 8.0, 2.0, 1.0) LIMIT ? OFFSET ?")
            for t, section, page, snip in db.execute(sql, args + [title, limit, offset]):
                out["results"].append({"title": t, "section": section, "page": page, "snippet": snip})
        return out

    def suggest(self, db, text):
        """'alternater' -> 'alternator': the typed words that aren't in any manual, swapped for the nearest
        word that is.  None when every word is known"""
        import difflib
        out, changed = [], False
        for tok in text.split():
            w = tok.lower().strip('"')
            if len(w) >= 4 and w.isalpha() and not tok.startswith("-") and \
                    not db.execute("SELECT 1 FROM words WHERE word = ?", (w,)).fetchone() and \
                    not db.execute("SELECT 1 FROM words WHERE word >= ? AND word < ? LIMIT 1", (w, w + "\uffff")).fetchone():
                cands = [r[0] for r in db.execute(
                    "SELECT word FROM words WHERE word >= ? AND word < ? AND length(word) BETWEEN ? AND ? "
                    "ORDER BY n DESC LIMIT 4000", (w[:1], w[:1] + "\uffff", len(w) - 2, len(w) + 2))]
                best = difflib.get_close_matches(w, cands, 1, 0.75)
                if best:
                    out.append(best[0])
                    changed = True
                    continue
            out.append(tok)
        return " ".join(out) if changed else None

    def stats(self):
        with self.connect() as db:
            return dict(db.execute("SELECT car, count(*) FROM pages GROUP BY car").fetchall())
