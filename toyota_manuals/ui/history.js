"use strict";
// Service history: what was done to each car, newest first.  Finished jobs are in it by themselves; Log a service
// adds work done by a shop, or from before the app.

let historyCar = "";          // garage id, or "" for every car
let history_ = [];
let svId = null, svShops = [];

function openHistory(c) { historyCar = c.gid; $("hs-filter").value = ""; show("history"); }

async function renderHistory() {
  if (historyCar && cars.length && !cars.some((c) => c.gid === historyCar)) historyCar = "";
  try { history_ = await call("history", historyCar || null); } catch (e) { toast(e.message); return; }
  svShops = [...new Set([...history_.map((x) => x.shop).filter(Boolean), ...svShops])].sort();
  drawHistory();
}
const usd = (n) => "$" + n.toLocaleString(undefined, n % 1 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : {});

function drawHistory() {
  $("hs-cars").replaceChildren(...[["", "All cars"], ...cars.map((c) => [c.gid, c.name])].map(([id, name]) =>
    el("button", { class: "chip" + (historyCar === id ? " active" : ""), text: name, onclick: () => { historyCar = id; renderHistory(); } })));
  const c = cars.find((x) => x.gid === historyCar);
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
      x.notes ? el("div", { class: "muted small hs-notes", text: x.notes }) : null),
    el("div", { class: "hs-cost", text: x.cost ? usd(x.cost) : "" }));
}
async function updateMileage(c) {
  const v = await ask("Update mileage", "Current mileage of " + c.name, c.mileage || "");
  if (!v) return;
  if (!/\d/.test(v)) { toast("Type the mileage as a number."); return; }
  try { await call("save_car_details", c.gid, { mileage: v.replace(/[^0-9]/g, "") }); await loadCars(); drawHistory(); } catch (e) { toast(e.message); }
}

// ---- log a service, or change one ----
async function logService(id) {
  let s = { gid: historyCar, date: today(), photo_urls: [] };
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
  openModal("m-service");
  if (!id) $("sv-name").focus();
}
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
      mileage: $("sv-miles").value, cost: $("sv-cost").value, parts: $("sv-parts").value, notes: $("sv-notes").value }, svId);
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
