"""Parts inventory to and from a spreadsheet (CSV, or .xlsx with openpyxl).

Columns are matched by their header, so a list kept in Excel can come in as it is: name / part / item,
part number / part # / pn, description, category, fits / vehicle / car, quantity / qty / on hand,
reorder / min, cost / price, vendor / source, link / url, notes.
"""

import csv
import os
import re

COLUMNS = {
    "name": ("name", "part name", "part", "item"),
    "num": ("part number", "part #", "part no", "part no.", "pn", "p/n", "number", "oem number", "oem #"),
    "desc": ("description", "desc", "details"),
    "category": ("category", "type", "system"),
    "fits": ("fits", "vehicle", "vehicles", "car", "cars", "model", "fitment"),
    "qty": ("quantity", "qty", "on hand", "count", "stock"),
    "min": ("reorder", "reorder at", "reorder level", "min", "minimum"),
    "cost": ("cost", "price", "paid"),
    "vendor": ("vendor", "source", "store", "supplier"),
    "link": ("link", "url", "web"),
    "notes": ("notes", "note", "comments"),
}


def _key(header):
    h = re.sub(r"\s+", " ", (header or "").strip().lower())
    for k, names in COLUMNS.items():
        if h in names:
            return k
    for k, names in COLUMNS.items():
        if any(h.startswith(n) for n in names if len(n) > 3):
            return k
    return None


def _rows(path):
    if path.lower().endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        for row in ws.iter_rows(values_only=True):
            yield ["" if v is None else str(v) for v in row]
        return
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        yield from csv.reader(fh, dialect)


def _fits(text, garage_cars):
    """'RAV4, Camry' -> garage ids of the cars whose name mentions each; 'any'/'all' -> ['any']"""
    out = []
    for word in re.split(r"[,;/]| and ", text or ""):
        w = word.strip().lower()
        if not w:
            continue
        if w in ("any", "all", "any toyota", "any toyota/lexus", "universal"):
            return ["any"]
        tokens = w.split()
        for c in garage_cars:
            hay = " ".join(str(c.get(k) or "") for k in ("name", "nickname", "year", "make", "model", "vin")).lower()
            if all(t in hay for t in tokens) and c["id"] not in out:
                out.append(c["id"])
    return out


def import_file(path, userdata, garage_cars):
    rows = list(_rows(path))
    if not rows:
        return {"added": 0, "updated": 0, "skipped": 0, "columns": []}
    head = None
    for i, r in enumerate(rows[:10]):           # the header may not be the first row
        keys = [_key(h) for h in r]
        if "name" in keys or "num" in keys:
            head, start = keys, i + 1
            break
    if head is None:
        raise ValueError("No header row with a part name or part number column was found.")
    added = updated = skipped = 0
    for r in rows[start:]:
        v = {}
        for k, cell in zip(head, r):
            if k and str(cell).strip():
                v[k] = str(cell).strip()
        if not v.get("name") and not v.get("num"):
            skipped += 1
            continue
        if "fits" in v:
            v["fits"] = _fits(v["fits"], garage_cars)
        if "cost" in v:
            v["cost"] = v["cost"].replace("$", "").strip()
        existing = userdata.inv_find(v.get("num", ""), v.get("name", ""))
        userdata.save_inv(v, existing["id"] if existing else None)
        if existing:
            updated += 1
        else:
            added += 1
    return {"added": added, "updated": updated, "skipped": skipped, "columns": [h for h in head if h]}


def export_csv(path, userdata, garage_cars):
    names = {c["id"]: c.get("name", "") for c in garage_cars}
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Name", "Part number", "Description", "Category", "Fits", "Quantity", "Reorder at", "Cost",
                    "Dealer price", "Vendor", "Link", "Notes"])
        for p in userdata.inventory():
            fits = ", ".join("Any" if f == "any" else names.get(f, f) for f in p.get("fits", []))
            w.writerow([p.get("name", ""), p.get("num", ""), p.get("desc", ""), p.get("category", ""), fits,
                        p.get("qty", 0), p.get("min", 0), p.get("cost", ""), p.get("price", ""), p.get("vendor", ""),
                        p.get("link", ""), p.get("notes", "")])
    return os.path.getsize(path)


def export_jobs_csv(path, jobs):
    """Jobs as a spreadsheet: one row a job, its parts on one line (the start of a maintenance history)"""
    status = {"planned": "Planned", "waiting": "Waiting on parts", "in_progress": "In progress", "done": "Done"}
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Job", "Category", "Car", "Status", "Mileage", "Planned for", "Done on", "Steps done",
                    "Parts", "Parts cost", "Notes"])
        for j in jobs:
            parts = "; ".join("%s%s x%s" % (p.get("name") or "", " (%s)" % p["num"] if p.get("num") else "", p.get("qty") or 1)
                              for p in j.get("parts", []))
            w.writerow([j.get("name", ""), j.get("category", ""), j.get("car_name") or "", status.get(j.get("shown_status"), j.get("status", "")),
                        j.get("mileage", ""), j.get("planned_for", ""), j.get("completed", ""),
                        "%s/%s" % (j.get("tasks_done", 0), j.get("tasks_total", 0)) if j.get("tasks_total") else "",
                        parts, j.get("total_cost", ""), j.get("notes", "")])
    return os.path.getsize(path)
