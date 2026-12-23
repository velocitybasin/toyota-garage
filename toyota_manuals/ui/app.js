"use strict";
// The main window.  Everything comes from window.pywebview.api (toyota_manuals/main.py); see common.js.

let cars = [];
let status = {};
let loggedIn = null;
let lastKey = "";
let importsDismissed = false;
let view = "cars";

// ---- navigation -------------------------------------------------------------------------------------

function show(v) {
  view = v;
  for (const b of document.querySelectorAll(".nav-item")) b.classList.toggle("active", b.dataset.view === v);
  for (const s of document.querySelectorAll(".view")) s.hidden = s.id !== "view-" + v;
  $("content").classList.toggle("full", v === "manuals");
  if (v === "saved") renderSaved();
  if (v === "jobs") { jobOpen = null; renderJobs(); }
  if (v === "recent") renderRecent();
  if (v === "history") renderHistory();
  if (v === "parts") renderParts();
  if (v === "settings") loadSettings();
  if (v === "search") { fillCarFilter(); setTimeout(() => $("q").focus(), 50); }
  if (v === "downloads") renderStatus();
}
for (const b of document.querySelectorAll(".nav-item")) b.addEventListener("click", () => {
  if (b.dataset.view === "jobs") jobsCar = "";        // from the menu: every car's jobs
  if (b.dataset.view === "history") { historyCar = ""; historyTab = "due"; }
  show(b.dataset.view);
});

// ---- modals and menus ---------------------------------------------------------------------------------

function openModal(id) { $(id).hidden = false; delete $(id).dataset.typed; }
document.addEventListener("input", (e) => {        // typed text that Esc shouldn't throw away without asking
  const m = e.target.closest(".modal");
  if (m && e.target.matches("textarea, input:not([type=checkbox], [type=radio], [type=search])")) m.dataset.typed = "1";
});
function closeModal(id) { $(id).hidden = true; }
document.addEventListener("click", (e) => {
  const c = e.target.closest("[data-close]");
  if (c) {
    const m = c.closest(".modal");
    if (m.id === "m-login") loginCancel();
    else m.hidden = true;
  }
  if (!e.target.closest("#menu") && !e.target.closest("[data-menu]")) $("menu").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    $("menu").hidden = true;
    for (const m of document.querySelectorAll(".modal")) {
      if (m.hidden || m.id === "m-login") continue;
      if (m.dataset.typed && !window.confirm("Close this without saving what you typed?")) continue;
      m.hidden = true;
    }
  }
});

function popupMenu(anchor, items) {
  const m = $("menu");
  m.replaceChildren();
  for (const it of items) {
    if (it === "-") { m.append(el("hr")); continue; }
    m.append(el("button", { text: it[0], onclick: () => { m.hidden = true; it[1](); } }));
  }
  const r = anchor.getBoundingClientRect();
  m.hidden = false;
  m.style.top = Math.min(r.bottom + 4, window.innerHeight - m.offsetHeight - 8) + "px";
  m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, window.innerWidth - m.offsetWidth - 8)) + "px";
}

function ask(title, label, value = "") {
  return new Promise((resolve) => {
    $("ask-title").textContent = title;
    $("ask-label").textContent = label;
    $("ask-input").value = value;
    openModal("m-ask");
    $("ask-input").focus();
    $("ask-input").select();
    const done = (v) => { closeModal("m-ask"); $("ask-ok").onclick = null; $("ask-input").onkeydown = null; resolve(v); };
    $("ask-ok").onclick = () => done($("ask-input").value.trim());
    $("ask-input").onkeydown = (e) => { if (e.key === "Enter") done($("ask-input").value.trim()); };
    $("m-ask").querySelector("[data-close]").onclick = () => resolve(null);
  });
}

// ---- My cars ------------------------------------------------------------------------------------------

async function loadCars() {
  try { cars = await call("cars"); } catch (e) { toast(e.message); return; }
  // kept for the next start, so the garage shows at once while the app checks the folders again
  try { localStorage.setItem("carsCache", JSON.stringify(cars.map((c) => (c.photo && c.photo.length > 300000 ? { ...c, photo: null } : c)))); }
  catch (e) { try { localStorage.setItem("carsCache", JSON.stringify(cars.map((c) => ({ ...c, photo: null })))); } catch (x) { /* full */ } }
  renderCars();
  tabs.forEach(drawTab);
  fillCarFilter();
  navCounts();
}

