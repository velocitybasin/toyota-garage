"use strict";
// The manual viewer: a toolbar around the car's own manual website (tis-clone's pages, in an iframe from the
// same local server, so the toolbar can see which page is open and restyle it).

const params = new URLSearchParams(location.search);
const CAR = params.get("car") || "";
let carName = params.get("name") || "";
let carGid = "";            // its id in the garage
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

// ---- a manual's own pages (made by tis-clone's website builder), restyled ----
// The frameset: no empty blue bar on top, a fixed-width contents column.  The contents (toc.html): clean rows
// with arrows, the search box on top, the open page marked.  The empty start page (main.html): a card for each
// section of the manual.
const NAV_CSS = `
  body { font: 13.5px/1.4 "Segoe UI", system-ui, sans-serif; background: #f6f7f9; color: #1d2330; margin: 0; }
  /* the site's own "< Home" lists every manual of every car: the toolbar's Home is the one to use here */
  body > a.nav-link[target=_top] { display: none; }
  #tis-search { padding: 6px 12px 10px !important; position: sticky; top: 0; background: #f6f7f9; z-index: 2; border-bottom: 1px solid #e3e6eb; }
  #tis-search input { border-radius: 8px; border: 1px solid #cfd4dc; padding: 6px 10px; font-size: 14px; }
  #tis-menu { padding: 6px 6px 30px; }
  #tis-menu > ul > b { display: block; font-size: 15px; font-weight: 650; padding: 6px 8px 10px; }
  #tis-menu ul { padding-left: 0; margin: 0; list-style: none; }
  #tis-menu ul ul ul { padding-left: 14px !important; }
  #tis-menu li.nav-item { padding: 0 !important; }
  #tis-menu a.nav-link { display: flex; align-items: flex-start; gap: 6px; padding: 5px 8px !important; border-radius: 6px; color: #1d2330; text-decoration: none; }
  #tis-menu a.nav-link:hover { background: #e8ebf0; }
  #tis-menu a.nav-link[data-toggle] { font-weight: 600; }
  #tis-menu a.nav-link[data-toggle]::before { content: ""; flex: none; width: 6px; height: 6px; margin: 6px 4px 0 2px; border-right: 1.6px solid #8a93a3;
    border-bottom: 1.6px solid #8a93a3; transform: rotate(45deg); transition: transform .12s; }
  #tis-menu a.nav-link[data-toggle].collapsed::before { transform: rotate(-45deg); }
  #tis-menu a.nav-link[target=manual_frame] { color: #3b4352; }
  #tis-menu a.nav-link[target=manual_frame] i { display: none; }
  #tis-menu a.nav-link.tm-here { background: #fde8eb; color: #c8102e; font-weight: 600; }
  #tm-search { padding: 10px 12px; position: sticky; top: 0; background: #f6f7f9; z-index: 2; border-bottom: 1px solid #e3e6eb; }
  #tm-search input, #tm-filter { font: inherit; font-size: 14px; border: 1px solid #cfd4dc; border-radius: 8px; background: #fff; color: #1d2330; }
  #tm-search input { width: 100%; box-sizing: border-box; padding: 7px 10px; }
  #tm-search input:focus, #tm-filter:focus { outline: 2px solid #c8102e; outline-offset: -1px; }
  /* results take the place of the contents until the search is cleared */
  body.tm-searching #tm-tools, body.tm-searching #tm-none, body.tm-searching #tis-menu { display: none; }
  #tis-search-results:not([style*="none"]) ~ #tm-tools, #tis-search-results:not([style*="none"]) ~ #tm-none,
  #tis-search-results:not([style*="none"]) ~ #tis-menu { display: none; }
  #tis-search-results { padding: 8px; }
  #tm-results { padding: 8px 8px 30px; }
  #tm-results:empty { display: none; }
  .tm-bar { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 2px 6px 8px; color: #535a66; font-size: 13.5px; }
  .tm-bar b { color: #1d2330; font-weight: 650; }
  .tm-link { font: inherit; font-size: 13.5px; border: 0; background: none; color: #c8102e; padding: 2px 0; cursor: pointer; white-space: nowrap; }
  .tm-link:hover { text-decoration: underline; }
  .tm-hit { display: block; padding: 8px; border-radius: 8px; color: #1d2330; text-decoration: none; border-left: 3px solid transparent; }
  .tm-hit:hover { background: #e8ebf0; color: #1d2330; text-decoration: none; }
  .tm-hit.on { background: #fde8eb; border-left-color: #c8102e; }
  .tm-hit b { display: block; font-size: 14px; font-weight: 600; }
  .tm-hit small { display: block; font-size: 13px; color: #535a66; margin: 1px 0 2px; }
  .tm-hit span { display: block; font-size: 13px; color: #3b4352; }
  .tm-hit mark { background: #ffe58a; color: inherit; padding: 0; border-radius: 2px; }
  .tm-more { display: block; width: 100%; margin: 8px 0; padding: 8px 10px; font: inherit; font-size: 13.5px; text-align: left; border: 1px solid #cfd4dc;
    border-radius: 8px; background: #fff; color: #1d2330; cursor: pointer; }
  .tm-more:hover { border-color: #c8102e; }
  #tm-tools { display: flex; gap: 10px; align-items: center; padding: 10px 12px 2px; }
  #tm-filter { flex: 1; min-width: 0; padding: 5px 9px; }
  .tm-count { margin-left: auto; flex: none; font-size: 13px; font-weight: 600; color: #6b4e00; background: #ffeeb5; border-radius: 9px; padding: 0 7px; }
  #tm-none { padding: 6px 14px 2px; color: #535a66; font-size: 13.5px; }
  .tm-hide { display: none !important; }
  #tis-menu a.nav-link[data-toggle] svg.tm-ico { width: 17px; height: 17px; flex: none; margin: 0 2px 0 0; fill: none; stroke: #c8102e;
    stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  #tis-menu a.nav-link mark { background: #ffe58a; color: inherit; border-radius: 2px; padding: 0; }
`;
const START_CSS = `
  body { font: 14px/1.45 "Segoe UI", system-ui, sans-serif; background: #f2f3f5; color: #1d2330; margin: 0; }
  .tm-start { max-width: 980px; margin: 0 auto; padding: 26px 26px 40px; }
  .tm-start h1 { font-size: 21px; margin: 0 0 4px; font-weight: 650; }
  .tm-start p { color: #5b6475; margin: 0 0 18px; font-size: 14px; }
  .tm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }
  .tm-card { display: flex; gap: 12px; align-items: center; text-align: left; font: inherit; background: #fff; border: 1px solid #e3e6eb;
    border-radius: 12px; padding: 14px; cursor: pointer; box-shadow: 0 1px 2px rgba(20,30,50,.05); color: inherit; }
  .tm-card:hover { border-color: #c8102e; box-shadow: 0 2px 8px rgba(200,16,46,.12); }
  .tm-card svg { width: 26px; height: 26px; flex: none; fill: none; stroke: #c8102e; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
  .tm-card b { display: block; font-weight: 600; }
  .tm-card span { color: #7a8394; font-size: 13px; }
`;
const SECTION_ICONS = [
  [/engine|hybrid|fuel|emission|cooling|lubric|intake|exhaust|ignition|starting|charging/i, "M4 10h3l2-3h6l2 3h3v7h-3l-2 2H9l-2-2H4zM9 7V5h6v2"],
  [/brake/i, "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"],
  [/drive|transmission|transaxle|clutch|axle|transfer|differential/i, "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"],
  [/steer/i, "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM3.5 10h6.5M14 10h6.5M12 14v7"],
  [/suspension|wheel|tire/i, "M7 3v6M17 3v6M5 9h14M7 9c0 4 10 4 10 8M7 17c0-4 10-4 10-8M7 15v6M17 15v6"],
  [/power|network|electric|wiring|battery|lighting|meter/i, "M13 2L4 14h7l-1 8 9-12h-7z"],
  [/audio|visual|telematic|navigation|radio/i, "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z"],
  [/air condition|hvac|heater|climate/i, "M12 2v20M4 6l16 12M20 6L4 18"],
  [/exterior|body|door|window|mirror|roof/i, "M3 15l2-5a3 3 0 0 1 3-2h8a3 3 0 0 1 3 2l2 5v3H3zM7 18v2M17 18v2"],
  [/interior|seat|instrument|restraint|airbag|belt/i, "M8 3h5l1 9H9zM7 12h9l2 9H6z"],
  [/maintenance|general|introduction|specification|service/i, "M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"],
];
function sectionIcon(name) {
  const hit = SECTION_ICONS.find(([re]) => re.test(name));
  return hit ? hit[1] : "M5 4h11l3 3v13H5zM9 9h6M9 13h6M9 17h4";
}
const cleanLabel = (t) => t.replace(/^\s*[+-]\s+/, "").trim();

