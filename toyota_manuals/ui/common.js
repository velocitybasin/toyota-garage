"use strict";
// Shared by the main window (app.js) and the manual viewer (viewer.js).  Text from TIS or from files is
// always set with textContent, never as HTML.

const $ = (id) => document.getElementById(id);
let api = null;

function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}

async function call(name, ...args) {
  const r = await api[name](...args);
  if (!r || !r.ok) throw new Error(r ? r.error : "No answer from the app");
  return r.result;
}

function toast(text, ms = 3500, action = null) {       // action: ["Undo", function]
  const t = $("toast");
  const later = () => { clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), ms); };
  t.replaceChildren(document.createTextNode(text));
  if (action) {
    const b = document.createElement("button");
    b.textContent = action[0];
    b.addEventListener("click", () => { t.hidden = true; action[1](); });
    t.append(b);
  }
  t.onmouseenter = action ? () => clearTimeout(toast.timer) : null;      // it waits while the mouse is on it
  t.onmouseleave = action ? later : null;
  t.hidden = false;
  later();
}

function bytes(n) {
  if (!n) return "";
  if (n > 1e9) return (n / 1e9).toFixed(1) + " GB";
  return Math.max(1, Math.round(n / 1e6)) + " MB";
}

function duration(s) {
  if (s === null || s === undefined || !isFinite(s)) return "";
  if (s < 90) return "under 2 min";
  const m = Math.round(s / 60);
  if (m < 60) return m + " min";
  const h = Math.floor(m / 60), r = m % 60;
  return h + " h" + (r ? " " + r + " min" : "");
}

function niceDate(d) {
  if (!d) return "";
  const dt = typeof d === "number" ? new Date(d * 1000) : new Date(d + "T12:00:00");
  return isNaN(dt) ? d : dt.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return niceDate(t);
}

function same(a, b) { return (a || "").toLowerCase() === (b || "").toLowerCase(); }

// "text [[hit]] text" (search snippets) as text nodes and <mark>s
function snippet(text) {
  const frag = document.createDocumentFragment();
  (text || "").split(/(\[\[.*?\]\])/).forEach((part) => {
    if (part.startsWith("[[") && part.endsWith("]]")) frag.append(el("mark", { text: part.slice(2, -2) }));
    else frag.append(document.createTextNode(part));
  });
  return frag;
}

let themeChoice = "system";
const TEXT_SIZES = { normal: 1, large: 1.12, larger: 1.25 };
function applyTextSize(size) {
  document.documentElement.style.setProperty("--ts", TEXT_SIZES[size] || 1);
}
function applyTheme(choice) {
  themeChoice = choice || themeChoice;
  const dark = themeChoice === "dark" || (themeChoice === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyTheme());

// The app's API: window.pywebview.api, once pywebview has added it
// In a tab of the main window (an iframe, so no pywebview here) the calls go through the main window instead.
function whenApi(start) {
  const go = () => { api = window.pywebview.api; start(); };
  if (window.pywebview && window.pywebview.api) go();
  else if (window.parent !== window) { api = parentApi(); start(); }
  else window.addEventListener("pywebviewready", go);
}
function parentApi() {
  const waiting = new Map();
  let n = 0;
  window.addEventListener("message", (e) => {
    if (e.source !== window.parent || !e.data || !e.data.rpc) return;
    const w = waiting.get(e.data.rpc);
    if (w) { waiting.delete(e.data.rpc); w(e.data.result); }
  });
  return new Proxy({}, { get: (_, name) => (...args) => new Promise((resolve) => {
    const rpc = ++n;
    waiting.set(rpc, resolve);
    window.parent.postMessage({ rpc, name, args }, "*");
  }) });
}
const inTab = window.parent !== window;
