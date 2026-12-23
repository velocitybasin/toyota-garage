"""What maintenance each car needs, and when: userdata.json's "schedules", {garage id: {"template", "use",
"edits": {item key: {...}}, "custom": [...]}}.

The items come from a template (Toyota's own schedule for the car where it's known here, else a general list); only
what you change is saved, in "edits".  "use" says which intervals count: the factory's for normal or heavy use, or
"custom", which is the factory's for "base" with your own miles and months in place of some.  When an item was last done comes from the service history (history.py): a job
or service that counts toward it, or a date and mileage typed in for work from before the history starts."""

import datetime
import re
import uuid

from .history import miles as to_miles

SOON_MILES, SOON_DAYS = 1000, 30
OLD_DAYS = 60           # a mileage older than this is worth entering again

# What a job or service has to say to count toward an item, when you don't pick the items yourself.  The second
# pattern rules out names that only sound like it.
MATCH = {
    "oil": (r"\boil (change|service)\b|\b(engine|motor) oil\b|\boil\b.{0,8}\bfilter\b", r"diff|transfer|gear|pump|leak|cooler|\bpan\b|seal|transmission|sensor"),
    "tires": (r"\brotat\w*\b.*\btires?\b|\btires?\b.*\brotat|\btire rotation\b", None),
    "propshaft": (r"(propeller|prop|drive) ?shafts?\b.*(lub|greas)|(lub|greas)\w*\b.*(propeller|prop|drive) ?shaft|u-?joints?\b.*greas", r"bearing"),
    "brakes": (r"\bbrakes?\b.*\b(inspect\w*|check\w*)|\b(inspect\w*|check\w*)\b.*\bbrakes?\b", None),
    "airfilter": (r"\b(engine )?air (filter|cleaner)\b", r"cabin|a/c|conditioning"),
    "cabin": (r"\b(cabin|a/c|air conditioning)\b.*\bfilter\b", None),
    "coolant": (r"\bcoolant\b|\bantifreeze\b|\bcooling system flush\b", r"leak|sensor|temp|hose|reservoir|tank"),
    "bearings": (r"\bwheel bearings?\b", r"noise|diagnos"),
    "plugs": (r"\bspark plugs?\b", r"wire|tube|diagnos"),
    "timing": (r"\btiming belt\b", r"inspect|check|cover"),
    "belts": (r"\b(drive|serpentine|accessory|fan) belts?\b", None),
    "atf": (r"\b(automatic )?transmission (fluid|oil|service|flush)\b|\batf\b", r"leak|cooler"),
    "diff": (r"\bdiff\w*\b.*\b(oil|fluid|service)\b|\b(oil|fluid)\b.*\bdiff", r"leak|seal|inspect|check"),
    "transfer": (r"\btransfer( case)?\b.*\b(oil|fluid|service)\b", r"leak|seal|inspect|check"),
    "ahc": (r"\b(height control|ahc|suspension)\b.*\bfluid\b", r"leak"),
    "keybattery": (r"\bkey\b.*\bbatter", None),
    "brakefluid": (r"\bbrake fluid\b|\bbrakes?\b.*\bflush\b", r"leak"),
}


# What an inspection looks at: what to check, and what counts as a problem (from the guides' own explanations)
CHECKS = {
    "brakes": ("Brake pads, shoes, discs and drums", "Look for thin pads or shoes, scoring, warped discs and leaking fluid."),
    "brakelines": ("Brake lines and hoses", "Look for chafing, cracks and leaks, and that they're clipped in place."),
    "steering": ("Steering linkage, gear and boots", "Engine off, turn the wheel and feel for free play. Look for bent parts, torn boots and leaks."),
    "balljoints": ("Ball joints and dust covers", "Pry gently and feel for looseness. Look for torn covers."),
    "axleboots": ("Drive shaft (axle) boots", "Look for cracks, loose clamps and grease thrown around the wheel."),
    "exhaust": ("Exhaust pipes and mountings", "Look for cracks, rust holes and broken hangers. Start the engine and listen for leaks."),
    "belts": ("Drive belts", "Look for cracks, wear and oil, and check the tension."),
    "diffs": ("Differential oil", "Check the level at the fill plug, and look for leaks around the housing."),
    "transfercase": ("Transfer case oil", "Check the level at the fill plug, and look for leaks."),
    "transmission": ("Transmission", "Look for leaks at the pan, the hoses and the fittings."),
    "fuel": ("Fuel lines, hoses and tank band", "Look for rust, cracks and loose or leaking connections."),
    "cap": ("Fuel cap gasket", "Look for cracks and flat spots."),
    "cooling": ("Coolant, radiator and hoses", "Check the level in the reservoir. Look for leaks, soft hoses, and leaves or bugs in the radiator."),
    "valves": ("Engine valve clearance", "Listen for loud ticking and feel for vibration. It only needs adjusting if you find either."),
    "ahc": ("Active height control", "Look for leaks at the lines, accumulators and pump."),
    "fluids": ("Fluid levels", "Check the engine oil, brake, power steering and washer fluid. Top up what's low."),
    "wipers": ("Wiper blades", "Look for cracks and splits, and check that they wipe clean."),
    "mat": ("Driver's floor mat", "Check that it's hooked down and clear of the pedals."),
    "chassisbolts": ("Chassis and body bolts", "Check the seat bolts and the suspension member bolts against the torque in the manual."),
    "canister": ("Charcoal canister", "Look for damage inside and clogging."),
}