const SUV = /cruiser|4runner|rav4|highlander|sequoia|tundra|tacoma|fj|lx|gx|rx|nx|ux|venza|grand|bz4x|c-hr|xb|sienna/i;
const SHAPES = {
  sedan: { d: "M6 46 L8 34 Q10 28 20 27 L44 24 L60 12 Q64 10 70 10 L102 10 Q108 10 112 14 L124 25 Q140 27 143 33 L144 46 Z", wheels: [38, 114] },
  suv: { d: "M8 46 L10 28 Q12 22 20 21 L38 20 L50 8 Q52 6 56 6 L112 6 Q118 6 121 11 L130 22 Q142 24 144 30 L145 46 Z", wheels: [40, 114] },
  truck: { d: "M6 46 L7 30 Q8 25 15 24 L40 23 L50 9 Q52 7 56 7 L80 7 Q84 7 84 11 L84 26 L144 26 Q146 26 146 29 L146 46 Z", wheels: [32, 118] },
  van: { d: "M6 46 L7 22 Q9 9 24 7 L118 6 Q130 6 136 16 L144 30 Q146 34 146 38 L146 46 Z", wheels: [34, 118] },
  hatch: { d: "M8 46 L9 33 Q11 27 22 26 L44 23 L62 10 Q66 8 72 8 L112 8 Q118 8 122 14 L132 30 Q140 32 142 36 L142 46 Z", wheels: [38, 112] },
};
function carShape(c) {
  if (c.icon && SHAPES[c.icon]) return c.icon;
  const name = (c.model || c.name || "").toString();
  if (/tacoma|tundra|t100|pickup|truck|hilux/i.test(name)) return "truck";
  if (/sienna|previa|van/i.test(name)) return "van";
  if (/prius|matrix|yaris|corolla im|xb|ct ?200/i.test(name)) return "hatch";
  return SUV.test(name) ? "suv" : "sedan";
}
function carArt(c) {
  const name = (c.model || c.name || "").toString();
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360;
  const gray = c.hue === "gray";
  const chosen = c.hue !== "" && c.hue != null && !gray && !isNaN(+c.hue);
  if (chosen) h = +c.hue;
  const year = (c.name.match(/\b(19|20)\d\d\b/) || [c.year || ""])[0];
  const bg = gray ? "linear-gradient(135deg, #5d636b, #33383e)"
    : chosen ? `linear-gradient(135deg, hsl(${h} 45% 40%), hsl(${(h + 30) % 360} 50% 28%))` : "";
  const art = el("div", { class: "car-art" + (c.photo ? " photo" : "") + (bg ? " tinted" : ""), style: c.photo || !bg ? "" : "background: " + bg },
    el("div", { class: "car-year", text: year }));
  if (c.photo) { art.style.backgroundImage = "url(" + JSON.stringify(c.photo) + ")"; return art; }
  const shape = SHAPES[carShape(c)];
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 150 64");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("fill", "rgba(255,255,255,.88)");
  path.setAttribute("d", shape.d);
  svg.append(path);
  for (const cx of shape.wheels) {
    const w = document.createElementNS(ns, "circle");
    w.setAttribute("cx", cx); w.setAttribute("cy", 47); w.setAttribute("r", 9);
    w.setAttribute("fill", "rgba(0,0,0,.45)"); w.setAttribute("stroke", "rgba(255,255,255,.88)"); w.setAttribute("stroke-width", 3);
    svg.append(w);
  }
  art.append(svg);
  return art;
}

function carState(c) {
  const cur = status.current;
  const mine = (p) => same(p, c.id) || (c.manuals_path && same(p, c.manuals_path));      // or the manuals it shares
  if (cur && mine(cur.car)) return status.paused_for_login || status.login_needed ? "login" : "downloading";
  const q = status.queue || [];
  if (q.some(mine)) return status.paused_for_login ? "login" : status.paused ? "paused" : "queued";
  return c.status;
}

// ---- car details: photo, icon, owners ------------------------------------------------------------------

let editing = null;
function ownerRow(o = {}) {
  const f = (k, label, ph) => el("label", {}, label, el("input", { "data-k": k, value: o[k] || "", placeholder: ph || "" }));
  const row = el("div", { class: "owner-row" }, f("name", "Owner"), f("from", "From", "ie: 2016-03"), f("to", "To", "now"),
    f("mileage", "Miles then"),
    el("button", { class: "btn ghost small", title: "Remove this owner", text: "✕", onclick: () => row.remove() }));
  return row;
}
function drawEditArt() {
  const c = Object.assign({}, editing.car, { icon: $("cd-icon").value, hue: $("cd-hue").value, photo: editing.photo, name: $("cd-name").value || editing.car.name });
  $("cd-art").replaceChildren(carArt(c));
  $("cd-photo-remove").hidden = !editing.photo;
}
async function editCar(c) {
  let d;
  try { d = await call("car_details", c.id); } catch (e) { toast(e.message); return; }
  editing = { car: c, photo: d.photo_url };
  $("cd-name").value = c.name;
  for (const k of ["vin", "plate", "color", "engine", "mileage", "purchased", "notes"]) $("cd-" + k).value = d[k] || "";
  $("cd-icon").value = d.icon || "";
  $("cd-hue").value = d.hue || "";
  $("cd-owners").replaceChildren(...(d.owners || []).map(ownerRow));
  if (!(d.owners || []).length) $("cd-owners").append(ownerRow());
  drawEditArt();
  openModal("m-car");
}
$("cd-icon").addEventListener("change", drawEditArt);
$("cd-hue").addEventListener("change", drawEditArt);
$("cd-add-owner").addEventListener("click", () => $("cd-owners").append(ownerRow()));
$("cd-photo").addEventListener("click", async () => {
  try { const url = await call("choose_car_photo", editing.car.id); if (url) { editing.photo = url; drawEditArt(); loadCars(); } }
  catch (e) { toast(e.message, 6000); }
});
$("cd-photo-remove").addEventListener("click", async () => {
  await call("remove_car_photo", editing.car.id); editing.photo = null; drawEditArt(); loadCars();
});
$("cd-save").addEventListener("click", async () => {
  const values = { name: $("cd-name").value, icon: $("cd-icon").value, hue: $("cd-hue").value };
  for (const k of ["vin", "plate", "color", "engine", "mileage", "purchased", "notes"]) values[k] = $("cd-" + k).value;
  values.owners = [...$("cd-owners").querySelectorAll(".owner-row")].map((r) =>
    Object.fromEntries([...r.querySelectorAll("input")].map((i) => [i.dataset.k, i.value])));
  try { await call("save_car_details", editing.car.id, values); closeModal("m-car"); toast("Saved."); loadCars(); }
  catch (e) { toast(e.message, 6000); }
});

