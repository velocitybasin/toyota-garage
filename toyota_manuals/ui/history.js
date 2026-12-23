"use strict";
// Maintenance.  What's due: each car's schedule (schedule.py).  History: what was done, newest first; finished jobs
// are in it by themselves, and Log a service adds work done by a shop, or from before the app.

let historyCar = "";          // garage id, or "" for every car
let historyTab = "due";       // or "done"
let history_ = [];
let plans = [];               // each car's schedule, for What's due
let svId = null, svShops = [];

function openHistory(c) { historyCar = c.gid; historyTab = "due"; $("hs-filter").value = ""; show("history"); }

async function renderHistory() {
  if (historyCar && cars.length && !cars.some((c) => c.gid === historyCar)) historyCar = "";
  try { [history_, plans] = await Promise.all([call("history", historyCar || null), call("maintenance", historyCar || null)]); } catch (e) { toast(e.message); return; }
  svShops = [...new Set([...history_.map((x) => x.shop).filter(Boolean), ...svShops])].sort();
  drawHistory();
}
const usd = (n) => "$" + n.toLocaleString(undefined, n % 1 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : {});

function drawHistory() {
  $("hs-cars").replaceChildren(...[["", "All cars"], ...cars.map((c) => [c.gid, c.name])].map(([id, name]) =>
    el("button", { class: "chip" + (historyCar === id ? " active" : ""), text: name, onclick: () => { historyCar = id; renderHistory(); } })));
  const c = cars.find((x) => x.gid === historyCar);
  const isDue = historyTab === "due";
  for (const b of document.querySelectorAll("#hs-tabs .tab")) b.classList.toggle("active", b.dataset.htab === historyTab);
  $("hs-find").hidden = $("hs-export").hidden = isDue;
  $("hs-add").hidden = !isDue || !c || !(plans[0] || {}).set;
  if (isDue) { drawDue(c); return; }
  const q = $("hs-filter").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const list = history_.filter((x) => {
    const t = [x.name, x.shop, x.car_name, x.notes, x.category, x.date, ...x.parts].join(" ").toLowerCase();
    return q.every((w) => t.includes(w));
  });
  const spent = list.reduce((n, x) => n + x.cost, 0);
  $("hs-sum").hidden = !c && !list.length;
  $("hs-sum").replaceChildren(...[
    el("span", {}, el("b", { text: String(list.length) }), list.length === 1 ? " entry" : " entries"),
    spent ? el("span", {}, el("b", { text: usd(spent) }), " spent") : null,
    c ? el("span", {}, el("b", { text: c.mileage ? Number(String(c.mileage).replace(/[^0-9]/g, "")).toLocaleString() + " mi" : "No mileage yet" }), " ",
      el("button", { class: "linkish", text: "Update mileage", onclick: () => updateMileage(c) })) : null].filter(Boolean));
  $("hs-export").disabled = !history_.length;
  const box = $("hs-list");
  if (!list.length) {
    box.replaceChildren(el("div", { class: "empty small-empty", text: history_.length ? "Nothing matches." :
      "No history" + (c ? " for " + c.name : "") + " yet. Jobs show up here when you mark them done. Use Log a service for work a shop did, or from before you had the app." }));
    return;
  }
  const out = [];
  let year = null;
  for (const x of list) {
    const y = x.date.slice(0, 4);
    if (y !== year) { year = y; out.push(el("h3", { class: "hs-year", text: y || "No date" })); }
    out.push(historyLine(x));
  }
  box.replaceChildren(...out);
}
function historyLine(x) {
  const open = () => x.kind === "job" ? openJobPage(x.id) : logService(x.id);
  const extra = [!historyCar && x.car_name, x.shop ? "By " + x.shop : x.kind === "job" ? "Your job" : "Done by you", x.category,
                 x.photos ? x.photos + (x.photos === 1 ? " photo" : " photos") : ""].filter(Boolean).join(" · ");
  return el("div", { class: "hs-line", role: "button", tabindex: "0", title: x.kind === "job" ? "Open the job" : "Edit this service", onclick: open,
                     onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } } },
    el("div", { class: "hs-when" }, el("b", { text: niceDate(x.date) }), el("div", { class: "muted small", text: x.mileage ? x.mileage.toLocaleString() + " mi" : "" })),
    el("div", { class: "hs-what" }, el("b", { text: x.name }), el("div", { class: "muted small", text: extra }),
      x.parts.length ? el("div", { class: "small", text: x.parts.join(", ") }) : null,
      x.counts.length ? el("div", { class: "small counts-line", text: "Counts toward: " + (x.counts.length > 3 ? x.counts.slice(0, 2).join(", ") + " and " + (x.counts.length - 2) + " more" : x.counts.join(", ")) }) : null,
      x.notes ? el("div", { class: "muted small hs-notes", text: x.notes }) : null),
    el("div", { class: "hs-cost", text: x.cost ? usd(x.cost) : "" }));
}
async function updateMileage(c) {
  const v = await ask("Update mileage", "Current mileage of " + c.name, c.mileage || "");
  if (!v) return;
  if (!/\d/.test(v)) { toast("Type the mileage as a number."); return; }
  try { await call("save_car_details", c.gid, { mileage: v.replace(/[^0-9]/g, "") }); await loadCars(); renderHistory(); } catch (e) { toast(e.message); }
}