def _item(key, name, normal, heavy=None, off=False, note="", checks=()):
    """normal, heavy: (miles, months) for ordinary use, and for towing, dust and short cold trips.  normal None:
    needed only with heavy use.  checks: for an inspection, what it looks at (CHECKS); inspections are done together"""
    return {"key": key, "name": name, "normal": normal, "heavy": heavy or normal, "off": off, "note": note, "checks": checks}


TEMPLATES = {
    "land-cruiser-2001": {
        "title": "Toyota's schedule for the 2001 Land Cruiser",
        "source": "Toyota 2001 Scheduled Maintenance Guide, SUVs and trucks, pages 40 to 55",
        "page": "/t3Portal/document/omms-s/MSTOY01_MS0003/xhtml/MSTOY01_MS0003.html",
        "fits": lambda model, year: year == 2001 and re.search(r"land ?cruiser", model) and not re.search(r"prado", model),
        "normal": "Every 7,500 miles or 6 months",
        "heavy": "Every 5,000 miles or 4 months",
        "items": [
            _item("oil", "Replace engine oil and filter", (7500, 6), (5000, 4)),
            _item("tires", "Rotate tires", (7500, 6), (5000, 4)),
            _item("propshaft", "Lubricate propeller shaft and re-torque bolts", (15000, 12), (5000, 4)),
            _item("brakes", "Inspect brake pads, discs, lines and hoses", (15000, 12), (5000, 4), checks=("brakes",)),
            _item("chassis", "Inspect steering, ball joints, drive shaft boots and exhaust", (15000, 12), (5000, 4), checks=("steering", "balljoints", "axleboots", "brakelines", "exhaust", "cooling", "chassisbolts")),
            _item("oils", "Inspect differential oil", (15000, 12), checks=("diffs",)),
            _item("belts", "Inspect drive belts", (15000, 12), note="Toyota starts these at 60,000 miles.", checks=("belts",)),
            _item("airfilter", "Replace engine air filter", (30000, 24), note="Check it every 5,000 miles on dusty roads."),
            _item("coolant", "Replace engine coolant", (30000, 24)),
            _item("bearings", "Lubricate wheel bearings and drive shaft bearings", (30000, 24)),
            _item("lines", "Inspect transmission fluid, transfer case oil, fuel lines and cap gasket", (30000, 24), checks=("transmission", "transfercase", "fuel", "cap")),
            _item("diff", "Replace differential oil, front and rear", None, (15000, 12)),
            _item("atf", "Replace automatic transmission fluid", None, (30000, 24)),
            _item("transfer", "Replace transfer case oil", None, (30000, 24)),
            _item("lsd", "Replace limited-slip differential oil", (30000, 24), off=True, note="Only with a limited-slip differential."),
            _item("valves", "Inspect engine valve clearance", (60000, 48), checks=("valves",)),
            _item("timing", "Replace timing belt", (90000, 72)),
            _item("plugs", "Replace spark plugs", (120000, 96)),
            _item("canister", "Inspect charcoal canister", (60000, 72), off=True, note="Only cars from California, Massachusetts and New York.", checks=("canister",)),
        ],
    },
    "camry-2005": {
        "title": "Toyota's schedule for the 2005 Camry",
        "source": "Toyota 2005 Scheduled Maintenance Guide, cars, pages 4 to 19",
        "page": "/t3Portal/document/omms-s/05ToyAllMS_MS0003/xhtml/05ToyAllMS_MS0003.html",
        "fits": lambda model, year: year == 2005 and re.search(r"camry", model) and not re.search(r"solara", model),
        "normal": "Every 5,000 miles or 6 months",
        "heavy": "Every 5,000 miles or 6 months, with more checks and fluid changes",
        "items": [
            _item("oil", "Replace engine oil and filter", (5000, 6)),
            _item("tires", "Rotate tires", (5000, 6)),
            _item("brakes", "Inspect brake pads, linings, discs and drums", (5000, 6), checks=("brakes",)),
            _item("chassis", "Inspect steering, ball joints, drive shaft boots, brake lines and exhaust", (15000, 18), (5000, 6), checks=("steering", "balljoints", "axleboots", "brakelines", "exhaust", "cooling")),
            _item("bolts", "Tighten chassis nuts and bolts", None, (5000, 6), note="Only if you tow or drive on dirt roads."),
            _item("belts", "Inspect drive belts", (15000, 18), note="Toyota starts these at 60,000 miles.", checks=("belts",)),
            _item("airfilter", "Replace engine air filter", (30000, 36), note="Check it every 5,000 miles on dusty roads."),
            _item("cabin", "Replace cabin air filter", (30000, 36), note="Clean it every 15,000 miles."),
            _item("lines", "Inspect transmission fluid, differential oil, fuel lines, cap gasket and radiator", (30000, 36), checks=("transmission", "diffs", "fuel", "cap")),
            _item("coolant", "Replace engine coolant", (50000, 60), note="The first change is at 100,000 miles or 10 years."),
            _item("atf", "Replace transmission fluid", None, (60000, 72), note="Only if you tow. Every 30,000 miles with a manual transmission."),
            _item("diff", "Replace front differential oil", None, (60000, 72), note="Only if you tow. Every 30,000 miles with a manual transmission."),
            _item("valves", "Inspect engine valve clearance", (60000, 72), checks=("valves",)),
            _item("timing", "Replace timing belt (V6 only)", (90000, 108), note="Turn this off if your Camry has the 4-cylinder engine, which has a chain."),
            _item("plugs", "Replace spark plugs", (120000, 144)),
        ],
    },
    "rav4-2016": {
        "title": "Toyota's schedule for the 2016 RAV4",
        "source": "Toyota 2016 RAV4 Warranty and Maintenance Guide, pages 38 to 53",
        "page": "/t3Portal/document/omms-s/T-MMS-16RAV4/xhtml/T-MMS-16RAV4.html",
        "fits": lambda model, year: year == 2016 and re.search(r"rav ?-?4", model) and not re.search(r"hybrid", model),
        "normal": "Every 5,000 miles or 6 months, with oil every 10,000 miles or 12 months",
        "heavy": "Every 5,000 miles or 6 months, including oil",
        "items": [
            _item("oil", "Replace engine oil and filter", (10000, 12), (5000, 6), note="Every 5,000 miles if the last change wasn't 0W-20."),
            _item("tires", "Rotate tires", (5000, 6)),
            _item("brakes", "Inspect brake pads, linings, discs and drums", (5000, 6), checks=("brakes",)),
            _item("basics", "Check fluid levels, wiper blades and floor mat", (5000, 6), checks=("fluids", "wipers", "mat")),
            _item("propshaft", "Re-torque propeller shaft bolts (AWD)", (15000, 18), (5000, 6), note="Turn this off with front-wheel drive."),
            _item("chassis", "Inspect steering, ball joints, drive shaft boots, brake lines and exhaust", (15000, 18), (5000, 6), checks=("steering", "balljoints", "axleboots", "brakelines", "exhaust", "cooling")),
            _item("bolts", "Tighten chassis nuts and bolts", None, (5000, 6), note="Only if you tow or drive on dirt roads."),
            _item("oils", "Inspect rear differential and transfer case oil (AWD)", (15000, 18), note="Turn this off with front-wheel drive.", checks=("diffs", "transfercase")),
            _item("belts", "Inspect drive belts", (15000, 18), note="Toyota starts these at 60,000 miles.", checks=("belts",)),
            _item("airfilter", "Replace engine air filter", (30000, 36), note="Check it every 5,000 miles on dusty roads."),
            _item("cabin", "Replace cabin air filter", (30000, 36)),
            _item("lines", "Inspect transmission for leaks, front differential oil, fuel lines and cap gasket", (30000, 36), checks=("transmission", "fuel", "cap")),
            _item("coolant", "Replace engine coolant", (50000, 60), note="The first change is at 100,000 miles or 10 years."),
            _item("diff", "Replace rear differential oil (AWD)", None, (15000, 18), note="Only if you tow or carry heavy loads, with all-wheel drive."),
            _item("transfer", "Replace transfer case oil (AWD)", None, (15000, 18), note="Only if you tow or carry heavy loads, with all-wheel drive."),
            _item("frontdiff", "Replace front differential oil", None, (60000, 72), note="Only if you tow or carry heavy loads."),
            _item("atf", "Replace automatic transmission fluid", None, (60000, 72)),
            _item("plugs", "Replace spark plugs", (120000, 144)),
        ],
    },
    "lx570-2018": {
        "title": "Lexus's schedule for the 2017 and 2018 LX 570",
        "source": "Lexus 2018 LX 570 Warranty and Services Guide, pages 48 to 67",
        "page": "/t3Portal/document/omms-s/L-MMS-18LX570/xhtml/L-MMS-18LX570.html",
        "fits": lambda model, year: year in (2017, 2018) and re.search(r"lx ?-?570", model),
        "normal": "Every 5,000 miles or 6 months, with oil every 10,000 miles or 12 months",
        "heavy": "Every 5,000 miles or 6 months, including oil",
        "items": [
            _item("oil", "Replace engine oil and filter", (10000, 12), (5000, 6), note="Every 5,000 miles if the last change wasn't 0W-20."),
            _item("tires", "Rotate tires", (5000, 6)),
            _item("brakes", "Inspect brake pads, calipers and rotors", (5000, 6), checks=("brakes",)),
            _item("basics", "Check fluid levels, wiper blades and floor mat", (5000, 6), checks=("fluids", "wipers", "mat")),
            _item("propshaft", "Lubricate drive shaft and re-torque bolts", (15000, 18), (5000, 6)),
            _item("chassis", "Inspect steering, ball joints, axle shaft boots, brake lines and exhaust", (15000, 18), (5000, 6), checks=("steering", "balljoints", "axleboots", "brakelines", "exhaust", "cooling")),
            _item("bolts", "Tighten chassis nuts and bolts", None, (5000, 6), note="Only if you tow or drive on dirt roads."),
            _item("oils", "Inspect front and rear differential oil", (15000, 18), checks=("diffs",)),
            _item("keybattery", "Replace Smart Key battery", (15000, 18)),
            _item("belts", "Inspect drive belt", (15000, 18), note="Lexus starts this at 60,000 miles.", checks=("belts",)),
            _item("cabin", "Replace cabin air filter", (30000, 36), note="Clean it every 15,000 miles."),
            _item("airfilter", "Replace engine air filter", (30000, 36), note="Check it every 5,000 miles on dusty roads."),
            _item("brakefluid", "Replace brake fluid", (30000, 36)),
            _item("lines", "Inspect transfer case oil, transmission hoses, height control and fuel lines", (30000, 36), checks=("transfercase", "transmission", "ahc", "fuel", "cap")),
            _item("coolant", "Replace engine coolant", (50000, 60), note="The first change is at 100,000 miles or 10 years."),
            _item("ahc", "Replace active height control fluid", (60000, 72)),
            _item("diff", "Replace differential oil, front and rear", None, (15000, 18), note="Only if you tow or carry heavy loads."),
            _item("transfer", "Replace transfer case oil", None, (30000, 36)),
            _item("atf", "Replace transmission fluid", None, (60000, 72), note="Only if you tow or carry heavy loads."),
            _item("plugs", "Replace spark plugs", (120000, 144)),
        ],
    },
    "general": {
        "title": "General schedule",
        "source": "Common intervals, not from a guide for this car. Check them against its own maintenance guide",
        "page": "",
        "fits": lambda model, year: True,
        "normal": "Oil every 5,000 miles or 6 months",
        "heavy": "Oil every 3,000 miles or 3 months",
        "items": [
            _item("oil", "Replace engine oil and filter", (5000, 6), (3000, 3)),
            _item("tires", "Rotate tires", (5000, 6)),
            _item("brakes", "Inspect brakes", (15000, 12), (5000, 6), checks=("brakes",)),
            _item("cabin", "Replace cabin air filter", (15000, 12)),
            _item("airfilter", "Replace engine air filter", (30000, 36), (15000, 18)),
            _item("brakefluid", "Replace brake fluid", (30000, 36)),
            _item("coolant", "Replace engine coolant", (50000, 60)),
            _item("atf", "Replace transmission fluid", (60000, 72), (30000, 36)),
            _item("plugs", "Replace spark plugs", (60000, 72)),
            _item("belts", "Inspect drive belts", (15000, 12), checks=("belts",)),
            _item("diff", "Replace differential oil", (30000, 36), off=True, note="Rear- and four-wheel drive."),
            _item("transfer", "Replace transfer case oil", (30000, 36), off=True, note="Four-wheel drive."),
            _item("timing", "Replace timing belt", (90000, 84), off=True, note="Only engines with a belt, not a chain."),
        ],
    },
}


