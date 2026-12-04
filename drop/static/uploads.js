/* Drop: sending files (resumable uploads), drag & drop, the transfer panel. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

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
    const to = Targets.current();  // "" = everyone, or the did of one device
    const group = { total: items.length, done: 0, failed: 0, jobs: [], to, toName: to ? Targets.name(to) : "" };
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
          if (r.done) { j.dest = r.path; return this.finish(j); }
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
          if (r.done) { j.dest = r.path; return this.finish(j); }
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
        const r = await this.xhr("POST", `/api/upload/batch?batch=${t.bid}`, fd, t, loaded => {
          let left = loaded;
          for (const j of jobs) { j.live = Math.max(0, Math.min(j.size, left)); left -= j.size; }
        });
        const res = (r && r.files) || [];
        jobs.forEach((j, i) => { j.dest = (res[i] && res[i].path) || j.path; j.sent = j.live = j.size; this.finish(j); });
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
      x.setRequestHeader("X-Drop-From", encodeURIComponent(prefs.name || ""));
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
    const ok = g.jobs.filter(j => j.status === "done"), n = ok.length, bad = g.jobs.filter(j => j.status === "error").length;
    if (n) {
      // for one device: the top-level items it should download (a folder once, not each file in it)
      // a trailing "/" marks a folder, so the other side knows to zip it
      const tops = g.to ? [...new Set(ok.map(j => { const p = (j.dest || j.path).split("/"); return p.length > 1 ? p[0] + "/" : p[0]; }))].slice(0, 50) : [];
      wsSend({ type: "sent", count: n, to: g.to, paths: tops });
      toast(`Sent ${n} file${n === 1 ? "" : "s"}${g.to ? " to " + g.toName : ""}${bad ? ` · ${bad} failed` : ""}`, { kind: bad ? "error" : "ok" });
    }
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
  busy() { return this.jobs.some(j => ["uploading", "queued", "retrying", "paused", "downloading"].includes(j.status)); },
  /* ---- downloads: the browser saves the file; the host reports progress over the WebSocket ---- */
  downloadStart(name) {
    if (!S.me || conn.state !== "connected") return null;
    const tid = "d" + Math.random().toString(36).slice(2, 12);
    const j = { id: ++this.seq, dl: true, tid, file: { name }, path: name, size: 0, live: 0, status: "downloading", speed: 0, sample: null, error: "", heard: false };
    this.jobs.push(j); this.renderList(); this.startUi();
    // no word from the host (old tab, lost connection): leave it to the browser's own download bar
    setTimeout(() => { if (!j.heard && this.jobs.includes(j)) { this.jobs = this.jobs.filter(x => x !== j); this.renderList(); } }, 8000);
    return tid;
  },
  onDownload(m) {
    const j = this.jobs.find(x => x.dl && x.tid === m.tid); if (!j) return;
    j.heard = true; j.size = m.total; j.live = Math.min(m.sent, m.total || m.sent);
    if (m.done) { j.live = j.size = Math.max(m.sent, m.total); j.status = "done"; }
    else if (m.error) j.status = "canceled";
    this.renderItem(j); this.renderSummarySoon();
    if (m.done || m.error) this.autoHideSoon();
  },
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
      if (j.status !== "uploading" && j.status !== "downloading") { if (j.status !== "retrying") j.speed = 0; continue; }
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
    if (!any && !this.jobs.some(j => ["queued", "retrying", "downloading"].includes(j.status))) { clearInterval(this.uiTimer); this.uiTimer = null; this.renderSummary(); }
  },
  renderSummary() {
    const panel = $("#transfers");
    const jobs = this.jobs;
    panel.hidden = !jobs.length;
    document.body.classList.toggle("has-transfers", !!jobs.length);
    if (!jobs.length) return;
    const live = jobs.filter(j => j.status !== "canceled");
    const total = live.reduce((a, j) => a + j.size, 0), done = live.reduce((a, j) => a + Math.min(j.size, j.live), 0);
    const speed = jobs.reduce((a, j) => a + (j.status === "uploading" || j.status === "downloading" ? j.speed : 0), 0);
    const nDone = live.filter(j => j.status === "done").length, nErr = live.filter(j => j.status === "error").length;
    const ups = live.filter(j => !j.dl), dls = live.filter(j => j.dl);
    const upActive = ups.some(j => ["uploading", "queued", "retrying"].includes(j.status)), dlActive = dls.some(j => j.status === "downloading");
    const active = upActive || dlActive;
    const pct = total ? done / total : 1;
    const doneOf = list => list.filter(j => j.status === "done").length;
    $("#trTitle").textContent = upActive ? `Sending ${doneOf(ups)} of ${ups.length}` : dlActive ? `Downloading ${doneOf(dls)} of ${dls.length}`
      : nErr ? `${nErr} failed · ${nDone} done` : !dls.length ? `Sent ${nDone} file${nDone === 1 ? "" : "s"}`
      : !ups.length ? `Downloaded ${nDone} file${nDone === 1 ? "" : "s"}` : `Done: ${nDone} file${nDone === 1 ? "" : "s"}`;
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
      downloading: j.size ? `${base} · ${fmtSpeed(j.speed)}${j.speed ? " · " + fmtEta((j.size - j.live) / j.speed) : ""}` : "Starting download…",
      paused: `Paused · ${base}`, retrying: `${j.error} · ${base}`, done: `${j.dl ? "Downloaded" : "Done"} · ${fmtBytes(j.size)}`, error: j.error || "Failed", canceled: j.dl ? "Stopped" : "Canceled",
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
  const pick = sel => { dlg.close(); $(sel).click(); };
  const acts = el("div", { class: "sheet-actions" },
    el("button", { class: "sheet-btn", onclick: () => pick("#pickFiles") }, icon("i-upload"), el("span", { text: "Files" })),
    $(".send-folder").hidden ? null : el("button", { class: "sheet-btn", onclick: () => pick("#pickFolder") }, icon("i-folder-up"), el("span", { text: "Folder" })));
  const body = el("div", { class: "send-sheet" }, Targets.field(), acts,
    el("p", { class: "hint", text: "Everything you send is saved on the host PC and shows up in Files on every device. Choosing one device also pops up a Download button on it." }));
  openDialog({ title: "Send files", body });
}

