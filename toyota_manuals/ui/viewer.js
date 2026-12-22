"use strict";
// The manual viewer: a toolbar around the car's own manual website (tis-clone's pages, in an iframe from the
// same local server, so the toolbar can see which page is open and restyle it).

const params = new URLSearchParams(location.search);
const CAR = params.get("car") || "";
let carName = params.get("name") || "";
const HOME = params.get("home") || "/";
let current = { page: "", title: "", manual: "" };
let fontScale = parseFloat(localStorage.getItem("tm-scale") || "1");
let shop = localStorage.getItem("tm-shop") === "1";
const frame = $("frame");

// ---- finding our way around the manual's frames -----------------------------------------------------

function docs(win, out = []) {
  try {
    const d = win.document;
    if (!d) return out;
    out.push(d);
    for (let i = 0; i < win.frames.length; i++) docs(win.frames[i], out);
  } catch (e) { /* a frame from somewhere else */ }
  return out;
}

function findFrame(win, name) {
  try {
    for (let i = 0; i < win.frames.length; i++) {
      const f = win.frames[i];
      if (f.name === name) return f;
      const inner = findFrame(f, name);
      if (inner) return inner;
    }
  } catch (e) { /* ignore */ }
  return null;
}

function pageNow() {
  const top = frame.contentWindow;
  const mf = findFrame(top, "manual_frame");
  let win = top;
  try {
    if (mf && mf.location.pathname && !mf.location.pathname.endsWith("/main.html")) win = mf;
  } catch (e) { /* ignore */ }
  let path = "", title = "";
  try { path = win.location.pathname + win.location.hash; title = win.document.title || ""; } catch (e) { return null; }
  let manual = "";
  const nav = findFrame(top, "navigationFrame");
  try { manual = nav ? nav.document.title : ""; } catch (e) { /* ignore */ }
  if (!title) {
    try {
      const h = win.document.querySelector("h1, h2, .title, title");
      title = h ? h.textContent.trim() : "";
    } catch (e) { /* ignore */ }
  }
  return { page: path, title: title.replace(/\s+/g, " ").trim(), manual: manual.replace(/\s+/g, " ").trim(), win };
}