def template_for(car):
    """The key of the template that fits a garage car"""
    text = " ".join(str(car.get(k) or "") for k in ("model", "name")).lower()
    year = re.search(r"\b(19|20)\d\d\b", "%s %s" % (car.get("year") or "", car.get("name") or ""))
    year = int(year.group(0)) if year else 0
    return next(k for k, t in TEMPLATES.items() if t["fits"](text, year))


def use_guide(sched, key):
    """Move a car from the general list to its own guide's (template `key`).  Your changes stay; an item the guide
    doesn't have becomes one of your own if you'd changed it or said when it was last done"""
    known = {i["key"] for i in TEMPLATES[key]["items"]}
    for i in items_of(sched):
        e = sched["edits"].get(i["key"])
        if e and not i["custom"] and i["key"] not in known:
            sched["custom"].append(dict({k: i[k] for k in ("name", "miles", "months", "off", "last")}, key="own-" + uuid.uuid4().hex[:8]))
            del sched["edits"][i["key"]]
    sched["template"] = key


def _factory(sched, use):
    """The template's items with the factory's interval for one kind of use: [(item, miles, months, needed)]"""
    t = TEMPLATES.get(sched.get("template")) or TEMPLATES["general"]
    out = []
    for i in t["items"]:
        every = i["heavy"] if use == "heavy" else i["normal"]
        n, m = every or i["heavy"]
        out.append((i, n, m, every is not None))
    return out


