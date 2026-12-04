/* Drop: the live notepad. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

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
/* line diff for History: prefix/suffix trimmed, then LCS on what's left (capped so a huge note can't freeze the page) */
function lineDiff(a, b) {
  const A = a.split("\n"), B = b.split("\n");
  let p = 0; while (p < A.length && p < B.length && A[p] === B[p]) p++;
  let s = 0; while (s < A.length - p && s < B.length - p && A[A.length - 1 - s] === B[B.length - 1 - s]) s++;
  const a2 = A.slice(p, A.length - s), b2 = B.slice(p, B.length - s);
  const out = A.slice(0, p).map(t => ["=", t]);
  if (a2.length * b2.length > 4e6) {
    a2.forEach(t => out.push(["-", t])); b2.forEach(t => out.push(["+", t]));
  } else {
    const n = a2.length, m = b2.length, L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = a2[i] === b2[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (a2[i] === b2[j]) { out.push(["=", a2[i]]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) out.push(["-", a2[i++]]);
      else out.push(["+", b2[j++]]);
    }
    while (i < n) out.push(["-", a2[i++]]);
    while (j < m) out.push(["+", b2[j++]]);
  }
  A.slice(A.length - s).forEach(t => out.push(["=", t]));
  return out;
}
const CHECK_RE = /^(\s*)(?:[-*]\s*)?\[( |x|X)\]\s?/;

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
    $("#searchNotes").onclick = () => this.search();
    $("#clAdd").onsubmit = e => {
      e.preventDefault();
      const inp = $("#clInput"), t = inp.value.trim(); if (!t) return;
      const v = this.ed.value;
      this.setLocal(v + (v && !v.endsWith("\n") ? "\n" : "") + "- [ ] " + t);
      inp.value = "";
    };
    $("#clText").onclick = () => this.setChecklist(false);
    $("#clClear").onclick = () => {
      const v = this.ed.value, keep = v.split("\n").filter(l => { const m = l.match(CHECK_RE); return !(m && m[2] !== " "); });
      if (keep.length === v.split("\n").length) { toast("Nothing is ticked"); return; }
      this.setLocal(keep.join("\n"));
      toast("Removed ticked items", { kind: "undo", action: "Undo", ms: 6000, onAction: () => this.setLocal(v) });
    };
    $$("[data-note]").forEach(b => b.addEventListener("click", () => this.action(b.dataset.note, b)));
  },
  cur() { return this.data[this.active]; },
  syncFull(st) {
    const ids = new Set(st.order.map(n => n.id));
    for (const id of Object.keys(this.data)) if (!ids.has(id)) delete this.data[id];
    for (const n of st.order) {
      const remote = st.texts[n.id] || { text: "", rev: 0, saved: true };
      const d = this.data[n.id];
      if (!d) { this.data[n.id] = { name: n.name, pinned: !!n.pinned, text: remote.text, base: remote.text, rev: remote.rev, savedRev: remote.saved ? remote.rev : -1 }; continue; }
      d.name = n.name; d.pinned = !!n.pinned;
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

    this.showMode();
  },
  onMeta(order) {
    for (const n of order) {
      if (!this.data[n.id]) this.data[n.id] = { name: n.name, pinned: !!n.pinned, text: "", base: "", rev: 0, savedRev: 0 };
      else { this.data[n.id].name = n.name; this.data[n.id].pinned = !!n.pinned; }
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
      }, d.pinned ? icon("i-pin", "i pin") : null, el("span", { text: d.name }), el("i", { class: "remote-dot" }));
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
    this.showMode();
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
    if (this.isChecklist()) this.renderChecklist();
  },
  /* ---- checklist view: the same text, shown as tick boxes ("- [ ] item" / "- [x] item") ---- */
  isChecklist(id = this.active) { return !!store.get("checklist." + id, false); },
  setChecklist(on) {
    store.set("checklist." + this.active, on);
    this.showMode();
    if (on && !/\[( |x|X)\]/.test(this.ed.value) && this.ed.value.trim())
      toast("Tip: each line is an item. Tick one and it becomes “- [x] …” in the text.", { ms: 6000 });
  },
  showMode() {
    const on = this.isChecklist();
    $("#pane-notes").classList.toggle("checklist-on", on);
    $("#checklist").hidden = !on;
    if (on) this.renderChecklist();
  },
  renderChecklist() {
    const lines = this.ed.value.split("\n"), ul = $("#clList");
    const items = [];
    lines.forEach((line, i) => {
      if (!line.trim()) return;
      const m = line.match(CHECK_RE);
      const done = !!m && m[2] !== " ", text = m ? line.slice(m[0].length) : line.trim();
      const cb = el("input", { type: "checkbox", "aria-label": text || "item" });
      cb.checked = done;
      cb.onchange = () => {
        const cur = this.ed.value.split("\n"); if (cur[i] !== line) return this.renderChecklist();
        const lead = m ? m[1] : "";
        cur[i] = `${lead}- [${cb.checked ? "x" : " "}] ${text}`;
        this.setLocal(cur.join("\n"));
      };
      items.push(el("li", { class: "cl-item" + (done ? " done" : "") }, el("label", {}, cb, el("span", { text: text || " " }))));
    });
    if (!items.length) items.push(el("li", { class: "muted small cl-empty", text: "No items yet. Add one below." }));
    ul.replaceChildren(...items);
  },
  /* ---- search every note ---- */
  search() {
    const input = el("input", { type: "search", placeholder: "Search all notes", "aria-label": "Search all notes", autocomplete: "off" });
    const out = el("div", { class: "ns-results" });
    const run = () => {
      const qy = input.value.trim().toLowerCase();
      if (!qy) { out.replaceChildren(el("p", { class: "hint", text: "Type to search the text of every note." })); return; }
      const hits = [];
      for (const id of this.order) {
        const d = this.data[id], text = id === this.active ? this.ed.value : d.text, low = text.toLowerCase();
        let at = low.indexOf(qy), n = 0;
        while (at >= 0 && n < 5) {
          const a = Math.max(0, at - 40), b = Math.min(text.length, at + qy.length + 60);
          hits.push({ id, name: d.name, at, len: qy.length, before: (a ? "…" : "") + text.slice(a, at), match: text.slice(at, at + qy.length), after: text.slice(at + qy.length, b) + (b < text.length ? "…" : "") });
          at = low.indexOf(qy, at + qy.length); n++;
        }
        if (hits.length >= 60) break;
      }
      if (!hits.length) { out.replaceChildren(el("p", { class: "hint", text: "No matches." })); return; }
      out.replaceChildren(...hits.map(h => el("button", { class: "ns-hit", type: "button", onclick: () => { dlg.close(); this.jumpTo(h.id, h.at, h.len); } },
        el("strong", { text: h.name }),
        el("span", { class: "ns-snip" }, h.before.replace(/\s+/g, " "), el("mark", { text: h.match }), h.after.replace(/\s+/g, " ")))));
    };
    input.oninput = debounce(run, 120);
    input.onkeydown = e => { if (e.key === "Enter") { const f = out.querySelector(".ns-hit"); if (f) f.click(); } };
    run();
    openDialog({ title: "Search notes", body: el("div", { class: "ns-body" }, input, out) });
    setTimeout(() => input.focus(), 30);
  },
  jumpTo(id, at, len) {
    if (id !== this.active) this.activate(id);
    if (this.isChecklist()) this.setChecklist(false);
    const ed = this.ed;
    ed.focus(); ed.setSelectionRange(at, at + len);
    // scroll the match into view: measure with the text up to it
    const lines = ed.value.slice(0, at).split("\n").length;
    const lh = parseFloat(getComputedStyle(ed).lineHeight) || 22;
    ed.scrollTop = Math.max(0, (lines - 3) * lh);
  },
  async setPinned(id, pinned) {
    try { await api("PUT", `/api/notes/${id}`, { pinned }); toast(pinned ? "Pinned: stays first in the tabs" : "Unpinned", { kind: "ok" }); }
    catch (e) { toast(e.message, { kind: "error" }); }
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
        { icon: "i-pin", text: d.pinned ? "Unpin note" : "Pin note", onClick: () => this.setPinned(this.active, !d.pinned) },
        { icon: "i-checklist", text: this.isChecklist() ? "Text view" : "Checklist view", onClick: () => this.setChecklist(!this.isChecklist()) },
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
    const compare = async h => {
      let old;
      try { old = (await api("GET", `/api/notes/${id}/history/${h.id}`)).text; } catch (e) { toast(e.message, { kind: "error" }); return; }
      const now = id === this.active ? this.ed.value : d.text;
      const rows = lineDiff(now, old), changed = rows.some(r => r[0] !== "=");
      const box = el("div", { class: "diff" });
      // long unchanged stretches fold to "… n unchanged lines"
      for (let i = 0; i < rows.length;) {
        if (rows[i][0] === "=") {
          let j = i; while (j < rows.length && rows[j][0] === "=") j++;
          const run = rows.slice(i, j), keepHead = i ? 2 : 0, keepTail = j < rows.length ? 2 : 0;
          if (run.length > keepHead + keepTail + 2) {
            run.slice(0, keepHead).forEach(r => box.append(el("div", { class: "dl same", text: r[1] || " " })));
            box.append(el("div", { class: "dl fold", text: `… ${run.length - keepHead - keepTail} unchanged line${run.length - keepHead - keepTail === 1 ? "" : "s"}` }));
            run.slice(run.length - keepTail).forEach(r => box.append(el("div", { class: "dl same", text: r[1] || " " })));
          } else run.forEach(r => box.append(el("div", { class: "dl same", text: r[1] || " " })));
          i = j;
        } else { box.append(el("div", { class: "dl " + (rows[i][0] === "+" ? "add" : "del"), text: rows[i][1] || " " })); i++; }
      }
      const info = el("p", { class: "hint", text: changed ? "If you restore this version: green lines come back, red lines go away. Your current text is kept in History, so you can undo." : "This version is the same as the note now." });
      openDialog({ title: `${fmtDate(h.time)} · ${ago(h.time)}`, wide: true, body: el("div", { class: "hist-wrap" }, info, box), buttons: [
        { text: "Back", onClick: () => { this.showHistory(); return false; } },
        changed && { text: "Restore this version", cls: "primary", onClick: () => { restore(h); return false; } },
      ].filter(Boolean) });
    };
    const body = el("div", { class: "hist-wrap" });
    const ul = el("ul", { class: "hist-list" });
    const count = el("p", { class: "hint" });
    const clearBtn = el("button", { class: "btn sm danger", type: "button", onclick: () => clearAll() }, icon("i-trash"), el("span", { text: "Clear all" }));
    const sync = () => {
      const n = ul.children.length;
      if (!n) { body.replaceChildren(emptyBox()); return; }
      count.textContent = `${n} saved version${n === 1 ? "" : "s"} · tap one to see what changed`;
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
      li.append(el("button", { class: "hist-item", type: "button", onclick: () => compare(h) },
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