// ---- log a service, or change one ----
async function logService(id, fill) {
  let s = { gid: historyCar, date: today(), photo_urls: [], ...(fill || {}) };
  if (id) { try { s = await call("service", id); } catch (e) { toast(e.message); return; } }
  svId = id || null;
  $("sv-title").textContent = id ? "Service" : "Log a service";
  $("sv-car").replaceChildren(...(s.gid ? [] : [el("option", { value: "", text: "Pick a car" })]), ...cars.map((c) => el("option", { value: c.gid, text: c.name })));
  $("sv-car").value = s.gid || (cars.length === 1 ? cars[0].gid : "");
  $("sv-shops").replaceChildren(...svShops.map((n) => el("option", { value: n })));
  for (const [k, f] of [["name", "name"], ["shop", "shop"], ["date", "date"], ["miles", "mileage"], ["cost", "cost"], ["parts", "parts"], ["notes", "notes"]])
    $("sv-" + k).value = s[f] || "";
  $("sv-delete").hidden = !id;
  drawServicePhotos(s.photo_urls);
  svTouched = false;
  await drawServiceCounts(fill && fill.key);
  openModal("m-service");
  if (!id) $("sv-name").focus();
}
let svTouched = false, svTimer = null;
const drawServiceCounts = (key) => drawCounts($("sv-items"), $("sv-car").value, $("sv-name").value, svId ? "service" : "", svId || "", key);
$("sv-items").addEventListener("change", () => { svTouched = true; });
$("sv-name").addEventListener("input", () => { clearTimeout(svTimer); if (!svTouched && !svId) svTimer = setTimeout(() => drawServiceCounts(), 250); });
$("sv-car").addEventListener("change", () => drawServiceCounts());
function drawServicePhotos(list) {
  $("sv-photos").replaceChildren(...list.map((ph) => el("div", { class: "photo" },
    ph.url ? el("img", { src: ph.url, alt: "", onclick: () => call("open_job_photo", ph.name) }) : el("div", { class: "muted small", text: ph.name }),
    el("button", { class: "icon-btn on-photo", title: "Remove photo", text: "✕", onclick: async () => {
      try { await call("remove_service_photo", svId, ph.name); drawServicePhotos((await call("service", svId)).photo_urls); renderHistory(); } catch (e) { toast(e.message); }
    } }))),
    el("button", { class: "photo add", title: "Add photos of the receipt or the work", onclick: async () => {
      if (!await saveService()) return;         // the photos belong to a saved service
      try { await call("add_service_photo", svId); drawServicePhotos((await call("service", svId)).photo_urls); renderHistory(); } catch (e) { toast(e.message); }
    } }, svgIcon(ICONS.photo), el("span", { class: "small", text: "Add receipt or photos" })));
}
async function saveService() {
  if (!$("sv-car").value) { toast("Pick the car."); return false; }
  try {
    svId = await call("save_service", { car: $("sv-car").value, name: $("sv-name").value, shop: $("sv-shop").value, date: $("sv-date").value,
      mileage: $("sv-miles").value, cost: $("sv-cost").value, parts: $("sv-parts").value, notes: $("sv-notes").value, items: pickedCounts($("sv-items")) }, svId);
  } catch (e) { toast(e.message); return false; }
  $("sv-delete").hidden = false;
  loadCars();
  renderHistory();
  return true;
}
$("sv-save").addEventListener("click", async () => {
  const isNew = !svId;
  if (await saveService()) { closeModal("m-service"); toast(isNew ? "Added to the history." : "Saved."); }
});
$("sv-delete").addEventListener("click", async () => {
  const name = $("sv-name").value;
  try {
    const token = await call("delete_service", svId);
    closeModal("m-service");
    undoToast("Deleted \u201c" + name + "\u201d.", token, () => { if (view === "history") renderHistory(); });
  } catch (e) { toast(e.message); }
  renderHistory();
});
$("hs-log").addEventListener("click", () => logService());
$("hs-filter").addEventListener("input", drawHistory);
$("hs-export").addEventListener("click", (e) => popupMenu(e.currentTarget, [
  ["Print or save as PDF", async () => { try { await call("export_history", historyCar || null, "print"); } catch (x) { toast(x.message); } }],
  ["Spreadsheet (CSV)…", async () => { try { const p = await call("export_history", historyCar || null, "csv"); if (p) toast("Saved to " + p, 6000); } catch (x) { toast(x.message); } }],
]));
for (const b of document.querySelectorAll("#hs-tabs .tab")) b.addEventListener("click", () => { historyTab = b.dataset.htab; drawHistory(); });