function removeCar(c) {
  $("rm-title").textContent = "Remove " + c.name + "?";
  const shared = (c.shared_with || []).length > 0;
  $("rm-text").textContent = shared ? "Its manuals stay for " + c.shared_with.join(" and ") + "."
    : c.combined
    ? "It's part of a shared site with other cars, so its files stay where they are. You can add it back with Import."
    : c.linked ? "It's in " + c.path + ". The folder stays where it is. You can add it back with Import."
    : "Its bookmarks, notes and jobs are kept.";
  $("rm-delete-wrap").hidden = shared || !c.in_library;
  $("rm-delete").checked = false;
  $("rm-delete-sub").textContent = c.size ? bytes(c.size) + " in " + c.path : c.path;
  $("rm-ok").onclick = async () => {
    try {
      await call("remove_car", c.id, !shared && c.in_library && $("rm-delete").checked);
      closeModal("m-remove");
      toast(c.name + " removed.");
      loadCars();
      refreshStatus();
    } catch (e) { toast(e.message, 6000); }
  };
  openModal("m-remove");
}

let manualsInWindow = false;
async function openCar(c, page) {
  const id = c.id || c;
  try {
    if (manualsInWindow) await call("open_page", id, page || "");
    else await openTab(id, page || "");
  } catch (e) { toast(e.message, 6000); }
}

// ---- manuals as tabs in this window ---------------------------------------------------------------------
// Each tab is the manual viewer (viewer.html, served by the car's own local server) in an iframe.  The viewer
// reaches the app's API through this window: it posts {rpc, name, args} and gets {rpc, result}.

const tabs = [];          // {id, name, frame, tab}
let activeTab = null;