function styleManual(d, st) {
  const body = d.body;
  if (!body) return "";
  // the frameset of a manual
  if (body.tagName === "FRAMESET" && body.getAttribute("name") === "main_frameset") {
    if (body.getAttribute("rows") !== "0,*") body.setAttribute("rows", "0,*");
    const sub = d.querySelector("frameset[name=subFrameSet]");
    if (sub && sub.getAttribute("cols") !== "300,*") sub.setAttribute("cols", "300,*");
    return "";
  }
  // its contents column
  const menu = d.getElementById("tis-menu");
  if (menu) {
    if (!d.tmNav) {
      d.tmNav = true;
      for (const a of menu.querySelectorAll("a.nav-link[data-toggle]")) a.textContent = cleanLabel(a.textContent);
      // each name in one piece, so a highlighted word doesn't break the row up
      for (const a of menu.querySelectorAll("a.nav-link")) {
        const label = d.createElement("span");
        label.className = "tm-label";
        label.textContent = a.textContent.replace(/\s+/g, " ").trim();
        for (const n of [...a.childNodes]) if (n.nodeType === 3) n.remove();
        a.append(label);
      }
      // an icon for each section at the top
      for (const a of menu.querySelectorAll(":scope > ul > ul > li > a.nav-link[data-toggle]")) {
        const svg = d.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("class", "tm-ico");
        const path = d.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", sectionIcon(a.textContent));
        svg.append(path);
        a.prepend(svg);
      }
      navTools(d, menu);
      setAll(d, menu, false);
      navSearch(d, menu);
    }
    markHere(d);
    return NAV_CSS;
  }
  // the manual's empty start page
  const path = d.location ? d.location.pathname : "";
  if (path === "/main.html") {
    const nav = findFrame(frame.contentWindow, "navigationFrame");
    let navDoc = null;
    try { navDoc = nav && nav.document; } catch (e) { /* ignore */ }
    const navMenu = navDoc && navDoc.getElementById("tis-menu");
    if (!navMenu) return "";
    if (!d.getElementById("tm-start")) {
      const top = [...navMenu.querySelectorAll(":scope > ul > ul > li > a.nav-link[data-toggle]")];
      const box = d.createElement("div");
      box.className = "tm-start"; box.id = "tm-start";
      const h = d.createElement("h1"); h.textContent = (navDoc.title || "").trim();
      const p = d.createElement("p"); p.textContent = "Pick a section, or search this manual from the box on the left.";
      const grid = d.createElement("div"); grid.className = "tm-grid";
      for (const a of top) {
        const li = a.closest("li");
        const pages = li ? li.querySelectorAll("a[target=manual_frame]").length : 0;
        const card = d.createElement("button");
        card.className = "tm-card";
        card.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path></path></svg><div><b></b><span></span></div>';
        card.querySelector("path").setAttribute("d", sectionIcon(a.textContent));
        card.querySelector("b").textContent = cleanLabel(a.textContent);
        card.querySelector("span").textContent = pages ? pages.toLocaleString() + " page" + (pages === 1 ? "" : "s") : "";
        card.addEventListener("click", () => {
          if (navDoc.tmClear) navDoc.tmClear();
          const sec = navDoc.querySelector(a.getAttribute("href"));
          if (sec) sec.classList.add("show");
          a.classList.remove("collapsed");
          a.setAttribute("aria-expanded", "true");
          a.scrollIntoView({ block: "start", behavior: "smooth" });
        });
        grid.append(card);
      }
      box.append(h, p, grid);
      body.replaceChildren(box);
    }
    return START_CSS;
  }
  return "";
}