def mode(sched):
    """(use, base) of a schedule.  Before there was "custom", a changed interval counted whatever the use was"""
    use = sched.get("use") or "normal"
    if "base" in sched:
        return use, sched["base"] if use == "custom" else use
    edits = sched.get("edits") or {}
    for i, n, m, _ in _factory(sched, use):
        e = edits.get(i["key"]) or {}
        if e.get("miles", n) != n or e.get("months", m) != m:
            return "custom", use
    return use, use


def set_use(sched, use):
    """Follow the factory schedule for normal or heavy use, or your custom one.  Your own intervals are kept either way"""
    was, base = mode(sched)
    mine = was == "custom" or any("miles" in e or "months" in e for e in (sched.get("edits") or {}).values())
    sched["base"] = base if was == "custom" else sched.get("base", was) if mine else was       # what custom started from
    sched["use"] = use if use in ("heavy", "custom") else "normal"


def items_of(sched):
    """Every item of a car's schedule with your changes in it: {key, name, miles, months, off, note, last, custom,
    changed, factory (its own miles and months), checks}"""
    out = []
    edits = sched.get("edits") or {}
    use, base = mode(sched)
    for i, n, m, needed in _factory(sched, base):
        e = edits.get(i["key"]) or {}
        mine = e if use == "custom" else {}
        miles, months = mine.get("miles", n), mine.get("months", m)
        out.append({"key": i["key"], "name": mine.get("name") or i["name"], "miles": miles, "months": months,
                    "off": e.get("off", i["off"] or not needed), "last": e.get("last"), "custom": False,
                    "note": i["note"] or ("The guide only asks for this with heavy use." if i["normal"] is None else ""),
                    "changed": (miles, months) != (n, m), "factory": [n, m], "checks": list(i["checks"])})
    for c in sched.get("custom") or []:
        out.append({"key": c["key"], "name": c["name"], "miles": c.get("miles", 0), "months": c.get("months", 0),
                    "off": bool(c.get("off")), "last": c.get("last"), "custom": True, "note": "", "changed": False,
                    "factory": None, "checks": []})
    return out


