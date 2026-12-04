/* Drop: connect panel, settings, speed test. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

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
    c.local_url && !noNetwork && el("div", { class: "field" },
      el("label", { text: "Or use this name: it stays the same when the router gives the PC a new address" }),
      el("div", { class: "link-box" }, el("input", { type: "text", readonly: true, value: c.local_url, "aria-label": "Name link", onfocus: e => e.target.select() }),
        el("button", { class: "btn", type: "button", onclick: async () => {
          const ok = await copyText(c.local_url); toast(ok ? "Link copied" : "Copy failed. Select the link and copy it", { kind: ok ? "ok" : "error" });
        } }, icon("i-link"), el("span", { text: "Copy" }))),
      el("p", { class: "hint", text: "Works on most phones and computers. If it doesn't open on a phone, use the QR code above." })),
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
    $("#approveNew").onchange = e => Devices.setApproval(e.target.checked);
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
    Devices.load();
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

/* ============================================================ known devices (host) */
const Devices = {
  asked: new Set(),
  label(d) { return d.name || d.agent || "A device"; },
  canManage() { return !!(S.boot && (S.boot.is_host || S.boot.admin)); },
  async load() {
    const card = $("#devicesCard");
    if (!Settings.data || !Settings.data.can_edit) { card.hidden = true; return; }
    let d;
    try { d = await api("GET", "/api/devices"); } catch { card.hidden = true; return; }
    card.hidden = false;
    $("#approveNew").checked = !!d.approve_new_devices;
    this.render(d.devices);
  },
  render(list) {
    const ul = $("#devList");
    if (!list.length) { ul.replaceChildren(el("li", { class: "muted small", text: "No other device has opened Drop yet." })); return; }
    ul.replaceChildren(...list.map(d => {
      const where = [d.agent, d.ip, d.status === "pending" ? "waiting for your OK" : d.online ? "online now" : "last seen " + ago(d.last_seen)].filter(Boolean).join(" · ");
      const acts = d.status === "pending"
        ? [el("button", { class: "btn sm primary", type: "button", text: "Allow", onclick: () => this.allow(d) }),
           el("button", { class: "btn sm", type: "button", text: "Refuse", onclick: () => this.remove(d, true) })]
        : [el("button", { class: "btn sm danger", type: "button", text: "Remove", onclick: () => this.remove(d) })];
      return el("li", { class: "dev-row" + (d.status === "pending" ? " pending" : "") },
        icon(d.kind === "phone" ? "i-phone" : d.kind === "tablet" ? "i-tablet" : "i-desktop"),
        el("span", { class: "dmeta" }, el("span", { class: "dname", text: this.label(d) }), el("span", { class: "dwhere", text: where })),
        d.online ? el("span", { class: "online", "aria-label": "online" }) : null,
        el("span", { class: "dev-acts" }, acts));
    }));
  },
  changed() { if (S.view === "settings") this.load(); },
  /* a new device is waiting: ask right away (or leave a message if a dialog is already open) */
  ask(d) {
    if (!this.canManage() || this.asked.has(d.pid)) return;
    this.asked.add(d.pid);
    chime();
    this.changed();
    if (dlg.open) { toast(`${this.label(d)} wants to join Drop`, { action: "Review", ms: 30000, onAction: () => this.prompt(d) }); return; }
    this.prompt(d);
  },
  prompt(d) {
    const body = el("div", { class: "approve" },
      el("div", { class: "approve-dev" }, icon(d.kind === "phone" ? "i-phone" : "i-desktop"),
        el("span", { class: "dmeta" }, el("strong", { text: this.label(d) }), el("span", { class: "muted small", text: `${d.ip} · just now` }))),
      el("p", { text: "This device opened your Drop link and is waiting. Allow it only if it's yours or someone you trust." }));
    openDialog({ title: "Allow a new device?", body, buttons: [
      { text: "Don't allow", value: "no", onClick: () => { this.remove(d, true, true); } },
      { text: "Allow", value: "yes", cls: "primary", onClick: () => { this.allow(d); } },
    ] });
  },
  async allow(d) {
    try { await api("POST", `/api/devices/${d.pid}/allow`); toast(`${this.label(d)} can now use Drop`, { kind: "ok" }); }
    catch (e) { toast(e.message, { kind: "error" }); }
    this.changed();
  },
  async remove(d, refuse = false, quiet = false) {
    if (!quiet && !refuse) {
      const ok = await confirmDialog(`Remove ${this.label(d)}?`, "It is signed out right away. To come back it has to scan the QR code (or open the link) again.", "Remove", true);
      if (ok !== "ok") return;
    }
    try { await api("POST", `/api/devices/${d.pid}/remove`); toast(refuse ? "Not allowed" : `${this.label(d)} removed`, { kind: "ok" }); }
    catch (e) { toast(e.message, { kind: "error" }); }
    this.changed();
  },
  async setApproval(on) {
    try {
      await api("POST", "/api/settings", { changes: { approve_new_devices: on } });
      toast(on ? "New devices now need your OK" : "New devices can join with the link or QR code", { kind: "ok" });
    } catch (e) { $("#approveNew").checked = !on; toast(e.message, { kind: "error" }); }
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