// Search this manual: the results show right under the box, in place of the contents, until it's cleared.  It
// asks the app, which finds the words side by side.  A manual the app hasn't indexed yet keeps the site's own box.
async function navSearch(d, menu) {
  const nav = d.location.pathname;
  const tools = d.getElementById("tm-tools");
  const own = d.getElementById("tis-search"), ownResults = d.getElementById("tis-search-results");
  if (own) tools.before(own);
  if (own && ownResults) own.after(ownResults);
  let ready = false;
  try { ready = !!api && (await call("search_manual", CAR, nav, "", false, 0)).indexed; } catch (e) { /* keep the site's box */ }
  if (!ready) return;
  if (own) own.remove();
  if (ownResults) ownResults.remove();
  const make = (tag, props, ...kids) => { const n = Object.assign(d.createElement(tag), props); n.append(...kids); return n; };
  const input = make("input", { id: "tm-q", type: "search", placeholder: "Search this manual", autocomplete: "off" });
  input.setAttribute("aria-label", "Search this manual");
  const box = make("div", { id: "tm-search" }, input);
  const list = make("div", { id: "tm-results" });
  tools.before(box, list);
  let seq = 0, timer = null;

  const clear = () => {
    seq++;
    input.value = "";
    list.replaceChildren();
    d.body.classList.remove("tm-searching");
    const here = menu.querySelector("a.tm-here");
    if (here) here.scrollIntoView({ block: "center" }); else d.defaultView.scrollTo(0, 0);
  };
  d.tmClear = () => { if (d.body.classList.contains("tm-searching")) clear(); };
  const hit = (x) => {
    const a = make("a", { className: "tm-hit", href: x.page, target: "manual_frame" }, make("b", { textContent: x.title }));
    if (x.section) a.append(make("small", { textContent: x.section.split(" · ")[0] }));
    if (x.snippet) {
      const s = make("span", {});
      for (const part of x.snippet.split(/(\[\[.*?\]\])/)) s.append(part.startsWith("[[") ? make("mark", { textContent: part.slice(2, -2) }) : part);
      a.append(s);
    }
    a.addEventListener("click", () => { for (const o of list.querySelectorAll(".tm-hit.on")) o.classList.remove("on"); a.classList.add("on"); });
    return a;
  };
  const pages = (n) => n.toLocaleString() + (n === 1 ? " page" : " pages");

  // a run of results into `into`, with a button for the next lot
  async function run(q, apart, offset, into, my) {
    const r = await call("search_manual", CAR, nav, q, apart, offset);
    if (my !== seq) return null;
    into.append(...r.results.map(hit));
    const left = (apart ? r.apart : r.total) - offset - r.results.length;
    if (left > 0 && r.results.length) {
      const more = make("button", { className: "tm-more", textContent: "Show more (" + left.toLocaleString() + " left)" });
      more.addEventListener("click", () => { more.remove(); run(q, apart, offset + r.results.length, into, my).catch(() => {}); });
      into.append(more);
    }
    return r;
  }
  async function search() {
    const q = input.value.trim(), my = ++seq;
    if (!q) { clear(); return; }
    const hits = make("div", {}), others = make("div", {});
    let r;
    try { r = await run(q, false, 0, hits, my); } catch (e) { r = undefined; }
    if (r === null) return;
    const said = make("span", {});
    const back = make("button", { className: "tm-link", textContent: "Back to contents" });
    back.addEventListener("click", clear);
    if (!r) said.textContent = "Search isn't working. Try again.";
    else said.append(make("b", { textContent: r.total ? pages(r.total) : "No pages" }), (r.total ? " with \u201c" : " say \u201c") + q.replace(/"/g, "") + "\u201d");
    if (r && r.apart) {
      const b = make("button", { className: "tm-more", textContent: "Show " + pages(r.apart) + " with these words apart" });
      b.addEventListener("click", () => {
        b.replaceWith(make("div", { className: "tm-bar" }, make("span", {}, make("b", { textContent: pages(r.apart) }), " with these words apart")));
        run(q, true, 0, others, my).catch(() => {});
      });
      others.append(b);
    }
    list.replaceChildren(make("div", { className: "tm-bar" }, said, back), hits, others);
    d.body.classList.add("tm-searching");
    d.defaultView.scrollTo(0, 0);
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 250); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { clearTimeout(timer); clear(); }
    if (e.key === "Enter") { clearTimeout(timer); search(); }
  });
}

