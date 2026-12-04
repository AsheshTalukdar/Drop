/* Drop: vanilla JS single-page app. No external requests. */
(() => {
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

async function api(method, url, body) {
  const opt = { method, headers: {}, credentials: "same-origin" };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch {}
  if (r.status === 401 && data && ["locked", "password required", "bad key"].includes(data.error)) { location.reload(); }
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
  const box = $("#toasts");
  box.append(t);
  while (box.children.length > 4) box.firstChild.remove();
  timer = setTimeout(close, ms);
  return close;
}

/* ============================================================ dialogs & menus */
const dlg = $("#dialog");
function openDialog({ title, body, buttons = [], wide = false, onClose }) {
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
  dlg.onclose = () => { onClose && onClose(dlg.returnValue); dlg.replaceChildren(); };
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
    const delay = ev.code === 4001 ? 300 : Math.min(8000, 400 * 2 ** conn.retry++);
    conn.timer = setTimeout(async () => { if (conn.retry > 2 || ev.code === 4001) await checkAuth(); connect(); }, delay);
  };
}
async function checkAuth() {
  try {
    const r = await fetch("/api/bootstrap", { credentials: "same-origin" });
    if (r.status === 401 || r.status === 429) location.reload();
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
    case "toast": toast(m.text, { kind: m.kind || "info", ms: 4500 }); if (m.kind === "received") chime(); break;
    case "config": refreshBoot(); break;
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

/* ============================================================ notes */
function diffRegion(a, b) {
  let p = 0; const m = Math.min(a.length, b.length);
  while (p < m && a.charCodeAt(p) === b.charCodeAt(p)) p++;
  let s = 0;
  while (s < m - p && a.charCodeAt(a.length - 1 - s) === b.charCodeAt(b.length - 1 - s)) s++;
  return { p, aEnd: a.length - s, bEnd: b.length - s };
}
/* three-way merge of two single-region edits; overlapping edits keep the local text (last write wins) */
function merge3(base, local, remote) {
  if (local === base) return remote;
  if (remote === base || remote === local) return local;
  const L = diffRegion(base, local), R = diffRegion(base, remote);
  if (L.aEnd <= R.p)
    return base.slice(0, L.p) + local.slice(L.p, L.bEnd) + base.slice(L.aEnd, R.p) + remote.slice(R.p, R.bEnd) + base.slice(R.aEnd);
  if (R.aEnd <= L.p)
    return base.slice(0, R.p) + remote.slice(R.p, R.bEnd) + base.slice(R.aEnd, L.p) + local.slice(L.p, L.bEnd) + base.slice(L.aEnd);
  return local;
}
const Notes = {
  order: [], data: {}, active: store.get("note", null), seq: 0, pending: new Map(), sendTimers: {}, lastTyping: 0, typingTimer: null,
  ed: null,
  init() {
    this.ed = $("#editor");
    this.ed.addEventListener("input", () => this.onInput());
    setupViewport();
    this.ed.addEventListener("keydown", e => {
      if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
        e.preventDefault(); document.execCommand("insertText", false, "\t") || this.insertAtCursor("\t");
      }
    });
    $("#addNote").onclick = () => this.create();
    $$("[data-note]").forEach(b => b.addEventListener("click", () => this.action(b.dataset.note, b)));
  },
  cur() { return this.data[this.active]; },
  syncFull(st) {
    const ids = new Set(st.order.map(n => n.id));
    for (const id of Object.keys(this.data)) if (!ids.has(id)) delete this.data[id];
    for (const n of st.order) {
      const remote = st.texts[n.id] || { text: "", rev: 0, saved: true };
      const d = this.data[n.id];
      if (!d) { this.data[n.id] = { name: n.name, text: remote.text, base: remote.text, rev: remote.rev, savedRev: remote.saved ? remote.rev : -1 }; continue; }
      d.name = n.name;
      const local = n.id === this.active ? this.ed.value : d.text;
      const merged = local === d.base ? remote.text : merge3(d.base, local, remote.text);
      d.base = remote.text; d.rev = remote.rev; d.savedRev = remote.saved ? remote.rev : -1;
      d.text = merged;
      if (merged !== remote.text) this.scheduleSend(n.id, 0);
    }
    this.order = st.order.map(n => n.id);
    if (!this.data[this.active]) this.active = this.order[0];
    this.renderTabs();
    this.applyText(this.cur() ? this.cur().text : "");
    this.updateSaveState();
  },
  onMeta(order) {
    for (const n of order) {
      if (!this.data[n.id]) this.data[n.id] = { name: n.name, text: "", base: "", rev: 0, savedRev: 0 };
      else this.data[n.id].name = n.name;
    }
    this.order = order.map(n => n.id);
    this.renderTabs();
  },
  renderTabs() {
    const box = $("#noteTabs");
    box.replaceChildren(...this.order.map((id, i) => {
      const d = this.data[id];
      const b = el("button", {
        class: "note-tab" + (d.unseen ? " unseen" : ""), role: "tab", "aria-selected": String(id === this.active),
        draggable: deviceKind === "desktop" ? "true" : null, "data-id": id, title: d.name + " (double-click to rename)",
        onclick: () => this.activate(id), ondblclick: () => this.rename(id),
        onkeydown: e => {
          if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
            const j = (i + (e.key === "ArrowRight" ? 1 : -1) + this.order.length) % this.order.length;
            this.activate(this.order[j]); box.children[j].focus();
          } else if (e.key === "F2") this.rename(id);
        },
      }, el("span", { text: d.name }), el("i", { class: "remote-dot" }));
      b.addEventListener("dragstart", e => { e.dataTransfer.setData("text/x-drop-note", id); e.dataTransfer.effectAllowed = "move"; });
      b.addEventListener("dragover", e => { if (e.dataTransfer.types.includes("text/x-drop-note")) { e.preventDefault(); b.classList.add("drag-over"); } });
      b.addEventListener("dragleave", () => b.classList.remove("drag-over"));
      b.addEventListener("drop", e => {
        const from = e.dataTransfer.getData("text/x-drop-note");
        b.classList.remove("drag-over");
        if (from && from !== id) { e.preventDefault(); e.stopPropagation(); this.move(from, this.order.indexOf(id)); }
      });
      return b;
    }));
    const sel = box.querySelector('[aria-selected="true"]'); if (sel) sel.scrollIntoView({ block: "nearest", inline: "nearest" });
  },
  activate(id) {
    if (!this.data[id]) return;
    const prev = this.cur();
    if (prev) prev.text = this.ed.value;
    this.active = id; store.set("note", id);
    this.data[id].unseen = false;
    this.renderTabs();
    this.applyText(this.data[id].text, true);
    this.updateSaveState();
  },
  /* replace editor text while keeping the caret/selection where the user had it */
  applyText(text, reset = false) {
    const ed = this.ed, old = ed.value;
    if (old === text) { this.updateCounts(); return; }
    const focused = document.activeElement === ed;
    if (reset || !focused) { const st = ed.scrollTop; ed.value = text; if (!reset) ed.scrollTop = st; else ed.scrollTop = 0; this.updateCounts(); return; }
    const { p, aEnd, bEnd } = diffRegion(old, text);
    const map = pos => (pos <= p ? pos : pos >= aEnd ? pos + (bEnd - aEnd) : bEnd);
    const s = map(ed.selectionStart), e = map(ed.selectionEnd), dir = ed.selectionDirection, st = ed.scrollTop;
    ed.value = text;
    ed.setSelectionRange(s, e, dir);
    ed.scrollTop = st;
    this.updateCounts();
  },
  onInput() {
    const d = this.cur(); if (!d) return;
    d.text = this.ed.value;
    this.scheduleSend(this.active, 70);
    const now = Date.now();
    if (now - this.lastTyping > 1200) { this.lastTyping = now; wsSend({ type: "typing", id: this.active }); }
    this.updateCounts(); this.updateSaveState();
  },
  scheduleSend(id, ms) {
    clearTimeout(this.sendTimers[id]);
    this.sendTimers[id] = setTimeout(() => this.send(id), ms);
  },
  send(id) {
    const d = this.data[id]; if (!d) return;
    const text = id === this.active ? this.ed.value : d.text;
    if (text === d.base && ![...this.pending.values()].some(p => p.id === id)) return;
    const seq = ++this.seq;
    if (wsSend({ type: "note", id, text, seq })) this.pending.set(seq, { id, text });
  },
  onAck(m) {
    const p = this.pending.get(m.seq); this.pending.delete(m.seq);
    const d = this.data[m.id]; if (!d || !p) return;
    if (m.rev >= d.rev) { d.rev = m.rev; d.base = p.text; }
    this.updateSaveState();
  },
  onSaved(m) { const d = this.data[m.id]; if (d) { d.savedRev = Math.max(d.savedRev, m.rev); this.updateSaveState(); } },
  onRemote(m) {
    let d = this.data[m.id];
    if (!d) return;
    if (m.rev < d.rev) return;  // stale
    const local = m.id === this.active ? this.ed.value : d.text;
    const merged = local === d.base ? m.text : merge3(d.base, local, m.text);
    d.base = m.text; d.rev = m.rev; d.text = merged;
    if (m.id === this.active) this.applyText(merged);
    else { d.unseen = true; this.renderTabs(); }
    if (merged !== m.text) this.scheduleSend(m.id, 30);
    this.updateSaveState();
  },
  onTyping(m) {
    if (m.id !== this.active) return;
    const t = $("#typing");
    t.textContent = `${m.name} is typing…`; t.classList.add("on");
    clearTimeout(this.typingTimer);
    this.typingTimer = setTimeout(() => t.classList.remove("on"), 1800);
  },
  updateCounts() {
    const v = this.ed.value;
    const words = (v.match(/\S+/g) || []).length;
    const full = `${words.toLocaleString()} word${words === 1 ? "" : "s"} · ${v.length.toLocaleString()} char${v.length === 1 ? "" : "s"}`;
    const c = $("#counts");
    c.textContent = innerWidth < 420 ? `${words.toLocaleString()} word${words === 1 ? "" : "s"}` : full;
    c.title = full;
  },
  updateSaveState() {
    const d = this.cur(), s = $("#saveState"); if (!s) return;
    let state = "saved", text = "Saved";
    if (d) {
      const dirty = this.ed.value !== d.base;
      if (conn.state !== "connected" && dirty) { state = "offline"; text = "Not synced (offline)"; }
      else if (dirty || d.savedRev < d.rev) { state = "saving"; text = "Saving…"; }
    }
    s.dataset.state = state; s.textContent = text;
  },
  insertAtCursor(txt) {
    const ed = this.ed, s = ed.selectionStart, e = ed.selectionEnd;
    ed.setRangeText(txt, s, e, "end");
    this.onInput();
  },
  async create() {
    const name = await promptDialog("New note", "Note " + (this.order.length + 1), "Create");
    if (!name) return;
    try {
      const r = await api("POST", "/api/notes", { name });
      this.data[r.id] = this.data[r.id] || { name: r.name, text: "", base: "", rev: r.rev, savedRev: r.rev };
      if (!this.order.includes(r.id)) this.order.push(r.id);
      this.activate(r.id); this.ed.focus();
    } catch (e) { toast(e.message, { kind: "error" }); }
  },
  async rename(id = this.active) {
    const d = this.data[id]; if (!d) return;
    const name = await promptDialog("Rename note", d.name, "Rename");
    if (!name || name === d.name) return;
    try { await api("PUT", `/api/notes/${id}`, { name }); d.name = name; this.renderTabs(); }
    catch (e) { toast(e.message, { kind: "error" }); }
  },
  async remove(id = this.active) {
    const d = this.data[id]; if (!d) return;
    const ok = await confirmDialog("Delete note?", `“${d.name}” and its history will be deleted on every device. This can't be undone.`, "Delete", true);
    if (ok !== "ok") return;
    try { await api("DELETE", `/api/notes/${id}`); toast("Note deleted", { kind: "ok" }); }
    catch (e) { toast(e.message, { kind: "error" }); }
  },
  async move(id, to) {
    const order = this.order.filter(x => x !== id);
    order.splice(Math.max(0, Math.min(order.length, to)), 0, id);
    this.order = order; this.renderTabs();
    try { await api("POST", "/api/notes/order", { order }); } catch (e) { toast(e.message, { kind: "error" }); }
  },
  setLocal(text) {
    this.ed.value = text; this.onInput();
  },
  async action(a, btn) {
    const d = this.cur(); if (!d && a !== "more") return;
    const ed = this.ed;
    if (a === "copy") {
      const ok = await copyText(ed.value);
      toast(ok ? "Copied" : "Couldn't copy. Select the text and copy manually", { kind: ok ? "ok" : "error" });
    } else if (a === "paste") {
      if (navigator.clipboard && navigator.clipboard.readText && window.isSecureContext) {
        try { const t = await navigator.clipboard.readText(); ed.focus(); this.insertAtCursor(t); return; } catch {}
      }
      ed.focus();
      toast(deviceKind === "desktop" ? "Press Ctrl+V to paste here" : "Long-press in the note and choose Paste");
    } else if (a === "clear") {
      if (!ed.value) return;
      const prev = ed.value;
      this.setLocal("");
      toast("Note cleared", { kind: "undo", action: "Undo", ms: 6000, onAction: () => { this.setLocal(prev); } });
    } else if (a === "save") {
      if (S.boot && S.boot.is_host) this.revealOnHost(); else this.downloadTxt();
    } else if (a === "send") {
      this.send(this.active);
      await sleep(150);
      try { const r = await api("POST", `/api/notes/${this.active}/send`); toast(`Sent to Files as ${r.path}`, { kind: "ok" }); }
      catch (e) { toast(e.message, { kind: "error" }); }
    } else if (a === "history") {
      this.showHistory();
    } else if (a === "more") {
      const i = this.order.indexOf(this.active);
      openMenu(btn, [
        { icon: "i-edit", text: "Rename note", onClick: () => this.rename() },
        i > 0 && { icon: "i-arrow-l", text: "Move left", onClick: () => this.move(this.active, i - 1) },
        i < this.order.length - 1 && { icon: "i-arrow-r", text: "Move right", onClick: () => this.move(this.active, i + 1) },
        "-",
        { icon: "i-text", text: prefs.mono ? "Normal font" : "Monospace font", onClick: () => { prefs.mono = !prefs.mono; store.set("mono", prefs.mono); applyEditorPrefs(); $("#prefMono").checked = prefs.mono; } },
        { icon: "i-plus", text: "Larger text", onClick: () => setSize(prefs.size + 1) },
        { icon: "i-minus", text: "Smaller text", onClick: () => setSize(prefs.size - 1) },
        "-",
        { icon: "i-trash", text: "Delete note", danger: true, onClick: () => this.remove() },
      ]);
    }
  },
  async revealOnHost() {
    this.send(this.active);
    await sleep(150);
    try {
      const r = await api("POST", `/api/notes/${this.active}/reveal`);
      toast(`Already saved on this PC: ${r.path}`, { kind: "ok", ms: 6000 });
    } catch (e) { toast(e.message, { kind: "error" }); }
  },
  downloadTxt() {
    const d = this.cur(); if (!d) return;
    const blob = new Blob([this.ed.value], { type: "text/plain;charset=utf-8" });
    const a = el("a", { href: URL.createObjectURL(blob), download: (d.name || "note").replace(/[<>:"/\\|?*]/g, "_") + ".txt" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast("Saved to this device", { kind: "ok" });
  },
  async showHistory() {
    const id = this.active, d = this.cur();
    let list;
    try { list = (await api("GET", `/api/notes/${id}/history`)).history; } catch (e) { toast(e.message, { kind: "error" }); return; }
    const emptyBox = () => el("div", { class: "empty" }, el("div", { class: "empty-ico" }, icon("i-history")), el("strong", { text: "No history yet" }),
      el("p", { text: "Drop keeps a snapshot at most once a minute while you edit (last 50)." }));
    const restore = async h => {
      dlg.close();
      try {
        const r = await api("POST", `/api/notes/${id}/restore`, { snapshot: h.id });
        toast(`Restored version from ${ago(h.time)}`, { kind: "ok", action: "Undo", ms: 7000, onAction: async () => {
          try { await api("POST", `/api/notes/${id}/restore`, { snapshot: r.undo }); } catch (e) { toast(e.message, { kind: "error" }); }
        } });
      } catch (e) { toast(e.message, { kind: "error" }); }
    };
    const body = el("div", { class: "hist-wrap" });
    const ul = el("ul", { class: "hist-list" });
    const count = el("p", { class: "hint" });
    const clearBtn = el("button", { class: "btn sm danger", type: "button", onclick: () => clearAll() }, icon("i-trash"), el("span", { text: "Clear all" }));
    const sync = () => {
      const n = ul.children.length;
      if (!n) { body.replaceChildren(emptyBox()); return; }
      count.textContent = `${n} saved version${n === 1 ? "" : "s"} · tap one to restore it`;
    };
    const removeOne = async (h, li, btn) => {
      btn.disabled = true;
      try { await api("DELETE", `/api/notes/${id}/history/${h.id}`); li.remove(); sync(); toast("Version deleted", { kind: "ok" }); }
      catch (e) { btn.disabled = false; toast(e.message, { kind: "error" }); }
    };
    const clearAll = async () => {
      const n = ul.children.length;
      const ok = await confirmDialog("Clear all history?", `All ${n} saved version${n === 1 ? "" : "s"} of “${d.name}” will be deleted. The note itself stays as it is. This can't be undone.`, "Clear history", true);
      if (ok !== "ok") { this.showHistory(); return; }
      try { const r = await api("DELETE", `/api/notes/${id}/history`); toast(`Cleared ${r.count} version${r.count === 1 ? "" : "s"}`, { kind: "ok" }); }
      catch (e) { toast(e.message, { kind: "error" }); }
    };
    list.forEach(h => {
      const li = el("li", { class: "hist-row" });
      const del = el("button", { class: "icon-btn sm hist-del", type: "button", "aria-label": `Delete version from ${fmtDate(h.time)}`, title: "Delete this version" }, icon("i-trash"));
      del.onclick = ev => { ev.stopPropagation(); removeOne(h, li, del); };
      li.append(el("button", { class: "hist-item", type: "button", onclick: () => restore(h) },
        el("strong", { text: `${fmtDate(h.time)} · ${ago(h.time)}` }), el("span", { text: h.preview.slice(0, 120) || "(empty)" })), del);
      ul.append(li);
    });
    if (list.length) body.append(el("div", { class: "hist-bar" }, count, clearBtn), ul);
    sync();
    openDialog({ title: `History · ${d.name}`, body });
  },
};
function setSize(n) {
  prefs.size = Math.max(12, Math.min(24, n)); store.set("size", prefs.size); applyEditorPrefs();
  $("#prefSize").value = prefs.size; $("#prefSizeOut").textContent = prefs.size + " px";
}

/* ============================================================ file kinds */
const EXT = {
  image: "jpg jpeg png gif webp bmp svg heic heif avif tif tiff ico",
  video: "mp4 mkv mov avi webm m4v wmv flv 3gp mpg mpeg ts",
  audio: "mp3 wav flac aac ogg oga m4a opus wma amr mid midi",
  archive: "zip rar 7z tar gz tgz bz2 xz zst iso dmg cab lz",
  pdf: "pdf",
  doc: "doc docx odt rtf xls xlsx ods csv ppt pptx odp pages numbers key epub",
  code: "js ts jsx tsx py java c cpp h hpp cs go rs rb php html htm css scss json xml yml yaml toml sh bat ps1 sql kt swift dart lua ini cfg",
  apk: "apk apks xapk aab",
  text: "txt md log nfo srt vtt",
};
const KIND = {};
for (const [k, v] of Object.entries(EXT)) v.split(" ").forEach(e => (KIND[e] = k));
const extOf = n => (n.lastIndexOf(".") > 0 ? n.slice(n.lastIndexOf(".") + 1).toLowerCase() : "");
const kindOf = (name, dir) => (dir ? "folder" : KIND[extOf(name)] || "file");
const previewable = k => ["image", "video", "audio", "pdf", "text", "code"].includes(k);
const THUMB = new Set("jpg jpeg png gif webp bmp heic heif avif tif tiff".split(" "));
const NO_THUMB = new Set();

/* ============================================================ file browser */
class Browser {
  constructor(kind, pane, { writable }) {
    this.kind = kind; this.pane = pane; this.writable = writable;
    this.path = store.get(kind + ".path", ""); this.entries = []; this.sel = new Set(); this.limit = 200;
    this.sort = store.get(kind + ".sort", "name"); this.filter = "";
    this.list = $(".list", pane); this.crumbs = $(".crumbs", pane);
    this.selbar = $(".selbar", pane); this.search = $(".search-input", pane); this.sortSel = $(".sort", pane);
    this.sortSel.value = this.sort;
    this.sortSel.onchange = () => { this.sort = this.sortSel.value; store.set(kind + ".sort", this.sort); this.render(); };
    this.search.oninput = debounce(() => { this.filter = this.search.value.trim().toLowerCase(); this.limit = 200; this.render(); }, 80);
    this.search.onkeydown = e => { if (e.key === "Escape") { this.search.value = ""; this.filter = ""; this.render(); } };
    $(".sel-clear", pane).onclick = () => { this.sel.clear(); this.render(); };
    $(".sel-zip", pane).onclick = () => this.download([...this.sel], true);
    const del = $(".sel-del", pane); if (del) del.onclick = () => this.remove([...this.sel]);
    const zh = $(".zip-here", pane); if (zh) zh.onclick = () => this.download([this.path], true);
    this.reloadSoon = debounce(() => this.reload(), 150);
    this.known = null;
  }
  url(ep, params) { return q(`/api/${this.kind}/${ep}`, params); }
  async reload() { return this.load(this.path, true); }
  async load(path, keep = false) {
    try {
      const r = await api("GET", this.url("list", { p: path }));
      this.known = keep && path === this.path ? new Set(this.entries.map(e => e.path)) : null;
      if (!keep || path !== this.path) { this.sel.clear(); this.limit = 200; this.list.scrollTop = 0; }
      this.path = r.path; this.entries = r.entries; store.set(this.kind + ".path", this.path);
      const paths = new Set(this.entries.map(e => e.path));
      for (const p of [...this.sel]) if (!paths.has(p)) this.sel.delete(p);
      this.render();
    } catch (e) {
      if (e.status === 404 && path) return this.load("", false);
      this.entries = []; this.error = e; this.render();
    }
  }
  sorted() {
    let list = this.entries;
    if (this.filter) list = list.filter(e => e.name.toLowerCase().includes(this.filter));
    const cmp = {
      name: (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }),
      new: (a, b) => b.mtime - a.mtime, old: (a, b) => a.mtime - b.mtime,
      big: (a, b) => b.size - a.size, small: (a, b) => a.size - b.size,
    }[this.sort];
    return [...list].sort((a, b) => (a.dir !== b.dir ? (a.dir ? -1 : 1) : cmp(a, b)));
  }
  renderCrumbs() {
    const parts = this.path ? this.path.split("/") : [];
    const rootName = this.kind === "files" ? "Received" : "Shared";
    const items = [el("button", { class: "crumb", text: rootName, "aria-current": parts.length ? null : "page", onclick: () => this.load("") })];
    parts.forEach((p, i) => {
      items.push(icon("i-chev-r", "i crumb-sep"));
      const sub = parts.slice(0, i + 1).join("/");
      items.push(el("button", { class: "crumb", text: p, title: p, "aria-current": i === parts.length - 1 ? "page" : null, onclick: () => this.load(sub) }));
    });
    this.crumbs.replaceChildren(...items);
    this.crumbs.scrollLeft = this.crumbs.scrollWidth;
  }
  render() {
    this.renderCrumbs();
    const n = this.sel.size;
    this.selbar.hidden = n === 0;
    $(".sel-count", this.pane).textContent = `${n} selected`;
    if (this.error && !this.entries.length) {
      const e = this.error; this.error = null;
      if (e.status === 404 && this.kind === "shared") {
        const box = this.empty("i-shared", "No shared folder yet",
          "Shared lets the host PC offer a folder (movies, music, documents…) that every device can browse and download, without anyone being able to change or delete it.");
        if (isHost()) box.append(el("button", { class: "btn primary", text: "Choose a folder to share…", onclick: () => pickSharedFolder() }));
        else box.append(el("p", { text: "The host can turn it on in Settings → Shared folder." }));
        this.list.replaceChildren(box);
      } else this.list.replaceChildren(this.empty("i-info", "Couldn't load", e.message));
      return;
    }
    const items = this.sorted();
    if (!items.length) {
      this.list.replaceChildren(this.filter ? this.empty("i-search", "Nothing matches", `No items named like “${this.filter}” here.`)
        : this.kind === "files" ? this.empty("i-upload", this.path ? "This folder is empty" : "No files yet", deviceKind === "desktop" ? "Drop files or folders here, paste with Ctrl+V, or click Send files." : "Tap + Send to share files from this device.")
        : this.empty("i-shared", "This folder is empty", "Files the host puts in the shared folder appear here."));
      return;
    }
    const frag = document.createDocumentFragment();
    items.slice(0, this.limit).forEach(e => frag.append(this.row(e)));
    if (items.length > this.limit) frag.append(el("div", { class: "more-row" }, el("button", { class: "btn", text: `Show ${Math.min(500, items.length - this.limit)} more (${(items.length - this.limit).toLocaleString()} left)`, onclick: () => { this.limit += 500; this.render(); } })));
    this.list.replaceChildren(frag);
    this.known = null;
  }
  empty(ic, title, text) {
    return el("div", { class: "empty" }, el("div", { class: "empty-ico" }, icon(ic)), el("strong", { text: title }), el("p", { text }));
  }
  row(e) {
    const kind = kindOf(e.name, e.dir), sel = this.sel.has(e.path);
    const cb = el("input", { type: "checkbox", "aria-label": "Select " + e.name });
    cb.checked = sel;
    cb.onclick = ev => { ev.stopPropagation(); cb.checked ? this.sel.add(e.path) : this.sel.delete(e.path); this.render(); };
    let ico;
    const thumbKey = `${this.kind}:${e.path}:${e.mtime}`;
    if (!e.dir && THUMB.has(extOf(e.name)) && !NO_THUMB.has(thumbKey)) {
      ico = el("img", { src: this.url("thumb", { p: e.path }), alt: "", loading: "lazy", decoding: "async" });
      // remember failures so the list doesn't ask the host again on every redraw
      ico.onerror = () => { NO_THUMB.add(thumbKey); ico.replaceWith(icon("ft-" + kind, "ft ft-" + kind)); };
    } else ico = icon("ft-" + kind, "ft ft-" + kind);
    const sub = e.dir ? "Folder · " + fmtDate(e.mtime) : `${fmtBytes(e.size)} · ${fmtDate(e.mtime)}`;
    const acts = el("div", { class: "acts" },
      isHost()
        ? el("button", { class: "icon-btn sm dl-btn", "aria-label": "Show " + e.name + " in folder", title: "Show in folder (it's already on this PC)", onclick: ev => { ev.stopPropagation(); this.reveal(e.path); } }, icon("i-files"))
        : el("button", { class: "icon-btn sm dl-btn", "aria-label": "Download " + e.name, title: e.dir ? "Download as zip" : "Download", onclick: ev => { ev.stopPropagation(); this.download([e.path], e.dir); } }, icon("i-download")),
      el("button", { class: "icon-btn sm", "aria-label": "More actions for " + e.name, onclick: ev => { ev.stopPropagation(); this.itemMenu(ev.currentTarget, e, kind); } }, icon("i-more")));
    const r = el("div", { class: "row" + (sel ? " selected" : "") + (this.known && !this.known.has(e.path) ? " new" : ""), role: "listitem", tabindex: "0", "data-path": e.path },
      el("label", { class: "check", onclick: ev => ev.stopPropagation() }, cb),
      el("div", { class: "ico" }, ico),
      el("div", { class: "meta" }, el("span", { class: "name", text: e.name, title: e.name }), el("span", { class: "sub", text: sub })),
      acts);
    r.onclick = () => this.open(e, kind);
    r.onkeydown = ev => {
      if (ev.key === "Enter") this.open(e, kind);
      else if (ev.key === " ") { ev.preventDefault(); cb.click(); }
      else if (ev.key === "Delete" && this.writable) this.remove([e.path]);
    };
    return r;
  }
  open(e, kind) {
    if (this.sel.size) { this.sel.has(e.path) ? this.sel.delete(e.path) : this.sel.add(e.path); this.render(); return; }
    if (e.dir) return this.load(e.path);
    if (previewable(kind)) return this.preview(e, kind);
    if (isHost()) return this.reveal(e.path);
    this.download([e.path], false);
  }
  async reveal(path) {
    try { const r = await api("POST", `/api/${this.kind}/reveal`, { p: path }); toast(`Opened in File Explorer: ${r.path}`, { kind: "ok", ms: 5000 }); }
    catch (err) { toast(err.message, { kind: "error" }); }
  }
  itemMenu(anchor, e, kind) {
    openMenu(anchor, [
      !e.dir && previewable(kind) && { icon: "i-eye", text: "Preview", onClick: () => this.preview(e, kind) },
      isHost() && { icon: "i-files", text: "Show in folder", onClick: () => this.reveal(e.path) },
      { icon: "i-download", text: isHost() ? (e.dir ? "Download a copy as zip" : "Download a copy") : e.dir ? "Download as zip" : "Download", onClick: () => this.download([e.path], e.dir) },
      e.dir && { icon: "i-files", text: "Open folder", onClick: () => this.load(e.path) },
      { icon: "i-select", text: "Select", onClick: () => { this.sel.add(e.path); this.render(); } },
      this.writable && "-",
      this.writable && { icon: "i-edit", text: "Rename", onClick: () => this.rename(e) },
      this.writable && { icon: "i-trash", text: "Delete", danger: true, onClick: () => this.remove([e.path]) },
    ]);
  }
  download(paths, zip) {
    const href = zip || paths.length > 1 ? q(`/api/${this.kind}/zip`, paths.map(p => ["p", p])) : this.url("dl", { p: paths[0] });
    const a = el("a", { href, download: "" });
    document.body.append(a); a.click(); a.remove();
    toast(zip || paths.length > 1 ? "Preparing zip… the download starts right away" : "Download started", { kind: "ok" });
  }
  async preview(e, kind) {
    const src = this.url("dl", { p: e.path, inline: "1" });
    let media;
    if (kind === "image") media = el("img", { src, alt: e.name });
    else if (kind === "video") media = el("video", { src, controls: true, autoplay: true, playsinline: true, preload: "metadata" });
    else if (kind === "audio") media = el("audio", { src, controls: true, autoplay: true });
    else if (kind === "pdf") media = el("iframe", { src, title: e.name });
    else {
      media = el("pre", { text: "Loading…" });
      fetch(src, { headers: { Range: "bytes=0-262143" } }).then(r => r.text()).then(t => { media.textContent = t + (e.size > 262144 ? "\n\n… (preview shows the first 256 KB)" : ""); }).catch(() => { media.textContent = "Couldn't load preview."; });
    }
    openDialog({
      title: e.name, wide: true, body: el("div", { class: "preview" }, media),
      buttons: [{ text: "Open in new tab", onClick: () => { open(src, "_blank", "noopener"); return false; } },
        { text: "Download", cls: "primary", onClick: () => this.download([e.path], false) }],
      onClose: () => { if (media.pause) media.pause(); media.removeAttribute("src"); },
    });
  }
  async rename(e) {
    const name = await promptDialog("Rename", e.name, "Rename");
    if (!name || name === e.name) return;
    try { await api("POST", "/api/files/rename", { p: e.path, name }); this.reload(); }
    catch (err) { toast(err.message, { kind: "error" }); }
  }
  async remove(paths) {
    if (!paths.length) return;
    try {
      const r = await api("POST", "/api/files/delete", { paths });
      this.entries = this.entries.filter(x => !paths.includes(x.path));
      paths.forEach(p => this.sel.delete(p)); this.render();
      toast(`Deleted ${r.count} item${r.count === 1 ? "" : "s"}`, { kind: "undo", action: "Undo", ms: 8000, onAction: async () => {
        try { await api("POST", "/api/files/undo", { token: r.token }); toast("Restored", { kind: "ok" }); this.reload(); }
        catch (err) { toast(err.message, { kind: "error" }); }
      } });
    } catch (err) { toast(err.message, { kind: "error" }); }
  }
}
let Files, Shared;

const isHost = () => !!(S.boot && S.boot.is_host);
async function pickSharedFolder() {
  try {
    const r = await api("POST", "/api/settings/browse", { initial: "" });
    if (!r.path) return;
    await api("POST", "/api/settings", { changes: { shared_dir: r.path } });
    toast(`Sharing ${r.path} (read-only)`, { kind: "ok" });
    await refreshBoot(); Shared.load("");
  } catch (err) { toast(err.message, { kind: "error" }); }
}

/* ============================================================ uploads */
const CHUNK = 8 * 1024 * 1024, SMALL = 2 * 1024 * 1024, BATCH_FILES = 40, BATCH_BYTES = 16 * 1024 * 1024;
const Up = {
  jobs: [], tasks: [], active: 0, uiTimer: null, seq: 0, groups: [],
  max() { return (S.boot && S.boot.max_parallel_uploads) || 3; },
  async add(items) {
    items = items.filter(x => x && x.file);
    if (!items.length) return;
    const total = items.reduce((a, x) => a + x.file.size, 0);
    try {
      const c = await api("POST", "/api/upload/check", { bytes: total });
      if (!c.ok) { toast(`Not enough space on the host: need ${fmtBytes(total)}, only ${fmtBytes(c.free)} free`, { kind: "error", ms: 7000 }); return; }
    } catch (e) { toast("Can't reach the host: " + e.message, { kind: "error" }); return; }
    const group = { total: items.length, done: 0, failed: 0, jobs: [] };
    this.groups.push(group);
    const jobs = items.map(x => ({
      id: ++this.seq, file: x.file, path: x.path.replace(/^\/+/, ""), size: x.file.size, sent: 0, live: 0,
      status: "queued", uid: null, xhr: null, speed: 0, sample: null, retries: 0, error: "", group, task: null,
    }));
    group.jobs = jobs;
    this.jobs.push(...jobs);
    let batch = null;
    for (const j of jobs) {
      if (j.size <= SMALL) {
        if (!batch || batch.jobs.length >= BATCH_FILES || batch.bytes + j.size > BATCH_BYTES) {
          batch = { type: "batch", jobs: [], bytes: 0, bid: Math.random().toString(36).slice(2) + Date.now().toString(36), status: "queued" };
          this.tasks.push(batch);
        }
        batch.jobs.push(j); batch.bytes += j.size; j.task = batch;
      } else {
        const t = { type: "chunked", jobs: [j], status: "queued" }; j.task = t; this.tasks.push(t);
      }
    }
    this.renderList(); this.pump(); this.startUi();
  },
  pump() {
    while (this.active < this.max()) {
      const t = this.tasks.find(t => t.status === "queued");
      if (!t) break;
      t.status = "running"; this.active++;
      (t.type === "batch" ? this.runBatch(t) : this.runChunked(t)).finally(() => {
        this.active--;
        if (t.status === "running") t.status = "finished";
        this.pump();
      });
    }
  },
  setStatus(j, st, err = "") { j.status = st; j.error = err; this.renderItem(j); this.renderSummarySoon(); },
  renderSummarySoon() {
    if (this._sumQueued) return;
    this._sumQueued = true;
    requestAnimationFrame(() => { this._sumQueued = false; this.renderSummary(); });
  },
  async backoff(j) {
    j.retries++;
    if (j.retries > 40) throw Object.assign(new Error("Gave up after many retries"), { fatal: true });
    this.setStatus(j, "retrying", "Connection lost, retrying…");
    await sleep(Math.min(15000, 600 * 2 ** Math.min(j.retries, 5)));
  },
  async runChunked(t) {
    const j = t.jobs[0];
    if (j.status === "canceled" || j.status === "paused") return;
    this.setStatus(j, "uploading");
    while (true) {
      if (j.status !== "uploading" && j.status !== "retrying") return;
      try {
        if (!j.uid) {
          const fp = `${j.file.name}|${j.size}|${j.file.lastModified}`;
          const r = await api("POST", "/api/upload/init", { path: j.path, size: j.size, fp, mtime: j.file.lastModified });
          j.uid = r.id; j.sent = j.live = r.offset;
          if (r.done) return this.finish(j);
        } else if (j.status === "retrying") {
          const st = await api("GET", `/api/upload/${j.uid}`);
          j.sent = j.live = st.offset;
        }
        if (j.status === "retrying") this.setStatus(j, "uploading");
        while (j.sent < j.size) {
          if (j.status !== "uploading") return;
          const end = Math.min(j.size, j.sent + CHUNK);
          const r = await this.xhr("PUT", `/api/upload/${j.uid}?offset=${j.sent}`, j.file.slice(j.sent, end), j, loaded => { j.live = j.sent + loaded; });
          j.sent = j.live = r.offset; j.retries = 0;
          if (r.done) return this.finish(j);
        }
        return;
      } catch (e) {
        if (e.aborted || j.status === "paused" || j.status === "canceled") return;
        if (e.status === 409 && e.data) { j.sent = j.live = e.data.offset; continue; }
        if (e.status === 404 && j.uid) { j.uid = null; j.sent = j.live = 0; continue; }
        if (e.status && e.status < 500 || e.status === 507) return this.fail(j, e.message);
        try { await this.backoff(j); } catch (e2) { return this.fail(j, e2.message); }
      }
    }
  },
  async runBatch(t) {
    const jobs = t.jobs.filter(j => j.status !== "canceled" && j.status !== "done");
    if (!jobs.length) return;
    jobs.forEach(j => this.setStatus(j, "uploading"));
    while (true) {
      if (t.status !== "running") return;
      const fd = new FormData();
      fd.append("meta", JSON.stringify(jobs.map(j => ({ path: j.path, size: j.size, mtime: j.file.lastModified }))));
      jobs.forEach(j => fd.append("f", j.file, j.file.name));
      try {
        await this.xhr("POST", `/api/upload/batch?batch=${t.bid}`, fd, t, loaded => {
          let left = loaded;
          for (const j of jobs) { j.live = Math.max(0, Math.min(j.size, left)); left -= j.size; }
        });
        jobs.forEach(j => { j.sent = j.live = j.size; this.finish(j); });
        return;
      } catch (e) {
        if (e.aborted || t.status !== "running") return;
        if (e.status && e.status < 500 || e.status === 507) { jobs.forEach(j => this.fail(j, e.message)); return; }
        try { await this.backoff(jobs[0]); jobs.forEach(j => this.setStatus(j, "uploading")); }
        catch (e2) { jobs.forEach(j => this.fail(j, e2.message)); return; }
      }
    }
  },
  xhr(method, url, body, owner, onProgress) {
    return new Promise((res, rej) => {
      const x = new XMLHttpRequest();
      owner.xhr = x;
      x.open(method, url);
      x.upload.onprogress = e => onProgress(e.loaded);
      x.onload = () => {
        owner.xhr = null;
        let d = null; try { d = JSON.parse(x.responseText); } catch {}
        if (x.status >= 200 && x.status < 300) res(d || {});
        else { if (x.status === 401) checkAuth(); rej(Object.assign(new Error((d && d.error) || `HTTP ${x.status}`), { status: x.status, data: d })); }
      };
      x.onerror = x.ontimeout = () => { owner.xhr = null; rej(Object.assign(new Error("Network error"), { network: true })); };
      x.onabort = () => { owner.xhr = null; rej(Object.assign(new Error("Aborted"), { aborted: true })); };
      x.send(body);
    });
  },
  finish(j) {
    if (j.status === "done") return;
    j.sent = j.live = j.size; this.setStatus(j, "done"); j.group.done++; this.groupCheck(j.group);
  },
  fail(j, msg) {
    if (j.status === "done") return;
    this.setStatus(j, "error", msg || "Failed"); j.group.failed++; this.groupCheck(j.group);
  },
  groupCheck(g) {
    const settled = g.jobs.every(j => ["done", "error", "canceled"].includes(j.status));
    if (!settled || g.reported) return;
    g.reported = true;
    this.renderSummary();
    this.autoHideSoon();
    const n = g.jobs.filter(j => j.status === "done").length, bad = g.jobs.filter(j => j.status === "error").length;
    if (n) { wsSend({ type: "sent", count: n }); toast(`Sent ${n} file${n === 1 ? "" : "s"}${bad ? ` · ${bad} failed` : ""}`, { kind: bad ? "error" : "ok" }); }
    else if (bad) toast(`${bad} file${bad === 1 ? "" : "s"} failed`, { kind: "error" });
  },
  pause(j) {
    const t = j.task;
    if (t.type === "batch") { t.status = "paused"; t.xhr && t.xhr.abort(); t.jobs.forEach(x => x.status !== "done" && x.status !== "canceled" && this.setStatus(x, "paused")); }
    else { this.setStatus(j, "paused"); t.status = "paused"; j.xhr && j.xhr.abort(); j.speed = 0; }
  },
  resume(j) {
    const t = j.task;
    if (t.type === "batch") { t.jobs.forEach(x => x.status === "paused" || x.status === "error" ? this.setStatus(x, "queued") : 0); }
    else { if (j.status === "error") { j.group.failed--; j.group.reported = false; } this.setStatus(j, "queued"); }
    if (t.type === "batch") t.jobs.forEach(x => { if (x.group.reported && x.status === "queued") x.group.reported = false; });
    t.status = "queued"; this.pump(); this.startUi();
  },
  cancel(j) {
    const t = j.task;
    const list = t.type === "batch" ? t.jobs.filter(x => x.status !== "done") : [j];
    if (t.type === "batch") { t.status = "canceled"; t.xhr && t.xhr.abort(); } else { t.status = "canceled"; j.xhr && j.xhr.abort(); }
    list.forEach(x => { x.status = "canceled"; this.renderItem(x); });
    if (t.type !== "batch" && j.uid) api("DELETE", `/api/upload/${j.uid}`).catch(() => {});
    list[0] && this.groupCheck(list[0].group);
  },
  busy() { return this.jobs.some(j => ["uploading", "queued", "retrying", "paused"].includes(j.status)); },
  /* once nothing is sending any more, the panel goes away by itself after a few seconds
     (failed files stay so they can be retried). Hovering or touching the panel postpones it. */
  autoHideSoon(ms = 4000) {
    clearTimeout(this.hideTimer);
    if (this.busy()) return;
    if (innerWidth < 768 && this.jobs.every(j => j.status !== "error")) {
      $("#transfers").classList.add("collapsed");
      $("#trToggle").setAttribute("aria-expanded", "false");
      this.renderSummary();
    }
    this.hideTimer = setTimeout(() => {
      if (this.busy()) return;
      const p = $("#transfers");
      const hovering = matchMedia("(hover: hover)").matches && p.matches(":hover");  // touch screens keep :hover stuck after a tap
      if (hovering && !p.hidden) return this.autoHideSoon(2500);
      this.clearFinished();
    }, ms);
  },
  clearFinished() {
    clearTimeout(this.hideTimer);
    this.jobs = this.jobs.filter(j => !["done", "canceled"].includes(j.status));
    this.tasks = this.tasks.filter(t => t.jobs.some(j => this.jobs.includes(j)));
    this.groups = this.groups.filter(g => g.jobs.some(j => this.jobs.includes(j)));
    this.renderList();
  },
  startUi() {
    if (this.uiTimer) return;
    this.uiTimer = setInterval(() => this.tick(), 500);
  },
  tick() {
    const now = performance.now();
    let any = false;
    for (const j of this.jobs) {
      if (j.status !== "uploading") { if (j.status !== "retrying") j.speed = 0; continue; }
      any = true;
      if (!j.sample) { j.sample = { t: now, b: j.live }; continue; }
      const dt = (now - j.sample.t) / 1000;
      if (dt >= 0.45) {
        const inst = Math.max(0, (j.live - j.sample.b) / dt);
        j.speed = j.speed ? j.speed * 0.6 + inst * 0.4 : inst;
        j.sample = { t: now, b: j.live };
      }
      this.renderItem(j);
    }
    this.renderSummary();
    if (!any && !this.jobs.some(j => ["queued", "retrying"].includes(j.status))) { clearInterval(this.uiTimer); this.uiTimer = null; this.renderSummary(); }
  },
  renderSummary() {
    const panel = $("#transfers");
    const jobs = this.jobs;
    panel.hidden = !jobs.length;
    document.body.classList.toggle("has-transfers", !!jobs.length);
    if (!jobs.length) return;
    const live = jobs.filter(j => j.status !== "canceled");
    const total = live.reduce((a, j) => a + j.size, 0), done = live.reduce((a, j) => a + Math.min(j.size, j.live), 0);
    const speed = jobs.reduce((a, j) => a + (j.status === "uploading" ? j.speed : 0), 0);
    const nDone = live.filter(j => j.status === "done").length, nErr = live.filter(j => j.status === "error").length;
    const active = live.some(j => ["uploading", "queued", "retrying"].includes(j.status));
    const pct = total ? done / total : 1;
    $("#trTitle").textContent = active ? `Sending ${nDone} of ${live.length}` : nErr ? `${nErr} failed · ${nDone} sent` : `Sent ${nDone} file${nDone === 1 ? "" : "s"}`;
    $("#trSub").textContent = active ? `${Math.floor(pct * 100)}% · ${fmtBytes(done)} of ${fmtBytes(total)} · ${fmtSpeed(speed)}${speed ? " · " + fmtEta((total - done) / speed) : ""}` : `${fmtBytes(total)} total`;
    $("#trBar").style.transform = `scaleX(${pct})`;
    document.body.style.setProperty("--tr-h", panel.offsetHeight + "px");
  },
  renderList() {
    const ul = $("#trList");
    const shown = this.jobs.slice(-150);
    ul.replaceChildren(...shown.map(j => { j.el = null; return this.itemEl(j); }));
    if (this.jobs.length > shown.length) ul.prepend(el("li", { class: "tr-more", text: `${this.jobs.length - shown.length} earlier items hidden` }));
    this.renderSummary();
  },
  itemEl(j) {
    const kind = kindOf(j.file.name, false);
    const li = el("li", { class: "tr-item" }, icon("ft-" + kind, "ft ft-" + kind),
      el("div", { class: "tr-name", text: j.path, title: j.path }), el("div", { class: "tr-info" }),
      el("div", { class: "bar" }, el("i")), el("div", { class: "tr-acts" }));
    j.el = li; this.renderItem(j);
    return li;
  },
  renderItem(j) {
    const li = j.el; if (!li) return;
    li.dataset.status = j.status;
    const pct = j.size ? Math.min(1, j.live / j.size) : j.status === "done" ? 1 : 0;
    $(".bar > i", li).style.transform = `scaleX(${pct})`;
    const base = `${fmtBytes(Math.min(j.live, j.size))} / ${fmtBytes(j.size)}`;
    $(".tr-info", li).textContent = {
      queued: `Waiting · ${fmtBytes(j.size)}`, uploading: `${base} · ${fmtSpeed(j.speed)}${j.speed ? " · " + fmtEta((j.size - j.live) / j.speed) : ""}`,
      paused: `Paused · ${base}`, retrying: `${j.error} · ${base}`, done: `Done · ${fmtBytes(j.size)}`, error: j.error || "Failed", canceled: "Canceled",
    }[j.status] || "";
    const acts = $(".tr-acts", li);
    const b = (ic, label, fn) => el("button", { class: "icon-btn sm", "aria-label": `${label} ${j.file.name}`, title: label, onclick: fn }, icon(ic));
    const want = j.status;
    if (acts.dataset.for === want) return;
    acts.dataset.for = want;
    acts.replaceChildren(...(
      want === "uploading" || want === "queued" || want === "retrying" ? [b("i-pause", "Pause", () => this.pause(j)), b("i-close", "Cancel", () => this.cancel(j))]
        : want === "paused" ? [b("i-play", "Resume", () => this.resume(j)), b("i-close", "Cancel", () => this.cancel(j))]
          : want === "error" ? [b("i-retry", "Retry", () => this.resume(j)), b("i-close", "Remove", () => this.cancel(j))] : []));
  },
};

/* gather files from inputs, drag & drop (folders included) and paste */
async function walkEntry(entry, prefix, out) {
  if (entry.isFile) {
    const f = await new Promise((res, rej) => entry.file(res, rej)).catch(() => null);
    if (f) out.push({ file: f, path: prefix + f.name });
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    let batch;
    do {
      batch = await new Promise((res, rej) => reader.readEntries(res, rej)).catch(() => []);
      for (const e of batch) await walkEntry(e, prefix + entry.name + "/", out);
    } while (batch.length);
  }
}
async function filesFromDataTransfer(dt) {
  const out = [];
  const entries = Array.from(dt.items || []).filter(i => i.kind === "file").map(i => (i.webkitGetAsEntry ? i.webkitGetAsEntry() : null));
  if (entries.length && entries.every(Boolean)) { for (const e of entries) await walkEntry(e, "", out); return out; }
  return Array.from(dt.files || []).map(f => ({ file: f, path: f.name }));
}
function sendFromInput(input) {
  const list = Array.from(input.files || []).map(f => ({ file: f, path: f.webkitRelativePath || f.name }));
  input.value = "";
  if (list.length) { Up.add(list); if (S.view !== "files" && innerWidth < 768) go("files"); }
}
function setupDrop() {
  const ov = $("#dropOverlay");
  let depth = 0;
  const hasFiles = e => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
  addEventListener("dragenter", e => { if (!hasFiles(e)) return; e.preventDefault(); depth++; ov.classList.add("on"); });
  addEventListener("dragover", e => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
  addEventListener("dragleave", e => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) ov.classList.remove("on"); });
  addEventListener("drop", async e => {
    if (!hasFiles(e)) return;
    e.preventDefault(); depth = 0; ov.classList.remove("on");
    const list = await filesFromDataTransfer(e.dataTransfer);
    if (list.length) Up.add(list);
  });
  document.addEventListener("paste", e => {
    const files = Array.from(e.clipboardData ? e.clipboardData.files : []);
    if (!files.length) return;
    if (isEditable(e.target) && e.target.id !== "editor") return;
    e.preventDefault();
    const stamp = new Date().toISOString().slice(0, 19).replace(/[T:]/g, "-");
    Up.add(files.map((f, i) => {
      const generic = /^image\.\w+$/i.test(f.name) || !f.name;
      const name = generic ? `Pasted ${stamp}${files.length > 1 ? "-" + (i + 1) : ""}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}` : f.name;
      return { file: f, path: name };
    }));
  });
}
function chooseSend() {
  const body = el("div", { class: "sheet-actions" },
    el("button", { class: "sheet-btn", onclick: () => { dlg.close(); $("#pickFiles").click(); } }, icon("i-upload"), el("span", { text: "Files" })),
    el("button", { class: "sheet-btn", onclick: () => { dlg.close(); $("#pickFolder").click(); } }, icon("i-folder-up"), el("span", { text: "Folder" })));
  openDialog({ title: "Send to all devices", body });
}

/* ============================================================ connect panel / QR */
const qrCache = new Map();
async function qrSvg(text) {
  if (qrCache.has(text)) return qrCache.get(text);
  const r = await fetch(q("/api/qr.svg", { text }), { credentials: "same-origin" });
  const svg = r.ok ? await r.text() : "";
  qrCache.set(text, svg);
  return svg;
}
function connectInfo() {
  const c = S.boot && S.boot.connect; if (!c) return null;
  let ip = store.get("ip", null);
  if (!c.ips.includes(ip)) ip = c.ips.includes(c.current_host) ? c.current_host : c.ips[0];
  return { ...c, ip, url: c.urls[ip] };
}
function buildConnect(container, big = true) {
  const c = connectInfo(); if (!c) return;
  const box = el("span", { class: "qr-box" });
  const linkInput = el("input", { type: "text", readonly: true, value: c.url, "aria-label": "Link", onfocus: e => e.target.select() });
  const select = c.ips.length > 1 ? el("select", { "aria-label": "Network address", onchange: e => { store.set("ip", e.target.value); refreshConnect(); } },
    c.ips.map(ip => { const o = el("option", { value: ip, text: ip }); if (ip === c.ip) o.selected = true; return o; })) : null;
  const noNetwork = c.ips.length === 1 && c.ips[0] === "127.0.0.1";
  const parts = [
    el("div", { class: big ? "qr-large" : "" }, box),
    el("div", { class: "link-box" }, linkInput, el("button", { class: "btn primary", type: "button", onclick: async () => {
      const ok = await copyText(c.url); toast(ok ? "Link copied" : "Copy failed. Select the link and copy it", { kind: ok ? "ok" : "error" });
    } }, icon("i-link"), el("span", { text: "Copy" }))),
    select && el("div", { class: "field" }, el("label", { text: "This PC has several network addresses. Pick the one on your Wi-Fi:" }), select),
    noNetwork
      ? el("p", { class: "hint warn-text", text: "This PC isn't connected to a network yet. Connect it to Wi-Fi or a cable; the code updates by itself." })
      : el("p", { class: "hint", text: `Address ${c.ip} · Open the camera on your phone and point it at the code. Both devices must be on the same Wi-Fi or hotspot.` }),
    el("p", { class: "hint warn-text", text: "Phone says \u201csite can't be reached\u201d? On Android 16/17 allow the browser to use your home network: Settings → Apps → Chrome → Permissions → Local network → Allow. More fixes: Settings → Phone can't connect?" }),
  ];
  container.replaceChildren(...parts.filter(Boolean));  // replaceChildren would print a null as the text "null"
  qrSvg(c.url).then(s => { box.innerHTML = s; });
}
function refreshConnect() {
  const c = connectInfo(); if (!c) return;
  qrSvg(c.url).then(s => { $("#qrSide").innerHTML = s; });
  buildConnect($("#connectCard"));
}
function showConnect() {
  const body = el("div", { class: "connect-body" });
  openDialog({ title: "Connect a device", body });
  buildConnect(body);
}

/* ============================================================ settings */
const Settings = {
  data: null,
  init() {
    const name = $("#prefName"), nameSave = $("#prefNameSave");
    name.value = prefs.name;
    const saveName = () => {
      const v = name.value.trim().slice(0, 40) || defaultName();
      name.value = v; nameSave.disabled = true;
      if (v === prefs.name) return;
      prefs.name = v; store.set("name", v);
      wsSend({ type: "hello", name: v, kind: deviceKind, did: DID });
      toast("Device name saved", { kind: "ok" });
    };
    name.addEventListener("input", () => { nameSave.disabled = name.value.trim() === prefs.name; });
    name.addEventListener("change", saveName);
    $("#prefNameForm").addEventListener("submit", e => { e.preventDefault(); saveName(); name.blur(); });
    $$("#themeSeg [data-theme-opt]").forEach(b => b.onclick = () => setTheme(b.dataset.themeOpt));
    const snd = $("#prefSound"); snd.checked = prefs.sound;
    snd.onchange = () => { prefs.sound = snd.checked; store.set("sound", prefs.sound); if (prefs.sound) chime(); };
    const mono = $("#prefMono"); mono.checked = prefs.mono;
    mono.onchange = () => { prefs.mono = mono.checked; store.set("mono", prefs.mono); applyEditorPrefs(); };
    const size = $("#prefSize"); size.value = prefs.size; $("#prefSizeOut").textContent = prefs.size + " px";
    size.oninput = () => setSize(+size.value);
    $("#hostForm").addEventListener("submit", e => { e.preventDefault(); this.save(); });
    $("#unlockForm").addEventListener("submit", e => { e.preventDefault(); this.unlock(); });
    $("#regenKey").onclick = () => this.regen();
    $("#pwRemove").onclick = () => this.removePw();
    $("#restartBtn").onclick = () => this.restart();
    $("#openStorage").onclick = () => api("POST", "/api/open_storage").catch(e => toast(e.message, { kind: "error" }));
    $("#lockAgain").onclick = async () => { await api("POST", "/api/settings/lock"); this.load(); };
    $$("[data-browse]").forEach(b => b.onclick = () => this.browse(b.dataset.browse));
    $("#speedBtn").onclick = () => speedTest();
    $("#quitBtn").onclick = () => this.quit();
  },
  async load() {
    let d;
    try { d = await api("GET", "/api/settings"); } catch (e) { return; }
    this.data = d;
    const s = d.settings, form = $("#hostForm");
    $$("[data-key]", form).forEach(inp => {
      const v = s[inp.dataset.key];
      if (inp.type === "checkbox") inp.checked = !!v; else inp.value = v == null ? "" : v;
      inp.disabled = !d.can_edit;
    });
    $("#s_access_key").value = s.access_key;
    $("#s_password").value = ""; $("#s_password").disabled = !d.can_edit;
    $("#pwState").textContent = s.has_password ? "(set)" : "(off)";
    $("#pwRemove").hidden = !s.has_password;
    form.classList.toggle("locked", !d.can_edit);
    $("#autostartRow").hidden = !d.autostart_supported;
    $$("[data-browse]").forEach(b => (b.hidden = !d.native_picker));
    $("#openStorage").hidden = !d.is_host;
    $("#diagCard").hidden = !d.is_host;
    if (d.is_host) loadDiag();
    fillDownloadGuide(d);
    $("#quitRow").hidden = !d.is_host;
    $("#lockAgain").hidden = d.is_host || !d.can_edit;
    $("#hostBadge").textContent = d.is_host ? "This computer" : d.can_edit ? "Unlocked" : "Locked";
    $("#lockbox").hidden = d.can_edit;
    $("#lockText").textContent = s.has_password ? "Enter the host password to change these settings from this device." : "These settings can only be changed on the host computer (set a password there to allow changes from other devices).";
    $("#unlockForm").hidden = !s.has_password;
    $("#restartBar").hidden = !d.restart_needed;
    $("#aboutText").textContent = `Drop ${d.version} · Storage: ${d.settings.storage_dir} · Port ${d.actual_port}`;
  },
  changes() {
    const s = this.data.settings, out = {};
    $$("#hostForm [data-key]").forEach(inp => {
      const k = inp.dataset.key;
      let v = inp.type === "checkbox" ? inp.checked : inp.type === "number" ? (inp.value === "" ? s[k] : Number(inp.value)) : inp.value.trim();
      if (v !== s[k]) out[k] = v;
    });
    const pw = $("#s_password").value;
    if (pw) out.password = pw;
    return out;
  },
  async save(extra = {}) {
    if (!this.data || !this.data.can_edit) return;
    const changes = { ...this.changes(), ...extra };
    if (!Object.keys(changes).length) { toast("Nothing changed"); return; }
    let move = false;
    if ("storage_dir" in changes) {
      const r = await confirmDialog("Move existing files?", `Move your received files and notes from “${this.data.settings.storage_dir}” to “${changes.storage_dir}”?`, "Yes, move them", false, { text: "No, start empty", value: "no" });
      if (r === "cancel" || r === "") return;
      move = r === "ok";
    }
    const btn = $("#hostSave"); btn.disabled = true;
    try {
      const d = await api("POST", "/api/settings", { changes, move_files: move });
      toast("Settings saved", { kind: "ok" });
      this.data = d; await this.load(); await refreshBoot();
      if ("access_key" in changes || "password" in changes) qrCache.clear(), refreshConnect();
    } catch (e) {
      const f = e.data && e.data.fields;
      toast(f ? Object.entries(f).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join("; ") : e.message, { kind: "error", ms: 6000 });
    } finally { btn.disabled = false; }
  },
  async unlock() {
    try { await api("POST", "/api/settings/unlock", { password: $("#unlockPw").value }); $("#unlockPw").value = ""; toast("Unlocked", { kind: "ok" }); this.load(); }
    catch (e) { toast(e.message, { kind: "error" }); }
  },
  async quit() {
    const ok = await confirmDialog("Quit Drop?", "Drop stops on this PC and other devices are disconnected until you start Drop.exe again. Notes are saved first.", "Quit Drop", true);
    if (ok !== "ok") return;
    try { await api("POST", "/api/quit"); } catch (e) { toast(e.message, { kind: "error" }); return; }
    toast("Drop has stopped. Double-click Drop.exe to start it again.", { ms: 60000 });
  },
  async regen() {
    const ok = await confirmDialog("New access key?", "The link and QR code change. Every other device is disconnected and must scan the new code.", "Regenerate", true);
    if (ok !== "ok") return;
    try { await api("POST", "/api/settings/regen_key"); qrCache.clear(); await refreshBoot(); await this.load(); showConnect(); }
    catch (e) { toast(e.message, { kind: "error" }); }
  },
  async removePw() {
    const ok = await confirmDialog("Remove password?", "Anyone with the link or QR code can open Drop without a password.", "Remove", true);
    if (ok === "ok") this.save({ password: "" });
  },
  async browse(id) {
    const inp = $("#" + id);
    try { const r = await api("POST", "/api/settings/browse", { initial: inp.value }); if (r.path) inp.value = r.path; }
    catch (e) { toast(e.message, { kind: "error" }); }
  },
  async restart() {
    const port = this.data.settings.port;
    try { await api("POST", "/api/restart"); } catch (e) { toast(e.message, { kind: "error" }); return; }
    toast("Restarting Drop…", { ms: 8000 });
    const target = `${location.protocol}//${location.hostname}:${port}/`;
    for (let i = 0; i < 40; i++) {
      await sleep(700);
      try { const r = await fetch(target + "favicon.svg", { mode: "no-cors", cache: "no-store" }); if (r) { location.href = target; return; } } catch {}
    }
    toast("Drop didn't come back. Start it again from the Start menu or Drop.exe", { kind: "error", ms: 8000 });
  },
};

function fillDownloadGuide(d) {
  const box = $("#dlGuide"); if (!box) return;
  const isEdge = /Edg\//.test(ua), isFirefox = /Firefox/.test(ua), isSamsung = /SamsungBrowser/.test(ua), isAndroid = /Android/.test(ua);
  let steps;
  if (d.is_host) {
    steps = [`You're on the host PC: received files are already saved in <b>${escapeHtml(d.settings.storage_dir)}\\Received</b> and notes in <b>${escapeHtml(d.settings.storage_dir)}\\Notes</b>.`,
      "So here, the download button becomes <b>Show in folder</b>: it opens File Explorer at the file instead of making a second copy in Downloads."];
  } else {
    const how = isSamsung ? "Samsung Internet → ☰ menu → <b>Settings → Sites and downloads → Save downloaded files to</b>."
      : isAndroid ? "Chrome → ⋮ menu → <b>Settings → Downloads</b> → turn on <b>Ask where to download files</b> (or pick <b>Download location</b>)."
      : isFirefox ? "Firefox → ☰ → <b>Settings → General → Files and Applications</b> → <b>Save files to</b> → Browse…, or tick <b>Always ask you where to save files</b>."
      : isEdge ? "Edge → ⋯ → <b>Settings → Downloads → Location → Change</b>, or turn on <b>Ask me what to do with each download</b>."
      : "Chrome → ⋮ → <b>Settings → Downloads → Location → Change</b>, or turn on <b>Ask where to save each file before downloading</b>.";
    steps = ["Files you download on this device are saved by <b>this browser</b>, into its download folder (usually <b>Downloads</b>). The storage folder in Host settings is on the host PC, not on this device.",
      "A web page isn't allowed to pick a folder on your device by itself (browsers block that on local http pages for safety). You choose the folder once in the browser:",
      how];
  }
  box.replaceChildren(...steps.map(t => { const li = el("li"); li.innerHTML = t; return li; }));
}
function escapeHtml(t) { return String(t).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
async function loadDiag() {
  let d;
  try { d = await api("GET", "/api/diag"); } catch { return; }
  $("#diagAddr").textContent = `Other devices must open http://${d.ips[0]}:${d.port}/ — attempts from them appear below within a second.`;
  const ul = $("#diagList");
  if (!d.events.length) { ul.replaceChildren(el("li", { class: "muted small", text: "No visits from other devices since Drop started. If a phone shows \u201csite can't be reached\u201d and nothing appears here, the phone never reached this PC (see Troubleshooting in WALKTHROUGH.md)." })); return; }
  ul.replaceChildren(...d.events.slice(0, 30).map(ev => el("li", { class: "diag-item" + (ev.ok ? " ok" : " bad") },
    el("span", { class: "dot" }),
    el("span", { class: "diag-main" }, el("strong", { text: ev.text }), el("span", { class: "muted small", text: `${ev.ip}${ev.device ? " · " + ev.device : ""} · ${ago(ev.t)}` })))));
}
setInterval(() => { if (S.view === "settings" && isHost() && document.visibilityState === "visible") loadDiag(); }, 4000);

async function speedTest() {
  const btn = $("#speedBtn"), bar = $("#spBar"), MB = 100;
  btn.disabled = true; $("#spDown").textContent = "…"; $("#spUp").textContent = "—";
  try {
    let t0 = performance.now(), got = 0;
    const r = await fetch(`/api/speed/down?mb=${MB}&_=${Date.now()}`, { cache: "no-store" });
    const reader = r.body.getReader();
    while (true) {
      const { done, value } = await reader.read(); if (done) break;
      got += value.length; bar.style.transform = `scaleX(${got / (MB * 1048576) / 2})`;
      $("#spDown").textContent = fmtSpeed(got / ((performance.now() - t0) / 1000));
    }
    $("#spDown").textContent = fmtSpeed(got / ((performance.now() - t0) / 1000));
    const chunk = new Uint8Array(1048576);
    const blob = new Blob(Array(MB).fill(chunk));
    $("#spUp").textContent = "…";
    t0 = performance.now();
    await new Promise((res, rej) => {
      const x = new XMLHttpRequest(); x.open("POST", "/api/speed/up");
      x.upload.onprogress = e => { bar.style.transform = `scaleX(${0.5 + e.loaded / blob.size / 2})`; $("#spUp").textContent = fmtSpeed(e.loaded / ((performance.now() - t0) / 1000)); };
      x.onload = res; x.onerror = rej; x.send(blob);
    });
    $("#spUp").textContent = fmtSpeed(blob.size / ((performance.now() - t0) / 1000));
    bar.style.transform = "scaleX(1)";
  } catch (e) { toast("Speed test failed: " + e.message, { kind: "error" }); }
  finally { btn.disabled = false; }
}

/* ============================================================ layout */
const TITLES = { notes: "Notes", files: "Files", shared: "Shared", settings: "Settings" };
function go(view) {
  S.view = view; store.set("view", view);
  $("#app").dataset.view = view;
  updateTitle();
  $$("[data-go]").forEach(b => b.toggleAttribute("aria-current", false));
  $$(`[data-go="${view}"]`).forEach(b => b.setAttribute("aria-current", "page"));
  if (view === "settings") Settings.load();
  if (view === "shared") Shared.reload();
}
function updateTitle() {
  const v = S.view;
  $("#viewTitle").textContent = S.split && innerWidth >= 768 && (v === "notes" || v === "files") ? "Notes & Files" : TITLES[v];
}
function setSplit(on) {
  S.split = !!on; store.set("split_on", S.split);
  $("#app").classList.toggle("split", S.split);
  $("#splitBtn").setAttribute("aria-pressed", String(S.split));
  $("#splitBtn").title = S.split ? "Show one view at a time (Ctrl+\\)" : "Side by side (Ctrl+\\)";
  updateTitle();
}
function setupSplitter() {
  const sp = $("#splitter"), ws = $("#workspace");
  const saved = store.get("split", 50);
  ws.style.setProperty("--split", saved + "%");
  let dragging = false;
  sp.addEventListener("pointerdown", e => { dragging = true; sp.setPointerCapture(e.pointerId); sp.classList.add("dragging"); });
  sp.addEventListener("pointermove", e => {
    if (!dragging) return;
    const r = ws.getBoundingClientRect();
    const pct = Math.max(25, Math.min(75, ((e.clientX - r.left) / r.width) * 100));
    ws.style.setProperty("--split", pct.toFixed(1) + "%");
  });
  const end = () => { if (!dragging) return; dragging = false; sp.classList.remove("dragging"); store.set("split", parseFloat(ws.style.getPropertyValue("--split"))); };
  sp.addEventListener("pointerup", end); sp.addEventListener("pointercancel", end);
  sp.addEventListener("keydown", e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const cur = parseFloat(ws.style.getPropertyValue("--split")) || 50;
    const pct = Math.max(25, Math.min(75, cur + (e.key === "ArrowLeft" ? -3 : 3)));
    ws.style.setProperty("--split", pct + "%"); store.set("split", pct);
  });
  sp.addEventListener("dblclick", () => { ws.style.setProperty("--split", "50%"); store.set("split", 50); });
}
function setupShortcuts() {
  addEventListener("keydown", e => {
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "s") { e.preventDefault(); if (S.boot && S.boot.is_host) Notes.revealOnHost(); else Notes.downloadTxt(); }
    else if (mod && e.key === "\\") { e.preventDefault(); setSplit(!S.split); }
    else if (mod && e.key.toLowerCase() === "k") {
      e.preventDefault();
      const b = S.view === "shared" ? Shared : Files;
      if (S.view !== "shared" && S.view !== "files" && !(S.split && S.view === "notes" && innerWidth >= 768)) go("files");
      b.search.focus(); b.search.select();
    } else if (e.key === "Escape" && !dlg.open) {
      closeMenu();
      if (Files.sel.size || Shared.sel.size) { Files.sel.clear(); Shared.sel.clear(); Files.render(); Shared.render(); }
    }
  });
}
async function refreshBoot() {
  try { S.boot = await api("GET", "/api/bootstrap"); } catch { return; }
  const b = S.boot;
  $("#hostName").textContent = b.host_name;
  document.title = `Drop · ${b.host_name}`;
  const showShared = b.has_shared || b.is_host;
  $$('[data-go="shared"]').forEach(x => (x.hidden = !showShared));
  $(".tabbar").style.setProperty("--tabs", showShared ? 4 : 3);
  if (!showShared && S.view === "shared") go("files");
  $("#firewallBanner").hidden = !(b.is_host && !store.get("fwDismissed", false));
  refreshConnect();
  // no network yet (e.g. Drop started at Windows login before Wi-Fi): check again shortly
  clearTimeout(S.bootTimer);
  if (b.connect.ips.length === 1 && b.connect.ips[0] === "127.0.0.1") S.bootTimer = setTimeout(refreshBoot, 5000);
}

/* ============================================================ boot */
async function boot() {
  setTheme(prefs.theme); applyEditorPrefs();
  Notes.init();
  Files = new Browser("files", $("#pane-files"), { writable: true });
  Shared = new Browser("shared", $("#pane-shared"), { writable: false });
  $$("[data-go]").forEach(b => b.addEventListener("click", () => go(b.dataset.go)));
  $$('[data-action="connect"]').forEach(b => b.addEventListener("click", showConnect));
  $("#fab").onclick = chooseSend;
  $("#splitBtn").onclick = () => setSplit(!S.split);
  setSplit(S.split);
  $(".send-files").onclick = () => $("#pickFiles").click();
  $(".send-folder").onclick = () => $("#pickFolder").click();
  $("#pickFiles").onchange = e => sendFromInput(e.target);
  $("#pickFolder").onchange = e => sendFromInput(e.target);
  $("#trToggle").onclick = () => { const p = $("#transfers"); p.classList.toggle("collapsed"); $("#trToggle").setAttribute("aria-expanded", String(!p.classList.contains("collapsed"))); Up.renderSummary(); };
  $("#trClose").onclick = () => Up.clearFinished();
  $("#fwDismiss").onclick = () => { store.set("fwDismissed", true); $("#firewallBanner").hidden = true; };
  if (!("webkitdirectory" in document.createElement("input"))) $(".send-folder").hidden = true;
  setupDrop(); setupSplitter(); setupShortcuts();
  if (deviceKind !== "desktop") $$(".search-input").forEach(i => (i.placeholder = "Search"));
  addEventListener("resize", debounce(() => Notes.updateCounts(), 150));
  await refreshBoot();
  if (!prefs.name) { prefs.name = S.boot && S.boot.is_host ? S.boot.host_name : defaultName(); store.set("name", prefs.name); }
  Settings.init();
  go(S.view in TITLES ? S.view : "notes");
  addEventListener("resize", debounce(updateTitle, 120));
  connect();
  Files.load(Files.path);
}
addEventListener("beforeunload", e => {
  if (Up.jobs.some(j => ["uploading", "queued", "retrying"].includes(j.status))) { e.preventDefault(); e.returnValue = ""; }
});
boot();
})();
