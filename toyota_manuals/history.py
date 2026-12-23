"""A car's service history: its finished jobs, and services logged by hand (work done by a shop, or before you
kept jobs here).  Finished jobs aren't copied: they're read from the jobs, so changing, reopening or deleting a
job changes its line in the history too.  Logged services are userdata.json's "services" list."""

import csv
import html
import os
import re
import time

FIELDS = ("car", "car_name", "name", "date", "mileage", "shop", "cost", "parts", "notes", "category")


def miles(text):
    """184200 from "184,200 mi"; 0 when there's no number"""
    m = re.search(r"\d[\d,]*", str(text or ""))
    return int(m.group(0).replace(",", "")) if m else 0


def money(text):
    try:
        return float(re.sub(r"[^\d.]", "", str(text or "")) or 0)
    except ValueError:
        return 0.0


def part_line(p):
    qty = int(p.get("qty") or 1)
    return (p.get("name") or p.get("num") or "") + (" (%s)" % p["num"] if p.get("num") and p.get("name") else "") + \
        (" × %d" % qty if qty > 1 else "")


def from_job(j, gid, car_name):
    """A finished job as a line in the history"""
    when = j.get("completed") or time.strftime("%Y-%m-%d", time.localtime(j.get("updated") or j.get("created") or 0))
    # parts left unused aren't part of what was done; jobs from older versions never said which, so all are listed
    parts = [p for p in j.get("parts", []) if p.get("status") == "installed"]
    if not parts and not j.get("parts_asked"):
        parts = j.get("parts", [])
    return {"kind": "job", "id": j["id"], "gid": gid, "car_name": car_name, "items": j.get("items"),
            "name": j.get("name", ""), "date": when, "mileage": miles(j.get("mileage")), "shop": "",
            "cost": round(sum(money(p.get("cost") or p.get("price")) * int(p.get("qty") or 1) for p in parts), 2),
            "parts": [part_line(p) for p in parts], "notes": j.get("notes", ""), "category": j.get("category", ""),
            "photos": len(j.get("photos", []))}


def from_service(s, gid, car_name):
    return {"kind": "service", "id": s["id"], "gid": gid, "car_name": car_name, "items": s.get("items"), "name": s.get("name", ""),
            "date": s.get("date", ""), "mileage": miles(s.get("mileage")), "shop": s.get("shop", ""),
            "cost": round(money(s.get("cost")), 2), "notes": s.get("notes", ""), "category": s.get("category", ""),
            "parts": [x.strip() for x in (s.get("parts") or "").splitlines() if x.strip()], "photos": len(s.get("photos", []))}


def lines(ud, garage, gid=None):
    """The history of a garage car, or of every car, newest first.  A line's "items" are the maintenance items it
    counts toward (schedule.py), or None when nobody picked them"""
    out = []
    for rows, make in (([ud.job_view(j) for j in ud.jobs()], from_job), (ud.services(), from_service)):
        for x in rows:
            if make is from_job and x["status"] != "done":
                continue
            g = garage.get(x["car"]) if x.get("car") else None
            if not gid or (g and g["id"] == gid):
                out.append(make(x, g["id"] if g else "", (g.get("name") if g else "") or x.get("car_name") or ""))
    return sorted(out, key=lambda x: (x["date"], x["mileage"]), reverse=True)


def export_csv(path, lines):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Mileage", "Car", "What was done", "Category", "Done by", "Parts", "Cost", "Notes"])
        for x in lines:
            w.writerow([x["date"], x["mileage"] or "", x["car_name"], x["name"], x["category"], x["shop"] or "Me",
                        "; ".join(x["parts"]), "%.2f" % x["cost"] if x["cost"] else "", x["notes"]])
    return os.path.getsize(path)


def page(title, facts, lines, many):
    """The history as a page to print or save as a PDF.  many: lines of several cars, so say which"""
    e = lambda t: html.escape(str(t or ""), True)
    rows = "".join(
        "<tr><td class='n'>%s</td><td class='n'>%s</td><td><b>%s</b>%s%s%s</td><td>%s</td><td class='n r'>%s</td></tr>" % (
            e(x["date"]), "{:,}".format(x["mileage"]) if x["mileage"] else "",
            e(x["name"]), "<div>%s</div>" % e(x["car_name"]) if many and x["car_name"] else "",
            "<div>%s</div>" % e(", ".join(x["parts"])) if x["parts"] else "",
            "<div class='notes'>%s</div>" % e(x["notes"]) if x["notes"] else "",
            e(x["shop"] or "Owner"), "$%s" % "{:,.2f}".format(x["cost"]) if x["cost"] else "") for x in lines)
    total = sum(x["cost"] for x in lines)
    return """<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>%s</title><style>
body{font:14px/1.45 'Segoe UI',system-ui,sans-serif;color:#1f2328;max-width:900px;margin:28px auto;padding:0 20px}
h1{font-size:24px;margin:0 0 4px}p{margin:0 0 18px;color:#535a66}table{width:100%%;border-collapse:collapse}
th{text-align:left;font-size:13px;color:#535a66;border-bottom:2px solid #1f2328;padding:6px 8px}
td{padding:8px;border-bottom:1px solid #d9dce1;vertical-align:top}td div{color:#535a66;font-size:13px}.notes{white-space:pre-wrap}
.n{white-space:nowrap}.r,th.r{text-align:right}tr{break-inside:avoid}thead{display:table-header-group}tfoot td{border:0;font-weight:600}
button{font:inherit;padding:7px 14px;margin-bottom:18px}@media print{button{display:none}body{margin:0;max-width:none}}
</style></head><body><button onclick='print()'>Print or save as PDF</button><h1>%s</h1><p>%s</p>
<table><thead><tr><th>Date</th><th>Mileage</th><th>What was done</th><th>Done by</th><th class='r'>Cost</th></tr></thead>
<tbody>%s</tbody>%s</table></body></html>""" % (
        e(title), e(title), e(" · ".join(f for f in facts if f)), rows,
        "<tfoot><tr><td colspan='4'>Total</td><td class='n r'>$%s</td></tr></tfoot>" % "{:,.2f}".format(total) if total else "")