// Above the contents: find in the contents (not the whole manual), and one button to open or close every section
function navTools(d, menu) {
  const box = d.createElement("div");
  box.id = "tm-tools";
  const input = d.createElement("input");
  input.id = "tm-filter"; input.type = "search"; input.placeholder = "Find in contents"; input.autocomplete = "off";
  input.title = "Find a page by its name in the list below";
  const all = d.createElement("button"); all.className = "tm-link"; all.id = "tm-all";
  const say = () => { all.textContent = menu.querySelector(".collapse.show") ? "Collapse all" : "Expand all"; };
  box.append(input, all);
  menu.before(box);
  const none = d.createElement("div"); none.id = "tm-none"; none.hidden = true;
  menu.before(none);
  all.addEventListener("click", () => setAll(d, menu, !menu.querySelector(".collapse.show")));
  new d.defaultView.MutationObserver(say).observe(menu, { subtree: true, attributes: true, attributeFilter: ["class"] });
  say();
  let t = null;
  input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => filterNav(d, menu, input.value), 150); });
  input.addEventListener("keydown", (e) => { if (e.key === "Escape") { input.value = ""; filterNav(d, menu, ""); } });
}
function sectionOf(d, a) { const id = (a.getAttribute("href") || "").slice(1); return id ? d.getElementById(id) : null; }
function setOpen(a, sec, on) {
  if (sec) sec.classList.toggle("show", on);
  a.classList.toggle("collapsed", !on);
  a.setAttribute("aria-expanded", on ? "true" : "false");
}
function setAll(d, menu, on) {
  for (const a of menu.querySelectorAll("a.nav-link[data-toggle]")) setOpen(a, sectionOf(d, a), on);
}
function mark(link, q) {
  // highlight the words found
  const a = link.querySelector(".tm-label") || link;
  for (const m of [...a.querySelectorAll("mark")]) m.replaceWith(m.textContent);
  a.normalize();
  if (!q) return;
  for (const node of [...a.childNodes]) {
    if (node.nodeType !== 3) continue;
    const i = node.textContent.toLowerCase().indexOf(q);
    if (i < 0) continue;
    const hit = node.splitText(i); hit.splitText(q.length);
    const m = a.ownerDocument.createElement("mark"); m.textContent = hit.textContent; hit.replaceWith(m);
    break;
  }
}
// Only the sections with a match stay, closed, each with how many it has.  A few matches in all: they just show.
const FEW = 12;
function filterNav(d, menu, raw) {
  const q = raw.trim().toLowerCase();
  const leaves = [...menu.querySelectorAll("a[target=manual_frame]")];
  const toggles = [...menu.querySelectorAll("a.nav-link[data-toggle]")];
  for (const el of menu.querySelectorAll(".tm-hide")) el.classList.remove("tm-hide");
  for (const el of menu.querySelectorAll(".tm-count")) el.remove();
  const none = d.getElementById("tm-none");
  const words = q.split(/\s+/).filter(Boolean);
  const text = new Map([...leaves, ...toggles].map((a) => [a, a.textContent.replace(/\s+/g, " ").toLowerCase()]));
  // the words as typed, side by side, when the contents have them; else every word, anywhere in the name
  const phrase = words.join(" ");
  const together = words.length > 1 && [...text.values()].some((t) => t.includes(phrase));
  const hits = (a) => together ? text.get(a).includes(phrase) : words.every((w) => text.get(a).includes(w));
  for (const a of [...leaves, ...toggles]) mark(a, words.length && hits(a) ? (together ? phrase : words[0]) : "");
  none.hidden = true;
  if (!q) { setAll(d, menu, false); d.tmHere = null; markHere(d); return; }
  const found = new Set(leaves.filter(hits));
  const few = found.size + toggles.filter(hits).length <= FEW;
  for (const a of leaves) if (!found.has(a)) (a.closest("li") || a).classList.add("tm-hide");
  let named = 0;
  for (const a of toggles.reverse()) {            // the deepest sections first
    const sec = sectionOf(d, a);
    const li = a.closest("li");
    const n = sec ? [...sec.querySelectorAll("a[target=manual_frame]")].filter((x) => found.has(x)).length : 0;
    const inside = n || (sec && sec.querySelector("a.nav-link[data-toggle].tm-named"));
    a.classList.toggle("tm-named", hits(a));
    if (hits(a)) {
      named++;
      // its name matches: opening it shows all of it, unless only some of its pages match too
      if (sec && !n) for (const x of sec.querySelectorAll(".tm-hide")) x.classList.remove("tm-hide");
    } else if (!inside) {
      if (li) li.classList.add("tm-hide");
      if (sec) sec.classList.add("tm-hide");
    }
    setOpen(a, sec, !!inside && few);
    if (n) { const c = d.createElement("span"); c.className = "tm-count"; c.textContent = n.toLocaleString(); a.append(c); }
  }
  none.textContent = found.size ? found.size.toLocaleString() + (found.size === 1 ? " page" : " pages") + " found" + (few ? "" : ". Open a section to see its pages.")
    : named ? named + (named === 1 ? " section" : " sections") + " found" : "Nothing in the contents matches.";
  none.hidden = false;
}

