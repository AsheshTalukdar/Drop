/* Drop: shared helpers, state, dialogs and the live connection. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

/* small fallbacks so older phone browsers (e.g. old Samsung Internet / Chrome) still work */
for (const proto of [Element.prototype, DocumentFragment.prototype]) {
  if (!proto.replaceChildren) proto.replaceChildren = function (...nodes) { while (this.firstChild) this.removeChild(this.firstChild); this.append(...nodes); };
}
if (!Element.prototype.toggleAttribute) Element.prototype.toggleAttribute = function (n, f) { const on = f === undefined ? !this.hasAttribute(n) : !!f; if (on) this.setAttribute(n, ""); else this.removeAttribute(n); return on; };
if (!Array.prototype.flat) Array.prototype.flat = function () { return [].concat(...this); };
const d0 = document.getElementById("dialog");
if (d0 && typeof d0.showModal !== "function") {
  d0.showModal = function () { this.setAttribute("open", ""); this.classList.add("no-native"); };
  d0.close = function (v) { if (!this.hasAttribute("open")) return; this.returnValue = v == null ? "" : v; this.removeAttribute("open"); if (this.onclose) this.onclose(); };
}

/* ============================================================ utils */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const SPRITE = "/static/icons.svg";
const sleep = ms => new Promise(r => setTimeout(r, ms));
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k);
  return e;
}
function icon(name, cls = "i") {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("class", cls); s.setAttribute("aria-hidden", "true");
  const u = document.createElementNS(ns, "use");
  u.setAttribute("href", `${SPRITE}#${name}`);
  s.append(u);
  return s;
}
const store = {
  get(k, d = null) { try { const v = localStorage.getItem("drop." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("drop." + k, JSON.stringify(v)); } catch {} },
};
function fmtBytes(n) {
  if (!isFinite(n)) return "—";
  if (n < 1024) return n + " B";
  const u = ["KB", "MB", "GB", "TB"]; let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return (n >= 100 ? n.toFixed(0) : n >= 10 ? n.toFixed(1) : n.toFixed(2)) + " " + u[i];
}
const fmtSpeed = bps => (bps > 0 ? (bps / 1048576).toFixed(bps >= 104857600 ? 0 : 1) + " MB/s" : "—");
function fmtEta(s) {
  if (!isFinite(s) || s < 0) return "";
  s = Math.round(s);
  if (s < 60) return s + " s left";
  if (s < 3600) return Math.floor(s / 60) + " min " + (s % 60) + " s left";
  return Math.floor(s / 3600) + " h " + Math.floor((s % 3600) / 60) + " min left";
}
function fmtDate(t) {
  const d = new Date(t * 1000), now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const opts = sameDay ? { hour: "2-digit", minute: "2-digit" } : d.getFullYear() === now.getFullYear()
    ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" } : { year: "numeric", month: "short", day: "numeric" };
  return (sameDay ? "Today " : "") + d.toLocaleString(undefined, opts);
}
function ago(t) {
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  return fmtDate(t);
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
const isEditable = t => t && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && !["checkbox", "radio", "range", "button"].includes(t.type)) || t.isContentEditable);

/* every request says which device it comes from, so received files can show "from Rahim's Phone" */
const fromHeader = () => ({ "X-Drop-From": encodeURIComponent((prefs && prefs.name) || "") });
async function api(method, url, body) {
  const opt = { method, headers: fromHeader(), credentials: "same-origin" };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch {}
  // signed out, removed by the host, or waiting for the host's OK: the server shows the right page
  if ((r.status === 401 || r.status === 403) && data && ["locked", "password required", "bad key", "removed", "pending"].includes(data.error)) { location.reload(); }
  if (!r.ok) { const e = new Error((data && data.error) || `Error ${r.status}`); e.status = r.status; e.data = data; throw e; }
  return data;
}
const q = (base, params) => base + "?" + new URLSearchParams(params).toString();

/* ============================================================ prefs */
const ua = navigator.userAgent;
const deviceKind = /iPad|Tablet/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "tablet"
  : /Android|iPhone|iPod|Mobile/i.test(ua) ? "phone" : "desktop";
