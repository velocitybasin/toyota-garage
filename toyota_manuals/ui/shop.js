"use strict";
// Toyota Garage: the garage page, Recent, Jobs and the Parts inventory.  Loaded after app.js.

const STORE = window.localStorage;
let garageView = STORE.getItem("garageView") || "grid";
let jobs = [];
let jobOpen = null;
let jobsTab = "open";
let jobsCat = "";
let jobsCar = "";           // a car's gid: only its jobs.  "none": jobs without a car
let jobsLayout = localStorage.getItem("jobsLayout") || "grid";
let inv = [];
let orderList = [];
let partsTab = "stock";
let partsFits = "";
let partsCat = "";
const CATEGORIES = ["Engine", "Filters & fluids", "Brakes", "Suspension", "Electrical", "Body", "Hardware"];
const JOB_STATUS = { planned: "Planned", waiting: "Waiting on parts", in_progress: "In progress", done: "Done" };
const PART_STATUS = { needed: "Needed", ordered: "Ordered", stock: "On hand", received: "On hand", installed: "Installed" };

function money(v) {
  const n = parseFloat(String(v || "").replace(/[$,]/g, ""));
  return isNaN(n) ? "" : "$" + n.toFixed(2);
}
function dayLabel(t) {
  const d = new Date(t * 1000), now = new Date();
  const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((start(now) - start(d)) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return d.toLocaleDateString(undefined, { weekday: "long" });
  return d.toLocaleDateString(undefined, { month: "long", day: "numeric", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}
function timeOf(t) { return new Date(t * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); }
function carById(id) { return cars.find((c) => c.id === id || c.gid === id); }
function svgIcon(d, cls) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", cls || "ico");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", d);
  s.append(p);
  return s;
}
const ICONS = {
  jobs: "M3 7h18v13H3zM8 7V4h8v3M3 12h18",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 21V5M8 7h7",
  wrench: "M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  photo: "M4 7h3l2-3h6l2 3h3v13H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
};

// ---- garage ------------------------------------------------------------------------------------------

function navCounts() {
  $("nav-cars").textContent = cars.length || "";
  const due = cars.reduce((n, c) => n + (c.due_count || 0), 0);
  $("nav-due").textContent = due || "";
  $("nav-due").title = due ? due + " due or overdue" : "";
  $("cars-count").textContent = cars.length === 1 ? "1 vehicle" : cars.length + " vehicles";
  call("jobs").then((list) => {
    jobs = list;
    const open = list.filter((j) => j.status !== "done").length;
    $("nav-jobs").textContent = open || "";
  }).catch(() => {});
  call("to_order").then((list) => {
    orderList = list;
    $("nav-parts").textContent = list.length || "";
    $("nav-parts").title = list.length ? list.length + " to order" : "";
  }).catch(() => {});
}

function carMatches(c, q) {
  if (!q) return true;
  const text = [c.name, c.year, c.make, c.model, c.vin, c.owner, c.nickname].join(" ").toLowerCase();
  return q.toLowerCase().split(/\s+/).every((w) => text.includes(w));
}

function sortedCars() {
  const by = $("cars-sort").value;
  const list = cars.filter((c) => carMatches(c, $("cars-filter").value.trim()));
  if (by === "recent") list.sort((a, b) => (b.last_opened || 0) - (a.last_opened || 0));
  else if (by === "year") list.sort((a, b) => (b.year || "").localeCompare(a.year || "") || a.name.localeCompare(b.name));
  else list.sort((a, b) => a.name.localeCompare(b.name));
  return list;
}

function carStatus(c) {
  const st = carState(c);
  const labels = { finished: "Ready", incomplete: "Not finished", downloading: "Downloading", queued: "Waiting to download",
                   paused: "Paused", login: "Needs TIS login", empty: "Nothing yet", error: "Can't read folder",
                   nomanuals: "No manuals yet" };
  let label = labels[st] || st;
  let pct = null;
  if (st === "downloading" && status.current) { pct = progressOf(status.current); label += " " + Math.round(pct * 100) + "%"; }
  else if (st === "incomplete" && c.steps_total) label += " · " + c.steps_done + " of " + c.steps_total;
  if (c.manuals_missing) label = "Manuals folder not found";
  return { st, label, pct };
}

function carLine(c) {
  const bits = [];
  const n = (c.manual_titles || []).length;
  if (c.has_manuals) bits.push(n === 1 ? "1 manual" : n + " manuals");
  if (c.added) bits.push("added " + niceDate(c.added));
  else if (c.added_car) bits.push("added " + niceDate(c.added_car));
  if (c.size) bits.push(bytes(c.size));
  if ((c.shared_with || []).length) bits.push("shared with " + c.shared_with.join(", "));
  return bits.join(" · ");
}

function renderCars() {
  const box = $("cars");
  box.className = garageView === "list" ? "cars-list" : "cars-grid";
  $("cars-grid").classList.toggle("active", garageView !== "list");
  $("cars-list").classList.toggle("active", garageView === "list");
  $("empty").hidden = cars.length > 0;
  const list = sortedCars();
  box.replaceChildren(...list.map((c) => garageView === "list" ? carRow(c) : carCard(c)));
  if (cars.length && !list.length) box.append(el("div", { class: "muted pad", text: "No cars match \u201c" + $("cars-filter").value + "\u201d." }));
}

function carButtons(c, st) {
  const out = [];
  if (c.has_manuals) out.push(el("button", { class: "btn small open-btn", disabled: !c.has_site, onclick: () => openCar(c) }, svgIcon(ICONS.book), "Open manuals"));
  else out.push(el("button", { class: "btn small", text: "Get manuals…", onclick: () => getManuals(c) }));
  if (st === "incomplete") out.push(el("button", { class: "btn small", text: "Resume", onclick: () => resumeCar(c) }));
  out.push(el("button", { class: "btn small jobs-btn", title: "Jobs for this car", onclick: () => {
      jobsCar = c.gid; jobsCat = ""; jobsTab = c.jobs_open ? "open" : "all"; $("jobs-filter").value = "";
      show("jobs");
    } }, svgIcon(ICONS.jobs), c.jobs_open ? c.jobs_open + " open job" + (c.jobs_open > 1 ? "s" : "") : "Jobs"));
  return out;
}

function dueLine(c) {          // "Engine oil and filter: overdue by 400 mi, and 2 more"
  const [d] = c.due || [];
  if (!d) return null;
  return el("button", { class: "due-line " + d.state, title: "See what's due", onclick: () => openHistory(c) },
    el("b", { text: d.name }), " " + d.text + (c.due_count > 1 ? ", and " + (c.due_count - 1) + " more" : ""));
}
function carCard(c) {
  const { st, label, pct } = carStatus(c);
  const art = carArt(c);
  art.title = "Change the photo or details";
  art.addEventListener("click", () => editCar(c));
  const sub = [c.owner ? "Owner: " + c.owner : "", c.mileage ? Number(String(c.mileage).replace(/,/g, "")).toLocaleString() + " mi" : ""].filter(Boolean).join(" · ");
  const body = el("div", { class: "car-body" },
    el("div", { class: "car-top" },
      el("div", { class: "car-name", text: c.name }),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => carMenu(e.currentTarget, c) }, svgIcon(ICONS.more))),
    sub ? el("div", { class: "car-owner", text: sub }) : null,
    dueLine(c),
    el("div", { class: "car-status" }, el("span", { class: "dot " + st }), el("span", { class: "st-label", text: label }),
      el("span", { class: "car-meta", text: carLine(c) })),
    c.failed && st !== "downloading" ? el("div", { class: "warn-text small", text: c.failed.toLocaleString() + " pages missing" }) : null,
    pct !== null ? el("div", { class: "mini-bar" }, el("div", { style: "width:" + Math.round(pct * 100) + "%" })) : null,
    el("div", { class: "car-actions" }, ...carButtons(c, st)));
  return el("div", { class: "car" }, art, body);
}

function carRow(c) {
  const { st, label } = carStatus(c);
  const art = carArt(c);
  art.addEventListener("click", () => editCar(c));
  return el("div", { class: "car-row" }, art,
    el("div", { class: "car-row-main" }, el("div", { class: "car-name", text: c.name }),
      el("div", { class: "muted small", text: [c.owner, c.vin].filter(Boolean).join(" · ") }), dueLine(c)),
    el("div", { class: "car-status" }, el("span", { class: "dot " + st }), el("span", { class: "st-label", text: label })),
    el("div", { class: "car-meta", text: carLine(c) }),
    el("div", { class: "car-actions" }, ...carButtons(c, st),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => carMenu(e.currentTarget, c) }, svgIcon(ICONS.more))));
}

