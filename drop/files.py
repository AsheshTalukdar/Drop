"""File transfer: chunked resumable uploads, streamed downloads and zips, shared folder, trash."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
import shutil
import stat
import time
import urllib.parse
import zipfile
from datetime import datetime
from pathlib import Path

from aiohttp import web

from .security import UnsafePath, check_relpath, clean_name, clean_relpath, safe_resolve, unique_path

log = logging.getLogger("drop.files")

BUF = 1 << 20  # 1 MB I/O buffer
SPACE_MARGIN = 64 * 1024 * 1024
STALE_PART_SECONDS = 24 * 3600
TRASH_SECONDS = 30  # a delete can be undone this long
PROGRESS_PIECE = 16 << 20  # downloads with a progress bar are sent in pieces of this size
PROGRESS_EVERY = 0.25  # seconds between progress messages
IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "heif", "avif", "tif", "tiff"}


def jerr(status: int, msg: str, **extra):
    return web.json_response({"error": msg, **extra}, status=status)


def content_disposition(name: str, inline: bool = False) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "_").replace("?", "_")
    quoted = urllib.parse.quote(name, safe="")
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"


def sender(request) -> str:
    """Name of the device making this request: the page sends it in X-Drop-From."""
    raw = urllib.parse.unquote(request.headers.get("X-Drop-From", ""))
    name = "".join(ch for ch in raw if ch.isprintable()).strip()[:40]
    if name:
        return name
    dev = request.get("device")
    if dev and dev.get("name"):
        return dev["name"]
    return request.app["settings"]["device_name"] if request.get("is_host") else ""


class FileInfo:
    """Who sent each received file: {path inside Received: {"from": name}}.

    Kept in <storage>/.drop-files.json (outside Received, so it never shows up as a file).
    Saved a moment after changes, so a batch of 500 small files is one write, not 500.
    """

    NAME = ".drop-files.json"

    def __init__(self):
        self.root: Path | None = None
        self.data: dict[str, dict] = {}
        self._timer = None

    def bind(self, root: Path) -> "FileInfo":
        root = Path(root)
        if root != self.root:
            if self.root is not None and self._timer:
                self.save()
            self.root, self.data = root, {}
            try:
                raw = json.loads((root / self.NAME).read_text(encoding="utf-8"))
                self.data = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}
            except FileNotFoundError:
                pass
            except Exception as e:
                log.warning("file info unreadable (%s); starting empty", e)
        return self

    def get(self, rel: str) -> dict | None:
        return self.data.get(rel)

    def set(self, rel: str, who: str):
        if who:
            self.data[rel] = {"from": who}
            self.save_soon()

    def _under(self, rel: str):
        return [k for k in self.data if k == rel or k.startswith(rel + "/")]

    def move(self, old: str, new: str):
        keys = self._under(old)
        for k in keys:
            self.data[new + k[len(old):]] = self.data.pop(k)
        if keys:
            self.save_soon()

    def pop(self, rel: str) -> dict:
        out = {k: self.data.pop(k) for k in self._under(rel)}
        if out:
            self.save_soon()
        return out

    def restore(self, entries: dict, old: str | None = None, new: str | None = None):
        for k, v in (entries or {}).items():
            if old is not None and new is not None and (k == old or k.startswith(old + "/")):
                k = new + k[len(old):]
            self.data[k] = v
        if entries:
            self.save_soon()

    def prune(self, received: Path):
        """Forget files that are gone (deleted in Explorer, auto-delete, …)."""
        gone = [k for k in self.data if not (received / k).exists()]
        for k in gone:
            del self.data[k]
        if gone:
            self.save()

    def save_soon(self):
        if self._timer:
            return
        try:
            self._timer = asyncio.get_running_loop().call_later(1.0, self.save)
        except RuntimeError:
            self.save()

    def save(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self.root is None:
            return
        try:
            tmp = self.root / (self.NAME + ".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            os.replace(tmp, self.root / self.NAME)
        except OSError:
            log.exception("could not save file info")


class Progress:
    """Sends download progress to the browser tab that asked for it, over its WebSocket.

    The file itself still goes straight from disk to the network (sendfile), so showing
    progress doesn't slow the download down.
    """

    def __init__(self, app, cid: str, tid: str, total: int, name: str):
        self.hub, self.cid, self.tid, self.total, self.name = app["hub"], cid, tid, total, name
        self.last = 0.0
        self.send(0)

    def send(self, sent: int, done: bool = False, error: str = "", force: bool = False):
        now = time.monotonic()
        if not (force or done or error) and now - self.last < PROGRESS_EVERY:
            return
        self.last = now
        self.hub.send_soon(self.cid, {"type": "dl", "tid": self.tid, "name": self.name, "sent": sent,
                                      "total": self.total, "done": done, "error": error})


def progress_for(request, name: str, total: int) -> Progress | None:
    tid, cid = request.query.get("tid", ""), request.query.get("ws", "")
    if not (tid.isalnum() and cid.isalnum() and len(tid) <= 32 and len(cid) <= 32):
        return None
    if cid not in request.app["hub"].clients:
        return None
    return Progress(request.app, cid, tid, total, name)


def free_space(path: Path) -> int:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 1 << 62


def _entry(root: Path, p: os.DirEntry, rel_dir: str):
    try:
        st = p.stat(follow_symlinks=True)
    except OSError:
        return None
    is_dir = stat.S_ISDIR(st.st_mode)
    return {
        "name": p.name,
        "path": f"{rel_dir}/{p.name}" if rel_dir else p.name,
        "dir": is_dir,
        "size": 0 if is_dir else st.st_size,
        "mtime": st.st_mtime,
    }


def list_dir(root: Path, rel: str):
    folder = safe_resolve(root, rel)
    if not folder.is_dir():
        raise FileNotFoundError(rel)
    parts = check_relpath(rel)
    rel_dir = "/".join(parts)
    out = []
    with os.scandir(folder) as it:
        for e in it:
            if e.name.startswith(".") and e.name in (".tmp", ".trash", ".history"):
                continue
            if e.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            item = _entry(root, e, rel_dir)
            if item:
                out.append(item)
    out.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"path": rel_dir, "entries": out}


SENDFILE_PIECE = 1 << 30  # Windows TransmitFile rejects counts >= 2 GB (WinError 87)


class BigFileResponse(web.FileResponse):
    """FileResponse that calls sendfile in pieces below 2 GB, so huge files work on Windows.

    With a Progress object it uses smaller pieces and reports after each one."""

    progress: Progress | None = None

    async def _sendfile(self, request, fobj, offset, count):
        writer = await web.StreamResponse.prepare(self, request)
        loop = request._loop
        transport = request.transport
        if transport is None:
            raise ConnectionResetError("Connection lost")
        pr = self.progress
        if pr:
            pr.total = count
        if self.compression:
            return await self._sendfile_fallback(writer, fobj, offset, count)
        piece = PROGRESS_PIECE if pr else SENDFILE_PIECE
        done = 0
        try:
            while done < count:
                n = min(piece, count - done)
                await loop.sendfile(transport, fobj, offset + done, n)
                done += n
                if pr:
                    pr.send(done)
        except NotImplementedError:
            w = await self._sendfile_fallback(writer, fobj, offset + done, count - done)
            if pr:
                pr.send(count, done=True)
            return w
        except (ConnectionError, asyncio.CancelledError):
            if pr:
                pr.send(done, error="Stopped")
            raise
        await web.StreamResponse.write_eof(self)
        if pr:
            pr.send(count, done=True)
        return writer


def file_response(root: Path, rel: str, inline: bool, request=None):
    p = safe_resolve(root, rel)
    if not p.is_file():
        raise FileNotFoundError(rel)
    resp = BigFileResponse(p, chunk_size=BUF)
    if request is not None and not inline:
        resp.progress = progress_for(request, p.name, p.stat().st_size)
    resp.headers["Content-Disposition"] = content_disposition(p.name, inline)
    resp.headers["Cache-Control"] = "private, no-cache"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if inline and p.suffix.lower() in (".html", ".htm", ".svg", ".xhtml", ".xml", ".js"):
        # never let previews run scripts in our origin
        resp.headers["Content-Security-Policy"] = "sandbox"
        resp.content_type = "text/plain"
    return resp


# ---------------------------------------------------------------- zip streaming
class _ThreadWriter:
    """File-like object used by zipfile in a worker thread; pushes bytes to an aiohttp response."""

    def __init__(self, loop, resp, progress: Progress | None = None):
        self.loop, self.resp, self.progress = loop, resp, progress
        self.buf = bytearray()
        self.closed = False
        self.sent = 0

    def write(self, b):
        self.buf += b
        if len(self.buf) >= BUF:
            self.push()
        return len(b)

    def push(self):
        if self.buf:
            data = bytes(self.buf)
            self.buf.clear()
            asyncio.run_coroutine_threadsafe(self.resp.write(data), self.loop).result()
            self.sent += len(data)
            if self.progress:
                # zip headers make the real size a little bigger than the estimate: never show 100% early
                shown = min(self.sent, max(0, self.progress.total - 1))
                self.loop.call_soon_threadsafe(self.progress.send, shown)

    def flush(self):
        pass

    def tell(self):
        raise OSError("not seekable")

    def seekable(self):
        return False


def zip_entries(root: Path, rels: list[str]):
    """Yield (abs_path, arcname, is_dir) for every item under the selected paths."""
    root_r = Path(root).resolve()
    for rel in rels:
        base = safe_resolve(root, rel)
        top = base.name if base != root_r else (root_r.name or "files")
        if base.is_file():
            yield base, top, False
            continue
        if not base.is_dir():
            continue
        yield base, top, True
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dp = Path(dirpath)
            dirnames[:] = [d for d in dirnames if not d.startswith(".tmp") and d not in (".trash",)]
            for d in dirnames:
                yield dp / d, f"{top}/{(dp / d).relative_to(base).as_posix()}", True
            for f in filenames:
                fp = dp / f
                try:
                    real = fp.resolve()
                except OSError:
                    continue
                if not real.is_relative_to(root_r) or not real.is_file():
                    continue
                yield fp, f"{top}/{fp.relative_to(base).as_posix()}", False


def _write_zip(writer: _ThreadWriter, entries):
    with zipfile.ZipFile(writer, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for path, arc, is_dir in entries:
            try:
                zi = zipfile.ZipInfo.from_file(path, arc)
                zi.compress_type = zipfile.ZIP_STORED
                if is_dir:
                    zf.writestr(zi, b"")
                    continue
                with open(path, "rb") as src, zf.open(zi, "w", force_zip64=zi.file_size > 0x7FFF0000) as dst:
                    while True:
                        chunk = src.read(BUF)
                        if not chunk:
                            break
                        dst.write(chunk)
            except (PermissionError, FileNotFoundError) as e:
                log.warning("zip: skipped %s (%s)", path, e)
    writer.push()


def _zip_plan(root: Path, rels: list[str]):
    entries = list(zip_entries(root, rels))  # validates every path before we start sending
    total = 0
    for path, _, is_dir in entries:
        if not is_dir:
            try:
                total += path.stat().st_size
            except OSError:
                pass
    return entries, total


async def zip_response(request: web.Request, root: Path, rels: list[str], name: str):
    loop = asyncio.get_running_loop()
    entries, total = await loop.run_in_executor(None, _zip_plan, root, rels)
    resp = web.StreamResponse(headers={
        "Content-Type": "application/zip",
        "Content-Disposition": content_disposition(name),
        "Cache-Control": "no-store",
    })
    await resp.prepare(request)
    pr = progress_for(request, name, total)
    writer = _ThreadWriter(loop, resp, pr)
    try:
        await loop.run_in_executor(None, _write_zip, writer, entries)
        await resp.write_eof()
        if pr:
            pr.send(writer.sent, done=True)
    except (ConnectionResetError, ConnectionError, asyncio.CancelledError, RuntimeError) as e:
        log.info("zip download aborted: %s", e)
        if pr:
            pr.send(writer.sent, error="Stopped")
    return resp


def zip_name(root: Path, rels: list[str]) -> str:
    if len(rels) == 1:
        p = safe_resolve(root, rels[0])
        if p == Path(root).resolve():
            return (Path(root).name or "Drop") + ".zip"
        return (p.stem if p.is_file() else p.name) + ".zip"
    return f"Drop {datetime.now():%Y-%m-%d %H%M}.zip"


# ---------------------------------------------------------------- thumbnails
def make_thumb(src: Path, cache_dir: Path, size: int = 160) -> Path:
    st = src.stat()
    h = hashlib.sha1(f"{src}|{st.st_size}|{st.st_mtime_ns}|{size}".encode()).hexdigest()
    out = cache_dir / f"{h}.jpg"
    if out.exists():
        return out
    from PIL import Image, ImageOps  # lazy: only when thumbnails are requested

    cache_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im.draft("RGB", (size * 2, size * 2))
        im = ImageOps.exif_transpose(im)
        im.thumbnail((size * 2, size * 2))
        im.convert("RGB").save(out, "JPEG", quality=78)
    return out


# ---------------------------------------------------------------- uploads
class Uploads:
    def __init__(self, app: web.Application):
        self.app = app
        self.locks: dict[str, asyncio.Lock] = {}
        self.final_lock = asyncio.Lock()
        self.batches: dict[str, tuple[float, set[int]]] = {}

    @property
    def paths(self):
        return self.app["rt"]["paths"]

    def _meta_path(self, uid):
        return self.paths["tmp"] / f"{uid}.json"

    def _part_path(self, uid):
        return self.paths["tmp"] / f"{uid}.part"

    def load_meta(self, uid: str):
        if not uid.isalnum() or len(uid) > 40:
            return None
        try:
            return json.loads(self._meta_path(uid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def offset(self, uid: str) -> int:
        try:
            return self._part_path(uid).stat().st_size
        except OSError:
            return 0

    def find_resumable(self, fp: str, size: int, path: str):
        for mp in self.paths["tmp"].glob("*.json"):
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if m.get("fp") == fp and m.get("size") == size and m.get("path") == path:
                if self._part_path(m["id"]).exists():
                    return m
        return None

    async def finalize(self, meta: dict, src: Path) -> str:
        parts = clean_relpath(meta["path"])
        if not parts:
            parts = ["file"]
        recv = self.paths["received"]
        async with self.final_lock:
            folder = safe_resolve(recv, parts[:-1]) if len(parts) > 1 else recv.resolve()
            folder.mkdir(parents=True, exist_ok=True)
            dest = unique_path(folder, parts[-1])
            os.rename(src, dest)
        if meta.get("mtime"):
            try:
                t = float(meta["mtime"]) / 1000
                os.utime(dest, (t, t))
            except (OSError, ValueError, OverflowError):
                pass
        rel = dest.relative_to(recv.resolve()).as_posix()
        self.app["finfo"].bind(self.paths["root"]).set(rel, meta.get("from", ""))
        self.app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return rel

    def cleanup_stale(self):
        now = time.time()
        tmp = self.paths["tmp"]
        for p in list(tmp.glob("*.part")) + list(tmp.glob("*.json")) + list(tmp.glob("batch-*")):
            try:
                if now - p.stat().st_mtime > STALE_PART_SECONDS:
                    p.unlink()
            except OSError:
                pass


async def _read_json(request):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except Exception:
        raise web.HTTPBadRequest(text=json.dumps({"error": "invalid JSON"}), content_type="application/json")


async def _write_stream(request: web.Request, f, limit: int) -> int:
    """Copy the request body into f in large blocks. Returns bytes written."""
    loop = asyncio.get_running_loop()
    written = 0
    buf = bytearray()
    while True:
        chunk = await request.content.readany()
        if not chunk:
            break
        buf += chunk
        if written + len(buf) > limit:
            raise ValueError("more data than declared")
        if len(buf) >= BUF:
            data = bytes(buf)
            buf.clear()
            await loop.run_in_executor(None, f.write, data)
            written += len(data)
    if buf:
        await loop.run_in_executor(None, f.write, bytes(buf))
        written += len(buf)
    return written


def setup_routes(app: web.Application):
    r = app.router
    up = Uploads(app)
    app["uploads"] = up
    app["finfo"] = FileInfo()

    def finfo() -> FileInfo:
        return app["finfo"].bind(app["rt"]["paths"]["root"])

    def recv_root():
        return app["rt"]["paths"]["received"]

    def shared_root():
        sd = app["settings"]["shared_dir"]
        if not sd or not Path(sd).is_dir():
            raise web.HTTPNotFound(text=json.dumps({"error": "No shared folder is set"}),
                                   content_type="application/json")
        return Path(sd)

    def guard(fn):
        async def wrapped(request):
            try:
                return await fn(request)
            except UnsafePath as e:
                return jerr(400, f"Unsafe path: {e}")
            except FileNotFoundError:
                return jerr(404, "Not found")
            except PermissionError:
                return jerr(403, "Permission denied by the operating system")
        return wrapped

    # ---- listings / downloads (shared by Received and Shared) ----
    def make_readers(prefix, root_fn):
        @guard
        async def h_list(request):
            root = root_fn()
            data = await asyncio.get_running_loop().run_in_executor(None, list_dir, root, request.query.get("p", ""))
            if prefix == "files":
                info = finfo()
                for e in data["entries"]:
                    i = info.get(e["path"])
                    if i:
                        e["from"] = i.get("from", "")
            return web.json_response(data)

        @guard
        async def h_dl(request):
            return file_response(root_fn(), request.query.get("p", ""), request.query.get("inline") == "1", request)

        @guard
        async def h_zip(request):
            root = root_fn()
            rels = request.query.getall("p", []) or [""]
            for rel in rels:
                safe_resolve(root, rel)
            return await zip_response(request, root, rels, zip_name(root, rels))

        @guard
        async def h_thumb(request):
            root = root_fn()
            src = safe_resolve(root, request.query.get("p", ""))
            if not src.is_file() or src.suffix.lower().lstrip(".") not in IMAGE_EXT:
                return jerr(404, "no thumbnail")
            try:
                out = await asyncio.get_running_loop().run_in_executor(
                    None, make_thumb, src, app["rt"]["paths"]["tmp"] / "thumbs")
            except Exception:
                return jerr(415, "cannot make thumbnail")
            resp = web.FileResponse(out)
            resp.headers["Cache-Control"] = "private, max-age=86400"
            return resp

        @guard
        async def h_reveal(request):
            """Host-only: the file is already on this PC, so show it in Explorer instead of downloading a copy."""
            if not request.get("is_host"):
                return jerr(403, "Only on the host")
            data = await _read_json(request)
            p = safe_resolve(root_fn(), data.get("p", ""))
            if not p.exists():
                return jerr(404, "Not found")
            from .tray import reveal_path
            reveal_path(p)
            return web.json_response({"ok": True, "path": str(p)})

        r.add_post(f"/api/{prefix}/reveal", h_reveal)
        r.add_get(f"/api/{prefix}/list", h_list)
        r.add_get(f"/api/{prefix}/dl", h_dl)
        r.add_get(f"/api/{prefix}/zip", h_zip)
        r.add_get(f"/api/{prefix}/thumb", h_thumb)

    make_readers("files", recv_root)
    make_readers("shared", shared_root)  # read-only: no write routes exist for the shared folder

    # ---- rename / delete / undo (Received only) ----
    trash: dict[str, dict] = {}

    @guard
    async def h_rename(request):
        data = await _read_json(request)
        root = recv_root()
        src = safe_resolve(root, data.get("p", ""))
        if src == root.resolve() or not src.exists():
            return jerr(404, "Not found")
        new = clean_name(data.get("name", ""))
        dest = src.parent / new
        if dest.exists() and dest.resolve() != src:
            return jerr(409, "An item with that name already exists")
        os.rename(src, dest)
        new_rel = dest.relative_to(root.resolve()).as_posix()
        finfo().move(src.relative_to(root.resolve()).as_posix(), new_rel)
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return web.json_response({"ok": True, "path": new_rel})

    def _purge(tok):
        item = trash.pop(tok, None)
        if item:
            shutil.rmtree(item["dir"], ignore_errors=True)

    @guard
    async def h_delete(request):
        data = await _read_json(request)
        rels = data.get("paths") or []
        if not isinstance(rels, list) or not rels:
            return jerr(400, "nothing to delete")
        root = recv_root()
        rr = root.resolve()
        targets = []
        for rel in rels:
            p = safe_resolve(root, rel)
            if p == rr:
                return jerr(400, "cannot delete the Received folder")
            if p.exists():
                targets.append(p)
        tok = secrets.token_hex(8)
        tdir = app["rt"]["paths"]["trash"] / tok
        info = finfo()
        moved = []
        for i, p in enumerate(targets):
            slot = tdir / str(i)
            slot.mkdir(parents=True, exist_ok=True)
            rel = p.relative_to(rr).as_posix()
            shutil.move(str(p), str(slot / p.name))
            # who sent it is kept with the item, so Undo brings that back too
            moved.append((str(slot / p.name), str(p), rel, info.pop(rel)))
        trash[tok] = {"dir": str(tdir), "root": str(rr), "items": moved}
        asyncio.get_running_loop().call_later(TRASH_SECONDS, _purge, tok)
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return web.json_response({"ok": True, "token": tok, "count": len(moved), "undo_seconds": TRASH_SECONDS})

    async def h_undo(request):
        data = await _read_json(request)
        item = trash.pop(str(data.get("token")), None)
        if not item:
            return jerr(410, "Too late to undo")
        rr = Path(item["root"])
        for t, orig, rel, meta in item["items"]:
            o = Path(orig)
            o.parent.mkdir(parents=True, exist_ok=True)
            dest = o if not o.exists() else unique_path(o.parent, o.name)
            shutil.move(t, str(dest))
            try:
                finfo().restore(meta, rel, dest.relative_to(rr).as_posix())
            except ValueError:  # the storage folder changed meanwhile
                pass
        shutil.rmtree(item["dir"], ignore_errors=True)
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return web.json_response({"ok": True})

    r.add_post("/api/files/rename", h_rename)
    r.add_post("/api/files/delete", h_delete)
    r.add_post("/api/files/undo", h_undo)

    # ---- uploads ----
    async def h_check(request):
        data = await _read_json(request)
        need = int(data.get("bytes") or 0)
        free = free_space(app["rt"]["paths"]["tmp"])
        return web.json_response({"ok": free >= need + SPACE_MARGIN, "free": free, "need": need})

    @guard
    async def h_init(request):
        data = await _read_json(request)
        path = str(data.get("path") or data.get("name") or "")
        parts = clean_relpath(path)
        if not parts:
            return jerr(400, "missing file name")
        clean = "/".join(parts)
        try:
            size = int(data.get("size"))
            if size < 0:
                raise ValueError
        except (TypeError, ValueError):
            return jerr(400, "invalid size")
        fp = str(data.get("fp") or "")[:300]
        if fp:
            m = up.find_resumable(fp, size, clean)
            if m:
                return web.json_response({"id": m["id"], "offset": up.offset(m["id"]), "resumed": True})
        free = free_space(app["rt"]["paths"]["tmp"])
        if free < size + SPACE_MARGIN:
            return jerr(507, "Not enough free space on the host", free=free, need=size)
        uid = secrets.token_hex(10)
        meta = {"id": uid, "path": clean, "size": size, "fp": fp, "mtime": data.get("mtime"), "created": time.time(),
                "from": sender(request)}
        part = up._part_path(uid)
        part.touch()
        if size == 0:
            dest = await up.finalize(meta, part)
            return web.json_response({"id": uid, "offset": 0, "done": True, "path": dest})
        up._meta_path(uid).write_text(json.dumps(meta), encoding="utf-8")
        return web.json_response({"id": uid, "offset": 0})

    async def h_status(request):
        uid = request.match_info["uid"]
        meta = up.load_meta(uid)
        if not meta:
            return jerr(404, "unknown upload")
        return web.json_response({"id": uid, "offset": up.offset(uid), "size": meta["size"]})

    async def h_chunk(request):
        uid = request.match_info["uid"]
        meta = up.load_meta(uid)
        if not meta:
            return jerr(404, "unknown upload")
        try:
            offset = int(request.query.get("offset", "-1"))
        except ValueError:
            return jerr(400, "invalid offset")
        lock = up.locks.setdefault(uid, asyncio.Lock())
        async with lock:
            part = up._part_path(uid)
            current = up.offset(uid)
            if offset != current:
                return jerr(409, "offset mismatch", offset=current)
            size = meta["size"]
            try:
                with open(part, "r+b", buffering=0) as f:
                    f.seek(offset)
                    try:
                        await _write_stream(request, f, size - offset)
                    except ValueError:
                        f.truncate(offset)
                        return jerr(400, "chunk is larger than the file")
            except (ConnectionResetError, asyncio.CancelledError):
                raise
            new_off = up.offset(uid)
            if new_off == size:
                up._meta_path(uid).unlink(missing_ok=True)
                up.locks.pop(uid, None)
                dest = await up.finalize(meta, part)
                return web.json_response({"offset": new_off, "done": True, "path": dest})
            return web.json_response({"offset": new_off})

    async def h_cancel(request):
        uid = request.match_info["uid"]
        if up.load_meta(uid):
            up._meta_path(uid).unlink(missing_ok=True)
            up._part_path(uid).unlink(missing_ok=True)
        return web.json_response({"ok": True})

    @guard
    async def h_batch(request):
        """Many small files in one multipart request: field 'meta' (JSON list) then one part per file."""
        bid = request.query.get("batch", "")[:40]
        now = time.time()
        for k in [k for k, (t, _) in up.batches.items() if now - t > 3600]:
            up.batches.pop(k, None)
        done = up.batches.setdefault(bid, (now, set()))[1] if bid else set()
        reader = await request.multipart()
        who = sender(request)
        meta = None
        results = []
        idx = 0
        loop = asyncio.get_running_loop()
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "meta":
                meta = json.loads(await part.text())
                total = sum(int(m.get("size") or 0) for m in meta)
                if free_space(app["rt"]["paths"]["tmp"]) < total + SPACE_MARGIN:
                    return jerr(507, "Not enough free space on the host")
                continue
            if meta is None or idx >= len(meta):
                return jerr(400, "meta must come first and match the files")
            m = meta[idx]
            if idx in done:  # already stored by an earlier, interrupted attempt
                while await part.read_chunk(BUF):
                    pass
                results.append({"skipped": True})
                idx += 1
                continue
            parts = clean_relpath(str(m.get("path") or ""))
            if not parts:
                return jerr(400, "missing file name")
            tmp = app["rt"]["paths"]["tmp"] / f"batch-{secrets.token_hex(8)}"
            try:
                with open(tmp, "wb") as f:
                    while True:
                        chunk = await part.read_chunk(BUF)
                        if not chunk:
                            break
                        await loop.run_in_executor(None, f.write, chunk)
                dest = await up.finalize({"path": "/".join(parts), "mtime": m.get("mtime"), "from": who}, tmp)
            finally:
                tmp.unlink(missing_ok=True)
            done.add(idx)
            results.append({"path": dest})
            idx += 1
        return web.json_response({"ok": True, "files": results})

    r.add_post("/api/upload/check", h_check)
    r.add_post("/api/upload/init", h_init)
    r.add_post("/api/upload/batch", h_batch)
    r.add_get("/api/upload/{uid}", h_status)
    r.add_put("/api/upload/{uid}", h_chunk)
    r.add_post("/api/upload/{uid}", h_chunk)
    r.add_delete("/api/upload/{uid}", h_cancel)

    # ---- speed test ----
    zeros = bytes(BUF)

    async def h_speed_down(request):
        mb = max(1, min(1000, int(request.query.get("mb", "100"))))
        resp = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})
        resp.content_length = mb * BUF
        await resp.prepare(request)
        for _ in range(mb):
            await resp.write(zeros)
        await resp.write_eof()
        return resp

    async def h_speed_up(request):
        t0 = time.perf_counter()
        n = 0
        while True:
            chunk = await request.content.readany()
            if not chunk:
                break
            n += len(chunk)
        dt = time.perf_counter() - t0
        return web.json_response({"bytes": n, "seconds": dt})

    r.add_get("/api/speed/down", h_speed_down)
    r.add_post("/api/speed/up", h_speed_up)


def purge_trash(trash_dir: Path):
    for p in trash_dir.iterdir() if trash_dir.exists() else []:
        shutil.rmtree(p, ignore_errors=True)


def auto_delete(received: Path, days: int) -> int:
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    n = 0
    for dirpath, dirnames, filenames in os.walk(received, topdown=False):
        for f in filenames:
            p = Path(dirpath) / f
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    n += 1
            except OSError:
                pass
        if Path(dirpath) != received:
            try:
                os.rmdir(dirpath)  # only succeeds when empty
            except OSError:
                pass
    return n