function manualIndexFor(page) {
  const m = page.match(/^\/t3Portal\/document\/([^/]+)\/([^/]+)\//);
  return m ? "/t3Portal/external/en/" + m[1] + "/" + m[2] + "/index.html" : null;
}

async function exists(url) {
  try { const r = await fetch(url, { method: "HEAD" }); return r.ok; } catch (e) { return false; }
}

// Open a page: inside its manual (menu on the left) when there is one, else on its own
async function goTo(page) {
  if (!page) { frame.src = HOME; return; }
  const idx = manualIndexFor(page);
  const mf = findFrame(frame.contentWindow, "manual_frame");
  let here = "";
  try { here = frame.contentWindow.location.pathname; } catch (e) { /* ignore */ }
  if (idx && mf && here === idx) { mf.location.href = page; return; }
  if (idx && await exists(idx)) {
    frame.addEventListener("load", function once() {
      frame.removeEventListener("load", once);
      const f = findFrame(frame.contentWindow, "manual_frame");
      if (f) f.location.href = page;
    });
    frame.src = idx;
  } else {
    frame.src = page;
  }
}

// ---- restyling the manual pages ---------------------------------------------------------------------

const SHOP_CSS = "html { filter: invert(.9) hue-rotate(180deg); background: #fff; } img, svg, embed, object, video, canvas { filter: invert(1) hue-rotate(180deg); }";

function decorate() {
  for (const d of docs(frame.contentWindow)) {
    if (!d.documentElement) continue;
    let st = d.getElementById("tm-style");
    if (!st) {
      st = d.createElement("style");
      st.id = "tm-style";
      (d.head || d.documentElement).appendChild(st);
    }
    const isFrameset = d.body && d.body.tagName === "FRAMESET";
    const css = (shop && !isFrameset ? SHOP_CSS : "") + (fontScale !== 1 && !isFrameset ? " body { zoom: " + fontScale + "; }" : "");
    if (st.textContent !== css) st.textContent = css;
    if (!d.tmHooked) {
      d.tmHooked = true;
      // Links meant for the whole browser window (target=_top, ie: the wiring viewer's "< Home") stay in the viewer
      d.addEventListener("click", (e) => {
        const a = e.target.closest && e.target.closest("a[target=_top], a[target=_blank]");
        if (!a || !a.href) return;
        const u = new URL(a.href, d.baseURI);
        if (u.origin !== location.origin) return;
        e.preventDefault();
        if (u.pathname.toLowerCase().endsWith(".pdf") && a.target === "_blank") { frame.src = u.pathname; return; }
        frame.src = u.pathname + u.search + u.hash;
      }, true);
      d.addEventListener("keydown", keys);
    }
  }
}

function applyView() {
  document.body.classList.toggle("shop", shop);
  $("v-shop").classList.toggle("on", shop);
  localStorage.setItem("tm-shop", shop ? "1" : "0");
  localStorage.setItem("tm-scale", String(fontScale));
  decorate();
}

// ---- the toolbar ------------------------------------------------------------------------------------

async function track() {
  decorate();
  const now = pageNow();
  if (!now || now.page === current.page && now.title === current.title) return;
  const pageChanged = now.page.split("#")[0] !== current.page.split("#")[0];
  current = now;
  document.title = (now.title || "Manual") + " — " + carName;
  if (inTab) window.parent.postMessage({ title: document.title }, "*");
  $("v-title").textContent = now.title || (now.page === "/" || now.page === "/index.html" ? "All manuals" : now.page);
  $("v-manual").textContent = [carName, now.manual].filter(Boolean).join(" › ");
  if (!pageChanged) return;
  const real = /^\/t3Portal\/(document|external)\//.test(now.page) && !/\/index\.html$|\/toc\.html$|\/main\.html$/.test(now.page);
  try {
    const info = await call("viewer_info", CAR, now.page);
    carName = info.car_name || carName;
    $("v-fav").innerHTML = info.favorite ? "&#9733;" : "&#9734;";
    $("v-fav").classList.toggle("on", info.favorite);
    showNote(info.note);
    if (real) call("visit", CAR, now.page, now.title, now.manual);
  } catch (e) { /* ignore */ }
}

function showNote(n) {
  n = n || { text: "", photos: [] };
  if (document.activeElement !== $("v-note")) $("v-note").value = n.text || "";
  $("v-note-dot").hidden = !(n.text || (n.photos || []).length);
  $("v-photos").replaceChildren(...(n.photos || []).map((p) => el("div", { class: "photo" },
    el("img", { src: "/__photos/" + encodeURIComponent(p), alt: "", onclick: () => lightbox("/__photos/" + encodeURIComponent(p)) }),
    el("button", { title: "Remove", text: "✕", onclick: async () => { showNote(await call("remove_photo", CAR, current.page, p)); } }))));
}

function lightbox(src) {
  const lb = el("div", { id: "lightbox", onclick: () => lb.remove() }, el("img", { src }));
  document.body.append(lb);
}

$("v-back").addEventListener("click", () => { try { frame.contentWindow.history.back(); } catch (e) { /* ignore */ } });
$("v-fwd").addEventListener("click", () => { try { frame.contentWindow.history.forward(); } catch (e) { /* ignore */ } });
$("v-home").addEventListener("click", () => { frame.src = HOME; });
$("v-fav").addEventListener("click", async () => {
  const on = await call("toggle_favorite", CAR, current.page, current.title, current.manual);
  $("v-fav").innerHTML = on ? "&#9733;" : "&#9734;";
  $("v-fav").classList.toggle("on", on);
  toast(on ? "Added to favorites." : "Removed from favorites.");
});
$("v-pin").addEventListener("click", async (e) => {
  const r = e.currentTarget.getBoundingClientRect();     // before any await: currentTarget is gone after it
  const m = $("menu");
  if (!m.hidden) { m.hidden = true; return; }
  let jobs = [];
  try { jobs = (await call("jobs")).filter((j) => j.status !== "done"); } catch (x) { toast(x.message); return; }
  const mine = jobs.filter((j) => j.car === CAR || (carName && j.car_name === carName));
  const others = jobs.filter((j) => !mine.includes(j));
  const row = (j) => el("button", { text: j.name + (j.car_name && !mine.includes(j) ? " · " + j.car_name : "") + "  (" + (j.pages || []).length + " pages)",
                                    onclick: () => pin(j.id, j.name) });
  const input = el("input", { class: "menu-input", placeholder: "New job, e.g. Front brakes", "aria-label": "New job name" });
  const make = async () => {
    const name = input.value.trim();
    if (!name) { input.focus(); return; }
    try { const j = await call("new_job", name, CAR); pin(j.id, j.name); } catch (x) { toast(x.message); }
  };
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") make(); if (ev.key === "Escape") m.hidden = true; });
  m.replaceChildren(el("div", { class: "muted small", style: "padding:4px 10px", text: jobs.length ? "Pin this page to:" : "No open jobs yet. Start one:" }),
    ...mine.map(row), ...(mine.length && others.length ? [el("hr")] : []), ...others.map(row),
    ...(jobs.length ? [el("hr")] : []),
    el("div", { class: "menu-new" }, input, el("button", { class: "btn small primary", text: "Add", onclick: make })));
  m.hidden = false;
  m.style.top = r.bottom + 4 + "px";
  m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, window.innerWidth - m.offsetWidth - 8)) + "px";
  if (!jobs.length) input.focus();
});
async function pin(id, name) {
  $("menu").hidden = true;
  try {
    await call("pin", id, CAR, current.page, current.title || document.title, current.manual);
    toast("Pinned to " + name + ". It's on the job's page under Manual pages.");
  } catch (x) { toast(x.message); }
}
document.addEventListener("click", (e) => { if (!e.target.closest("#menu") && !e.target.closest("#v-pin")) $("menu").hidden = true;
  if (!e.target.closest(".vsearch")) $("v-results").hidden = true; });

