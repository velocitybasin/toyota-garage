"""Download one car: tis-clone's `tis-clone` command and its dl-*.sh scripts, in Python.

The folder layout and the progress files are tis-clone's own (MANIFEST, tis-clone.resume, tis-clone.log,
techinfo.toyota.com/...), so a car downloaded with tis-clone under WSL carries on here where it stopped,
and the other way round.
"""

import gzip
import os
import re
import shutil
import time

from . import engine

EN = "/t3Portal/external/en"
EXIT_SESSION = 75
EXIT_STOPPED = 130
HREF_XHTML_RE = re.compile(r'href=.*xhtml')
TOC_HREF_RE = re.compile(r'href="([^"]*xhtml[^"]*)"')

# dl-html-*.sh and dl-pdf-*.sh: script -> (folder under EN, prefix)
SIMPLE = {
    "dl-html-rm.sh": ("rm", "RM"), "dl-html-bm.sh": ("cr", "BM"), "dl-html-cr.sh": ("cr", "CR"),
    "dl-html-nm.sh": ("ncf", "NM"), "dl-html-ncf.sh": ("ncf", "NCF"),
    "dl-pdf-ewd.sh": ("ewd", "EWD"), "dl-pdf-em.sh": ("ewd", "EM"), "dl-pdf-wd.sh": ("ewd", "WD"),
    "dl-pdf-br.sh": ("cr", "BR"),
}
STEP_NAMES = {
    "rm": "Repair manual", "ewd": "Wiring diagrams", "bm": "Body/collision manual", "nm": "New car features",
    "dl-html-doc.sh": "Other manual", "dl-ref.sh": "Owner's manuals and reference", "dl-bulletins.sh":
    "Service bulletins and recalls", "tis-frm.py": "Labor times", "dl-framework.sh": "Viewer files",
}
SECTION_OF = {
    "dl-html-rm.sh": "rm", "dl-html-ewd.sh": "ewd", "dl-pdf-ewd.sh": "ewd", "dl-pdf-em.sh": "ewd", "dl-pdf-wd.sh": "ewd",
    "dl-html-bm.sh": "bm", "dl-html-cr.sh": "bm", "dl-pdf-br.sh": "bm", "dl-html-nm.sh": "nm", "dl-html-ncf.sh": "nm",
}


def step_name(step):
    script, _, arg = step.partition(":")
    if script == "dl-html-doc.sh":
        return "%s %s" % (STEP_NAMES[script], arg)
    return STEP_NAMES.get(SECTION_OF.get(script, script), script)


# ---- what to download (tis-clone's arguments) -----------------------------------------------------------

def parse_args(text):
    """tis-clone's argument string (as saved in tis-clone.resume) -> options dict"""
    o = {"code": "", "rm": "", "ewd": "", "bm": "", "nm": "", "docs": [], "ref": "", "no_ref": False,
         "no_sb": False, "no_frm": False, "no_refdocs": False}
    words = text.split()
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("--rm", "--ewd", "--bm", "--nm") and i + 1 < len(words):
            o[w[2:]] = words[i + 1]
            i += 2
        elif w == "--doc":
            i += 1
            while i < len(words) and not words[i].startswith("-"):
                if words[i] not in o["docs"]:
                    o["docs"].append(words[i])
                i += 1
        elif w == "--ref" and i + 1 < len(words):
            o["ref"] = words[i + 1]
            i += 2
        elif w in ("--no-ref", "--no-sb", "--no-frm", "--no-refdocs"):
            o[w[2:].replace("-", "_")] = True
            i += 1
        elif w == "--no-pdf":
            i += 1
        elif not w.startswith("-") and not o["code"]:
            o["code"] = w
            i += 1
        else:
            i += 1
    return o


def format_args(o):
    parts = [o.get("code") or ""]
    for s in ("rm", "ewd", "bm", "nm"):
        if o.get(s):
            parts.append("--%s %s" % (s, o[s]))
    parts += ["--doc %s" % d for d in o.get("docs", [])]
    if o.get("ref") and not o.get("no_ref"):
        parts.append("--ref %s" % o["ref"])
    for flag in ("no_ref", "no_sb", "no_frm", "no_refdocs"):
        if o.get(flag):
            parts.append("--" + flag.replace("_", "-"))
    return " ".join(p for p in parts if p)