// mark the open page in the contents column and open the sections above it
function markHere(navDoc) {
  const page = (current.page || "").split("#")[0];
  if (navDoc.tmHere === page) return;
  navDoc.tmHere = page;
  for (const a of navDoc.querySelectorAll("a.tm-here")) a.classList.remove("tm-here");
  if (!page) return;
  const a = [...navDoc.querySelectorAll("a[target=manual_frame]")].find((x) => x.getAttribute("href") === page);
  if (!a) return;
  a.classList.add("tm-here");
  for (let c = a.parentElement; c && c.id !== "tis-menu"; c = c.parentElement) {
    if (c.classList.contains("collapse") && !c.classList.contains("show")) {
      c.classList.add("show");
      const t = navDoc.querySelector('a[href="#' + c.id + '"]');
      if (t) t.classList.remove("collapsed");
    }
  }
  a.scrollIntoView({ block: "nearest" });
}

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
    const css = styleManual(d) + (shop && !isFrameset ? SHOP_CSS : "") + (fontScale !== 1 && !isFrameset ? " body { zoom: " + fontScale + "; }" : "");
    if (st.textContent !== css) st.textContent = css;
    if (!d.tmHooked) {
      d.tmHooked = true;
      // Links meant for the whole browser window (target=_top, ie: the wiring viewer's "< Home") stay in the viewer
      d.addEventListener("click", (e) => {
        const a = e.target.closest && e.target.closest("a[href]");
        if (!a || !a.href) return;
        const u = new URL(a.href, d.baseURI);
        if (u.origin !== location.origin) return;
        // a page's own "< Home" goes where the toolbar's Home goes, not to the site's list of every car
        const siteHome = u.pathname === "/" || u.pathname === "/index.html";
        if (siteHome && !u.hash) { e.preventDefault(); frame.src = HOME; return; }
        if (a.target !== "_top" && a.target !== "_blank") return;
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
  $("v-title").textContent = now.title || (now.page === "/" || now.page === "/index.html" ? "All manuals" : /\/index\.html$/.test(now.page) ? "Contents" : now.page);
  $("v-manual").textContent = [carName, now.manual].filter(Boolean).join(" › ");
  if (!pageChanged) return;
  const real = /^\/t3Portal\/(document|external)\//.test(now.page) && !/\/index\.html$|\/toc\.html$|\/main\.html$/.test(now.page);
  try {
    const info = await call("viewer_info", CAR, now.page);
    carName = info.car_name || carName;
    carGid = info.gid || carGid;
    showBookmark(info.favorite);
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
function showBookmark(on) {
  $("v-fav").classList.toggle("on", on);
  $("v-fav").title = on ? "Bookmarked. Click to remove the bookmark" : "Bookmark this page";
  $("v-fav").setAttribute("aria-pressed", on ? "true" : "false");
}
$("v-fav").addEventListener("click", async () => {
  const on = await call("toggle_favorite", CAR, current.page, current.title, current.manual);
  showBookmark(on);
  toast(on ? "Bookmarked." : "Bookmark removed.");
});
$("v-pin").addEventListener("click", async (e) => {
  const r = e.currentTarget.getBoundingClientRect();     // before any await: currentTarget is gone after it
  const m = $("menu");
  if (!m.hidden) { m.hidden = true; return; }
  let jobs = [];
  try { jobs = (await call("jobs")).filter((j) => j.status !== "done"); } catch (x) { toast(x.message); return; }
  const mine = jobs.filter((j) => j.car === CAR || (carGid ? j.gid === carGid : carName && j.car_name === carName));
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
  m.replaceChildren(el("div", { class: "muted small", style: "padding:4px 10px", text: jobs.length ? "Add this page to:" : "No open jobs yet. Start one:" }),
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
    toast("Added to " + name + ". It's on the job's page under Manual pages.");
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
  try { const s = await call("settings"); applyTheme(s.theme); applyTextSize(s.text_size); } catch (e) { applyTheme("system"); }
  applyView();
  frame.addEventListener("load", () => { decorate(); track(); });
  goTo(params.get("page") || "");
  setInterval(track, 700);
});
// Opened without the app (ie: in a web browser): just show the manuals
setTimeout(() => { if (!api) { applyTheme("system"); frame.src = params.get("page") || HOME; document.querySelectorAll("#toolbar .group:nth-child(4), .vsearch").forEach((x) => x.hidden = true); } }, 1500);

// in a tab of the main window: the main window can send us to a page, and asks where we are
// a job clicked on the car's front page: the app's own window shows it
window.addEventListener("message", (e) => {
  if (e.source !== frame.contentWindow || !e.data || typeof e.data.openJob !== "string") return;
  if (inTab) window.parent.postMessage({ openJob: e.data.openJob }, "*");
  else call("show_job", e.data.openJob).catch((x) => toast(x.message));
});
if (inTab) window.addEventListener("message", (e) => {
  if (e.source !== window.parent || !e.data) return;
  if (e.data.textSize) applyTextSize(e.data.textSize);
  if (e.data.goTo) goTo(String(e.data.goTo));
  if (e.data.where) window.parent.postMessage({ here: current.page || "" }, "*");
});