function defaultName() {
  const tag = Math.random().toString(36).slice(2, 4).toUpperCase();
  if (/Android/i.test(ua)) return (/Mobile/i.test(ua) ? "Android phone " : "Android tablet ") + tag;
  if (/iPhone/i.test(ua)) return "iPhone " + tag;
  if (deviceKind === "tablet") return "iPad " + tag;
  if (/Windows/i.test(ua)) return "Windows PC " + tag;
  if (/Mac/i.test(ua)) return "Mac " + tag;
  return "Computer " + tag;
}
const prefs = {
  theme: (() => { try { return localStorage.getItem("drop.theme") || "auto"; } catch { return "auto"; } })(),
  name: store.get("name", null),
  sound: store.get("sound", true),
  mono: store.get("mono", false),
  size: store.get("size", 15),
};
function setTheme(t) {
  prefs.theme = t;
  try { localStorage.setItem("drop.theme", t); } catch {}
  document.documentElement.setAttribute("data-theme", t);
  $$("#themeSeg [data-theme-opt]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.themeOpt === t)));
}
function applyEditorPrefs() {
  const ed = $("#editor");
  ed.classList.toggle("mono", !!prefs.mono);
  document.documentElement.style.setProperty("--note-size", prefs.size + "px");
}

/* ============================================================ sound */
let audioCtx = null;
function chime() {
  if (!prefs.sound) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t = audioCtx.currentTime;
    [[880, 0], [1320, 0.09]].forEach(([f, d]) => {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t + d); g.gain.exponentialRampToValueAtTime(0.12, t + d + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.35);
      o.connect(g).connect(audioCtx.destination); o.start(t + d); o.stop(t + d + 0.4);
    });
  } catch {}
}

/* ============================================================ toasts */
function toast(text, { kind = "info", action, onAction, ms = 3200 } = {}) {
  const ic = { info: "i-info", ok: "i-check", error: "i-info", received: "i-download", undo: "i-trash" }[kind] || "i-info";
  const t = el("div", { class: "toast " + kind }, icon(ic), el("span", { text }));
  let timer;
  const close = () => { clearTimeout(timer); t.classList.add("out"); setTimeout(() => t.remove(), 220); };
  if (action) t.append(el("button", { text: action, onclick: () => { close(); onAction && onAction(); } }));
  // messages that stay up a while (a link, files sent to you) get their own ✕
  if (ms > 8000) t.append(el("button", { class: "toast-x", "aria-label": "Dismiss", onclick: close }, icon("i-close")));
  const box = $("#toasts");
  box.append(t);
  while (box.children.length > 4) box.firstChild.remove();
  timer = setTimeout(close, ms);
  return close;
}

/* ============================================================ dialogs & menus */
const dlg = $("#dialog");
let dlgDone = null;  // finishes the dialog on screen (runs its onClose once)
function openDialog({ title, body, buttons = [], wide = false, onClose }) {
  // a dialog closed just before this one still has its "close" event queued: finish it now,
  // so that late event can't wipe the new dialog
  if (dlgDone) dlgDone();
  dlg.className = "dialog" + (wide ? " wide" : "");
  dlg.replaceChildren();
  const head = el("div", { class: "dlg-head" }, el("h2", { text: title }),
    el("button", { class: "icon-btn sm", "aria-label": "Close", onclick: () => dlg.close("cancel") }, icon("i-close")));
  const b = el("div", { class: "dlg-body" });
  if (typeof body === "string") b.append(el("p", { text: body })); else if (body) b.append(body);
  dlg.append(head, b);
  if (buttons.length) {
    const foot = el("div", { class: "dlg-foot" });
    buttons.forEach(btn => foot.append(el("button", {
      class: "btn " + (btn.cls || ""), text: btn.text, type: "button",
      onclick: () => { if (btn.onClick && btn.onClick() === false) return; dlg.close(btn.value == null ? "" : btn.value); },
    })));
    dlg.append(foot);
  }
  let done = false;
  const finish = dlgDone = () => { if (done) return; done = true; if (dlgDone === finish) dlgDone = null; onClose && onClose(dlg.returnValue); };
  dlg.onclose = () => { if (dlg.open) return; finish(); if (!dlg.open) dlg.replaceChildren(); };
  dlg.returnValue = "";
  dlg.showModal();
  return dlg;
}
dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close("cancel"); });
function confirmDialog(title, text, okText = "OK", danger = false, extra) {
  return new Promise(res => {
    const buttons = [{ text: "Cancel", value: "cancel" }];
    if (extra) buttons.push(extra);
    buttons.push({ text: okText, value: "ok", cls: danger ? "danger solid" : "primary" });
    openDialog({ title, body: text, buttons, onClose: v => res(v) });
  });
}
function promptDialog(title, value = "", okText = "Save") {
  return new Promise(res => {
    const input = el("input", { type: "text", value, maxlength: "60", "aria-label": title });
    const form = el("form", { onsubmit: e => { e.preventDefault(); dlg.close("ok"); } }, input);
    openDialog({ title, body: form, buttons: [{ text: "Cancel", value: "cancel" }, { text: okText, value: "ok", cls: "primary" }],
      onClose: v => res(v === "ok" ? input.value.trim() : null) });
    setTimeout(() => { input.focus(); input.select(); }, 30);
  });
}
const menuEl = $("#menu");
function openMenu(anchor, items) {
  menuEl.replaceChildren();
  for (const it of items) {
    if (it === "-") { menuEl.append(el("hr")); continue; }
    if (!it) continue;
    menuEl.append(el("button", { role: "menuitem", class: it.danger ? "danger" : "", onclick: () => { closeMenu(); it.onClick(); } },
      icon(it.icon), el("span", { text: it.text })));
  }
  menuEl.hidden = false;
  const r = anchor.getBoundingClientRect(), mw = menuEl.offsetWidth, mh = menuEl.offsetHeight;
  let left = Math.min(r.right - mw, innerWidth - mw - 8); left = Math.max(8, left);
  let top = r.bottom + 4; if (top + mh > innerHeight - 8) top = Math.max(8, r.top - mh - 4);
  menuEl.style.left = left + "px"; menuEl.style.top = top + "px";
  const first = menuEl.querySelector("button"); if (first) first.focus();
}
function closeMenu() { menuEl.hidden = true; }
document.addEventListener("pointerdown", e => { if (!menuEl.hidden && !menuEl.contains(e.target)) closeMenu(); }, true);
document.addEventListener("scroll", e => { if (!menuEl.hidden && !menuEl.contains(e.target)) closeMenu(); }, true);
addEventListener("resize", () => { if (!menuEl.hidden) closeMenu(); });
menuEl.addEventListener("keydown", e => {
  const bs = $$("button", menuEl), i = bs.indexOf(document.activeElement);
  if (e.key === "ArrowDown") { e.preventDefault(); bs[(i + 1) % bs.length].focus(); }
  if (e.key === "ArrowUp") { e.preventDefault(); bs[(i - 1 + bs.length) % bs.length].focus(); }
  if (e.key === "Escape") closeMenu();
});

