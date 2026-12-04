/* Drop: the Received and Shared file browsers. Plain scripts loaded in order (see index.html); they share top-level names. No external requests. */
"use strict";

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
    const sub = (e.dir ? "Folder · " + fmtDate(e.mtime) : `${fmtBytes(e.size)} · ${fmtDate(e.mtime)}`) + (e.from ? ` · from ${e.from}` : "");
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
    zip = zip || paths.length > 1;
    const name = zip ? (paths.length === 1 ? paths[0].split("/").pop() || "Received" : `${paths.length} items`) + ".zip" : paths[0].split("/").pop();
    // tid + ws: the host reports progress for this download over our WebSocket (the file itself is sent as usual)
    const tid = Up.downloadStart(name);
    const track = tid ? [["tid", tid], ["ws", S.me]] : [];
    const href = zip ? q(`/api/${this.kind}/zip`, [...paths.map(p => ["p", p]), ...track]) : q(`/api/${this.kind}/dl`, [["p", paths[0]], ...track]);
    const a = el("a", { href, download: "" });
    document.body.append(a); a.click(); a.remove();
    if (!tid) toast(zip ? "Preparing zip… the download starts right away" : "Download started", { kind: "ok" });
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