async function openTab(id, page) {
  let t = tabs.find((x) => x.id === id);
  if (t) {
    if (page) t.frame.contentWindow.postMessage({ goTo: page }, "*");
  } else {
    const v = await call("viewer_url", id, page);
    const frame = el("iframe", { class: "mframe", src: v.url, title: v.name });
    const tab = el("div", { class: "mtab", role: "tab", tabindex: "0", title: v.name });
    t = { id, name: v.name, frame, tab };
    drawTab(t);
    tab.addEventListener("click", () => selectTab(id));
    tab.addEventListener("keydown", (e) => { if (e.target === tab && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); selectTab(id); } });
    tab.addEventListener("auxclick", (e) => { if (e.button === 1) closeTab(id); });
    tabs.push(t);
    $("mtabs").append(tab);
    $("mframes").append(frame);
  }
  selectTab(id);
}
function drawTab(t) {        // the car's photo or drawing, its name in the garage, and Close
  const c = cars.find((x) => x.id === t.id || x.gid === t.id);
  if (c) t.name = c.name;
  const art = carArt(c || { name: t.name });
  art.classList.add("mtab-art");
  t.tab.replaceChildren(art, el("span", { class: "mtab-name", text: t.name }),
    el("button", { class: "mtab-x", title: "Close", "aria-label": "Close " + t.name, text: "✕", onclick: (e) => { e.stopPropagation(); closeTab(t.id); } }));
}
$("mtabs").addEventListener("wheel", (e) => { if (e.deltaY) $("mtabs").scrollLeft += e.deltaY; }, { passive: true });
function selectTab(id) {
  activeTab = id;
  for (const t of tabs) {
    t.tab.classList.toggle("active", t.id === id);
    t.tab.setAttribute("aria-selected", t.id === id ? "true" : "false");
    t.frame.hidden = t.id !== id;
    if (t.id === id) t.tab.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  drawTabNav();
  if (view !== "manuals") show("manuals");
}
function closeTab(id) {
  const i = tabs.findIndex((x) => x.id === id);
  if (i < 0) return;
  const [t] = tabs.splice(i, 1);
  t.tab.remove(); t.frame.remove();
  if (activeTab === id) {
    const next = tabs[i] || tabs[i - 1];
    if (next) selectTab(next.id); else { activeTab = null; drawTabNav(); show("cars"); }
  } else drawTabNav();
}
function drawTabNav() {
  $("nav-manuals").hidden = !tabs.length;
  $("nav-manuals-n").textContent = tabs.length > 1 ? tabs.length : "";
}
$("mtab-window").addEventListener("click", async () => {
  const t = tabs.find((x) => x.id === activeTab);
  if (!t) return;
  // ask the viewer which page it is on, so the window opens there
  t.frame.contentWindow.postMessage({ where: 1 }, "*");
  const page = await new Promise((res) => { tabWhere = res; setTimeout(() => res(""), 600); });
  try { await call("open_page", t.id, page); closeTab(t.id); } catch (e) { toast(e.message); }
});
let tabWhere = null;
function openJobPage(id) { show("jobs"); openJob(id); }       // from a car's page in the manuals (also main.py show_job)
window.addEventListener("message", async (e) => {
  const t = tabs.find((x) => x.frame.contentWindow === e.source);
  if (!t || !e.data || typeof e.data !== "object") return;
  if ("here" in e.data) { if (tabWhere) { tabWhere(e.data.here || ""); tabWhere = null; } return; }
  if (typeof e.data.openJob === "string") { openJobPage(e.data.openJob); return; }
  if (e.data.title !== undefined) { t.tab.title = e.data.title; return; }
  if (!e.data.rpc || typeof e.data.name !== "string" || typeof api[e.data.name] !== "function") return;
  let r;
  try { r = await api[e.data.name](...(Array.isArray(e.data.args) ? e.data.args : [])); }
  catch (x) { r = { ok: false, error: String(x) }; }
  if (e.data.name === "pin" || e.data.name === "new_job") navCounts();
  e.source.postMessage({ rpc: e.data.rpc, result: r }, "*");
});
async function resumeCar(c) {
  try { await call("resume_car", c.id); toast(c.name + " will carry on downloading."); refreshStatus(); } catch (e) { toast(e.message); }
}
async function refreshCar(c) {
  try { await call("refresh_car", c.id); toast("Checking TIS for new pages for " + c.name + "."); refreshStatus(); } catch (e) { toast(e.message); }
}
async function fixCar(c) {
  try { await call("fix_car", c.id); toast("Trying the missing pages of " + c.name + " again."); refreshStatus(); } catch (e) { toast(e.message); }
}
async function makePdfs(c) {
  try { await call("make_pdfs", c.id); toast("Making PDFs for " + c.name + ". This takes a while; see Downloads."); refreshStatus(); }
  catch (e) { toast(e.message, 9000); }
}
async function renameCar(c) {
  const name = await ask("Rename", "Name for this car", c.name);
  if (name) { await call("rename_car", c.id, name); loadCars(); }
}
async function addSameCar(c) {
  const name = await ask("Add another " + ([c.year, c.model].filter(Boolean).join(" ") || c.name),
    "Name for the other car. It gets its own photo, mileage, jobs and notes" + (c.has_manuals ? ", and opens the same manuals." : "."), "");
  if (!name) return;
  try { await call("add_same_car", c.gid, name); toast(name + " added to your garage."); loadCars(); } catch (e) { toast(e.message, 6000); }
}
$("btn-add").addEventListener("click", () => openNewCar());
$("btn-empty-add").addEventListener("click", () => openNewCar());

// ---- status and Downloads ------------------------------------------------------------------------------

function progressOf(cur) {
  const steps = (cur.steps || []).length || 1;
  const within = cur.item_total ? cur.item_done / cur.item_total : 0;
  return Math.min(1, ((cur.step_index || 0) + within) / (steps + 0.3));
}

async function refreshStatus() {
  let s;
  try { s = await call("status"); } catch (e) { return; }
  status = s;
  if (s.logged_in !== null && s.logged_in !== loggedIn) loggedIn = s.logged_in;
  renderLogin();
  renderStatus();
  const key = JSON.stringify([s.queue, s.current && s.current.car, s.paused, s.paused_for_login,
    Object.values(s.results || {}).map((r) => r.time), Object.values(s.imports || {}).map((i) => i.done), s.pdf && s.pdf.done]);
  if (key !== lastKey) { lastKey = key; loadCars(); }
  else if (s.current && view === "cars") renderCars();
  if (s.login_needed && $("m-login").hidden) openLogin(s.login_needed);
}

function renderStatus() {
  const s = status;
  const cur = s.current;
  $("login-needed").hidden = !(s.login_needed || s.paused_for_login);
  const limit = (s.session_hours || 5) * 3600;
  const renew = s.session_age && s.session_age > limit - 1800 && (cur || (s.queue || []).length);
  $("renew-alert").hidden = !renew || !!s.login_needed;
  if (renew) $("renew-text").textContent = "It's " + duration(s.session_age) + " old. Renew it now so TIS doesn't stop the download later.";
  const waiting = (s.queue || []).length;
  $("dl-badge").hidden = !waiting;
  $("dl-badge").textContent = waiting;
  $("nav-progress").hidden = !cur;
  if (cur) {
    $("nav-bar").style.width = Math.round(progressOf(cur) * 100) + "%";
    $("nav-progress-text").textContent = cur.name;
  }
  $("current").hidden = !cur;
  $("idle").hidden = !!cur || s.paused || s.paused_for_login;
  $("paused-note").hidden = !(s.paused && !cur && waiting);
  $("btn-pause-all").textContent = s.paused ? "Resume all" : "Pause all";
  if (cur) {
    $("cur-name").textContent = cur.name;
    $("cur-step").textContent = cur.step_label + (cur.item_label ? " · " + cur.item_label : "");
    const bar = $("cur-bar").parentElement;
    if (cur.item_total) {
      bar.classList.remove("indeterminate");
      $("cur-bar").style.width = Math.round((cur.item_done / cur.item_total) * 100) + "%";
      $("cur-count").textContent = cur.item_done.toLocaleString() + " of " + cur.item_total.toLocaleString();
    } else {
      bar.classList.add("indeterminate");
      $("cur-bar").style.width = "";
      $("cur-count").textContent = "";
    }
    const left = (cur.steps || []).length - (cur.step_index || 0) - 1;
    $("cur-eta").textContent = cur.eta ? "about " + duration(cur.eta) + " left for this part" + (left > 0 ? ", then " + left + " more" : "") : "";
    $("cur-bytes").textContent = cur.bytes ? bytes(cur.bytes) + " so far" : "";
    $("cur-steps").replaceChildren(...(cur.steps || []).map((name, i) =>
      el("li", { class: i < cur.step_index ? "done" : i === cur.step_index ? "now" : "", text: name })));
  }
  const q = (s.queue || []).filter((p) => !(cur && same(p, cur.car)));
  $("queue-head").hidden = q.length === 0;
  $("queue").replaceChildren(...q.map((p, i) => {
    const c = cars.find((x) => same(x.id, p));
    return el("li", {}, el("span", { text: c ? c.name : p }),
      i > 0 ? el("button", { class: "btn ghost small", title: "Move up", text: "↑", onclick: () => call("move_up", p).then(refreshStatus) }) : null,
      el("button", { class: "btn ghost small", title: "Take it out of the queue (it keeps what's downloaded)", text: "Pause", onclick: () => call("hold", p).then(refreshStatus) }));
  }));
  const tasks = [];
  for (const i of Object.values(s.imports || {})) {
    if (i.done && !i.error) continue;
    tasks.push(taskCard("Importing " + i.name, i.error, i.total ? i.files / i.total : null,
      i.total ? i.files.toLocaleString() + " of " + i.total.toLocaleString() + " files" : "Counting files…"));
  }
  if (s.pdf && !s.pdf.done) tasks.push(taskCard("PDFs for " + s.pdf.name, null, s.pdf.item_total ? s.pdf.item_done / s.pdf.item_total : null, s.pdf.item_label || ""));
  for (const ix of Object.values(s.indexing || {}))
    tasks.push(taskCard("Building search for " + ix.name, null, ix.total ? ix.done / ix.total : null, ix.done.toLocaleString() + " of " + ix.total.toLocaleString() + " pages"));
  $("tasks").replaceChildren(...tasks);
  const log = $("log");
  if ($("activity").open) {
    const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
    log.textContent = (s.log || []).join("\n");
    if (atBottom) log.scrollTop = log.scrollHeight;
  }
}

function taskCard(title, error, frac, text) {
  return el("div", { class: "panel job" }, el("div", { class: "job-name", text: title }),
    error ? el("p", { class: "error", text: error })
      : el("div", { class: "bar" + (frac === null ? " indeterminate" : ""), style: "margin-top:8px" }, el("div", { style: frac === null ? "" : "width:" + Math.round(frac * 100) + "%" })),
    el("div", { class: "job-meta" }, el("span", { text })));
}

$("btn-hold").addEventListener("click", async () => {
  if (!status.current) return;
  await call("hold", status.current.car);
  toast("Paused. It carries on from the same page when you click Resume.");
  refreshStatus();
});
$("btn-pause-all").addEventListener("click", async () => { await call(status.paused ? "resume" : "pause"); refreshStatus(); });
$("btn-resume-all").addEventListener("click", async () => { await call("resume"); refreshStatus(); });
$("btn-login-needed").addEventListener("click", () => openLogin(status.login_needed || "Log in to carry on downloading."));
$("btn-renew").addEventListener("click", () => openLogin("Renewing replaces your TIS login with a fresh one. The download carries on by itself."));

// ---- login --------------------------------------------------------------------------------------------

function loginStep(step) { for (const s of document.querySelectorAll(".login-step")) s.hidden = s.dataset.step !== step; }
function loginError(text) { $("login-error").textContent = text || ""; $("login-error").hidden = !text; }

async function openLogin(reason) {
  if (!$("m-login").hidden) return;
  loginError("");
  $("login-reason").textContent = reason || "";
  $("login-reason").hidden = !reason;
  $("login-guard").hidden = true;
  $("login-guard-ok").checked = false;
  loginStep("creds");
  openModal("m-login");
  try {
    const d = await call("login_defaults");
    $("login-user").value = d.username || "";
    $("login-pass").value = "";
    $("login-pass").placeholder = d.has_password ? "Saved — leave empty to use it" : "";
    $("login-remember").checked = d.remember !== false;
    if (d.other_sessions && d.other_sessions.length) {
      $("login-guard-list").textContent = d.other_sessions.join(", ");
      $("login-guard").hidden = false;
    }
    (d.username ? (d.has_password ? $("login-go") : $("login-pass")) : $("login-user")).focus();
  } catch (e) { /* ignore */ }
}

async function loginCancel() {
  closeModal("m-login");
  try { await call("login_cancel"); } catch (e) { /* ignore */ }
  refreshStatus();
}

async function busy(text, fn, back) {
  loginError("");
  $("login-busy-text").textContent = text;
  loginStep("busy");
  try { return await fn(); } catch (e) { loginStep(back); loginError(e.message); return null; }
}

$("login-go").addEventListener("click", async () => {
  if (!$("login-guard").hidden && !$("login-guard-ok").checked)
    return loginError("Ubuntu is still downloading. Wait for it to finish, or tick \"Log in here anyway\".");
  const r = await busy("Checking your username and password…",
    () => call("login_start", $("login-user").value, $("login-pass").value, $("login-remember").checked), "creds");
  if (!r) return;
  if (r.done) return loginDone();
  $("login-choices").replaceChildren(...r.choices.map((c, i) => el("label", {},
    el("input", { type: "radio", name: "mfa", value: String(i), checked: i === r.default }), el("span", { text: c }))));
  if (!r.choices.length) return showCode();
  loginStep("choose");
});
$("login-pass").addEventListener("keydown", (e) => { if (e.key === "Enter") $("login-go").click(); });
$("login-send").addEventListener("click", async () => {
  const pick = document.querySelector("input[name=mfa]:checked");
  const ok = await busy("Asking TIS to send the code…", () => call("login_choose", pick ? pick.value : 0), "choose");
  if (ok) showCode();
});
function showCode() { loginStep("code"); $("login-code").value = ""; $("login-code").focus(); }
$("login-code").addEventListener("keydown", (e) => { if (e.key === "Enter") $("login-finish").click(); });
$("login-finish").addEventListener("click", async () => {
  const code = $("login-code").value.trim();
  if (!code) return loginError("Type the code first.");
  const ok = await busy("Logging in…", () => call("login_finish", code), "code");
  if (ok) loginDone();
});
$("login-restart").addEventListener("click", () => { loginError(""); loginStep("creds"); });

function loginDone() {
  closeModal("m-login");
  loggedIn = true;
  renderLogin();
  toast("Logged in to TIS.");
  refreshStatus();
}

function renderLogin() {
  const chip = $("login-chip");
  const age = status.session_age;
  const limit = (status.session_hours || 5) * 3600;
  let cls = "off", text = "Not logged in to TIS";
  if (loggedIn === null) { cls = ""; text = "Checking TIS login…"; }
  else if (loggedIn) {
    cls = age && age > limit - 1800 ? "old" : "on";
    text = "TIS: logged in" + (age >= 90 ? " " + duration(age) + " ago" : "");
  }
  chip.className = "session " + cls;
  $("login-text").textContent = text;
}
$("login-chip").addEventListener("click", () => openLogin(loggedIn ? "Log in again. TIS allows one login at a time, so this replaces the current one." : ""));

// ---- add car -------------------------------------------------------------------------------------------

let found = null;
function addLoading(text) { $("add-loading").hidden = !text; $("add-loading-text").textContent = text || ""; }
function addError(text) { $("add-error").hidden = !text; $("add-error").textContent = text || ""; }
function fillSelect(sel, items, prompt) {
  sel.replaceChildren(el("option", { value: "", text: prompt }), ...items.map((v) => el("option", { value: v, text: v })));
  sel.disabled = !items.length;
}
let addGid = null;
function openAdd(gid) {
  addGid = typeof gid === "string" ? gid : null;
  found = null;
  $("add-results").hidden = true;
  $("add-go").disabled = true;
  addError("");
  openModal("m-add");
}
$("add-make").addEventListener("change", async () => {
  const make = $("add-make").value;
  fillSelect($("add-model"), [], "Loading…");
  fillSelect($("add-year"), [], "Choose the model first");
  $("add-results").hidden = true; $("add-go").disabled = true; addError("");
  if (!make) return;
  addLoading("Getting " + make.toLowerCase() + " models from TIS (you may be asked to log in)…");
  try { fillSelect($("add-model"), await call("models", make), "Choose…"); }
  catch (e) { addError(e.message); fillSelect($("add-model"), [], "Choose the make first"); }
  addLoading("");
});
$("add-model").addEventListener("change", async () => {
  const make = $("add-make").value, model = $("add-model").value;
  fillSelect($("add-year"), [], "Loading…");
  $("add-results").hidden = true; $("add-go").disabled = true; addError("");
  if (!model) return;
  addLoading("Getting model years…");
  try { fillSelect($("add-year"), await call("years", make, model), "Choose…"); } catch (e) { addError(e.message); }
  addLoading("");
});
$("add-year").addEventListener("change", async () => {
  const make = $("add-make").value, model = $("add-model").value, year = $("add-year").value;
  $("add-results").hidden = true; $("add-go").disabled = true; addError("");
  if (!year) return;
  addLoading("Finding the manuals for the " + year + " " + model + "…");
  try { found = await call("find_manuals", make, model, year); } catch (e) { addError(e.message); addLoading(""); return; }
  addLoading("");
  if (!found.sections.length && !found.docs.length) { addError("TIS has no manuals for that car."); return; }
  $("add-sections").replaceChildren(...found.sections.map((s) => el("label", { class: "check" },
    el("input", { type: "checkbox", "data-key": s.key, "data-code": s.code, checked: true }),
    el("span", {}, document.createTextNode(s.title + " "), el("span", { class: "sub", text: s.pub })))));
  $("add-docs-wrap").hidden = !found.docs.length;
  $("add-docs").replaceChildren(...found.docs.map((d) => el("label", { class: "check" },
    el("input", { type: "checkbox", "data-doc": d, checked: true }), el("span", { text: d }))));
  const existing = cars.find((c) => same(c.name, found.name));
  $("add-name").value = found.name + (existing ? " (2)" : "");
  $("add-results").hidden = false;
  $("add-go").disabled = false;
});
$("add-go").addEventListener("click", async () => {
  const sections = {};
  for (const i of document.querySelectorAll("#add-sections input:checked")) sections[i.dataset.key] = i.dataset.code;
  const docs = [...document.querySelectorAll("#add-docs input:checked")].map((i) => i.dataset.doc);
  if (!Object.keys(sections).length && !docs.length) return addError("Tick at least one manual.");
  const extras = { ref: $("x-ref").checked, sb: $("x-sb").checked, frm: $("x-frm").checked };
  $("add-go").disabled = true;
  try {
    await call("add_car", $("add-name").value.trim() || found.name, $("add-make").value, $("add-model").value,
      $("add-year").value, sections, docs, extras, addGid);
    closeModal("m-add");
    toast("Added to the download queue.");
    refreshStatus();
  } catch (e) { addError(e.message); $("add-go").disabled = false; }
});

// ---- import --------------------------------------------------------------------------------------------

async function checkImports() {
  let list = [];
  try { list = await call("find_imports"); } catch (e) { return []; }
  $("import-banner").hidden = importsDismissed || !list.length;
  const n = list.reduce((t, it) => t + (it.count || 1), 0);
  $("import-count").textContent = n === 1 ? "1 car" : n + " cars";
  $("import-text").textContent = "you downloaded before can be added to My cars without downloading them again.";
  return list;
}
let importGid = null;
async function openImport(gid) {
  importGid = typeof gid === "string" ? gid : null;
  openModal("m-import");
  const list = await checkImports();
  $("import-none").hidden = list.length > 0;
  $("import-list").replaceChildren(...(list.length ? [el("h4", { text: "Found on this PC" })] : []), ...list.map((it) => {
    const note = it.combined
      ? "These cars share one website. Each one shows up as its own car, read where it is (nothing is copied)."
      : it.wsl
      ? (it.finished ? "From Ubuntu (WSL). It gets copied into your library folder."
                     : "From Ubuntu (WSL), not finished yet. Import it once Ubuntu's download has stopped, then click Resume here to finish it.")
      : "On " + it.path.slice(0, 2) + ". Use it where it is, or copy it into your library folder.";
    const buttons = el("div", {});
    if (it.combined) buttons.append(el("button", { class: "btn primary", text: "Add these cars", onclick: (e) => doImport(it, false, e.target) }));
    else if (!it.wsl) buttons.append(el("button", { class: "btn", text: "Use where it is", onclick: (e) => doImport(it, false, e.target) }), document.createTextNode(" "));
    if (!it.combined) buttons.append(el("button", { class: "btn primary", text: "Copy into library", onclick: (e) => doImport(it, true, e.target) }));
    return el("div", { class: "import-item" },
      el("div", { class: "row" }, el("div", {}, el("b", { text: it.name }), el("div", { class: "muted small", text: it.path })), buttons),
      el("div", { class: "muted small", text: note }));
  }));
}
async function doImport(it, copy, btn) {
  btn.disabled = true;
  try {
    await call("import_car", it.path, copy, importGid);
    toast(copy ? "Copying " + it.name + " into your library…" : it.name + " added.");
    btn.closest(".import-item").remove();
    refreshStatus();
    loadCars();
    checkImports();
  } catch (e) { toast(e.message); btn.disabled = false; }
}
$("btn-import-open").addEventListener("click", () => openImport());
$("btn-import-more").addEventListener("click", () => openImport());
$("btn-empty-import").addEventListener("click", () => openImport());
$("btn-import-dismiss").addEventListener("click", () => { importsDismissed = true; $("import-banner").hidden = true; });
$("btn-add-folder").addEventListener("click", async () => {
  try {
    const r = await call("add_folder");
    if (!r) return;
    await call("import_car", r.path, false, importGid);
    toast(r.name + " added.");
    closeModal("m-import");
    loadCars();
  } catch (e) { toast(e.message, 6000); }
});

// ---- search --------------------------------------------------------------------------------------------

let qKind = "";
let qSystem = "";
let qOffset = 0;
let qTimer = null;

function fillCarFilter() {
  const sel = $("q-car"), keep = sel.value;
  sel.replaceChildren(el("option", { value: "", text: "All cars" }), ...cars.map((c) => el("option", { value: c.id, text: c.name })));
  sel.value = keep;
}

function hitRow(r, extra) {
  return el("button", { class: "hit", onclick: () => openCar(r.car, r.page) },
    el("div", { class: "hit-row" }, el("div", { class: "hit-title", text: r.title }), extra || el("span", { class: "tag", text: r.kind || "" })),
    el("div", { class: "hit-where", text: [r.car_name, r.manual, r.section].filter(Boolean).join(" › ") + (r.system ? "  ·  " + r.system : "") }),
    r.snippet ? el("div", { class: "hit-snippet" }, snippet(r.snippet)) : null);
}

async function runSearch(more) {
  const q = $("q").value.trim();
  if (!more) qOffset = 0;
  if (!q) { $("q-results").replaceChildren(); $("q-kinds").replaceChildren(); $("q-systems").replaceChildren(); $("q-hints").replaceChildren();
            $("q-status").textContent = ""; $("q-more").hidden = true; renderMine(null); return; }
  let r;
  try { r = await call("search", q, $("q-car").value, qKind, qOffset, qSystem); } catch (e) { $("q-status").textContent = e.message; return; }
  if (!more) {
    const systems = Object.entries(r.systems || {}).sort((a, b) => b[1] - a[1]);
    if (qSystem && !(qSystem in (r.systems || {}))) systems.unshift([qSystem, 0]);
    $("q-systems").replaceChildren(...(systems.length > 1 || qSystem ? [el("span", { class: "chips-label", text: "System" }),
      el("button", { class: "chip" + (qSystem ? "" : " active"), text: "All", onclick: () => { qSystem = ""; runSearch(); } }),
      ...systems.map(([k, n]) => el("button", { class: "chip" + (qSystem === k ? " active" : ""), text: k + " · " + n.toLocaleString(),
        onclick: () => { qSystem = qSystem === k ? "" : k; runSearch(); } }))] : []));
    const hints = [];
    if (r.suggest) hints.push(el("div", { class: "hint" }, document.createTextNode("Did you mean "),
      el("button", { class: "linkish strong", text: r.suggest, onclick: () => { $("q").value = r.suggest; runSearch(); } }), document.createTextNode("?")));
    if ((r.synonyms || []).length) hints.push(el("div", { class: "hint muted small", text: "Also searching: " +
      r.synonyms.map((s) => s.term + " → " + s.also.join(", ")).join("; ") + ". Put words in \"quotes\" to search only them." }));
    $("q-hints").replaceChildren(...hints);
  }
  const kinds = Object.entries(r.facets || {}).sort((a, b) => b[1] - a[1]);
  $("q-kinds").replaceChildren(el("button", { class: "chip" + (qKind ? "" : " active"), text: "Everything", onclick: () => { qKind = ""; runSearch(); } }),
    ...kinds.map(([k, n]) => el("button", { class: "chip" + (qKind === k ? " active" : ""), text: k + " · " + n.toLocaleString(), onclick: () => { qKind = qKind === k ? "" : k; runSearch(); } })));
  if (!more) renderMine(r);
  $("q-status").textContent = (r.dtc ? "Trouble code " + r.dtc + ": exact matches first. " : "") + (r.total ? r.total.toLocaleString() + " manual pages" + (r.indexing ? " (still building the search for some cars)" : "")
    : "No manual pages found." + (r.indexing ? " The search for some cars is still being built." : ""));
  const rows = r.results.map((x) => hitRow(x));
  if (!more && r.dtc && r.results[0] && r.results[0].title.toUpperCase().includes(r.dtc)) rows[0].classList.add("top-hit");
  if (more) $("q-results").append(...rows); else $("q-results").replaceChildren(...rows);
  qOffset += r.results.length;
  $("q-more").hidden = qOffset >= r.total;
}
$("q").addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(() => runSearch(), 250); });
$("q-car").addEventListener("change", () => runSearch());
$("q-more").addEventListener("click", () => runSearch(true));
for (const b of document.querySelectorAll("#q-quick .chip")) b.addEventListener("click", () => {
  const w = b.dataset.q;
  const cur = $("q").value.trim();
  $("q").value = cur.toLowerCase().includes(w.toLowerCase()) ? cur : (cur + " " + w).trim();
  runSearch();
});

