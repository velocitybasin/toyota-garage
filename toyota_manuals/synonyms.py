"""Car words that mean the same thing, for search.  Each group: every way people (and the manuals) say it.
A search for any of them also finds the others.  Lower case; "/" and "-" count as spaces."""

GROUPS = [
    # symptoms and plain words
    ["lean", "fuel trim", "air fuel ratio", "air-fuel ratio", "system too lean"],
    ["rich", "system too rich", "fuel trim"],
    ["no start", "won't start", "wont start", "doesn't start", "no crank", "cranks but", "hard start",
     "engine does not start", "difficult to start"],
    ["misfire", "misfiring", "cylinder misfire"],
    ["rough idle", "idle unstable", "unstable idle", "idling rough", "hunting idle"],
    ["overheat", "overheating", "running hot", "high engine coolant temperature"],
    ["stall", "stalls", "stalling", "engine stalls"],
    ["noise", "squeal", "squeak", "rattle", "knock", "abnormal noise"],
    ["vibration", "shimmy", "shake", "shaking"],
    ["leak", "leaking", "leakage", "seepage"],
    ["check engine light", "check engine", "cel", "mil", "malfunction indicator lamp", "malfunction indicator"],
    # specs
    ["torque", "torque specification", "tightening torque"],
    ["capacity", "capacities", "fluid capacity", "oil capacity", "refill capacity"],
    ["specs", "specifications", "service specifications"],
    # parts and systems
    ["ac", "a/c", "air conditioning", "air conditioner", "aircon", "climate control"],
    ["heater", "heater core", "hvac"],
    ["coolant", "antifreeze", "engine coolant", "llc", "long life coolant"],
    ["tranny", "transmission", "transaxle", "automatic transmission", "atf"],
    ["clutch", "clutch disc", "clutch cover"],
    ["4wd", "4x4", "four wheel drive", "transfer case"],
    ["awd", "all wheel drive"],
    ["cv joint", "cv axle", "drive shaft", "axle shaft", "front drive shaft"],
    ["driveshaft", "propeller shaft", "prop shaft"],
    ["diff", "differential"],
    ["brake pads", "brake pad", "pad kit", "disc brake pad"],
    ["rotor", "rotors", "disc rotor", "brake disc"],
    ["caliper", "brake caliper", "disc brake cylinder"],
    ["abs", "anti-lock brake", "antilock brake", "skid control"],
    ["vsc", "stability control", "vehicle stability control", "trac", "traction control"],
    ["shocks", "shock absorber"],
    ["tie rod", "tie rod end", "steering knuckle arm"],
    ["ball joint", "lower ball joint", "upper ball joint"],
    ["control arm", "suspension arm", "lower arm", "upper arm"],
    ["wheel bearing", "hub bearing", "axle hub", "front axle hub"],
    ["alignment", "wheel alignment", "toe-in", "camber", "caster"],
    ["power steering", "steering pump", "vane pump", "ps pump", "eps"],
    ["alternator", "generator", "charging system"],
    ["starter", "starter motor", "starting system"],
    ["battery", "12v battery", "auxiliary battery"],
    ["spark plug", "spark plugs"],
    ["ignition coil", "coil pack"],
    ["o2 sensor", "oxygen sensor", "heated oxygen sensor", "air fuel ratio sensor", "a/f sensor", "ho2s"],
    ["maf", "mass air flow", "mass air flow meter", "air flow meter"],
    ["tps", "throttle position sensor", "throttle position", "throttle body"],
    ["map sensor", "manifold absolute pressure", "manifold pressure"],
    ["iat", "intake air temperature"],
    ["ect", "engine coolant temperature sensor", "coolant temp sensor"],
    ["knock sensor", "knock control sensor"],
    ["cam sensor", "camshaft position sensor", "vvt sensor"],
    ["crank sensor", "crankshaft position sensor"],
    ["egr", "exhaust gas recirculation"],
    ["evap", "evaporative emission", "charcoal canister"],
    ["catalytic converter", "catalyst", "exhaust manifold converter", "tw converter"],
    ["muffler", "exhaust pipe", "tail pipe"],
    ["serpentine belt", "drive belt", "v-ribbed belt", "fan belt", "accessory belt"],
    ["timing belt", "timing chain", "camshaft timing"],
    ["valve cover", "cylinder head cover", "cam cover"],
    ["head gasket", "cylinder head gasket"],
    ["oil pan", "sump"],
    ["oil change", "engine oil", "oil filter", "oil and filter"],
    ["fuel", "gasoline", "petrol"],
    ["gas tank", "fuel tank"],
    ["fuel pump", "fuel pump assembly", "fuel sender"],
    ["injector", "injectors", "fuel injector"],
    ["water pump", "coolant pump"],
    ["thermostat", "engine coolant thermostat"],
    ["radiator", "radiator assembly", "radiator cap"],
    ["cooling fan", "radiator fan", "fan clutch", "fluid coupling"],
    ["ecu", "ecm", "pcm", "computer", "engine control module", "engine control computer"],
    ["obd", "obd2", "obd ii", "dtc", "trouble code", "diagnostic trouble code"],
    ["headlight", "headlights", "headlamp", "head lamp", "head light"],
    ["tail light", "taillight", "tail lamp", "rear combination lamp"],
    ["turn signal", "blinker", "blinkers", "turn signal flasher"],
    ["drl", "daytime running light", "daytime running lamp"],
    ["dome light", "interior light", "room light", "map light"],
    ["gauge", "gauges", "combination meter", "instrument cluster", "speedometer"],
    ["wiper", "wipers", "windshield wiper", "wiper and washer"],
    ["washer", "washer fluid", "windshield washer"],
    ["radio", "stereo", "audio", "audio system", "head unit"],
    ["nav", "navigation", "gps"],
    ["key fob", "transmitter", "keyless entry", "wireless door lock", "smart key", "entry and start"],
    ["immobilizer", "immobiliser", "transponder key", "engine immobiliser system"],
    ["door lock", "power door lock", "lock actuator", "door lock motor"],
    ["power window", "window regulator", "window motor", "power window regulator motor"],
    ["sunroof", "moonroof", "sliding roof"],
    ["mirror", "mirrors", "outer rear view mirror", "side mirror"],
    ["airbag", "air bag", "srs", "supplemental restraint system"],
    ["seat belt", "seatbelt", "pretensioner"],
    ["horn", "horns"],
    ["fuse", "fuses", "fuse box", "relay", "junction block", "relay block"],
    ["ground", "grounds", "ground point"],
    ["wiring", "wiring diagram", "ewd", "electrical wiring diagram", "pinout"],
    ["bumper", "bumper cover", "front bumper", "rear bumper"],
    ["hood", "bonnet"],
    ["trunk", "luggage compartment", "back door", "liftgate", "tailgate"],
    ["windshield", "windshield glass", "front windshield"],
    ["tire", "tires", "tyre", "tire pressure", "tpms", "tire pressure warning"],
    ["lug nut", "hub nut", "wheel nut"],
    ["recall", "campaign", "special service campaign", "safety recall"],
    ["tsb", "bulletin", "service bulletin", "technical service bulletin"],
    ["labor time", "flat rate"],
    ["maintenance", "scheduled maintenance", "maintenance schedule", "service interval"],
]


def _norm(t):
    return " ".join(t.lower().replace("/", " ").replace("-", " ").replace("'", "").split())


# variant (normalized) -> the other variants of its groups
INDEX = {}
for _g in GROUPS:
    _n = [_norm(v) for v in _g]
    for _v in _n:
        INDEX.setdefault(_v, [])
        for _o in _n:
            if _o != _v and _o not in INDEX[_v]:
                INDEX[_v].append(_o)
LONGEST = max(len(v.split()) for v in INDEX)


def find(words):
    """Split a list of plain words into [(words of a known term, its synonyms), ...] taking the longest
    known phrase at each place; words that aren't part of any known term come with []"""
    out, i = [], 0
    norm = [_norm(w) for w in words]
    while i < len(norm):
        for n in range(min(LONGEST, len(norm) - i), 0, -1):
            key = " ".join(norm[i:i + n])
            if key in INDEX:
                out.append((words[i:i + n], INDEX[key]))
                i += n
                break
        else:
            out.append(([words[i]], []))
            i += 1
    return out