def matches(items, name):
    """The keys of the items a job called `name` counts toward"""
    text = (name or "").lower()
    said = set(re.findall(r"[a-z0-9]+", text))
    out = []
    for i in items:
        if i["off"]:
            continue
        rule = MATCH.get(i["key"])
        if rule:
            hit = re.search(rule[0], text) and not (rule[1] and re.search(rule[1], text))
        else:
            words = re.findall(r"[a-z0-9]+", i["name"].lower()) if i["custom"] else []
            hit = words and all(w in said for w in words)
        if hit:
            out.append(i["key"])
    return out


def add_months(date, n):
    y, m = divmod(date.year * 12 + date.month - 1 + n, 12)
    for day in (date.day, 30, 29, 28):
        try:
            return datetime.date(y, m + 1, day)
        except ValueError:
            pass


def _date(text):
    try:
        return datetime.date.fromisoformat(text or "")
    except ValueError:
        return None


def odometer(car, lines, today=None):
    """What the car has on it now: {"miles", "on" (when that was read), "now" (estimated for today), "estimated",
    "per_month", "old" (time to read it again)}.  How far it goes comes from the readings in its history, over the
    last two years or so; without two readings a month or more apart there's nothing to estimate from"""
    today = today or datetime.date.today()
    miles = to_miles(car.get("mileage"))
    seen = {}
    for x in lines:
        d = _date(x["date"])
        if d and x["mileage"] and d <= today:
            seen[d] = max(x["mileage"], seen.get(d, 0))
    on = _date(car.get("mileage_on")) or next((d for d, n in sorted(seen.items(), reverse=True) if n == miles), None)
    if miles and on:
        seen[on] = miles
    out = {"miles": miles, "on": on.isoformat() if on else "", "now": miles, "estimated": False, "per_month": 0, "old": False}
    if not miles or not on:
        return out
    age = (today - on).days
    out["old"] = age > OLD_DAYS
    past = [(d, n) for d, n in sorted(seen.items()) if d < on and n < miles and (on - d).days >= 30]
    if past:
        d, n = next(((d, n) for d, n in past if (on - d).days <= 730), past[-1])
        rate = (miles - n) / (on - d).days
        if rate <= 300:             # more a day than that is a typing mistake
            out["per_month"] = round(rate * 30.4)
            if age >= 7 and rate * age >= 50:
                out["now"], out["estimated"] = int(round(miles + rate * age, -1)), True
    return out