# ---- the resume file --------------------------------------------------------------------------------------

class State:
    """tis-clone.resume: ARGS, TODO, NOTFOUND, DONE <step> and FINISHED lines"""

    def __init__(self, folder):
        self.path = os.path.join(folder, "tis-clone.resume")

    def lines(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def get(self, key):
        return [line[len(key) + 1:] for line in self.lines() if line.startswith(key + " ") or line == key]

    def args(self):
        a = self.get("ARGS")
        return a[0] if a else None

    def todo(self):
        t = self.get("TODO")
        return t[-1].split() if t else None

    def done(self):
        return set(self.get("DONE"))

    def finished(self):
        return any(line.startswith("FINISHED") for line in self.lines())

    def start(self, args):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("# tis-clone: the last command, the manuals it found and the steps it finished.  "
                     "Read by tis-clone --resume\nARGS %s\n" % args)

    def add(self, line):
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def unfinish(self):
        """Allow another run (Check for updates) to go through every step again"""
        keep = [line for line in self.lines() if not line.startswith(("FINISHED", "DONE "))]
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(keep) + "\n")


# ---- the job ---------------------------------------------------------------------------------------------

class Job:
    """Downloads one car folder.  run() returns 0 (finished), 1 (some files failed), 75 (needs a login) or 130"""

    def __init__(self, folder, cfg, options=None, log=print, progress=lambda **kw: None, cancelled=lambda: False):
        self.folder = folder
        self.cfg = cfg
        self.root = cfg["FSM_URLBASE"]
        self.options = options
        self.log = log
        self.progress = progress
        self.cancelled = cancelled
        self.state = State(folder)
        self.tracking = None

    # progress: the pages of the step that's running
    def track(self, paths, label):
        tf = engine.script("tis-fetch")
        status = {}
        mf = os.path.join(self.folder, "MANIFEST")
        if os.path.exists(mf):
            with open(mf, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    f = line.rstrip("\n").split("\t")
                    if len(f) > 1 and not line.startswith("#"):
                        status[f[1]] = f[0]
        paths = set(paths)
        done = sum(1 for p in paths if status.get(p) in tf.DONE)
        self.tracking = {"paths": paths, "done": done, "total": len(paths), "label": label}
        self.progress(item_done=done, item_total=len(paths), item_label=label)

    def on_record(self, status, path, size, note):
        t = self.tracking
        if t and path in t["paths"]:
            t["paths"].discard(path)
            if status in ("OK", "MISSING", "FORBIDDEN"):
                t["done"] += 1
            self.progress(item_done=t["done"], item_total=t["total"], item_label=t["label"])
        if status == "OK":
            self.progress(bytes_added=size)

    def fetch(self, items, **kw):
        if self.cancelled():
            return EXIT_STOPPED
        return engine.fetch(items, **kw)

    # ---- tis-clone ----

    def run(self, refresh=False):
        with engine.using_cfg(self.cfg):
            os.makedirs(self.root, exist_ok=True)
            try:
                return self._run(refresh)
            except engine.Cancelled:
                return EXIT_STOPPED
            except SystemExit as e:             # tis-refsearch exits 75 when a re-login is refused
                return e.code if isinstance(e.code, int) else 1

    def _run(self, refresh):
        st = self.state
        saved = st.args()
        if self.options is not None:
            args = format_args(self.options)
        elif saved:
            args = saved
        else:
            self.log("Nothing to download: this folder has no tis-clone.resume.")
            return 1
        o = parse_args(args)
        if refresh:
            st.unfinish()
            self.forget_tocs()
        if saved != args:
            st.start(args)
        if st.finished() and not refresh:
            self.log("Already finished.  Building the website again in case anything changed.")
            self.build_website()
            return 0

        failed = False
        todo = st.todo()
        if todo is None or refresh:
            todo = self.probe(o)
            if todo is None:
                return self.last_rc
            # A refresh asks TIS for each table of contents again, so new pages get downloaded
            st.add("TODO " + " ".join(todo))
        else:
            for nf in st.get("NOTFOUND"):
                self.log("    ** " + nf)
                failed = True

        mf = os.path.join(self.folder, "MANIFEST")
        if os.path.exists(mf):
            self.log("Checking the last files downloaded ...")
            engine.run_main("tis-verify", ["--last", "20", "--fix"])

        steps = todo + ["dl-framework.sh:"]
        done = st.done()
        self.progress(steps=[step_name(s) for s in steps], step_index=0)
        for i, step in enumerate(steps):
            self.progress(step_index=i, step_label=step_name(step), item_done=0, item_total=0, item_label="")
            if step in done:
                self.log("########## %s: finished last time, skipping" % step)
                continue
            self.log("########## %s" % step)
            rc = self.run_step(step)
            self.tracking = None
            if rc in (EXIT_SESSION, EXIT_STOPPED):
                return rc
            if rc == 0:
                st.add("DONE " + step)
            else:
                failed = True
        self.progress(step_index=len(steps), step_label="Building the website", item_done=0, item_total=0)
        if failed:
            self.log("Some files didn't download.  The website was still built with everything that did; "
                     "Resume tries the missing files again.")
        self.build_website()
        if not failed:
            st.add("FINISHED " + time.strftime("%Y-%m-%d %H:%M:%S"))
        return 1 if failed else 0

    def forget_tocs(self):
        """Check for updates: mark every table of contents FAILED in the MANIFEST so it's fetched again, and
        with it any pages TIS has added since"""
        lines = []
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        for dirpath, dirnames, filenames in os.walk(os.path.join(self.root, "t3Portal", "external")):
            dirnames[:] = [d for d in dirnames if d not in ("ewd", "search")]
            for f in filenames:
                if f in ("toc.xml", "termdata.xml"):
                    p = os.path.join(dirpath, f)
                    if "Made by tis-refsearch.py" in read_text(p, 400):
                        continue
                    rel = "/" + os.path.relpath(p, self.root).replace(os.sep, "/")
                    lines.append("FAILED\t%s\t0\t%s\tcheck for updates\n" % (rel, stamp))
        if lines:
            with open(os.path.join(self.folder, "MANIFEST"), "a", encoding="utf-8") as fh:
                fh.writelines(lines)
            self.log("Checking %d tables of contents for new pages" % len(lines))

    def probe(self, o):
        """Which manuals TIS has: tis-clone's candidate list, fetched in one go.  Returns the TODO steps"""
        rm, ewd, bm, nm = (o[s] or o["code"] for s in ("rm", "ewd", "bm", "nm"))
        asked = [s for s in ("rm", "ewd", "bm", "nm") if o[s]]
        cands = []
        if rm:
            cands += [("rm", "dl-html-rm.sh", rm, "%s/rm/RM%s/toc.xml" % (EN, rm)),
                      ("rm", "dl-html-doc.sh", "RM" + rm, "%s/atm/RM%s/toc.xml" % (EN, rm))]
        if ewd:
            cands += [("ewd", "dl-html-ewd.sh", ewd, "%s/ewdappu/%s%s/xhtml/termdata.xml" % (EN, p, ewd)) for p in ("EM", "EWD", "")]
            cands += [("ewd", "dl-pdf-%s.sh" % p.lower(), ewd, "%s/ewd/%s%s/toc.xml" % (EN, p, ewd)) for p in ("EWD", "EM", "WD")]
        if bm:
            cands += [("bm", s, bm, "%s/cr/%s%s/toc.xml" % (EN, p, bm)) for s, p in
                      (("dl-html-bm.sh", "BM"), ("dl-html-cr.sh", "CR"), ("dl-pdf-br.sh", "BR"))]
        if nm:
            cands += [("nm", s, nm, "%s/ncf/%s%s/toc.xml" % (EN, p, nm)) for s, p in (("dl-html-nm.sh", "NM"), ("dl-html-ncf.sh", "NCF"))]
        for d in o["docs"]:
            cands += [("doc", "dl-html-doc.sh", d, "%s/%s/%s/toc.xml" % (EN, t, d)) for t in ("rm", "atm", "cr", "ncf")]

        self.log("Checking which manuals TIS has ...")
        self.progress(step_label="Checking which manuals TIS has")
        rc = self.fetch([c[3] for c in cands], quiet=True, requisites=False)
        if rc in (EXIT_SESSION, EXIT_STOPPED) or rc != 0:
            if rc not in (EXIT_SESSION, EXIT_STOPPED):
                self.log("Could not check which manuals exist (see above).")
            self.last_rc = rc
            return None
        todo, found = [], set()
        for section, script, code, path in cands:
            f = self.local(path)
            if os.path.isfile(f) and (script == "dl-html-ewd.sh" or HREF_XHTML_RE.search(read_text(f))):
                step = "%s:%s" % (script, code)
                if step not in todo:
                    todo.append(step)
                    found.add(section)
                    self.log("    found %s" % "/".join(path.split("/")[4:6]))
        for s in ("rm", "ewd", "bm", "nm"):
            c = o[s] or o["code"]
            if c and s not in found:
                if s in asked:
                    msg = "no %s manual on TIS for %s (asked for with --%s)" % (s, c, s)
                    self.log("    ** " + msg)
                    self.state.add("NOTFOUND " + msg)
                else:
                    self.log("    (no %s manual on TIS for %s, skipping)" % (s, c))
        for d in o["docs"]:
            if "dl-html-doc.sh:" + d not in todo:
                self.log("    (no HTML publication %s on TIS, skipping)" % d)
        if not todo:
            self.log("TIS has none of the manuals asked for.")
            self.last_rc = 1
            return None
        if o["ref"] and not o["no_ref"]:
            if not o["no_refdocs"]:
                todo.append("dl-ref.sh:" + o["ref"])
            if not o["no_sb"]:
                todo.append("dl-bulletins.sh:" + o["ref"])
            if not o["no_frm"]:
                todo.append("tis-frm.py:" + o["ref"])
        return todo

    def run_step(self, step):
        script, _, arg = step.partition(":")
        if script in SIMPLE:
            folder, prefix = SIMPLE[script]
            return self.dl_inc("%s/%s/%s%s" % (EN, folder, prefix, arg), step_name(step))
        if script == "dl-html-doc.sh":
            return self.dl_doc(arg)
        if script == "dl-html-ewd.sh":
            return self.dl_ewd(arg)
        if script in ("dl-ref.sh", "dl-bulletins.sh"):
            return self.dl_ref(arg, bulletins=script == "dl-bulletins.sh")
        if script == "tis-frm.py":
            div, model, years = split_ref(arg)
            if self.cancelled():
                return EXIT_STOPPED
            return engine.run_main("tis-frm", [div, model, years])
        if script == "dl-framework.sh":
            return self.dl_framework()
        self.log("Don't know how to run %s" % step)
        return 1

    def local(self, path):
        return os.path.join(self.root, path.lstrip("/").replace("/", os.sep))

    # ---- dl-html-inc.sh ----

    def dl_inc(self, folder, label):
        toc = self.local(folder + "/toc.xml")
        if "Made by tis-refsearch.py" not in read_text(toc, 400):
            rc = self.fetch([folder + "/toc.xml"])
            if rc in (EXIT_SESSION, EXIT_STOPPED):
                return rc
        text = read_text(toc)
        hrefs = [m.group(1) for line in text.splitlines() if HREF_XHTML_RE.search(line)
                 for m in [re.search(r'href="([^"]*)"', line)] if m]
        if not hrefs:
            self.log("No documents in %s/toc.xml.  Is the identifier right for this manual type?" % folder)
            return 1
        siid = self.cfg.get("SIID") or "1520435234586"
        items = ["%s?sisuffix=ff&locale=en&siid=%s" % (h, siid) for h in hrefs]
        self.track([h.split("?")[0].split("#")[0] for h in hrefs], label + " pages")
        rc = self.fetch(items)
        if rc in (EXIT_SESSION, EXIT_STOPPED):
            return rc
        self.make_toc_html(toc)
        return rc

    def make_toc_html(self, toc):
        out = os.path.join(os.path.dirname(toc), "toc.html")
        with open(out + ".new", "w", encoding="utf-8") as fh:
            ok = engine.run_main("toc2html", [toc], fh) == 0
        if ok:
            os.replace(out + ".new", out)
        else:
            os.remove(out + ".new")
        shutil.copy(os.path.join(engine.FRAMEWORK, "index.html"), os.path.dirname(toc))

    # ---- dl-html-doc.sh ----

    def dl_doc(self, pub):
        for t in ("rm", "atm", "cr", "ncf"):
            if os.path.isfile(self.local("%s/%s/%s/toc.xml" % (EN, t, pub))):
                return self.dl_inc("%s/%s/%s" % (EN, t, pub), pub)
        for t in ("rm", "atm", "cr", "ncf"):
            rc = self.fetch(["%s/%s/%s/toc.xml" % (EN, t, pub)], quiet=True, requisites=False)
            if rc in (EXIT_SESSION, EXIT_STOPPED):
                return rc
            if os.path.isfile(self.local("%s/%s/%s/toc.xml" % (EN, t, pub))):
                return self.dl_inc("%s/%s/%s" % (EN, t, pub), pub)
        self.log("TIS has no %s in rm/, atm/, cr/ or ncf/" % pub)
        return 1

    # ---- dl-ref.sh / dl-bulletins.sh ----

    def dl_ref(self, ref, bulletins=False):
        div, model, years = split_ref(ref)
        kind, what, rerun = ("bulletins", "Service Bulletins, Tech Tips and Campaigns", "dl-bulletins.sh") if bulletins \
            else ("ref", "Reference Information", "dl-ref.sh")
        name = re.sub(r"[ /]", "_", "%s_%s_%s" % (div, model, years)).upper().replace(",", "+")
        folder = "%s/%s/%s" % (EN, kind, name)
        toc = self.local(folder + "/toc.xml")
        os.makedirs(os.path.dirname(toc), exist_ok=True)
        argv = (["-g", "bulletins", "-g", "campaigns"] if bulletins else []) + \
            ["--toc", toc, "--rerun", rerun, "--what", what, div, model, years]
        self.progress(item_label="Searching TIS")
        if self.cancelled():
            return EXIT_STOPPED
        rc = engine.run_main("tis-refsearch", argv)
        if rc == EXIT_SESSION:
            return rc
        if 'href="/' not in read_text(toc):
            self.log("TIS found no %s documents for %s %s %s" % (what, div, model, years))
            return rc
        rc2 = self.dl_inc(folder, step_name(("dl-bulletins.sh" if bulletins else "dl-ref.sh") + ":"))
        return rc2 if rc2 else rc

    # ---- dl-html-ewd.sh ----

    def dl_ewd(self, code):
        failed = False
        uri = None

        def fetch(items, **kw):
            nonlocal failed
            items = [i.replace("\r", "") for i in items]
            items = [i for i in items if not re.search(r"/-?\.[a-z0-9]*$", i)]
            if not items:
                return 0
            rc = self.fetch(items, base=uri + "/ewd/", **kw)
            if rc in (EXIT_SESSION, EXIT_STOPPED):
                raise _Stop(rc)
            if rc:
                failed = True
            return rc

        try:
            for em in ("EM" + code, "EWD" + code, code):
                uri = "%s/ewdappu/%s" % (EN, em)
                fetch([uri + "/xhtml/termdata.xml"])
                if os.path.isfile(self.local(uri + "/xhtml/termdata.xml")):
                    break
            ewd = self.local(uri)
            termdata = os.path.join(ewd, "xhtml", "termdata.xml")
            if not os.path.isfile(termdata):
                self.log("termdata.xml did not download for EM%s, EWD%s or %s." % (code, code, code))
                return 1
            self.log("Wiring diagrams are in " + uri)
            months = [re.sub(r'".*$', "", re.sub(r'^.*startdate="', "", line))
                      for line in read_text(termdata).splitlines() if "yeardata" in line]

            items = [uri + "/ewd/" + f for f in (
                "ewd_index.html print.html intro/intro.html intro/intro.xml intro/repair.html intro/wh-intro.html "
                "intro/glossary.html intro/abbre.html intro/guide.html intro/srs_caution.html contents/overall/overall.html "
                "defs/indexList.xml defs/common-id.xml defs/sc.xml defs/area.xml styles/loads/ps_cap.xsl "
                "styles/connector/partsRefsHtml.xsl styles/connector/termInfo.xsl contents/system/text/svglang.xml "
                "contents/connector/connlist.xml contents/connector/parts.xml contents/overall/title.xml "
                "contents/relay/title.xml contents/routing/title.xml contents/routing/wire.xml contents/system/title.xml").split()]
            items += ["%s/ewd/icon/zoombar_0%d.png" % (uri, i) for i in range(1, 10)]
            for ym in months:
                items += ["%s/ewd/contents/connector/locrefs-%s.xml" % (uri, ym),
                          "%s/ewd/contents/connector/sysrefs-%s.xml" % (uri, ym),
                          "%s/ewd/contents/loads/ps-%s.xml" % (uri, ym)]
                items += ["%s/ewd/contents/tree/%s/tree-%s.xml" % (uri, ym, t)
                          for t in "connlist fuselist intro overall root routing system".split()]
            self.progress(item_label="Wiring diagram index")
            fetch(items)

            tree = os.path.join(ewd, "ewd", "contents", "tree")
            for _ in range(5):
                items = set()
                for ym in months:
                    d = os.path.join(tree, ym)
                    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                        if f.startswith("tree-") and f.endswith(".xml"):
                            for line in read_text(os.path.join(d, f)).splitlines():
                                if re.search(r"(book|note).*id=", line):
                                    m = re.search(r'.*id="([^"]*)"', line)
                                    if m:
                                        items.add("%s/ewd/contents/tree/%s/tree-%s.xml" % (uri, ym, m.group(1)))
                before = count_files(tree, "tree-")
                fetch(sorted(items))
                if count_files(tree, "tree-") == before:
                    break

            c = os.path.join(ewd, "ewd", "contents")
            cu = uri + "/ewd/contents"

            def figs(rel, pattern="<fig"):
                text = read_text(os.path.join(c, rel))
                out = set()
                for line in text.splitlines():
                    if pattern in line:
                        parts = line.split(">")
                        if len(parts) > 1:
                            out.add(parts[1].split("<")[0])
                return sorted(out)

            items = []
            for s in figs("connector/parts.xml"):
                items += ["%s/connector/figsvg/%s.svg" % (cu, s), "%s/connector/fig/%s.svgz" % (cu, s)]
            items += ["%s/connector/figrepair/%s.png" % (cu, p) for p in attr_lines(os.path.join(c, "connector", "connlist.xml"), "fig")]
            items += ["%s/connector/video/%s.mp4" % (cu, v) for v in attr_lines(os.path.join(c, "connector", "connlist.xml"), "video")]
            for d in ("relay", "routing"):
                for s in figs(d + "/title.xml"):
                    items += ["%s/%s/figsvg/%s.svg" % (cu, d, s), "%s/%s/fig/%s.svgz" % (cu, d, s), "%s/%s/pdf/%s.pdf" % (cu, d, s)]
            for s in figs("system/title.xml", "svgz"):
                items += ["%s/system/figsvg/%s.svg" % (cu, s), "%s/system/fig/%s.svgz" % (cu, s)]
            system = figs("system/title.xml")
            for x in system:
                items += ["%s/system/connect/%s.xml" % (cu, x), "%s/system/compact/%s.xml" % (cu, x), "%s/system/pdf/%s.pdf" % (cu, x)]
            items += ["%s/overall/pdf/%s.pdf" % (cu, p) for p in figs("overall/title.xml")]
            self.track([i for i in items], "Wiring diagram files")
            fetch(items)

            for x in system:
                compact = os.path.join(c, "system", "compact", x + ".xml")
                connect = os.path.join(c, "system", "connect", x + ".xml")
                if not os.path.isfile(compact) and os.path.isfile(connect):
                    os.makedirs(os.path.dirname(compact), exist_ok=True)
                    shutil.copy(connect, compact)
            for d in ("connector", "relay", "routing", "system"):
                figsvg = os.path.join(c, d, "figsvg")
                for f in os.listdir(figsvg) if os.path.isdir(figsvg) else []:
                    if f.endswith(".svg"):
                        svgz = os.path.join(c, d, "fig", f[:-4] + ".svgz")
                        if not os.path.isfile(svgz):
                            os.makedirs(os.path.dirname(svgz), exist_ok=True)
                            with open(os.path.join(figsvg, f), "rb") as src:
                                data = src.read()
                            with open(svgz, "wb") as dst:
                                dst.write(gzip.compress(data, mtime=0))
        except _Stop as s:
            return s.rc
        if failed:
            self.log("Some wiring diagram files FAILED.  Resume retries them.")
        return 1 if failed else 0

    # ---- dl-framework.sh ----

    def dl_framework(self):
        copytree(os.path.join(engine.FRAMEWORK, "framework"), os.path.join(self.root, "framework"))
        shutil.copy(os.path.join(engine.FRAMEWORK, "main.html"), self.root)
        items = ["/t3Portal/external/en/ewdappu/system/js/ewd/ewd.js", "/t3Portal/framework/skins/t3/js/all-t3.js"]
        items += ["/t3Portal/" + f for f in (
            "ewdappu/index.jsp ewdappu/pdrSelect.html external/en/ewdappu/system/js/ewd/EMUtil.js "
            "external/en/ewdappu/system/js/ewd/dict_ewdconst.js external/en/ewdappu/system/js/ewd/dict_ewdmessage.js "
            "external/en/ewdappu/system/js/ewd/lib/EWDPrint.js external/en/ewdappu/system/js/ewd/lib/WireList.js "
            "external/en/ewdappu/system/js/ewd/lib/domparser.js external/en/ewdappu/system/js/ewd/fig/svgfig.js "
            "staticcontent/js/t3StaticContentCommon.js portlets/tis/document/myFavorite/addLastVisitedDocs.do").split()]
        items += ["/t3Portal/resources/jsp/siviewer/icons/%s.gif" % f for f in
                  "empty page pagesel folder foldersel folderopen plus minus".split()]
        items += ["/t3Portal/resources/images/language/en/%s.png" % f for f in
                  ("english_selected spanish_selected french_selected english_available spanish_available "
                   "french_available en_unavailable es_unavailable fr_unavailable").split()]
        items += ["/t3Portal/framework/skins/t3/css/all-t3.css", "/t3Portal/resources/jsp/images/clear.gif",
                  "/t3Portal/resources/jsp/siviewer/icons/tis.png"]
        rc = self.fetch(items)
        if rc in (EXIT_SESSION, EXIT_STOPPED):
            return rc

        def patch(path, marker, subs):
            f = self.local(path)
            if not os.path.isfile(f):
                return
            if marker not in read_text(f):
                os.replace(f, f + ".orig")
            if os.path.isfile(f + ".orig"):
                text = read_text(f + ".orig")
                for a, b, is_re in subs:
                    text = re.sub(a, b, text) if is_re else text.replace(a, b)
                with open(f, "w", encoding="utf-8", newline="") as fh:
                    fh.write(text)

        patch("/t3Portal/external/en/ewdappu/system/js/ewd/ewd.js", 'ElY.EsZ="/figsvg";ElY.Esa=".svg";ElY.Esb', [
            ('ElY.EsZ="/fig";', 'ElY.EsZ="/figsvg";', False), ('ElY.Esa=".svgz";', 'ElY.Esa=".svg";', False),
            ('Ejx.EsZ="/fig";', 'Ejx.EsZ="/figsvg";', False), ('Ejx.Esa=".svgz";', 'Ejx.Esa=".svg";', False)])
        patch("/t3Portal/ewdappu/index.jsp", 'title="Home"', [
            ('<td class="left-align" id="back"', '<td style="vertical-align:top;"><a href="/index.html" target="_top" '
             'title="Home" style="font:bold 9pt Arial, sans-serif; color:black; text-decoration:none; white-space:nowrap; '
             'padding:0px 8px;">&lt; Home</a></td><td class="left-align" id="back"', False),
            (r'value="https?://techinfo\.toyota\.com(:443)?/t3Portal/external"', 'value="/t3Portal/external"', True)])
        patch("/t3Portal/external/en/ewdappu/system/js/ewd/fig/svgfig.js", 'if(this.EtV.getAttribute("width")!=Evw+"px")', [
            ('EtP.prototype.Evy=function(Evw,Elw){try{this.EtV.setAttribute("width",Evw+"px");this.EtV.setAttribute("height",Elw+"px");',
             'EtP.prototype.Evy=function(Evw,Elw){try{if(this.EtV.getAttribute("width")!=Evw+"px"){this.EtV.setAttribute("width",Evw+"px");}'
             'if(this.EtV.getAttribute("height")!=Elw+"px"){this.EtV.setAttribute("height",Elw+"px");}', False)])
        patch("/t3Portal/framework/skins/t3/js/all-t3.js", '//self.AJAX.setRequestHeader("Connection"', [
            ('self.AJAX.setRequestHeader("Connection"', '//self.AJAX.setRequestHeader("Connection"', False)])
        clear = self.local("/t3Portal/stylegraphics/clear.gif")
        src = self.local("/t3Portal/resources/jsp/images/clear.gif")
        if not os.path.isfile(clear) and os.path.isfile(src):
            os.makedirs(os.path.dirname(clear), exist_ok=True)
            shutil.copy(src, clear)
        return rc

    # ---- the website ----

    def build_website(self):
        with engine.using_cfg(self.cfg):
            self.log("########## Building the website")
            self.progress(step_label="Building the website", item_label="Fixing links")
            strip_urls(self.root, self.log)
            copytree(os.path.join(engine.FRAMEWORK, "framework"), os.path.join(self.root, "framework"))
            self.log("Search indexes:")
            self.progress(item_label="Building search")
            bs = engine.script("build-search")
            for dirpath, dirnames, filenames in os.walk(os.path.join(self.root, "t3Portal", "external")):
                dirnames.sort()
                if "toc.xml" in filenames and "toc.html" in filenames:
                    try:
                        bs.build(self.root, os.path.join(dirpath, "toc.xml"), False)
                    except Exception as e:
                        self.log("    search index for %s failed: %s" % (dirpath, e))
            self.progress(item_label="Menus and front page")
            for dirpath, dirnames, filenames in os.walk(os.path.join(self.root, "t3Portal", "external")):
                if "toc.html" in filenames and "toc.xml" in filenames:
                    self.make_toc_html(os.path.join(dirpath, "toc.xml"))
            self.build_index()
            self.log("Website ready in " + self.root)

    def build_index(self):
        out = os.path.join(self.root, "index.html")
        with open(out + ".new", "w", encoding="utf-8") as fh:
            rc = engine.run_main("build-index", [self.root], fh)
        if rc == 0:
            os.replace(out + ".new", out)
        else:
            os.remove(out + ".new")


class _Stop(Exception):
    def __init__(self, rc):
        self.rc = rc


def split_ref(ref):
    """MAKE:MODEL_WITH_UNDERSCORES:YEARS -> (MAKE, MODEL, YEARS)"""
    div, model, years = ref.split(":", 2)
    return div, model.replace("_", " "), years


def read_text(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit) if limit else fh.read()
    except OSError:
        return ""


def attr_lines(path, name):
    """grep 'name=' | sed 's/^.*name="//; s/".*$//' | sort -u"""
    out = set()
    for line in read_text(path).splitlines():
        if name + "=" in line:
            m = re.search(r'.*%s="([^"]*)"' % name, line)
            if m:
                out.add(m.group(1))
    return sorted(out)


def count_files(folder, prefix):
    return sum(1 for _, _, fs in os.walk(folder) for f in fs if f.startswith(prefix)) if os.path.isdir(folder) else 0


def copytree(src, dst):
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isdir(s):
            copytree(s, d)
        else:
            shutil.copy2(s, d)


HOSTS = re.compile(rb"https://techinfo\.toyota\.com:443|https://techinfo\.toyota\.com|techinfo\.toyota\.com|"
                   rb"https://techinfo\.qa2ddc\.toyota\.com|https://techinfo\.snapon\.com")
STRIP_EXT = (".xml", ".htm", ".html", ".xsl", ".js", ".css", ".jsp", ".orig")


def strip_urls(root, log):
    """tis-urlstripper.sh: drop wget's *linkId=* duplicates and TIS's host names, so the copy works offline"""
    removed = rewrote = 0
    for dirpath, dirnames, filenames in os.walk(root):
        for f in filenames:
            p = os.path.join(dirpath, f)
            if "linkId=" in f:
                os.remove(p)
                removed += 1
                continue
            if not f.lower().endswith(STRIP_EXT):
                continue
            try:
                with open(p, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if b"techinfo." not in data:
                continue
            new = HOSTS.sub(b"", data)
            if new != data:
                with open(p + ".part", "wb") as fh:
                    fh.write(new)
                os.replace(p + ".part", p)
                rewrote += 1
    log("Removed %d duplicate files, fixed links in %d files" % (removed, rewrote))