$("v-notes").addEventListener("click", () => { $("notes").hidden = !$("notes").hidden; $("v-notes").classList.toggle("on", !$("notes").hidden); });
$("v-notes-close").addEventListener("click", () => { $("notes").hidden = true; $("v-notes").classList.remove("on"); });
let noteTimer = null;
$("v-note").addEventListener("input", () => {
  clearTimeout(noteTimer);
  $("v-note-saved").textContent = "";
  noteTimer = setTimeout(async () => {
    const n = await call("set_note", CAR, current.page, current.title, $("v-note").value);
    $("v-note-saved").textContent = "Saved";
    $("v-note-dot").hidden = !(n.text || (n.photos || []).length);
  }, 600);
});
$("v-add-photo").addEventListener("click", async () => {
  try { const n = await call("add_photo", CAR, current.page, current.title); if (n) showNote(n); } catch (e) { toast(e.message); }
});

function printPage() {
  const now = pageNow();
  try { (now && now.win ? now.win : frame.contentWindow).print(); } catch (e) { toast("This page can't be printed from here."); }
}
$("v-print").addEventListener("click", printPage);
$("v-smaller").addEventListener("click", () => { fontScale = Math.max(0.7, +(fontScale - 0.1).toFixed(2)); applyView(); });
$("v-bigger").addEventListener("click", () => { fontScale = Math.min(2.2, +(fontScale + 0.1).toFixed(2)); applyView(); });
$("v-shop").addEventListener("click", () => {
  shop = !shop;
  if (shop && fontScale < 1.3) fontScale = 1.3;
  if (!shop && fontScale === 1.3) fontScale = 1;
  applyView();
});

function keys(e) {
  if (e.ctrlKey && e.key.toLowerCase() === "p") { e.preventDefault(); printPage(); }
  if (e.ctrlKey && e.key.toLowerCase() === "f") { e.preventDefault(); $("v-q").focus(); }
  if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); $("v-back").click(); }
  if (e.altKey && e.key === "ArrowRight") { e.preventDefault(); $("v-fwd").click(); }
}
document.addEventListener("keydown", keys);

// ---- search this car ------------------------------------------------------------------------------------

let qTimer = null;
$("v-q").addEventListener("input", () => {
  clearTimeout(qTimer);
  qTimer = setTimeout(async () => {
    const q = $("v-q").value.trim();
    const box = $("v-results");
    if (!q) { box.hidden = true; return; }
    let r;
    try { r = await call("search", q, CAR, "", 0); } catch (e) { return; }
    box.replaceChildren(el("div", { class: "muted small", style: "padding:4px 8px", text: r.total ? r.total.toLocaleString() + " pages" : "Nothing found" + (r.indexing ? " (search is still being built)" : "") }),
      ...r.results.map((x) => el("button", { class: "hit", onclick: () => { box.hidden = true; goTo(x.page); } },
        el("div", { class: "hit-title", text: x.title }),
        el("div", { class: "hit-where", text: [x.manual, x.section].filter(Boolean).join(" › ") }),
        x.snippet ? el("div", { class: "hit-snippet" }, snippet(x.snippet)) : null)));
    box.hidden = false;
  }, 250);
});
$("v-q").addEventListener("focus", () => { if ($("v-results").childElementCount) $("v-results").hidden = false; });

// ---- start ---------------------------------------------------------------------------------------------

whenApi(async () => {
  try { applyTheme((await call("settings")).theme); } catch (e) { applyTheme("system"); }
  applyView();
  frame.addEventListener("load", () => { decorate(); track(); });
  goTo(params.get("page") || "");
  setInterval(track, 700);
});
// Opened without the app (ie: in a web browser): just show the manuals
setTimeout(() => { if (!api) { applyTheme("system"); frame.src = params.get("page") || HOME; document.querySelectorAll("#toolbar .group:nth-child(4), .vsearch").forEach((x) => x.hidden = true); } }, 1500);

// in a tab of the main window: the main window can send us to a page, and asks where we are
if (inTab) window.addEventListener("message", (e) => {
  if (e.source !== window.parent || !e.data) return;
  if (e.data.goTo) goTo(String(e.data.goTo));
  if (e.data.where) window.parent.postMessage({ here: current.page || "" }, "*");
});