// ---- which maintenance items a job or service counts toward ----
async function drawCounts(box, gid, name, kind, ref, key) {
  let items = [];
  try { items = gid ? await call("schedule_match", gid, name, kind || "", ref || "") : []; } catch (e) { /* no schedule */ }
  if (key) for (const i of items) if ([].concat(key).includes(i.key)) i.on = true;
  box.hidden = !items.length;
  if (!items.length) { box.replaceChildren(); return; }
  const row = (i) => el("label", { class: "check" }, el("input", { type: "checkbox", checked: i.on, value: i.key }), document.createTextNode(" " + i.name));
  const rest = items.filter((i) => !i.on);
  const more = el("div", { class: "checks", hidden: true }, ...rest.map(row));
  const on = items.filter((i) => i.on);
  const btn = rest.length ? el("button", { class: "linkish small", type: "button", text: on.length ? "Pick others" : "Pick what it counts toward",
    onclick: () => { more.hidden = false; btn.remove(); } }) : null;
  box.replaceChildren(...[el("h4", { text: "Resets this maintenance" }), el("div", { class: "checks" }, ...on.map(row)), more, btn].filter(Boolean));
}
const pickedCounts = (box) => box.hidden ? null : [...box.querySelectorAll("input:checked")].map((i) => i.value);
let countsJob = null;
async function editCounts(j) {
  countsJob = j;
  await drawCounts($("ct-items"), j.gid, j.name, "job", j.id);
  const btn = $("ct-items").querySelector(".linkish");
  if (btn) btn.click();
  openModal("m-counts");
}
$("ct-save").addEventListener("click", async () => {
  try { await call("update_job", countsJob.id, { items: pickedCounts($("ct-items")) || [] }); closeModal("m-counts"); openJob(countsJob.id); loadCars(); }
  catch (e) { toast(e.message); }
});

// ---- what's due ----
const every = (i) => [i.miles ? i.miles.toLocaleString() + " mi" : "", i.months ? i.months + " months" : ""].filter(Boolean).join(" or ");
const DUE_GROUPS = [["overdue", "Overdue"], ["soon", "Due soon"], ["unknown", "No record yet"], ["ok", "Later"], ["off", "Turned off"]];