// ---- bookmarks ----------------------------------------------------------------------------------------

let savedTab = "favorites";
for (const t of document.querySelectorAll("#view-saved .tab")) t.addEventListener("click", () => {
  savedTab = t.dataset.tab;
  for (const x of document.querySelectorAll("#view-saved .tab")) x.classList.toggle("active", x === t);
  renderSaved();
});
async function renderSaved() {
  const d = await call("saved");
  const list = d[savedTab] || [];
  const box = $("saved-list");
  if (!list.length) {
    box.replaceChildren(el("div", { class: "empty small-empty", text: { favorites: "Click Bookmark on a page in the manual viewer and it shows up here.",
      notes: "Pages you add a note or photo to show up here." }[savedTab] }));
    return;
  }
  box.replaceChildren(...list.map((r) => {
    const row = hitRow({ ...r, snippet: null, section: "" },
      savedTab === "favorites" ? el("span", { class: "btn ghost small", role: "button", title: "Remove", text: "✕", onclick: async (e) => {
        e.stopPropagation(); await call("remove_saved", savedTab, r.car, r.page); renderSaved(); } }) : null);
    if (savedTab === "notes" && r.text) row.append(el("div", { class: "hit-snippet", text: r.text.slice(0, 300) }));
    if (savedTab === "notes" && r.photos && r.photos.length) row.append(el("div", { class: "muted small", text: r.photos.length + " photo" + (r.photos.length > 1 ? "s" : "") }));
    return row;
  }));
}