/* ============================================================ clipboard */
async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true; } catch {}
  }
  const h = $("#clipHelper");
  h.value = text; h.removeAttribute("aria-hidden");
  const active = document.activeElement;
  h.focus(); h.select(); h.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch {}
  h.value = ""; h.setAttribute("aria-hidden", "true");
  active && active.focus && active.focus({ preventScroll: true });
  return ok;
}

/* ============================================================ state */
/* one id per browser, so several tabs show up as one device */
const DID = store.get("did", null) || (() => { const v = Math.random().toString(36).slice(2, 12) + Date.now().toString(36); store.set("did", v); return v; })();
const S = { boot: null, me: null, devices: [], view: store.get("view", "notes"), split: store.get("split_on", false) };

/* ============================================================ connection */
const conn = { ws: null, retry: 0, timer: null, state: "connecting" };
function setConn(state) {
  conn.state = state;
  const p = $("#connPill");
  p.dataset.state = state;
  $(".label", p).textContent = { connected: "Connected", connecting: "Connecting…", reconnecting: "Reconnecting…", offline: "Offline" }[state];
  Notes.updateSaveState();
}
function wsSend(msg) {
  if (conn.ws && conn.ws.readyState === 1) { conn.ws.send(JSON.stringify(msg)); return true; }
  return false;
}
function connect() {
  clearTimeout(conn.timer);
  if (conn.ws && conn.ws.readyState <= 1) return;
  const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  conn.ws = ws;
  if (conn.state !== "connected") setConn(conn.retry ? "reconnecting" : "connecting");
  ws.onopen = () => { conn.retry = 0; ws.send(JSON.stringify({ type: "hello", name: prefs.name, kind: deviceKind, did: DID })); };
  ws.onmessage = e => { let m; try { m = JSON.parse(e.data); } catch { return; } onMessage(m); };
  ws.onclose = ev => {
    if (conn.ws !== ws) return;
    conn.ws = null;
    setConn(navigator.onLine === false ? "offline" : "reconnecting");
    const kicked = ev.code === 4001 || ev.code === 4003;  // new key, or this device was removed by the host
    const delay = kicked ? 300 : Math.min(8000, 400 * 2 ** conn.retry++);
    conn.timer = setTimeout(async () => { if (conn.retry > 2 || kicked) await checkAuth(); connect(); }, delay);
  };
}
async function checkAuth() {
  try {
    const r = await fetch("/api/bootstrap", { credentials: "same-origin" });
    if (r.status === 401 || r.status === 403 || r.status === 429) location.reload();
  } catch {}
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && (!conn.ws || conn.ws.readyState > 1)) { conn.retry = 0; connect(); }
});
addEventListener("online", () => { conn.retry = 0; connect(); });
addEventListener("offline", () => setConn("offline"));
addEventListener("pageshow", e => { if (e.persisted) { conn.retry = 0; connect(); } });