function carMenu(btn, c) {
  const items = [["Details, photo and owners…", () => editCar(c)]];
  if (c.has_manuals) {
    const site = (c.combined ? c.root : c.path) + "\\techinfo.toyota.com";
    items.push(["Open in my web browser", () => call("open_in_browser", c.id).catch((x) => toast(x.message))],
      ["Search this car", () => { show("search"); $("q-car").value = c.id; runSearch(); }],
      ["Show the folder", () => call("open_folder", c.combined ? c.root : c.path).catch((x) => toast(x.message))], "-");
    if (!c.combined) {
      if (c.args) items.push(["Check TIS for new pages", () => refreshCar(c)]);
      if (c.failed) items.push(["Fix " + c.failed.toLocaleString() + " missing pages", () => fixCar(c)]);
      if (c.status === "incomplete") items.push(["Resume download", () => resumeCar(c)]);
      items.push([c.has_pdfs ? "Update PDFs" : "Make PDFs", () => makePdfs(c)]);
    }
    if (c.has_pdfs) items.push(["Open the PDFs folder", () => call("open_folder", site + "\\PDFs").catch((x) => toast(x.message))]);
    if (!c.combined) items.push(["Rebuild contents and search", async () => {
      toast("Rebuilding " + c.name + "…");
      try { await call("rebuild_site", c.id); toast("Done"); } catch (x) { toast(x.message); }
    }]);
    items.push(["Take the manuals off this car", async () => {
      try { await call("detach_manuals", c.gid); toast("The manuals were taken off " + c.name + ". Its jobs and parts stay."); loadCars(); }
      catch (x) { toast(x.message); }
    }]);
  } else {
    items.push(["Get manuals…", () => getManuals(c)]);
  }
  items.push("-", ["New job for this car", () => newJob(c)], ["Maintenance", () => openHistory(c)], ["Rename…", () => renameCar(c)],
    ["Add another car like this…", () => addSameCar(c)], ["Remove from the garage…", () => removeCar(c)]);
  popupMenu(btn, items);
}

$("cars-filter").addEventListener("input", renderCars);
$("cars-sort").addEventListener("change", () => { STORE.setItem("garageSort", $("cars-sort").value); renderCars(); });
$("cars-sort").value = STORE.getItem("garageSort") || "name";
$("cars-grid").addEventListener("click", () => { garageView = "grid"; STORE.setItem("garageView", "grid"); renderCars(); });
$("cars-list").addEventListener("click", () => { garageView = "list"; STORE.setItem("garageView", "list"); renderCars(); });

// ---- adding a car, with or without manuals ------------------------------------------------------------

function openNewCar() {
  $("nc-choices").hidden = false;
  $("nc-choices-actions").hidden = false;
  $("nc-form").hidden = true;
  $("nc-title").textContent = "Add a car";
  openModal("m-newcar");
}
$("nc-download").addEventListener("click", () => { closeModal("m-newcar"); openAdd(); });
$("nc-plain").addEventListener("click", () => {
  $("nc-choices").hidden = true;
  $("nc-choices-actions").hidden = true;
  $("nc-form").hidden = false;
  for (const k of ["model", "year", "name", "vin"]) $("nc-" + k).value = "";
  $("nc-title").textContent = "Just add the car";
  $("nc-model").focus();
});
for (const k of ["make", "model", "year"]) $("nc-" + k).addEventListener("input", () => {
  $("nc-name").placeholder = [$("nc-year").value, $("nc-make").value, $("nc-model").value].filter(Boolean).join(" ") || "Filled in from the above";
});
$("nc-save").addEventListener("click", async () => {
  const values = { make: $("nc-make").value, model: $("nc-model").value.trim(), year: $("nc-year").value.trim(),
                   vin: $("nc-vin").value.trim().toUpperCase() };
  values.name = $("nc-name").value.trim() || [values.year, values.make, values.model].filter(Boolean).join(" ");
  if (!values.model) { toast("Type the model."); return; }
  try { await call("garage_add", values); closeModal("m-newcar"); toast(values.name + " added to your garage."); loadCars(); }
  catch (e) { toast(e.message, 6000); }
});

let gmCar = null;
function getManuals(c) {
  gmCar = c;
  $("gm-title").textContent = "Get manuals for " + c.name;
  // two of the same car: use the manuals the other one has.  The likeliest car first
  const alike = (o) => (o.model && c.model && same(o.model, c.model) ? 2 : 0) + (o.year && String(o.year) === String(c.year) ? 1 : 0);
  const have = cars.filter((o) => o.has_manuals && o.gid !== c.gid).sort((a, b) => alike(b) - alike(a));
  $("gm-share").hidden = !have.length;
  $("gm-share-car").replaceChildren(...have.map((o) => el("option", { value: o.gid, text: o.name })));
  openModal("m-getman");
}
$("gm-tis").addEventListener("click", () => {
  closeModal("m-getman");
  openAdd(gmCar.gid);
  const make = gmCar.make && [...$("add-make").options].find((o) => same(o.value, gmCar.make));
  if (make) { $("add-make").value = make.value; $("add-make").dispatchEvent(new Event("change")); }
});
$("gm-folder").addEventListener("click", async () => {
  let r;
  try { r = await call("add_folder"); } catch (e) { toast(e.message, 7000); return; }
  if (!r) return;
  try {
    await call("import_car", r.path, false, gmCar.gid);
    closeModal("m-getman");
    toast("Manuals linked to " + gmCar.name + ".");
    loadCars(); refreshStatus();
  } catch (e) { toast(e.message, 7000); }
});
$("gm-share-ok").addEventListener("click", async () => {
  try {
    await call("share_manuals", gmCar.gid, $("gm-share-car").value);
    closeModal("m-getman");
    toast(gmCar.name + " now opens the same manuals.");
    loadCars();
  } catch (e) { toast(e.message, 6000); }
});
$("gm-import").addEventListener("click", () => { closeModal("m-getman"); openImport(gmCar.gid); });

// ---- recent -------------------------------------------------------------------------------------------

async function renderRecent() {
  let d;
  try { d = await call("saved"); } catch (e) { toast(e.message); return; }
  const list = d.recent || [];
  const box = $("recent-list");
  if (!list.length) { box.replaceChildren(el("div", { class: "empty small-empty", text: "Pages you open in the manuals show up here." })); return; }
  const groups = [];
  for (const r of list) {
    const label = r.time ? dayLabel(r.time) : "Earlier";
    if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, items: [] });
    groups[groups.length - 1].items.push(r);
  }
  box.replaceChildren(...groups.map((g) => el("div", { class: "day-group" },
    el("div", { class: "day-label", text: g.label }),
    el("div", { class: "list-card" }, ...g.items.map((r) => el("button", { class: "recent-row", onclick: () => openCar(r.car, r.page) },
      el("span", { class: "recent-time", text: r.time ? timeOf(r.time) : "" }),
      el("span", { class: "recent-main" }, el("span", { class: "recent-title", text: r.title || r.page }),
        el("span", { class: "muted small", text: [r.car_name, r.manual].filter(Boolean).join(" › ") })),
      el("span", { class: "icon-btn", role: "button", title: "Remove from Recent", text: "✕", onclick: async (e) => {
        e.stopPropagation(); await call("remove_saved", "recent", r.car, r.page); renderRecent(); } })))))));
}
$("recent-clear").addEventListener("click", async () => {
  const d = await call("saved");
  for (const r of d.recent || []) await call("remove_saved", "recent", r.car, r.page);
  renderRecent();
});

// ---- jobs ---------------------------------------------------------------------------------------------

const JOB_CATEGORIES = ["Maintenance", "Repair", "Diagnosis", "Upgrade", "Inspection", "Other"];
function categorySelect(sel, value) {
  sel.replaceChildren(el("option", { value: "", text: "No category" }), ...JOB_CATEGORIES.map((k) => el("option", { value: k, text: k })));
  sel.value = value || "";
}
function newJob(c) {
  $("nj-name").value = ""; $("nj-miles").value = ""; $("nj-date").value = "";
  $("nj-car").replaceChildren(el("option", { value: "", text: "No car" }), ...cars.map((x) => el("option", { value: x.id, text: x.name })));
  if (!c && jobsCar) c = cars.find((x) => x.gid === jobsCar);         // the car the list is showing
  $("nj-car").value = c ? c.id : (cars.length === 1 ? cars[0].id : "");
  categorySelect($("nj-cat"), jobsCat || "");
  openModal("m-newjob");
  $("nj-name").focus();
}
async function saveNewJob() {
  const name = $("nj-name").value.trim();
  if (!name) { toast("Type what the job is."); $("nj-name").focus(); return; }
  try {
    const j = await call("new_job", name, $("nj-car").value || null,
      { category: $("nj-cat").value, mileage: $("nj-miles").value.trim(), planned_for: $("nj-date").value });
    closeModal("m-newjob");
    show("jobs");
    openJob(j.id);
  } catch (e) { toast(e.message); }
}
$("nj-save").addEventListener("click", saveNewJob);
$("nj-name").addEventListener("keydown", (e) => { if (e.key === "Enter") saveNewJob(); });
$("btn-new-job").addEventListener("click", () => newJob(null));

const jobCar = (j) => { const c = cars.find((x) => x.gid === j.gid || x.id === j.car); return c ? c.gid : "none"; };
function drawJobsCar() {
  const none = jobs.some((j) => jobCar(j) === "none");
  if (jobsCar && jobsCar !== "none" && cars.length && !cars.some((c) => c.gid === jobsCar)) jobsCar = "";       // the car is gone
  if (jobsCar === "none" && !none) jobsCar = "";
  const sel = $("jobs-car");
  sel.replaceChildren(el("option", { value: "", text: "All cars" }), ...cars.map((c) => el("option", { value: c.gid, text: c.name })),
    ...(none ? [el("option", { value: "none", text: "No car" })] : []));
  sel.value = jobsCar;
  $("jobs-car-bar").hidden = !jobsCar;
  $("jobs-car-how").textContent = jobsCar === "none" ? "without" : "for";
  $("jobs-car-name").textContent = jobsCar === "none" ? "a car" : (carById(jobsCar) || {}).name || "";
}
$("jobs-car").addEventListener("change", () => { jobsCar = $("jobs-car").value; renderJobs(); });
$("jobs-car-clear").addEventListener("click", () => { jobsCar = ""; renderJobs(); });

