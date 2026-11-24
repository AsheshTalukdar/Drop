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
TRASH_SECONDS = 30
IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "heif", "avif", "tif", "tiff"}


def jerr(status: int, msg: str, **extra):
    return web.json_response({"error": msg, **extra}, status=status)


def content_disposition(name: str, inline: bool = False) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "_").replace("?", "_")
    quoted = urllib.parse.quote(name, safe="")
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"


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
    """FileResponse that calls sendfile in pieces below 2 GB, so huge files work on Windows."""

    async def _sendfile(self, request, fobj, offset, count):
        writer = await web.StreamResponse.prepare(self, request)
        loop = request._loop
        transport = request.transport
        if transport is None:
            raise ConnectionResetError("Connection lost")
        if self.compression:
            return await self._sendfile_fallback(writer, fobj, offset, count)
        done = 0
        try:
            while done < count:
                n = min(SENDFILE_PIECE, count - done)
                await loop.sendfile(transport, fobj, offset + done, n)
                done += n
        except NotImplementedError:
            return await self._sendfile_fallback(writer, fobj, offset + done, count - done)
        await web.StreamResponse.write_eof(self)
        return writer


def file_response(root: Path, rel: str, inline: bool):
    p = safe_resolve(root, rel)
    if not p.is_file():
        raise FileNotFoundError(rel)
    resp = BigFileResponse(p, chunk_size=BUF)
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

    def __init__(self, loop, resp):
        self.loop, self.resp = loop, resp
        self.buf = bytearray()
        self.closed = False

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


async def zip_response(request: web.Request, root: Path, rels: list[str], name: str):
    entries = list(zip_entries(root, rels))  # validates every path before we start sending
    resp = web.StreamResponse(headers={
        "Content-Type": "application/zip",
        "Content-Disposition": content_disposition(name),
        "Cache-Control": "no-store",
    })
    await resp.prepare(request)
    loop = asyncio.get_running_loop()
    writer = _ThreadWriter(loop, resp)
    try:
        await loop.run_in_executor(None, _write_zip, writer, entries)
        await resp.write_eof()
    except (ConnectionResetError, ConnectionError, asyncio.CancelledError, RuntimeError) as e:
        log.info("zip download aborted: %s", e)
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
        self.app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return dest.relative_to(recv.resolve()).as_posix()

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
            return web.json_response(data)

        @guard
        async def h_dl(request):
            return file_response(root_fn(), request.query.get("p", ""), request.query.get("inline") == "1")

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
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return web.json_response({"ok": True, "path": dest.relative_to(root.resolve()).as_posix()})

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
        targets = []
        for rel in rels:
            p = safe_resolve(root, rel)
            if p == root.resolve():
                return jerr(400, "cannot delete the Received folder")
            if p.exists():
                targets.append(p)
        tok = secrets.token_hex(8)
        tdir = app["rt"]["paths"]["trash"] / tok
        moved = []
        for i, p in enumerate(targets):
            slot = tdir / str(i)
            slot.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(slot / p.name))
            moved.append((str(slot / p.name), str(p)))
        trash[tok] = {"dir": str(tdir), "items": moved}
        asyncio.get_running_loop().call_later(TRASH_SECONDS, _purge, tok)
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
        return web.json_response({"ok": True, "token": tok, "count": len(moved), "undo_seconds": TRASH_SECONDS})

    async def h_undo(request):
        data = await _read_json(request)
        item = trash.pop(str(data.get("token")), None)
        if not item:
            return jerr(410, "Too late to undo")
        for t, orig in item["items"]:
            o = Path(orig)
            o.parent.mkdir(parents=True, exist_ok=True)
            dest = o if not o.exists() else unique_path(o.parent, o.name)
            shutil.move(t, str(dest))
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
        meta = {"id": uid, "path": clean, "size": size, "fp": fp, "mtime": data.get("mtime"), "created": time.time()}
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
                dest = await up.finalize({"path": "/".join(parts), "mtime": m.get("mtime")}, tmp)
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