/* ============================================================ who to send to */
/* "" means everyone. Otherwise the did (browser id) of one online device. */
const Targets = {
  chosen: "",
  others() {
    return (S.devices || []).filter(d => d.did && !(d.ids || [d.id]).includes(S.me)).map(d => ({ did: d.did, name: d.name, kind: d.kind }));
  },
  current() { return this.others().some(d => d.did === this.chosen) ? this.chosen : ""; },
  name(did) { const d = this.others().find(x => x.did === did); return d ? d.name : "that device"; },
  select(onChange) {
    const s = el("select", { class: "target-select", "aria-label": "Send to" },
      el("option", { value: "", text: "Everyone" }),
      this.others().map(d => el("option", { value: d.did, text: d.name })));
    s.value = this.current();
    s.onchange = () => { this.chosen = s.value; this.sync(); onChange && onChange(s.value); };
    return s;
  },
  field() {
    if (!this.others().length) return null;
    return el("label", { class: "field target-field" }, el("span", { class: "label", text: "Send to" }), this.select());
  },
  /* keep the "To" menu in the Files header in step with who is online */
  sync() {
    const box = $("#sendTo"); if (!box) return;
    const others = this.others();
    box.hidden = !others.length;
    if (others.length) box.replaceChildren(el("span", { class: "to-label", text: "To" }), this.select());
  },
};

/* ============================================================ send a link */
const Links = {
  inbox: store.get("links", []),
  dialog(prefill = "") {
    const input = el("input", { type: "url", inputmode: "url", placeholder: "https://…", value: prefill, "aria-label": "Link", autocomplete: "off", spellcheck: "false" });
    const to = Targets.select();
    const send = () => {
      let url = input.value.trim();
      if (url && !/^https?:\/\//i.test(url)) url = "https://" + url;
      if (!/^https?:\/\/\S+$/i.test(url)) { toast("That doesn't look like a link", { kind: "error" }); return false; }
      if (!wsSend({ type: "link", url, to: to.value })) { toast("Not connected to the host", { kind: "error" }); return false; }
    };
    const form = el("form", { class: "link-form", onsubmit: e => { e.preventDefault(); if (send() !== false) dlg.close("ok"); } },
      el("label", { class: "field" }, el("span", { class: "label", text: "Link" }), input),
      this.others() ? el("label", { class: "field" }, el("span", { class: "label", text: "Send to" }), to) : null,
      el("p", { class: "hint", text: "It pops up on the other device with an Open button. Handy for a page you found on the PC that you want on your phone." }));
    const recent = this.inbox.length ? el("div", { class: "field" }, el("span", { class: "label", text: "Links sent to this device" }),
      el("ul", { class: "link-list" }, this.inbox.slice(0, 8).map(l => el("li", {},
        el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer", text: l.url }),
        el("span", { class: "muted small", text: `from ${l.name} · ${ago(l.time)}` }))))) : null;
    openDialog({ title: "Send a link", body: el("div", { class: "link-body" }, form, recent), buttons: [
      { text: "Cancel", value: "cancel" }, { text: "Send", cls: "primary", onClick: () => send() },
    ] });
    setTimeout(() => { if (!prefill && deviceKind === "desktop") input.focus(); }, 30);
  },
  others() { return Targets.others().length > 0; },
  received(m) {
    this.inbox.unshift({ url: m.url, name: m.name, time: Date.now() / 1000 });
    this.inbox = this.inbox.slice(0, 10); store.set("links", this.inbox);
    chime();
    let short = m.url.replace(/^https?:\/\//, ""); if (short.length > 48) short = short.slice(0, 46) + "…";
    toast(`${m.name} sent a link: ${short}`, { kind: "received", action: "Open", ms: 30000, onAction: () => open(m.url, "_blank", "noopener") });
  },
};

/* files sent to this device: one tap to download them (or to show them, on the host PC) */
function receivedForMe(m) {
  const paths = m.paths.map(p => p.replace(/\/+$/, "")), folder = m.paths.some(p => p.endsWith("/"));
  toast(m.text, { kind: "received", ms: 30000, action: isHost() ? "Show" : "Download", onAction: () => {
    if (isHost()) Files.reveal(paths[0]);
    else Files.download(paths, folder || paths.length > 1);
  } });
}