async function renderJobs() {
  if (jobOpen) return openJob(jobOpen);
  $("jobs-home").hidden = false;
  $("job-page").hidden = true;
  try { jobs = await call("jobs"); } catch (e) { toast(e.message); return; }
  drawJobsCar();
  const ofCar = jobs.filter((j) => !jobsCar || jobCar(j) === jobsCar);
  const counts = { open: 0, planned: 0, waiting: 0, in_progress: 0, done: 0 };
  for (const j of ofCar) { counts[j.shown_status] = (counts[j.shown_status] || 0) + 1; if (j.status !== "done") counts.open++; }
  const tabs = [["open", "Open"], ["planned", "Planned"], ["waiting", "Waiting on parts"], ["in_progress", "In progress"], ["done", "Done"], ["all", "All"]];
  $("jobs-tabs").replaceChildren(...tabs.map(([k, label]) => el("button", { class: "chip" + (jobsTab === k ? " active" : ""),
    text: label + (k === "all" ? "" : " · " + (counts[k] || 0)), onclick: () => { jobsTab = k; renderJobs(); } })));
  const q = $("jobs-filter").value.trim().toLowerCase();
  const catCounts = {};
  for (const j of ofCar) if (j.category) catCounts[j.category] = (catCounts[j.category] || 0) + 1;
  const cats = JOB_CATEGORIES.filter((k) => catCounts[k] || jobsCat === k);
  $("jobs-cats").replaceChildren(...(cats.length ? [el("span", { class: "chips-label", text: "Category" }),
    el("button", { class: "chip" + (jobsCat ? "" : " active"), text: "All", onclick: () => { jobsCat = ""; renderJobs(); } }),
    ...cats.map((k) => el("button", { class: "chip" + (jobsCat === k ? " active" : ""), text: k + " · " + (catCounts[k] || 0),
      onclick: () => { jobsCat = jobsCat === k ? "" : k; renderJobs(); } }))] : []));
  for (const b of document.querySelectorAll("#jobs-layout button")) b.classList.toggle("active", b.dataset.layout === jobsLayout);
  let list = ofCar.filter((j) => jobsTab === "all" || (jobsTab === "open" ? j.status !== "done" : j.shown_status === jobsTab));
  if (jobsCat) list = list.filter((j) => j.category === jobsCat);
  if (q) list = list.filter((j) => [j.name, j.car_name, j.notes, j.category].join(" ").toLowerCase().includes(q));
  sortJobs(list);
  jobsShown = list;
  const box = $("jobs-list");
  for (const id of [...jobPicked]) if (!jobs.some((j) => j.id === id)) jobPicked.delete(id);
  drawJobBar();
  if (!list.length) {
    box.replaceChildren(el("div", { class: "empty small-empty", text: jobsCar && !ofCar.length ? "No jobs for this car yet." : jobs.length ? "No jobs here." :
      "Plan a repair: a checklist, the parts it needs, manual pages, notes and photos. Click + New job, or Add to job in the manual viewer." }));
    return;
  }
  box.className = jobsLayout === "list" ? "jobs-table" : "jobs-grid";
  if (jobsLayout === "list") box.replaceChildren(jobTable(list)); else box.replaceChildren(...list.map(jobCard));
  drawJobBar();
}
let jobsShown = [];
let jobsSortKey = "", jobsSortDir = 1;
const jobDate = (j) => (j.status === "done" ? j.completed : j.planned_for) || "";
const jobMiles = (j) => Number(String(j.mileage || "").replace(/[^0-9.]/g, "")) || 0;
const JOB_COLS = [
  ["name", "Job", (j) => j.name.toLowerCase()],
  ["category", "Category", (j) => j.category || "~"],
  ["car", "Car", (j) => (j.car_name || "~").toLowerCase()],
  ["status", "Status", (j) => ["in_progress", "waiting", "planned", "done"].indexOf(j.shown_status)],
  ["mileage", "Mileage", jobMiles],
  ["date", "Date", (j) => jobDate(j) || "0"],
  ["cost", "Parts cost", (j) => +j.total_cost || 0],
];
function sortJobs(list) {
  const by = jobsSortKey || $("jobs-sort").value;
  const col = JOB_COLS.find((c) => c[0] === by);
  if (col) {
    const f = col[2];
    list.sort((a, b) => { const x = f(a), y = f(b); return (x < y ? -1 : x > y ? 1 : 0) * jobsSortDir; });
  } else if (jobsTab === "done") list.sort((a, b) => (b.completed || "").localeCompare(a.completed || ""));
  else list.sort((a, b) => (b.updated || 0) - (a.updated || 0));
}
function jobTable(list) {
  const all = el("input", { type: "checkbox", class: "pick", title: "Select all", checked: list.length && list.every((j) => jobPicked.has(j.id)) });
  all.addEventListener("change", () => { for (const j of list) all.checked ? jobPicked.add(j.id) : jobPicked.delete(j.id); renderJobs(); });
  const head = el("tr", {}, el("th", { class: "pick-col" }, all), ...JOB_COLS.map(([k, label]) => el("th", {
    class: "sortable" + (k === "mileage" || k === "cost" ? " num" : "") + (jobsSortKey === k ? " sorted" : ""),
    text: label + (jobsSortKey === k ? (jobsSortDir > 0 ? " ▲" : " ▼") : ""),
    onclick: () => { if (jobsSortKey === k) jobsSortDir = -jobsSortDir; else { jobsSortKey = k; jobsSortDir = k === "date" || k === "cost" || k === "mileage" ? -1 : 1; } renderJobs(); } })),
    el("th", {}));
  const rows = list.map((j) => {
    const box = el("input", { type: "checkbox", class: "pick", checked: jobPicked.has(j.id) });
    box.addEventListener("click", (e) => e.stopPropagation());
    box.addEventListener("change", () => { box.checked ? jobPicked.add(j.id) : jobPicked.delete(j.id); drawJobBar(); });
    return el("tr", { class: "click-row" + (jobPicked.has(j.id) ? " picked" : ""), tabindex: "0", onclick: () => openJob(j.id), onkeydown: (e) => openOnKey(e, j.id) },
      el("td", { class: "pick-col" }, box),
      el("td", {}, el("b", { text: j.name }), j.tasks_total ? el("div", { class: "muted small", text: j.tasks_done + "/" + j.tasks_total + " steps" }) : null),
      el("td", { class: "small", text: j.category || "" }),
      el("td", { class: "small", text: j.car_name || "" }),
      el("td", {}, el("span", { class: "status-pill " + j.shown_status, text: JOB_STATUS[j.shown_status] })),
      el("td", { class: "num small", text: jobMiles(j) ? jobMiles(j).toLocaleString() : "" }),
      el("td", { class: "small", text: jobDate(j) }),
      el("td", { class: "num small", text: j.total_cost ? "$" + j.total_cost : "" }),
      el("td", { class: "row-actions" }, el("button", { class: "icon-btn", title: "More", "data-menu": "1",
        onclick: (e) => { e.stopPropagation(); jobMenu(e.currentTarget, j); } }, svgIcon(ICONS.more))));
  });
  return el("table", { class: "table jobs" }, el("thead", {}, head), el("tbody", {}, ...rows));
}
for (const b of document.querySelectorAll("#jobs-layout button")) b.addEventListener("click", () => {
  jobsLayout = b.dataset.layout; localStorage.setItem("jobsLayout", jobsLayout); renderJobs();
});
$("jobs-export").addEventListener("click", async () => {
  const ids = jobPicked.size ? [...jobPicked] : jobsShown.map((j) => j.id);
  try { const p = await call("export_jobs", ids); if (p) toast("Saved " + ids.length + " job" + (ids.length === 1 ? "" : "s") + " to " + p, 6000); }
  catch (e) { toast(e.message); }
});
$("jobs-filter").addEventListener("input", () => { jobOpen = null; renderJobs(); });
$("jobs-sort").addEventListener("change", () => { jobsSortKey = ""; jobsSortDir = 1; renderJobs(); });

function openOnKey(e, id) {
  if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return;   // not from a checkbox or button inside
  e.preventDefault();
  openJob(id);
}
function jobCard(j) {
  const pc = j.part_counts || {};
  const parts = (j.parts || []).length;
  const partBits = [];
  if (pc.needed) partBits.push(pc.needed + " needed");
  if (pc.ordered) partBits.push(pc.ordered + " ordered");
  const have = (pc.stock || 0) + (pc.received || 0);
  if (have) partBits.push(have + " on hand");
  if (pc.installed) partBits.push(pc.installed + " installed");
  const pct = j.tasks_total ? Math.round(j.tasks_done / j.tasks_total * 100) : (j.status === "done" ? 100 : 0);
  const box = el("input", { type: "checkbox", class: "pick", title: "Select", checked: jobPicked.has(j.id) });
  box.addEventListener("click", (e) => e.stopPropagation());
  box.addEventListener("change", () => { box.checked ? jobPicked.add(j.id) : jobPicked.delete(j.id); drawJobBar(); });
  return el("div", { class: "job-card" + (jobPicked.has(j.id) ? " picked" : ""), role: "button", tabindex: "0", onclick: () => openJob(j.id), onkeydown: (e) => openOnKey(e, j.id) },
    el("div", { class: "job-top" }, box, el("span", { class: "jc-name", text: j.name }),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => { e.stopPropagation(); jobMenu(e.currentTarget, j); } }, svgIcon(ICONS.more))),
    el("div", {}, el("span", { class: "status-pill " + j.shown_status, text: JOB_STATUS[j.shown_status] })),
    el("div", { class: "muted small", text: [j.category, j.car_name || "No car", j.status === "done" && j.completed ? "done " + j.completed : "",
      j.mileage ? Number(String(j.mileage).replace(/,/g, "")).toLocaleString() + " mi" : ""].filter(Boolean).join(" · ") }),
    el("div", { class: "progress-row" }, el("div", { class: "mini-bar" }, el("div", { style: "width:" + pct + "%" })),
      el("span", { class: "small muted", text: j.tasks_total ? j.tasks_done + "/" + j.tasks_total + " steps" : "No steps yet" })),
    el("div", { class: "small job-foot" },
      el("span", { class: pc.needed ? "warn-text" : "muted", text: parts ? parts + " part" + (parts > 1 ? "s" : "") + (partBits.length ? ": " + partBits.join(", ") : "") : "No parts" }),
      el("span", { class: "muted", text: [(j.pages || []).length ? j.pages.length + " pages" : "", (j.photos || []).length ? j.photos.length + " photos" : "",
        j.total_cost && +j.total_cost ? "$" + j.total_cost : ""].filter(Boolean).join(" · ") })));
}