function onMessage(m) {
  switch (m.type) {
    case "welcome":
      S.me = m.id; setConn("connected"); refreshBoot();
      Notes.syncFull(m.notes); renderDevices(m.devices);
      Files.reload(); if (S.boot && S.boot.has_shared) Shared.reload();
      break;
    case "presence": renderDevices(m.devices); break;
    case "note": Notes.onRemote(m); break;
    case "note_ack": Notes.onAck(m); break;
    case "saved": Notes.onSaved(m); break;
    case "notes_meta": Notes.onMeta(m.order); break;
    case "notes_full": Notes.syncFull(m.notes); break;
    case "typing": Notes.onTyping(m); break;
    case "files": if (m.scope === "received") Files.reloadSoon(); else Shared.reloadSoon(); break;
    case "toast":
      if (m.paths && m.paths.length) receivedForMe(m);
      else toast(m.text, { kind: m.kind || "info", ms: 4500 });
      if (m.kind === "received") chime();
      break;
    case "config": refreshBoot(); break;
    case "approve": Devices.ask(m.device); break;
    case "devices": Devices.changed(); break;
    case "dl": Up.onDownload(m); break;
    case "link": Links.received(m); break;
    case "link_sent": toast(m.count ? `Link sent to ${m.count} device${m.count === 1 ? "" : "s"}` : "No other device is online right now", { kind: m.count ? "ok" : "error" }); break;
  }
}

/* ============================================================ devices */
function renderDevices(list) {
  S.devices = list || [];
  $("#devCount").textContent = S.devices.length;
  const ul = $("#devices");
  ul.replaceChildren(...S.devices.map(d => {
    const mine = (d.ids || [d.id]).includes(S.me);
    const where = (d.where || "") + (d.tabs > 1 ? ` · ${d.tabs} tabs` : "");
    return el("li", { class: "device", title: `${d.name} — ${where}` },
      icon(d.kind === "phone" ? "i-phone" : d.kind === "tablet" ? "i-tablet" : "i-desktop"),
      el("span", { class: "dmeta" }, el("span", { class: "dname", text: d.name }), el("span", { class: "dwhere", text: where })),
      mine ? el("span", { class: "tag", text: "you" }) : null,
      el("span", { class: "online", "aria-label": "online" }));
  }));
  Targets.sync();
}

/* ============================================================ viewport & on-screen keyboard */
/* The app is sized to the real visible height (100vh is taller than the screen on many phone browsers,
   which pushed the bottom tabs out of sight). While the on-screen keyboard is open, the bottom tabs and
   + Send are hidden so they don't sit on top of the text. "Open" is measured from the visible height,
   not from focus: closing the keyboard with the Back button keeps the text box focused, and the tabs
   must come back then. */
function setupViewport() {
  const root = document.documentElement, body = document.body, vv = window.visualViewport;
  const touch = deviceKind !== "desktop" || (window.matchMedia && matchMedia("(pointer: coarse)").matches);
  const tallest = { p: 0, l: 0 };
  const visibleH = () => (vv ? vv.height * vv.scale : innerHeight);
  const update = () => {
    root.style.setProperty("--app-h", innerHeight + "px");
    const o = innerWidth > innerHeight ? "l" : "p", h = visibleH();
    const editing = touch && isEditable(document.activeElement);
    if (!editing || h > tallest[o]) tallest[o] = Math.max(tallest[o], h);
    // a keyboard takes far more than the browser's own toolbars (~60 px) when they slide in and out
    const kb = editing && (vv ? tallest[o] - h > 150 : true);
    if (kb !== body.classList.contains("kb")) {
      body.classList.toggle("kb", kb);
      if (!kb && window.scrollY) scrollTo(0, 0);
    }
  };
  const later = () => { update(); setTimeout(update, 120); setTimeout(update, 400); };  // keyboards animate in
  addEventListener("resize", update);
  if (vv) vv.addEventListener("resize", update);
  addEventListener("orientationchange", later);
  document.addEventListener("focusin", later);
  document.addEventListener("focusout", () => setTimeout(update, 60));
  update();
}
