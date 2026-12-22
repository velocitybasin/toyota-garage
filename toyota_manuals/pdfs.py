"""One PDF per manual: tis-clone's tis-mkpdfs.sh in Python.  Pages are rendered by tis-pdfbook.py with
wkhtmltopdf (installed separately from wkhtmltopdf.org) and the wiring diagrams joined with pdfjoin.py."""

import glob
import html
import os
import shutil
import subprocess
import types
import urllib.parse

from . import engine

WKHTML_PLACES = [r"C:\Program Files\wkhtmltopdf\bin", r"C:\Program Files (x86)\wkhtmltopdf\bin"]
WKHTML_URL = "https://wkhtmltopdf.org/downloads.html"


def find_wkhtmltopdf(extra=None):
    exe = "wkhtmltopdf.exe" if os.name == "nt" else "wkhtmltopdf"
    for d in ([extra] if extra else []) + WKHTML_PLACES:
        if d and os.path.isfile(os.path.join(d, exe)):
            return os.path.join(d, exe)
    return shutil.which("wkhtmltopdf")


def _quiet_subprocess():
    """subprocess for tis-pdfbook.py: no console window flashing up for every page"""
    shim = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("_")})
    flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW

    def run(cmd, **kw):
        if flags:
            kw.setdefault("creationflags", flags)
        return subprocess.run(cmd, **kw)
    shim.run = run
    return shim


def _pdfbook():
    mod = engine.script_extra("tis-pdfbook")
    mod.load_cfg = engine.current_cfg
    mod.subprocess = _quiet_subprocess()

    def start_server(folder, bind="", port=8080, handler=None):
        import functools
        import http.server
        return http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=folder))
    mod.tis_serve.start_server = start_server
    return mod


TYPES = [("RM", "RepairManual"), ("NM", "NewCarFeatures"), ("NCF", "NewCarFeatures"), ("BM", "CollisionRepair"),
         ("CR", "CollisionRepair"), ("BR", "BodyRepair"), ("EM", "ElectricalWiringDiagram"),
         ("EWD", "ElectricalWiringDiagram"), ("WD", "ElectricalWiringDiagram")]


def make_pdfs(cfg, log, progress=lambda **kw: None, cancelled=lambda: False):
    """Every manual of the car folder as PDFs/<vehicle>/<Type>-<DOCID>.pdf.  Returns 0 or 1 (some failed)"""
    wk = find_wkhtmltopdf()
    if not wk:
        log("wkhtmltopdf isn't installed, so no PDFs.  Get it from %s" % WKHTML_URL)
        return 2
    os.environ["PATH"] = os.path.dirname(wk) + os.pathsep + os.environ.get("PATH", "")
    root = cfg["FSM_URLBASE"]
    pdfdir = os.path.join(root, "PDFs")
    failed = 0
    with engine.using_cfg(cfg):
        book = _pdfbook()
        topic = engine.script("toc2topic")
        join = engine.script_extra("pdfjoin")
        jobs = []
        doc_root = os.path.join(root, "t3Portal", "document")
        for kind in sorted(os.listdir(doc_root)) if os.path.isdir(doc_root) else []:
            for docid in sorted(os.listdir(os.path.join(doc_root, kind))):
                if not os.path.isdir(os.path.join(doc_root, kind, docid, "xhtml")):
                    continue
                toc = os.path.join(root, "t3Portal", "external", "en", kind, docid, "toc.xml")
                if not os.path.isfile(toc):
                    continue
                t = next((name for p, name in TYPES if docid.startswith(p)), "Manual")
                if kind == "atm":
                    t = "TransmissionManual"
                if kind in ("ref", "bulletins", "frmapp"):
                    continue
                jobs.append((toc, t, docid))
        ewds = sorted(glob.glob(os.path.join(root, "t3Portal", "external", "en", "ewdappu", "*", "xhtml", "termdata.xml")))
        total = len(jobs) + len(ewds)
        model = None
        for i, (toc, t, docid) in enumerate(jobs):
            if cancelled():
                return 130
            if model is None:
                model = _topic(topic, toc) or "Manuals"
            out = os.path.join(pdfdir, model, "%s-%s.pdf" % (t, docid))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            progress(step_label="Making PDFs", item_label="%s-%s.pdf" % (t, docid), item_done=i, item_total=total)
            log("* Making " + out)
            if engine.run_main_mod(book, [toc, out, "-j", str(max(2, (os.cpu_count() or 4) - 1))]) != 0:
                failed = 1
        for i, term in enumerate(ewds):
            ewd = os.path.dirname(os.path.dirname(term))
            code = os.path.basename(ewd)
            if model is None:
                model = _topic(topic, term) or "Manuals"
            progress(step_label="Making PDFs", item_label="Wiring diagrams " + code, item_done=len(jobs) + i, item_total=total)
            for sub, label in (("overall", "Overall"), ("relay", "Relay"), ("routing", "Routing"), ("system", "System")):
                pdfs = sorted(glob.glob(os.path.join(ewd, "ewd", "contents", sub, "pdf", "*.pdf")))
                out = os.path.join(pdfdir, model, "ElectricalWiringDiagrams-%s-%s.pdf" % (code, label))
                if not pdfs:
                    continue
                if os.path.exists(out) and os.path.getmtime(out) >= max(os.path.getmtime(p) for p in pdfs):
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                log("* Joining %d %s wiring diagrams" % (len(pdfs), label.lower()))
                if engine.run_main_mod(join, [out] + pdfs) != 0:
                    failed = 1
        write_pdf_index(root)
    return failed


def _topic(mod, toc):
    try:
        return mod.topic_of(toc)
    except SystemExit:
        return None


def write_pdf_index(root):
    """PDFs/index.html: every PDFs/*/*.pdf, linked relatively so it works from any folder or a USB stick"""
    pdfdir = os.path.join(root, "PDFs")
    if not os.path.isdir(pdfdir):
        return
    parts = ['<!DOCTYPE html><html><head><meta charset="utf-8"><title>PDFs</title>'
             '<link rel="stylesheet" href="../framework/bootstrap.min.css"></head><body style="padding:20px">'
             '<p><a href="../index.html">&lt; Home</a></p><h3>PDFs</h3>']
    for folder in sorted(os.listdir(pdfdir)):
        files = sorted(glob.glob(os.path.join(pdfdir, folder, "*.pdf")))
        if not files:
            continue
        parts.append("<h5 style='margin-top:18px'>%s</h5><ul>" % html.escape(folder))
        for f in files:
            name = os.path.basename(f)
            size = os.path.getsize(f) // 1000000
            parts.append("<li><a href='%s/%s'>%s</a> <small>(%d MB)</small></li>" % (
                urllib.parse.quote(folder), urllib.parse.quote(name), html.escape(name), max(1, size)))
        parts.append("</ul>")
    parts.append("</body></html>")
    with open(os.path.join(pdfdir, "index.html"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts))