// "Deleted." with an Undo button.  token: what the API call returned; after: draw the page again
function undoToast(text, token, after) {
  toast(text, 10000, token ? ["Undo", async () => {
    try { toast(await call("undo", token) ? "Undone." : "That can't be undone any more."); } catch (e) { toast(e.message); }
    after(); navCounts();
  }] : null);
}
const today = () => { const d = new Date(); return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-"); };
const again = (id) => () => { if (view === "history") renderHistory(); else if (view === "jobs" && (!id || jobOpen === id)) renderJobs(); };   // unless you went elsewhere
async function reopenJob(j) {
  try { undoToast("\u201c" + j.name + "\u201d is in progress again.", await call("reopen_job", j.id), again()); } catch (e) { toast(e.message); }
  renderJobs(); navCounts();
}

const jobPicked = new Set();
function jobMenu(btn, j) {
  popupMenu(btn, [
    ["Open", () => openJob(j.id)],
    j.status === "done" ? ["Reopen", () => reopenJob(j)]
                        : ["Mark done", () => finishJobs([j], () => renderJobs())],
    "-",
    ["Delete job", () => deleteJobs([j.id])],
  ]);
}
async function deleteJobs(ids, open) {          // open: the job whose page this is, which may be an inspection
  const names = (open ? [open] : jobs.filter((j) => ids.includes(j.id))).map((j) => j.name);
  if (!names.length) return;
  if (ids.length > 1 && !window.confirm("Delete " + ids.length + " jobs with their photos?")) return;
  try {
    const token = await call("delete_jobs", ids);
    for (const id of ids) jobPicked.delete(id);
    if (ids.includes(jobOpen)) jobOpen = null;
    undoToast(ids.length === 1 ? "Deleted \u201c" + names[0] + "\u201d." : ids.length + " jobs deleted.", token, again());
  } catch (e) { toast(e.message); }
  if (open) leaveJob(open); else renderJobs();
  navCounts();
}
function leaveJob(j) {          // back to where it's listed: an inspection to the car's Maintenance page, the rest to Jobs
  jobOpen = null;
  if (!j.inspection) return renderJobs();
  historyCar = j.gid || ""; historyTab = "due";
  show("history");
}
function drawJobBar() {
  const n = jobPicked.size;
  $("jobs-bar").hidden = !n;
  $("jobs-bar-text").textContent = n === 1 ? "1 job selected" : n + " jobs selected";
  for (const c of document.querySelectorAll("#jobs-list .job-card")) c.classList.toggle("picked", !!c.querySelector(".pick:checked"));
}
$("jobs-bar-delete").addEventListener("click", () => deleteJobs([...jobPicked]));
$("jobs-bar-done").addEventListener("click", () => finishJobs(jobs.filter((j) => jobPicked.has(j.id) && j.status !== "done"),
  () => { jobPicked.clear(); renderJobs(); }));

// Mark jobs done.  When they have parts that aren't marked installed yet, ask which ones were used first.
let finishing = null;
const loose = (j) => (j.parts || []).filter((p) => p.status !== "installed");
async function finishJobs(list, after) {
  const parts = list.some((j) => loose(j).length);
  const one = list.length === 1 && list[0].status !== "done" ? list[0] : null;        // its date and mileage
  if (!parts && !one) return finishNow(list, {}, after);
  $("fj-items").hidden = true;
  if (one) await drawCounts($("fj-items"), one.gid, one.name, "job", one.id);
  $("fj-when").hidden = !one;
  $("fj-used").hidden = !parts;
  if (one) {
    const c = cars.find((x) => x.gid === one.gid);
    $("fj-date").value = today();
    $("fj-miles").value = one.mileage || "";
    $("fj-miles").placeholder = c && c.mileage ? "Last known: " + Number(String(c.mileage).replace(/[^0-9]/g, "")).toLocaleString() : "Optional";
  }
  finishing = { list, after };
  $("fj-title").textContent = one && one.inspection ? "Finish inspection" : list.length > 1 ? "Finish " + list.length + " jobs" : list[0].status === "done" ? "Parts used" : "Finish job";
  $("fj-save").textContent = list.every((j) => j.status === "done") ? "Save" : "Mark done";
  $("fj-parts").replaceChildren(...list.filter((j) => loose(j).length).flatMap((j) => [
    list.length > 1 ? el("h4", { text: j.name }) : null,
    ...loose(j).map((p) => {
      const here = p.status === "stock" || p.status === "received";
      return el("label", { class: "check" }, el("input", { type: "checkbox", checked: here, "data-job": j.id, "data-part": p.id }),
        document.createTextNode(" " + (p.name || p.num || "(no name)") + " × " + p.qty + (here ? "" : " (still marked " + PART_STATUS[p.status].toLowerCase() + ")")));
    })]).filter(Boolean));
  openModal("m-finish");
  (one ? $("fj-miles") : $("fj-save")).focus();
}
async function finishNow(list, used, after, details) {
  const were = list.every((j) => j.status === "done");
  try {
    const token = await call("finish_jobs", Object.fromEntries(list.map((j) => [j.id, used[j.id] || []])), details || {});
    undoToast(were ? "Parts updated." : list.length > 1 ? list.length + " jobs marked done." : "\u201c" + list[0].name + "\u201d is done.", token, again());
    if (details) loadCars();
  } catch (e) { toast(e.message); }
  if (after) after();
  navCounts();
}
$("fj-save").addEventListener("click", async () => {
  if (!finishing) return;
  const { list, after } = finishing, used = {};
  const details = $("fj-when").hidden ? null : { [list[0].id]: { completed: $("fj-date").value, mileage: $("fj-miles").value.trim(), items: pickedCounts($("fj-items")) } };
  finishing = null;
  for (const b of document.querySelectorAll("#fj-parts input:checked")) (used[b.dataset.job] = used[b.dataset.job] || []).push(b.dataset.part);
  closeModal("m-finish");
  await finishNow(list, used, after, details);
});
$("jobs-bar-clear").addEventListener("click", () => { jobPicked.clear(); renderJobs(); });

async function openJob(id) {
  jobOpen = id;
  let j;
  try { j = await call("job", id); } catch (e) { toast(e.message); return; }
  if (!j) { jobOpen = null; return renderJobs(); }
  $("jobs-home").hidden = true;
  if (view === "jobs") for (const b of document.querySelectorAll(".nav-item")) b.classList.toggle("active", b.dataset.view === (j.inspection ? "history" : "jobs"));
  const page = $("job-page");
  page.hidden = false;
  const save = async (values) => { try { await call("update_job", id, values); } catch (e) { toast(e.message); } };

  const removeFrom = async (text, ...what) => {
    try { undoToast(text, await call(...what), again(id)); } catch (e) { toast(e.message); }
    openJob(id); navCounts();
  };

  // header
  const name = el("input", { class: "title-input", value: j.name, "aria-label": "Job name" });
  name.addEventListener("change", () => save({ name: name.value }));
  const carSel = el("select", { "aria-label": "Car" }, el("option", { value: "", text: "No car" }),
    ...cars.map((c) => el("option", { value: c.id, text: c.name })));
  const cur = cars.find((c) => c.gid === j.gid || c.id === j.car);
  carSel.value = cur ? cur.id : "";
  carSel.addEventListener("change", () => save(carSel.value ? { car: carSel.value } : { car: null, car_name: "" }).then(() => openJob(id)));
  const catSel = el("select", { "aria-label": "Category" });
  categorySelect(catSel, j.category);
  catSel.addEventListener("change", () => save({ category: catSel.value }));
  const miles = el("input", { value: j.mileage || "", placeholder: "Mileage", class: "short", inputmode: "numeric" });
  miles.addEventListener("change", () => save({ mileage: miles.value.trim() }));
  const when = el("input", { type: "date", value: j.status === "done" ? (j.completed || "") : (j.planned_for || "") });
  when.addEventListener("change", () => save(j.status === "done" ? { completed: when.value } : { planned_for: when.value }));

  // the one place that shows the status, and where it's changed.  "Waiting on parts" comes from the parts.
  const setStatus = (k) => save({ status: k }).then(() => { openJob(id); navCounts(); });
  const statusBtn = el("button", { class: "status-pill status-btn " + j.shown_status, title: "Change the status", "data-menu": "1", "aria-haspopup": "menu",
    text: JOB_STATUS[j.shown_status] + " ▾", onclick: (e) => popupMenu(e.currentTarget, [
      ["Planned", () => setStatus("planned")], ["In progress", () => (j.status === "done" ? reopenJob(j) : setStatus("in_progress"))],
      ["Done", () => { if (j.status !== "done") finishJobs([j], () => (j.inspection ? leaveJob(j) : openJob(id))); }]]
      .map(([label, fn]) => [(label === JOB_STATUS[j.status === "waiting" ? "planned" : j.status] ? "✓ " : "") + label, fn])) });

  const head = el("div", { class: "jd-head" },
    el("button", { class: "btn ghost small", text: j.inspection ? "‹ Maintenance" : "‹ All jobs", onclick: () => leaveJob(j) }),
    el("div", { class: "job-title-row" }, name, statusBtn,
      j.status === "done" ? el("button", { class: "btn", text: "Reopen", onclick: () => reopenJob(j) })
                          : el("button", { class: "btn primary", text: "Mark done", onclick: () => finishJobs([j], () => (j.inspection ? leaveJob(j) : openJob(id))) }),
      el("button", { class: "icon-btn", title: "More", "data-menu": "1", onclick: (e) => popupMenu(e.currentTarget, [[j.inspection ? "Delete inspection" : "Delete job", () => deleteJobs([id], j)]]) }, svgIcon(ICONS.more))),
    el("div", { class: "job-fields" },
      j.inspection ? null : el("label", {}, "Car", carSel), j.inspection ? null : el("label", {}, "Category", catSel),
      el("label", {}, "Mileage", miles), el("label", {}, j.status === "done" ? "Done on" : "Planned for", when)));
  if (j.shown_status === "waiting") head.append(el("div", { class: "note-bar", text: j.part_counts.ordered + " part" + (j.part_counts.ordered > 1 ? "s are" : " is") + " ordered. When you set " + (j.part_counts.ordered > 1 ? "them" : "it") + " to On hand, the job goes back to " + JOB_STATUS[j.status].toLowerCase() + "." }));
  const unused = j.status === "done" ? (j.parts || []).filter((p) => p.status === "stock" || p.status === "received").length : 0;
  if (unused) head.append(el("div", { class: "note-bar" }, document.createTextNode(unused + " part" + (unused > 1 ? "s" : "") + " of this finished job "
    + (unused > 1 ? "are" : "is") + " still counted in your inventory. "), el("button", { class: "linkish", text: unused > 1 ? "Were they used?" : "Was it used?", onclick: () => finishJobs([j], () => openJob(id)) })));

  if (j.gid) call("schedule_match", j.gid, j.name, "job", id).then((items) => {      // the maintenance this job resets
    if (!items.length || jobOpen !== id) return;
    const on = items.filter((i) => i.on).map((i) => i.name);
    head.append(el("div", { class: "muted small counts-line" }, on.length ? "Counts toward: " + (on.length > 3 ? on.slice(0, 2).join(", ") + " and " + (on.length - 2) + " more" : on.join(", ")) + " " : "Doesn't count toward any scheduled maintenance. ",
      el("button", { class: "linkish", text: "Change", onclick: () => editCounts(j) })));
  }).catch(() => {});

  // checklist
  const list = j.checklist || [];
  const saveList = () => save({ checklist: list }).then(() => openJob(id));
  const problem = async (t) => {          // a step turned something up: a repair job of its own, linked from the step
    const what = await ask("What did you find?", "This becomes a repair job for the car.", t.text + ": ");
    if (!what || !what.trim()) return;
    try {
      const made = await call("new_job", what.trim(), j.car, { category: "Repair", notes: "Found during \u201c" + j.name + "\u201d on " + niceDate(today()) + "." });
      t.done = true; t.found = made.id;
      await saveList();
      navCounts();
      toast("Added a repair job.", 6000, ["Open it", () => openJobPage(made.id)]);
    } catch (e) { toast(e.message); }
  };
  const steps = el("div", { class: "checklist" }, ...list.map((t, i) => {
    const box = el("input", { type: "checkbox", checked: !!t.done });
    box.addEventListener("change", () => { t.done = box.checked; saveList(); });
    const txt = el("input", { class: "plain", value: t.text });
    txt.addEventListener("change", () => { t.text = txt.value; saveList(); });
    const look = t.hint || t.found ? el("div", { class: "check-hint small" }, t.hint ? el("span", { class: "muted", text: t.hint + " " }) : null,
      t.found ? el("button", { class: "linkish found", text: "Problem found: open its job", onclick: () => openJobPage(t.found) })
        : el("button", { class: "linkish", text: "Found a problem", title: "Makes a repair job for it", onclick: () => problem(t) })) : null;
    return el("div", { class: "check-row" + (t.done ? " done" : "") + (t.found ? " bad" : "") }, box, look ? el("div", { class: "check-main" }, txt, look) : txt,
      el("button", { class: "icon-btn", title: "Move up", text: "↑", disabled: i === 0, onclick: () => { list.splice(i - 1, 0, list.splice(i, 1)[0]); saveList(); } }),
      el("button", { class: "icon-btn", title: "Remove", text: "✕", onclick: async () => {
        list.splice(i, 1);
        await saveList();
        toast("Step removed.", 10000, ["Undo", async () => {        // into the list as it is by then
          const now = await call("job", id).catch(() => null);
          if (!now) return;
          now.checklist.splice(i, 0, t);
          await save({ checklist: now.checklist });
          again(id)();
        }]);
      } }));
  }));
  const addStep = el("input", { placeholder: "Add a step and press Enter" });
  addStep.addEventListener("keydown", (e) => { if (e.key === "Enter" && addStep.value.trim()) { list.push({ text: addStep.value.trim(), done: false }); saveList(); } });
  const pct = j.tasks_total ? Math.round(j.tasks_done / j.tasks_total * 100) : 0;

  // parts
  const partRows = (j.parts || []).map((p) => {
    const st = el("select", { class: "small-select" }, ...["needed", "ordered", "stock", "installed"].map((k) => el("option", { value: k, text: PART_STATUS[k] })));
    st.value = p.status === "received" ? "stock" : p.status;
    st.addEventListener("change", async () => { await call("set_job_part", id, p.id, { status: st.value }); openJob(id); navCounts(); });
    const stock = p.on_hand == null ? "" : p.on_hand + " on hand";
    return el("tr", {},
      el("td", {}, el("button", { class: "part-link", title: p.inv ? "Show in Parts" : "Add to your inventory", text: p.name || "(no name)",
        onclick: () => openInvPart(p, j) }), partNum(p.num)),
      el("td", { class: "num", text: "× " + p.qty }),
      el("td", {}, st, el("div", { class: "muted small", text: p.status === "ordered" && p.ordered_on ? "ordered " + p.ordered_on.replace(/-/g, "\u2011") : stock })),
      el("td", { class: "num" }, el("div", { text: money(p.price) }), p.cost ? el("div", { class: "muted small", text: "paid " + money(p.cost) }) : null),
      el("td", { class: "row-actions jp-actions" },
        p.num || p.link ? el("button", { class: "btn ghost small", text: "Look up", onclick: () => (p.link ? call("open_url", p.link) : call("lookup_part", p.num)).catch((e) => toast(e.message)) }) : null,
        el("button", { class: "btn ghost small", text: "Edit", onclick: () => editJobPart(id, p) }),
        el("button", { class: "icon-btn", title: "Remove from job", text: "✕", onclick: () => removeFrom("Part removed from the job.", "remove_job_part", id, p.id) })));
  });
  const partsTable = partRows.length ? el("table", { class: "table job-parts" },
    el("thead", {}, el("tr", {}, el("th", { text: "Part" }), el("th", { class: "num", text: "Qty" }), el("th", { text: "Status" }), el("th", { class: "num", text: "Dealer price" }), el("th", {}))),
    el("tbody", {}, ...partRows)) : el("div", { class: "muted small", text: "No parts yet. Parts you have in your inventory are held for this job; anything short goes to Parts › To order." });

  // pages
  const pages = (j.pages || []).map((p, i) => el("div", { class: "page-row" },
    el("button", { class: "linkish", text: p.title || p.page, onclick: () => openCar(p.car, p.page) }),
    el("span", { class: "muted small", text: [p.car_name, p.manual].filter(Boolean).join(" › ") }),
    el("button", { class: "icon-btn", title: "Remove", text: "✕", onclick: () => removeFrom("Page removed from the job.", "unpin", id, p.car, p.page) })));

  // notes
  const notes = el("textarea", { rows: 5, placeholder: "Torque specs, what you found, what to check next time…" });
  notes.value = j.notes || "";
  notes.addEventListener("change", () => save({ notes: notes.value }));

  // photos
  const photos = el("div", { class: "photo-grid" }, ...(j.photo_urls || []).map((ph) => el("div", { class: "photo" },
    ph.url ? el("img", { src: ph.url, alt: "", onclick: () => call("open_job_photo", ph.name) }) : el("div", { class: "muted small", text: ph.name }),
    el("button", { class: "icon-btn on-photo", title: "Remove photo", text: "✕", onclick: () => removeFrom("Photo removed.", "remove_job_photo", id, ph.name) }))),
    el("button", { class: "photo add", title: "Add photos", onclick: async () => { try { if (await call("add_job_photo", id)) openJob(id); } catch (e) { toast(e.message); } } },
      svgIcon(ICONS.photo), el("span", { class: "small", text: "Add photos" })));

  page.replaceChildren(head,
    el("div", { class: "job-cols" },
      el("div", {},
        el("div", { class: "panel" }, el("div", { class: "panel-head" }, el("h3", { text: "Checklist" }),
          el("span", { class: "muted small", text: j.tasks_total ? j.tasks_done + " of " + j.tasks_total + " done" : "" })),
          el("div", { class: "mini-bar" }, el("div", { style: "width:" + pct + "%" })), steps, addStep),
        el("div", { class: "panel" }, el("div", { class: "panel-head" }, el("h3", { text: "Parts" }),
          el("span", { class: "muted small", text: j.total_cost && +j.total_cost ? "Total $" + j.total_cost : "" }),
          el("button", { class: "btn small", text: "+ Add part", onclick: () => addJobPart(j) })), partsTable)),
      el("div", {},
        el("div", { class: "panel" }, el("div", { class: "panel-head" }, el("h3", { text: "Manual pages" })),
          pages.length ? el("div", {}, ...pages) : el("div", { class: "muted small", text: "In the manual viewer, use Add to job to save pages here." })),
        el("div", { class: "panel" }, el("h3", { text: "Notes" }), notes),
        el("div", { class: "panel" }, el("h3", { text: "Photos" }), photos))));
}

function partNum(num) {
  if (!num) return null;
  return el("div", { class: "muted small" }, el("span", { class: "mono selectable", text: num }),
    el("button", { class: "icon-btn copy-btn", title: "Copy part number", text: "Copy", onclick: async (e) => {
      e.stopPropagation();
      try { await navigator.clipboard.writeText(num); toast("Copied " + num); }
      catch (x) { toast("Couldn't copy. Select the number and press Ctrl+C."); }
    } }));
}

async function openInvPart(p, j) {
  try { inv = await call("inventory"); } catch (e) { inv = []; }
  const item = p.inv && inv.find((x) => x.id === p.inv);
  if (item) { show("parts"); editPart(item); return; }
  // not in the inventory yet: start a new inventory part from it
  editPart(null);
  $("pt-title").textContent = "Add to your inventory";
  $("pt-name").value = p.name || ""; $("pt-num").value = p.num || ""; $("pt-cost").value = p.cost || ""; $("pt-link").value = p.link || "";
  $("pt-qty").value = 0;
  const c = cars.find((x) => x.gid === j.gid);
  ptFits = c ? [c.gid] : [];
  drawFits();
  ptAfterSave = () => openJob(j.id);
}
let ptAfterSave = null;

// add a part to a job
let jpJob = null, jpEdit = null;
async function addJobPart(j) {
  jpJob = j; jpEdit = null;
  $("jp-title").textContent = "Add a part to this job"; $("jp-save").textContent = "Add"; $("jp-search-row").hidden = false;
  try { inv = await call("inventory"); } catch (e) { inv = []; }
  $("jp-inv").replaceChildren(...inv.map((p) => el("option", { value: (p.num ? p.num + " · " : "") + p.name })));
  for (const k of ["search", "name", "num", "cost", "price", "where"]) $("jp-" + k).value = "";
  $("jp-qty").value = 1;
  $("jp-stock").textContent = "";
  openModal("m-jobpart");
  $("jp-search").focus();
}
$("jp-search").addEventListener("change", () => {
  const v = $("jp-search").value;
  const p = inv.find((x) => (x.num ? x.num + " · " : "") + x.name === v);
  if (!p) return;
  $("jp-name").value = p.name; $("jp-num").value = p.num || ""; $("jp-price").value = p.price || ""; $("jp-cost").value = p.cost || "";
  $("jp-stock").textContent = p.free > 0 ? p.free + " free in your inventory; they'll be held for this job." : "None free in your inventory; it goes to To order.";
});
// edit a job's part (from the job page or Parts > To order)
function editJobPart(jobId, p, after) {
  jpJob = { id: jobId }; jpEdit = { id: p.id, after };
  $("jp-title").textContent = "Edit part"; $("jp-save").textContent = "Save"; $("jp-search-row").hidden = true;
  $("jp-name").value = p.name || ""; $("jp-num").value = p.num || ""; $("jp-qty").value = p.qty || 1;
  $("jp-price").value = p.price || ""; $("jp-cost").value = p.cost || ""; $("jp-where").value = p.where || "";
  $("jp-stock").textContent = p.status === "ordered" && p.ordered_on ? "Ordered " + p.ordered_on + "." : "";
  openModal("m-jobpart");
  $("jp-name").focus();
}
$("jp-save").addEventListener("click", async () => {
  const values = { name: $("jp-name").value.trim(), num: $("jp-num").value.trim(), qty: $("jp-qty").value, cost: $("jp-cost").value.trim(),
    price: $("jp-price").value.trim(), where: $("jp-where").value.trim() };
  if (!values.name && !values.num) { toast("Type a name or a part number."); return; }
  if (jpEdit) {
    try { await call("set_job_part", jpJob.id, jpEdit.id, values); closeModal("m-jobpart"); toast("Part saved."); (jpEdit.after || (() => openJob(jpJob.id)))(); }
    catch (e) { toast(e.message); }
    return;
  }
  try {
    const p = await call("add_job_part", jpJob.id, values);
    closeModal("m-jobpart");
    toast(p && p.status === "stock" ? "Taken from your inventory." : "Added. It's on the To order list.");
    openJob(jpJob.id); navCounts();
    if (p && p.num && (!p.price || !p.name)) {
      // the dealer price is looked up in the background: show it when it comes in
      const jid = jpJob.id;
      for (const ms of [3000, 8000, 20000]) setTimeout(() => { if (jobOpen === jid && view === "jobs" && !$("job-page").contains(document.activeElement)) openJob(jid); }, ms);
    }
  } catch (e) { toast(e.message); }
});

// ---- parts inventory ----------------------------------------------------------------------------------

function fitsNames(p) {
  const f = p.fits || [];
  if (!f.length) return "";
  if (f.includes("any")) return "Any Toyota/Lexus";
  return f.map((id) => (carById(id) || {}).name || "").filter(Boolean).join(", ");
}

async function renderParts() {
  try { [inv, orderList] = await Promise.all([call("inventory"), call("to_order")]); } catch (e) { toast(e.message); return; }
  $("parts-count").textContent = inv.length === 1 ? "1 part" : inv.length + " parts";
  $("order-count").textContent = orderList.length ? "· " + orderList.length : "";
  $("nav-parts").textContent = orderList.length || "";
  for (const t of document.querySelectorAll("#view-parts .tab")) t.classList.toggle("active", t.dataset.ptab === partsTab);
  $("parts-filters").hidden = partsTab !== "stock";
  const fitChips = [["", "All cars"], ...cars.map((c) => [c.gid, c.name]), ["any", "Any Toyota/Lexus"]];
  $("parts-fits").replaceChildren(...fitChips.map(([k, label]) => el("button", { class: "chip" + (partsFits === k ? " active" : ""), text: label,
    onclick: () => { partsFits = k; renderParts(); } })));
  const cats = [...new Set([...CATEGORIES, ...inv.map((p) => p.category).filter(Boolean)])];
  const catCount = (c) => inv.filter((p) => p.category === c).length;
  $("parts-cats").replaceChildren(el("button", { class: "chip" + (partsCat ? "" : " active"), text: "All", onclick: () => { partsCat = ""; renderParts(); } }),
    ...cats.filter((c) => catCount(c)).map((c) => el("button", { class: "chip" + (partsCat === c ? " active" : ""), text: c + " · " + catCount(c),
      onclick: () => { partsCat = partsCat === c ? "" : c; renderParts(); } })));
  if (partsTab === "order") return renderOrder();
  const q = $("parts-filter").value.trim().toLowerCase();
  const list = inv.filter((p) => (!partsCat || p.category === partsCat)
    && (!partsFits || (p.fits || []).includes(partsFits) || (partsFits !== "any" && (p.fits || []).includes("any")))
    && (!q || [p.name, p.num, p.desc, p.category, p.vendor].join(" ").toLowerCase().includes(q)));
  list.sort((a, b) => (a.category || "~").localeCompare(b.category || "~") || a.name.localeCompare(b.name));
  drawPartBar();
  if (!list.length) {
    $("parts-table").replaceChildren(el("div", { class: "empty small-empty", text: inv.length ? "No parts match." :
      "Keep a running list of the parts you have: what they fit, how many, and what they cost. Add them one at a time, or import a spreadsheet." }));
    return;
  }
  $("parts-table").replaceChildren(el("table", { class: "table parts" },
    el("thead", {}, el("tr", {}, el("th", { class: "pick-col" }, pickAll(list)), ...["Part", "Fits", "Category", "On hand", "Dealer price", ""].map((h, i) => el("th", { class: i === 3 || i === 4 ? "num" : "", text: h })))),
    el("tbody", {}, ...list.map((p) => el("tr", { class: "clickable" + (partPicked.has(p.id) ? " picked" : ""), onclick: (e) => { if (!e.target.closest("button, input")) editPart(p); } },
      el("td", { class: "pick-col" }, pickBox(p)),
      el("td", {}, el("div", { class: "strong", text: p.name }), el("div", { class: "muted small" },
        p.num ? el("span", { class: "mono", text: p.num }) : null,
        p.num ? el("button", { class: "icon-btn copy-btn", title: "Copy part number", text: "Copy", onclick: (e) => { e.stopPropagation();
          navigator.clipboard.writeText(p.num).then(() => toast("Copied " + p.num), () => toast("Couldn't copy.")); } }) : null,
        p.num && p.desc ? " · " : null, p.desc ? document.createTextNode(p.desc.slice(0, 120)) : null)),
      el("td", { class: "small", text: fitsNames(p) }),
      el("td", { class: "small", text: p.category || "" }),
      el("td", { class: "num" }, el("span", { class: p.low ? "warn-text strong" : "", text: String(p.qty || 0) }),
        p.held ? el("div", { class: "muted small", title: (p.jobs || []).join(", "), text: p.held + " held for jobs" }) : null),
      el("td", { class: "num" }, el("div", { text: money(p.price) || money(p.cost) }),
        p.price && p.cost && money(p.price) !== money(p.cost) ? el("div", { class: "muted small", text: "paid " + money(p.cost) }) : null),
      el("td", { class: "row-actions" },
        p.num || p.link ? el("button", { class: "btn ghost small", text: "Look up", onclick: () => (p.link ? call("open_url", p.link) : call("lookup_part", p.num)).catch((e) => toast(e.message)) }) : null,
        el("button", { class: "icon-btn", title: "Delete this part", onclick: () => deleteParts([p.id]) }, svgIcon(ICONS.trash))))))));
  drawPartBar();
}

const partPicked = new Set();
function pickBox(p) {
  const b = el("input", { type: "checkbox", class: "pick", checked: partPicked.has(p.id), "aria-label": "Select " + p.name });
  b.addEventListener("change", () => { b.checked ? partPicked.add(p.id) : partPicked.delete(p.id); b.closest("tr").classList.toggle("picked", b.checked); drawPartBar(); });
  return b;
}
function pickAll(list) {
  const b = el("input", { type: "checkbox", class: "pick", title: "Select all shown", checked: list.length > 0 && list.every((p) => partPicked.has(p.id)) });
  b.addEventListener("change", () => { for (const p of list) b.checked ? partPicked.add(p.id) : partPicked.delete(p.id); renderParts(); });
  return b;
}
function drawPartBar() {
  for (const id of [...partPicked]) if (!inv.some((p) => p.id === id)) partPicked.delete(id);
  const n = partPicked.size;
  $("parts-bar").hidden = !n || partsTab !== "stock";
  $("parts-bar-text").textContent = n === 1 ? "1 part selected" : n + " parts selected";
}
async function deleteParts(ids) {
  const names = inv.filter((p) => ids.includes(p.id)).map((p) => p.name);
  if (!names.length) return;
  if (ids.length > 1 && !window.confirm("Delete " + ids.length + " parts from your inventory? Jobs that use them keep their part lines.")) return;
  try {
    const token = await call("delete_parts", ids);
    for (const id of ids) partPicked.delete(id);
    undoToast(ids.length === 1 ? "Deleted \u201c" + names[0] + "\u201d." : ids.length + " parts deleted.", token, () => { if (view === "parts") renderParts(); });
  } catch (e) { toast(e.message); }
  renderParts(); navCounts();
}
$("parts-bar-delete").addEventListener("click", () => deleteParts([...partPicked]));
$("parts-bar-clear").addEventListener("click", () => { partPicked.clear(); renderParts(); });

function renderOrder() {
  $("parts-bar").hidden = true;
  if (!orderList.length) { $("parts-table").replaceChildren(el("div", { class: "empty small-empty", text: "Nothing to order. Parts that jobs need and you don't have, and parts at their reorder level, show up here." })); return; }
  $("parts-table").replaceChildren(el("table", { class: "table" },
    el("thead", {}, el("tr", {}, ...["Part", "For", "Qty", "Status", "Dealer price", ""].map((h, i) => el("th", { class: i === 2 || i === 4 ? "num" : "", text: h })))),
    el("tbody", {}, ...orderList.map((p) => el("tr", {},
      el("td", {}, p.kind === "job" ? el("button", { class: "part-link", title: "Edit", text: p.name || "(no name)", onclick: () => editJobPart(p.job, p, () => { renderParts(); navCounts(); }) })
        : el("button", { class: "part-link", title: "Edit", text: p.name || "(no name)", onclick: () => { const it = inv.find((x) => x.id === p.inv); if (it) editPart(it); } }), partNum(p.num)),
      el("td", { class: "small" }, p.kind === "job" ? el("button", { class: "linkish", text: p.job_name + (p.car_name ? " · " + p.car_name : ""),
        onclick: () => { show("jobs"); openJob(p.job); } }) : el("span", { class: "muted", text: "Restock (" + p.free + " left)" })),
      el("td", { class: "num", text: String(p.qty || 1) }),
      el("td", {}, el("span", { class: "status-pill " + (p.status === "ordered" ? "waiting" : "planned"), text: p.status === "low" ? "Low stock" : PART_STATUS[p.status] }),
        p.ordered_on ? el("div", { class: "muted small", text: "ordered " + p.ordered_on }) : null),
      el("td", { class: "num", text: money(p.price || p.cost) }),
      el("td", { class: "row-actions" },
        p.num || p.link ? el("button", { class: "btn ghost small", text: "Look up", onclick: () => (p.link ? call("open_url", p.link) : call("lookup_part", p.num)).catch((e) => toast(e.message)) }) : null,
        el("button", { class: "btn ghost small", text: "Edit", onclick: () => { if (p.kind === "job") editJobPart(p.job, p, () => { renderParts(); navCounts(); }); else { const it = inv.find((x) => x.id === p.inv); if (it) editPart(it); } } }),
        p.kind === "job" && p.status === "needed" ? el("button", { class: "btn small", text: "Mark ordered", onclick: async () => { await call("set_job_part", p.job, p.id, { status: "ordered" }); renderParts(); navCounts(); } }) : null,
        p.kind === "job" && p.status === "ordered" ? el("button", { class: "btn small", text: "Mark received", onclick: async () => { await call("set_job_part", p.job, p.id, { status: "stock" }); renderParts(); navCounts(); } }) : null))))));
}

for (const t of document.querySelectorAll("#view-parts .tab")) t.addEventListener("click", () => { partsTab = t.dataset.ptab; renderParts(); });
$("parts-filter").addEventListener("input", () => { if (partsTab !== "stock") partsTab = "stock"; renderParts(); });
$("parts-add").addEventListener("click", () => editPart(null));
$("parts-import").addEventListener("click", async () => {
  try {
    const r = await call("import_parts");
    if (r) { toast("Imported: " + (r.added || 0) + " new, " + (r.updated || 0) + " updated" + (r.skipped ? ", " + r.skipped + " rows skipped" : "") + ".", 7000); renderParts(); }
  } catch (e) { toast(e.message, 8000); }
});
$("parts-export").addEventListener("click", async () => {
  try { const p = await call("export_parts"); if (p) toast("Saved " + p, 6000); } catch (e) { toast(e.message, 8000); }
});

let ptEditing = null;
let ptFits = [];
function drawFits() {
  const chips = [...cars.map((c) => [c.gid, c.name]), ["any", "Any Toyota/Lexus"]];
  $("pt-fits").replaceChildren(...chips.map(([k, label]) => el("button", { class: "chip" + (ptFits.includes(k) ? " active" : ""), text: label, onclick: () => {
    if (k === "any") ptFits = ptFits.includes("any") ? [] : ["any"];
    else { ptFits = ptFits.filter((x) => x !== "any"); ptFits = ptFits.includes(k) ? ptFits.filter((x) => x !== k) : [...ptFits, k]; }
    drawFits();
  } })));
}
function editPart(p) {
  ptEditing = p;
  ptAfterSave = null;
  $("pt-title").textContent = p ? p.name : "Add a part";
  const v = p || {};
  $("pt-name").value = v.name || ""; $("pt-num").value = v.num || ""; $("pt-desc").value = v.desc || "";
  $("pt-cat").value = v.category || ""; $("pt-qty").value = v.qty ?? 1; $("pt-min").value = v.min || "";
  $("pt-cost").value = v.cost || ""; $("pt-vendor").value = v.vendor || ""; $("pt-link").value = v.link || ""; $("pt-notes").value = v.notes || "";
  $("pt-price").value = v.price ? money(v.price) + (v.price_checked ? "  (" + v.price_checked + ")" : "") : "";
  const cats = [...new Set([...CATEGORIES, ...inv.map((x) => x.category).filter(Boolean)])];
  $("pt-cats").replaceChildren(...cats.map((c) => el("option", { value: c })));
  ptFits = [...(v.fits || [])].map((id) => { const c = carById(id); return c ? c.gid : id; });
  if (!p && partsFits) ptFits = [partsFits];
  drawFits();
  $("pt-delete").hidden = !p;
  openModal("m-part");
  $("pt-name").focus();
}
function partValues() {
  return { name: $("pt-name").value.trim(), num: $("pt-num").value.trim(), desc: $("pt-desc").value.trim(), category: $("pt-cat").value.trim(),
           qty: $("pt-qty").value || 0, min: $("pt-min").value || "", cost: $("pt-cost").value.trim(), vendor: $("pt-vendor").value.trim(),
           link: $("pt-link").value.trim(), notes: $("pt-notes").value.trim(), fits: ptFits };
}
$("pt-save").addEventListener("click", async () => {
  const v = partValues();
  if (!v.name && !v.num) { toast("Type a name or a part number."); return; }
  const lookup = !v.name;
  if (!v.name) v.name = v.num;
  try {
    await call("save_part", v, ptEditing ? ptEditing.id : null); closeModal("m-part");
    if (ptAfterSave) { const f = ptAfterSave; ptAfterSave = null; f(); } else renderParts();
    if (lookup) for (const ms of [3000, 8000]) setTimeout(() => { if (view === "parts" && $("m-part").hidden) renderParts(); }, ms);
    navCounts();
  }
  catch (e) { toast(e.message, 6000); }
});
$("pt-delete").addEventListener("click", () => { if (ptEditing) { closeModal("m-part"); deleteParts([ptEditing.id]); } });
$("pt-open").addEventListener("click", () => {
  const link = $("pt-link").value.trim(), num = $("pt-num").value.trim();
  if (link) call("open_url", link).catch((e) => toast(e.message));
  else if (num) call("lookup_part", num).catch((e) => toast(e.message));
  else toast("Type a part number or paste a link first.");
});
$("pt-getprice").addEventListener("click", async () => {
  const num = $("pt-num").value.trim();
  if (!num) { toast("Type the part number first."); return; }
  $("pt-getprice").disabled = true;
  $("pt-price").value = "Looking it up…";
  try {
    const r = ptEditing ? await call("refresh_price", ptEditing.id) : await call("part_price", num);
    $("pt-price").value = r.price ? money(r.price) : "Not found";
    if (r.url && !$("pt-link").value) $("pt-link").value = r.url;
    if (r.title && !$("pt-name").value) $("pt-name").value = r.title;
  } catch (e) { $("pt-price").value = ""; toast(e.message, 7000); }
  $("pt-getprice").disabled = false;
});

// ---- search: your own parts and jobs ------------------------------------------------------------------

function renderMine(r) {
  const box = $("q-mine");
  const parts = (r && r.parts) || [], js = (r && r.jobs) || [];
  if (!parts.length && !js.length) { box.replaceChildren(); return; }
  box.replaceChildren(el("div", { class: "mine" },
    parts.length ? el("div", {}, el("div", { class: "day-label", text: "Parts inventory" }), ...parts.map((p) => el("button", { class: "hit", onclick: () => { show("parts"); editPart(p); } },
      el("div", { class: "hit-row" }, el("div", { class: "hit-title", text: p.name }), el("span", { class: "tag", text: (p.qty || 0) + " on hand" })),
      el("div", { class: "hit-where", text: [p.num, p.category, fitsNames(p)].filter(Boolean).join(" · ") })))) : null,
    js.length ? el("div", {}, el("div", { class: "day-label", text: "Jobs" }), ...js.map((j) => el("button", { class: "hit", onclick: () => { show("jobs"); openJob(j.id); } },
      el("div", { class: "hit-title", text: j.name }), el("div", { class: "hit-where", text: j.car_name || "" })))) : null));
}

// ---- closing while something runs; your data --------------------------------------------------------------

function askClose(work) {
  $("close-text").textContent = "It's " + work.join(" and ") + ". Keep going in the background (it stays by the clock), "
    + "or quit now. A download carries on from where it stopped next time.";
  openModal("m-close");
}
$("close-quit").addEventListener("click", () => { closeModal("m-close"); call("close_choice", "quit"); });
$("close-tray").addEventListener("click", () => { closeModal("m-close"); call("close_choice", "tray"); });

async function loadDataInfo() {
  try { const d = await call("data_info"); $("s-datadir").textContent = d.folder + (d.portable ? " (portable)" : "");
    $("s-lastcopy").textContent = d.last_copy ? " (newest: " + d.last_copy + ")" : ""; } catch (e) { /* ignore */ }
}
const DATA_NAMES = { "settings.json": "settings", "garage.json": "garage", "userdata.json": "jobs, parts, bookmarks and notes" };
async function showDataIssues() {
  let d;
  try { d = await call("data_info"); } catch (e) { return; }
  if (!d.issues || !d.issues.length) return;
  const lost = d.issues.some((i) => !i.restored_from);
  $("data-alert").classList.toggle("danger", lost); $("data-alert").classList.toggle("warn", !lost);
  $("data-alert-title").textContent = lost ? "Some of your data couldn't be read." : "Your data was recovered.";
  $("data-alert-text").textContent = d.issues.map((i) => "Your " + (DATA_NAMES[i.file] || i.file) + (i.kept_as ? " file was damaged" : " file was missing")
    + (i.restored_from ? ", so the copy from " + i.restored_from + " was put back. Changes made after that copy may be missing."
                       : " and there's no daily copy to put back. If you have a backup, restore it in Settings.")
    + (i.kept_as ? " The damaged file was kept as \u201c" + i.kept_as + "\u201d." : "")).join(" ");
  $("data-alert").hidden = false;
}
$("data-alert-open").addEventListener("click", () => call("open_data_folder").catch((e) => toast(e.message)));
$("data-alert-close").addEventListener("click", () => { $("data-alert").hidden = true; });
$("s-data-open").addEventListener("click", () => call("open_data_folder").catch((e) => toast(e.message)));
$("s-backup").addEventListener("click", async () => {
  try { const p = await call("backup_data"); if (p) toast("Backup saved: " + p, 7000); } catch (e) { toast(e.message, 8000); }
});
$("s-restore").addEventListener("click", async () => {
  let p;
  try { p = await call("restore_data"); } catch (e) { toast(e.message, 8000); return; }
  if (!p) return;
  openModal("m-restore");
});
$("restore-quit").addEventListener("click", () => call("quit"));

// type a part number, get its name (and dealer price) from the parts site
async function nameFromNumber(numId, nameId, after) {
  const num = $(numId).value.trim();
  if (!num || $(nameId).value.trim() || num.replace(/[^0-9a-z]/gi, "").length < 5) return;
  const was = $(nameId).placeholder;
  $(nameId).placeholder = "Looking up " + num + "…";
  try {
    const r = await call("part_price", num);
    if ($(numId).value.trim() === num) {        // still the same part in the form
      if (r.title && !$(nameId).value.trim()) $(nameId).value = r.title;
      if (after) after(r);
      if (!r.title && r.error) toast(r.error, 6000);
    }
  } catch (e) { /* offline: leave it */ }
  $(nameId).placeholder = was;
}
$("pt-num").addEventListener("change", () => nameFromNumber("pt-num", "pt-name", (r) => {
  if (r.price && !$("pt-price").value) $("pt-price").value = money(r.price);
  if (r.url && r.title && !$("pt-link").value) $("pt-link").value = r.url;
}));
$("jp-num").addEventListener("change", () => nameFromNumber("jp-num", "jp-name", (r) => {
  if (r.price) $("jp-price").value = r.price;
}));

// ---- updates ------------------------------------------------------------------------------------------------

let updateFound = null;
async function loadUpdateInfo() {
  try {
    const u = await call("update_info");
    $("u-version").textContent = u.version; $("u-repo").textContent = u.repo;
    $("u-token-state").textContent = u.has_token ? "(token saved; save an empty one to remove it)" : "";
    $("u-install").disabled = !u.installable;
    if (!u.installable) $("u-install").title = "Updates install into the built Toyota Garage.exe";
    return u;
  } catch (e) { return null; }
}
function showUpdate(r) {
  updateFound = r.newer ? r : null;
  $("u-new").hidden = !r.newer;
  $("u-status").textContent = r.newer ? "" : "You have the latest version (" + r.current + ").";
  if (r.newer) {
    $("u-new-title").textContent = "Version " + r.latest + " is available" + (r.published ? " (" + r.published + ")" : "");
    $("u-new-notes").textContent = r.notes || "";
  }
  const dot = document.querySelector('[data-view=settings] .count');
  if (dot) dot.textContent = r.newer ? "New" : "";
  $("update-bar").hidden = !r.newer || localStorage.getItem("updateDismissed") === r.latest;
  if (r.newer) $("update-bar-title").textContent = "Toyota Garage " + r.latest + " is available.";
}
$("update-bar-install").addEventListener("click", () => { show("settings"); $("u-install").click(); });
$("update-bar-notes").addEventListener("click", () => { show("settings"); $("u-new").scrollIntoView({ block: "center" }); });
$("update-bar-close").addEventListener("click", () => {      // for this version; Settings keeps its "New"
  if (updateFound) localStorage.setItem("updateDismissed", updateFound.latest);
  $("update-bar").hidden = true;
});
$("u-token-save").addEventListener("click", async () => {
  const t = $("u-token").value.trim();
  $("u-status").textContent = t ? "Checking the token…" : "";
  try { await call("set_github_token", t); $("u-token").value = ""; $("u-status").textContent = t ? "Token saved." : "Token removed."; loadUpdateInfo(); }
  catch (e) { $("u-status").textContent = e.message; }
});
$("u-check").addEventListener("click", async () => {
  $("u-status").textContent = "Checking…";
  try { showUpdate(await call("check_update")); } catch (e) { $("u-status").textContent = e.message; }
});
$("u-install").addEventListener("click", async () => {
  if ((status.current || (status.queue || []).length) && !window.confirm("A download is running. Installing the update stops it; it carries on from where it was when you resume it. Install now?")) return;
  $("u-install").disabled = true;
  $("u-status").textContent = "Backing up and downloading…";
  try {
    const r = await call("install_update");
    $("u-status").textContent = r.installed ? "Restarting into version " + r.info.latest + "…" : "You already have the latest version.";
  } catch (e) { $("u-status").textContent = e.message; $("u-install").disabled = false; }
});
// a quiet check when the app starts, then once a day while it stays open.  The clock is looked at every
// hour, so a PC that was asleep checks soon after it wakes; when GitHub can't be reached it tries again then.
const DAY = 24 * 3600 * 1000;
let updateChecked = 0;
async function quietUpdateCheck() {
  if (Date.now() - updateChecked < DAY) return;
  try { const r = await call("check_update"); updateChecked = Date.now(); if (r.newer) showUpdate(r); } catch (e) { /* offline */ }
}
setTimeout(async () => { await loadUpdateInfo(); quietUpdateCheck(); }, 4000);
setInterval(quietUpdateCheck, 3600 * 1000);