function drawDue(c) {
  const box = $("hs-list");
  $("hs-sum").hidden = true;
  if (!cars.length) { box.replaceChildren(el("div", { class: "empty small-empty", text: "Add a car to the garage first." })); return; }
  if (!c) { box.replaceChildren(...plans.map(duePanel)); return; }
  const p = plans[0];
  if (!p) return;
  if (!p.set) { box.replaceChildren(dueSetup(p)); return; }
  $("hs-sum").hidden = false;
  $("hs-sum").replaceChildren(
    el("span", { title: p.odometer.per_month ? "You drive about " + p.odometer.per_month.toLocaleString() + " miles a month" : "" },
      el("b", { text: p.odometer.miles ? (p.odometer.estimated ? "About " : "") + p.odometer.now.toLocaleString() + " mi" : "No mileage yet" }),
      p.odometer.estimated ? " estimated (" + p.odometer.miles.toLocaleString() + " on " + niceDate(p.odometer.on) + ") " : " ",
      el("button", { class: "linkish", text: "Update mileage", onclick: () => updateMileage(c) })),
);
  const own = p.use === "custom" ? p.items.filter((i) => i.changed).length : 0;
  const out = [el("div", { class: "use-bar" },
    el("div", { class: "seg", role: "group", "aria-label": "Schedule" }, ...USES.map(([k, t]) => el("button", { class: p.use === k ? "active" : "", "aria-pressed": String(p.use === k), text: t, onclick: () => p.use !== k && setUse(p, k) }))),
    el("span", { class: "muted small", text: p.use === "custom" ? (own ? own + (own === 1 ? " interval" : " intervals") + " changed by you. The rest follow the " : "Nothing changed yet. Use Change interval on any item. For now it follows the ") + (p.base === "heavy" ? "towing and heavy use" : "normal") + " schedule."
      : (p.use === "heavy" ? p.heavy : p.normal) + "." }))];
  if (p.odometer.old || !p.odometer.miles) out.push(el("div", { class: "note-bar" }, p.odometer.miles
    ? "The mileage was last entered on " + niceDate(p.odometer.on) + ". Enter what it shows now to keep this list right. " : "Enter the car's mileage to see what's due by miles. ",
    el("button", { class: "linkish", text: "Update mileage", onclick: () => updateMileage(c) })));
  if (p.guide) out.push(el("div", { class: "note-bar" }, p.guide + " is now in the app. Your history and changes stay. ",
    el("button", { class: "linkish", text: "Use it", onclick: async () => { try { await call("schedule_guide", p.gid); await loadCars(); renderHistory(); } catch (e) { toast(e.message); } } })));
  for (const [state, title] of DUE_GROUPS) {
    const list = p.items.filter((i) => i.state === state && (state === "off" || !i.checks.length));
    const insp = p.inspection && p.inspection.state === state;
    if (!list.length && !insp) continue;
    const rows = [...(insp ? [inspectionRow(p, true)] : []), ...list.map((i) => dueRow(p, i))];
    if (state === "off") {
      out.push(el("details", { class: "due-off" }, el("summary", { text: title + " (" + list.length + ")" }), ...rows));
      continue;
    }
    out.push(el("h3", { class: "hs-year", text: title }));
    if (state === "unknown") out.push(el("p", { class: "muted small due-hint", text: "The app doesn't know when these were last done. Set a date or mileage, even a rough one, and it works out when each is due." }));
    out.push(...rows);
  }
  out.push(dueSource(p));
  box.replaceChildren(...out);
}
function dueSource(p) {
  return el("p", { class: "muted small due-source" }, "Based on: " + p.source + ". ",
    p.page ? el("button", { class: "linkish", text: "Open the guide", onclick: () => openCar(p.id, p.page) }) : null);
}
function dueRow(p, i) {
  const last = i.last_date || i.last_miles ? "Last done " + [i.last_date ? niceDate(i.last_date) : "", i.last_miles ? "at " + i.last_miles.toLocaleString() + " mi" : ""].filter(Boolean).join(" ") : "";
  const next = i.state === "ok" ? [i.due_miles ? i.due_miles.toLocaleString() + " mi" : "", i.due_date ? niceDate(i.due_date) : ""].filter(Boolean).join(" or ") : "";
  return el("div", { class: "due-row " + i.state },
    el("div", { class: "hs-what" }, el("b", { text: i.name }),
      el("div", { class: "muted small", text: ["Every " + every(i) + (i.changed ? " (factory: " + every({ miles: i.factory[0], months: i.factory[1] }) + ")" : ""), last].filter(Boolean).join(" · ") }),
      i.note && (i.state === "off" || i.state === "unknown") ? el("div", { class: "muted small", text: i.note }) : null),
    el("div", { class: "due-when" }, i.text ? el("b", { class: "due-text", text: i.text[0].toUpperCase() + i.text.slice(1) }) : null, next ? el("div", { class: "muted small", text: "At " + next }) : null),
    el("div", { class: "due-actions" }, ...(i.state === "off" ? [el("button", { class: "btn small", text: "Turn on", onclick: () => saveItem(p.gid, i.key, { off: false }) })] : [
      i.state === "unknown" ? el("button", { class: "btn small", text: "Set last done", onclick: () => editItem(p.gid, { ...i, use: p.use }) })
        : el("button", { class: "btn small", text: "Log it", title: "It's done: add it to the history", onclick: () => logService(null, { gid: p.gid, name: i.name, key: i.key }) }),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => popupMenu(e.currentTarget, [
        ...(i.checks.length ? [] : [["Start a job", () => jobFor(p, i)]]), ["Log it as done", () => logService(null, { gid: p.gid, name: i.name, key: i.key })],
        ["Change interval or last done…", () => editItem(p.gid, { ...i, use: p.use })], "-", ["Turn off", () => saveItem(p.gid, i.key, { off: true })]]) }, svgIcon(ICONS.more))])));
}
function inspectionRow(p, full) {          // every inspection as one visit under the car, started as one job
  const n = p.inspection, checks = p.items.filter((i) => i.checks.length && i.state !== "off");
  const row = el("div", { class: "due-row " + n.state },
    el("div", { class: "hs-what" }, el("b", { text: "Inspection" }),
      p.started ? el("div", { class: "muted small", text: "Started: " + p.started.done + " of " + p.started.steps + " steps done" })
        : el("div", { class: "muted small", text: n.steps.length + " things to look at" + (n.due && n.due < checks.length ? ", only the ones due now" : "") + ": " + n.steps.slice(0, 3).map((s) => s.text.toLowerCase()).join("; ") + (n.steps.length > 3 ? "\u2026" : "") })),
    el("div", { class: "due-when" }, n.text ? el("b", { class: "due-text", text: n.text[0].toUpperCase() + n.text.slice(1) }) : null),
    el("div", { class: "due-actions" }, el("button", { class: "btn small", text: p.started ? "Continue" : "Start inspection", title: "A checklist with what to look for", onclick: () => startInspection(p) }),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => popupMenu(e.currentTarget, [
        ["Log it as done", () => logService(null, { gid: p.gid, name: "Inspection", key: n.keys })]]) }, svgIcon(ICONS.more))));
  if (!full) return row;
  return el("div", { class: "insp" }, row, el("details", { class: "insp-more" }, el("summary", { text: "Intervals for each check (" + checks.length + ")" }), ...checks.map((i) => dueRow(p, i))));
}
async function startInspection(p) {
  try { openJobPage(await call("start_inspection", p.gid)); navCounts(); } catch (e) { toast(e.message); }
}
function duePanel(p) {           // All cars: only what needs doing
  const now = (i) => i.state === "overdue" || i.state === "soon";
  const need = p.items.filter((i) => now(i) && !i.checks.length);
  const insp = p.inspection && (p.started || now(p.inspection));
  const unknown = p.items.filter((i) => i.state === "unknown").length;
  const go = () => { historyCar = p.gid; renderHistory(); };
  return el("div", { class: "due-car" }, el("div", { class: "due-car-head" }, el("h3", { class: "hs-year", text: p.name }),
      el("button", { class: "btn small", text: p.set ? "Full schedule" : "Set up", onclick: go })),
    ...(need.length || insp ? [...(insp ? [inspectionRow(p)] : []), ...need.map((i) => dueRow(p, i))] : [el("p", { class: "muted small", text: !p.set ? "No schedule yet." : unknown ? "Nothing known to be due. " + unknown + " item" + (unknown > 1 ? "s have" : " has") + " no record yet." : "Nothing due." })]));
}
function dueSetup(p) {
  const pick = (use, title, text) => el("button", { class: "choice", onclick: () => setUse(p, use) }, el("b", { text: title }), el("span", { text }));
  return el("div", { class: "panel due-setup" }, el("h2", { text: "Set up maintenance for " + p.name }),
    el("p", { text: (p.exact ? "This uses " + p.title + "." : "There's no " + p.name + " schedule in the app yet, so this starts from common intervals. Check them against the car's own maintenance guide.")
      + " You can change any item. How is the car driven?" }),
    el("div", { class: "choice-row three" }, pick("normal", "Factory: normal", p.normal), pick("heavy", "Factory: towing and heavy use", p.heavy + ". Mostly towing, dusty or unpaved roads, or short trips in freezing weather."),
      pick("custom", "Custom", "Starts as the normal schedule. Set your own miles and months for any item.")),
    dueSource(p));
}
const USES = [["normal", "Factory: normal"], ["heavy", "Factory: towing and heavy use"], ["custom", "Custom"]];
async function setUse(p, use) {
  try { await call("schedule_use", p.gid, use); await loadCars(); renderHistory(); } catch (e) { toast(e.message); }
}
async function saveItem(gid, key, values) {
  try { await call("schedule_save", gid, key, values); } catch (e) { toast(e.message); return false; }
  loadCars();
  renderHistory();
  return true;
}
async function jobFor(p, i) {
  try { const j = await call("new_job", i.name, p.gid, { category: "Maintenance", items: [i.key] }); openJobPage(j.id); navCounts(); } catch (e) { toast(e.message); }
}
let itFor = null;
function editItem(gid, i) {
  itFor = { gid, item: i || null };
  const last = (i && i.last) || {};
  $("it-title").textContent = i ? i.name : "Add a maintenance item";
  $("it-name").value = i ? i.name : "";
  $("it-miles").value = i && i.miles ? i.miles.toLocaleString() : "";
  $("it-months").value = i && i.months ? i.months : "";
  $("it-date").value = last.date || "";
  $("it-last").value = last.mileage ? last.mileage.toLocaleString() : "";
  $("it-note").textContent = i && i.last_date && !(i.last && i.last.date === i.last_date) ? "The history has it done on " + niceDate(i.last_date) + ". The latest of the two counts." : (i && i.note) || "";
  $("it-reset").hidden = !i || !(i.custom || i.changed);
  $("it-reset").textContent = i && i.custom ? "Delete" : "Back to the factory interval";
  openModal("m-item");
  $(i ? (i.state === "unknown" ? "it-last" : "it-miles") : "it-name").focus();
}
$("it-save").addEventListener("click", async () => {
  const { gid, item } = itFor;
  const v = { last: { date: $("it-date").value, mileage: $("it-last").value }, miles: $("it-miles").value || 0, months: $("it-months").value || 0, name: $("it-name").value };
  const num = (x) => +String(x).replace(/[^0-9]/g, "");
  const own = item && !item.custom && item.use !== "custom" && (num(v.miles) !== item.miles || num(v.months) !== item.months || v.name.trim() !== item.name);
  if (await saveItem(gid, item ? item.key : "", v)) { closeModal("m-item"); if (own) toast("Now on the Custom schedule. The factory one is still there to switch back to.", 7000); }
});
$("it-reset").addEventListener("click", async () => {
  const { gid, item } = itFor;
  try {
    const token = await call("schedule_delete", gid, item.key);
    closeModal("m-item");
    undoToast(item.custom ? "Deleted \u201c" + item.name + "\u201d." : "Back to the factory interval.", token, () => { if (view === "history") renderHistory(); });
  } catch (e) { toast(e.message); }
  loadCars(); renderHistory();
});
$("hs-add").addEventListener("click", () => editItem(historyCar, null));