def due(sched, lines, mileage, today=None):
    """A car's items with when each was last done and when it's next due, most urgent first.
    lines: the car's service history.  state: overdue, soon, ok, unknown (never recorded) or off"""
    today = today or datetime.date.today()
    now = to_miles(mileage)
    items = items_of(sched)
    done = {}
    for x in lines:
        for key in x["items"] if x.get("items") is not None else matches(items, x["name"]):
            done.setdefault(key, []).append((x["date"], x["mileage"], x["name"], x["kind"], x["id"]))
    for i in items:
        got = list(done.get(i["key"], []))
        if i["last"]:
            got.append((i["last"].get("date") or "", to_miles(i["last"].get("mileage")), "", "typed", ""))
        # the latest one; work typed in without a date goes by its miles
        by = (0, 1) if all(g[0] for g in got) else (1, 0)
        last = max(got, key=lambda g: (g[by[0]], g[by[1]])) if got else None
        i.update(last_date=last[0] if last else "", last_miles=last[1] if last else 0, due_miles=0, due_date="", left_miles=None, left_days=None)
        if i["off"]:
            i["state"] = "off"
            continue
        if not last:
            i["state"] = "unknown"
            continue
        when = _date(last[0])
        if i["miles"] and last[1]:
            i["due_miles"] = last[1] + i["miles"]
            if now:
                i["left_miles"] = i["due_miles"] - now
        if i["months"] and when:
            d = add_months(when, i["months"])
            i["due_date"], i["left_days"] = d.isoformat(), (d - today).days
        n, days = i["left_miles"], i["left_days"]
        if n is None and days is None:
            i["state"] = "unknown"
        elif (n is not None and n < 0) or (days is not None and days < 0):
            i["state"] = "overdue"
        elif (n is not None and n <= SOON_MILES) or (days is not None and days <= SOON_DAYS):
            i["state"] = "soon"
        else:
            i["state"] = "ok"
    rank = {"overdue": 0, "soon": 1, "unknown": 2, "ok": 3, "off": 4}

    def urgency(i):          # how near, with a day counted as the 40 miles or so most cars go
        near = [x for x in (i["left_miles"], i["left_days"] * 40 if i["left_days"] is not None else None) if x is not None]
        return (rank[i["state"]], min(near) if near else 0)
    return sorted(items, key=urgency)