// ---- settings ------------------------------------------------------------------------------------------

async function loadSettings() {
  const s = await call("settings");
  $("s-lib").value = s.library_dir;
  $("s-wait").value = s.wait;
  $("s-hours").value = s.session_hours;
  $("s-tray").checked = s.close_to_tray;
  $("s-mwin").checked = !!s.manuals_in_window;
  manualsInWindow = !!s.manuals_in_window;
  $("s-parts-url").value = s.parts_lookup_url || "";
  partsUrlError("");
  loadDataInfo();
  loadUpdateInfo();
  $("s-user").textContent = s.username ? "TIS user: " + s.username : "No TIS user saved yet.";
  $("s-pdf").textContent = s.wkhtmltopdf ? "PDFs are made with wkhtmltopdf (" + s.wkhtmltopdf + ")."
    : "To make PDFs of whole manuals, install the free wkhtmltopdf (Windows 64-bit installer from wkhtmltopdf.org). Printing or saving single pages works without it.";
  markTheme(s.theme);
}
function showTextSize(size) {
  applyTextSize(size);
  try { localStorage.setItem("textSize", size || "normal"); } catch (e) { /* full */ }       // for the next start's first moment
  for (const b of document.querySelectorAll("[data-text-size]")) b.classList.toggle("active", b.dataset.textSize === (size || "normal"));
  for (const t of tabs) t.frame.contentWindow.postMessage({ textSize: size }, "*");
}
applyTextSize(localStorage.getItem("textSize"));
for (const b of document.querySelectorAll("[data-text-size]")) b.addEventListener("click", () => {
  showTextSize(b.dataset.textSize);
  saveSetting({ text_size: b.dataset.textSize }, "Text size saved.");
});
function markTheme(t) { for (const b of document.querySelectorAll("[data-theme-choice]")) b.classList.toggle("active", b.dataset.themeChoice === t); }
for (const b of document.querySelectorAll("[data-theme-choice]")) b.addEventListener("click", async () => {
  applyTheme(b.dataset.themeChoice);
  markTheme(b.dataset.themeChoice);
  await call("save_settings", { theme: b.dataset.themeChoice });
});
function partsUrlError(text) {
  $("s-parts-url-error").textContent = text;
  $("s-parts-url-error").hidden = !text;
  $("s-parts-url").setAttribute("aria-invalid", text ? "true" : "false");
}
async function saveSetting(patch, note) {
  try { await call("save_settings", patch); }
  catch (e) {
    if ("parts_lookup_url" in patch) { partsUrlError(e.message); return false; }    // what was typed stays, to fix
    toast(e.message); loadSettings(); return false;
  }
  if ("manuals_in_window" in patch) manualsInWindow = patch.manuals_in_window;
  if ("parts_lookup_url" in patch) { partsUrlError(""); if (!patch.parts_lookup_url) loadSettings(); }
  toast(note || "Saved.");
  return true;
}
$("s-lib-change").addEventListener("click", async () => {
  const p = await call("choose_folder");
  if (p && p !== $("s-lib").value) { $("s-lib").value = p; if (await saveSetting({ library_dir: p }, "Library folder changed.")) loadCars(); }
});
$("s-forget").addEventListener("click", async () => { await call("save_settings", { forget_password: true }); toast("Saved password removed."); });
for (const inp of document.querySelectorAll("#view-settings [data-setting]")) inp.addEventListener("change", () => {
  const v = inp.type === "checkbox" ? inp.checked : inp.value.trim();
  saveSetting({ [inp.dataset.setting]: v }).then((ok) => { if (ok && inp.type === "number") loadSettings(); });
});
$("s-quit").addEventListener("click", () => call("quit"));

// ---- start ---------------------------------------------------------------------------------------------

// the garage as it was last time, until the real list comes in
document.addEventListener("DOMContentLoaded", () => {
  if (cars.length) return;
  try {
    const cached = JSON.parse(localStorage.getItem("carsCache") || "null");
    if (Array.isArray(cached) && cached.length) { cars = cached; renderCars(); }
  } catch (e) { /* ignore */ }
});

whenApi(async () => {
  const carsNow = loadCars();
  try { const s = await call("settings"); manualsInWindow = !!s.manuals_in_window; applyTheme(s.theme); showTextSize(s.text_size); } catch (e) { applyTheme("system"); }
  showDataIssues();
  renderLogin();
  await carsNow;
  await refreshStatus();
  checkImports();
  setInterval(refreshStatus, 1000);
  setInterval(checkImports, 300000);
  window.addEventListener("focus", () => { if (view === "saved") renderSaved(); if (view === "recent") renderRecent(); });
});
