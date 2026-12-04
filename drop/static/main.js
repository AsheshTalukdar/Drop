/* Drop: layout, keyboard shortcuts and start-up. Loaded last. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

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
    else if (mod && e.shiftKey && e.key.toLowerCase() === "f") { e.preventDefault(); if (S.view !== "notes" && !(S.split && innerWidth >= 768)) go("notes"); Notes.search(); }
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
  (b.pending_devices || []).forEach(d => Devices.ask(d));  // devices that knocked while no Drop page was open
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
  $("#linkBtn").onclick = () => Links.dialog();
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