def due_text(i):
    """"overdue by 400 mi", "due in 12 days": the nearer of the two"""
    n, days = i["left_miles"], i["left_days"]

    def span(d):
        d = abs(d)
        if d < 60:
            return "%d day%s" % (d, "" if d == 1 else "s")
        return "%d months" % round(d / 30.4) if d < 730 else "%.1f years" % (d / 365.25)
    late = [t for t in (n is not None and n < 0 and "{:,} mi".format(-n), days is not None and days < 0 and span(days)) if t]
    if late:
        return "overdue by " + " and ".join(late)
    by_miles = n is not None and (days is None or n <= days * 40)
    if by_miles:
        return "due in {:,} mi".format(n) if n else "due now"
    if days is not None:
        return "due in " + span(days) if days else "due today"
    return ""


def inspection(items):
    """A car's inspections as the one visit under the car they are, from due(): {"state", "text", "keys" (the ones to
    do now, or all when none is due), "due", "steps"}, or None"""
    checks = [i for i in items if i["checks"] and i["state"] != "off"]
    if not checks:
        return None
    first = checks[0]                   # due() puts the most urgent first
    now = [i for i in checks if i["state"] != "ok"]
    steps = list(dict.fromkeys(c for i in now or checks for c in i["checks"]))
    return {"state": first["state"], "text": due_text(first) if first["state"] != "unknown" else "", "keys": [i["key"] for i in now or checks],
            "due": len(now), "steps": [{"text": CHECKS[c][0], "hint": CHECKS[c][1]} for c in CHECKS if c in steps]}


def needed(items):
    """What needs doing on a car, for a short list: its overdue and soon items, with the inspections as one"""
    out, seen = [], False
    for i in items:
        if i["state"] not in ("overdue", "soon") or (i["checks"] and seen):
            continue
        seen = seen or bool(i["checks"])
        out.append({"name": "Inspection" if i["checks"] else i["name"], "text": due_text(i), "state": i["state"]})
    return out


def new(template, use):
    sched = {"template": template, "use": use if use in ("heavy", "custom") else "normal", "base": "heavy" if use == "heavy" else "normal", "edits": {}, "custom": []}
    return sched


def save_item(sched, key, values):
    """Change an item, or add one of your own (key empty).  Returns its key"""
    clean = {}
    if "name" in values:
        clean["name"] = str(values["name"] or "").strip()[:120]
    for k in ("miles", "months"):
        if k in values:
            clean[k] = min(1000000, to_miles(values[k]))
    if "off" in values:
        clean["off"] = bool(values["off"])
    if "last" in values:
        last = values["last"] or {}
        clean["last"] = {"date": str(last.get("date") or "")[:10], "mileage": to_miles(last.get("mileage"))}
        if not clean["last"]["date"] and not clean["last"]["mileage"]:
            clean["last"] = None
    own = next((c for c in sched["custom"] if c["key"] == key), None) if key else None
    if not key:
        own = {"key": "own-" + uuid.uuid4().hex[:8], "name": "", "miles": 0, "months": 0}
        sched["custom"].append(own)
    if own is None:
        now = next((i for i in items_of(sched) if i["key"] == key), None)
        if now and all(clean.get(k, now[k]) == now[k] for k in ("name", "miles", "months")):
            for k in ("name", "miles", "months"):
                clean.pop(k, None)
        elif now:
            set_use(sched, "custom")            # your own interval; the factory's stay as they are
    (own if own is not None else sched["edits"].setdefault(key, {})).update(clean)
    return own["key"] if own is not None else key
