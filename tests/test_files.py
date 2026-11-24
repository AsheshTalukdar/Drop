import io
import json
import os
import zipfile
from pathlib import Path

import aiohttp
import pytest


def recv(settings) -> Path:
    return Path(settings["storage_dir"]) / "Received"


async def upload(c, path, data: bytes, chunk=3):
    r = await c.post("/api/upload/init", json={"path": path, "size": len(data)})
    assert r.status == 200, await r.text()
    d = await r.json()
    off = d["offset"]
    uid = d["id"]
    if d.get("done"):
        return d
    while off < len(data):
        r = await c.put(f"/api/upload/{uid}?offset={off}", data=data[off:off + chunk])
        d = await r.json()
        off = d["offset"]
    assert d.get("done")
    return d


async def test_chunked_upload_and_list(guest, settings):
    d = await upload(guest, "hello.txt", b"hello world")
    assert d["path"] == "hello.txt"
    assert (recv(settings) / "hello.txt").read_bytes() == b"hello world"
    lst = await (await guest.get("/api/files/list")).json()
    assert lst["entries"][0]["name"] == "hello.txt" and lst["entries"][0]["size"] == 11


async def test_zero_byte_file(guest, settings):
    d = await upload(guest, "empty.bin", b"")
    assert d["done"] and (recv(settings) / "empty.bin").stat().st_size == 0


async def test_folder_structure_kept(guest, settings):
    await upload(guest, "Trip/Day 1/a.jpg", b"AAA")
    await upload(guest, "Trip/Day 2/b.jpg", b"BBB")
    assert (recv(settings) / "Trip" / "Day 1" / "a.jpg").read_bytes() == b"AAA"
    lst = await (await guest.get("/api/files/list", params={"p": "Trip"})).json()
    assert [e["name"] for e in lst["entries"]] == ["Day 1", "Day 2"]


async def test_name_clash_never_overwrites(guest, settings):
    await upload(guest, "a.txt", b"1")
    d2 = await upload(guest, "a.txt", b"2")
    d3 = await upload(guest, "a.txt", b"3")
    assert d2["path"] == "a (1).txt" and d3["path"] == "a (2).txt"
    assert (recv(settings) / "a.txt").read_bytes() == b"1"


@pytest.mark.parametrize("bad", ["../escape.txt", "..\\escape.txt", "/abs.txt", "C:\\x.txt", "a/../../x"])
async def test_upload_traversal_rejected(guest, settings, bad):
    r = await guest.post("/api/upload/init", json={"path": bad, "size": 1})
    assert r.status == 400
    assert not (Path(settings["storage_dir"]) / "escape.txt").exists()


async def test_reserved_and_unicode_names(guest, settings):
    d = await upload(guest, "CON.txt", b"x")
    assert d["path"] == "_CON.txt"
    d = await upload(guest, "Фото/日本 🎉.txt", "ü".encode())
    assert (recv(settings) / "Фото" / "日本 🎉.txt").exists()


async def test_resume_after_interrupted_chunk(guest, settings):
    data = os.urandom(50_000)
    r = await guest.post("/api/upload/init", json={"path": "big.bin", "size": len(data), "fp": "big|50000|1"})
    uid = (await r.json())["id"]
    # first chunk OK
    await guest.put(f"/api/upload/{uid}?offset=0", data=data[:20_000])
    # client thinks it is at 30k (lost response) → server says where it really is
    r = await guest.put(f"/api/upload/{uid}?offset=30000", data=data[30_000:40_000])
    assert r.status == 409
    assert (await r.json())["offset"] == 20_000

    # an interrupted chunk: the connection dies mid-body
    async def broken_body():
        yield data[20_000:25_000]
        raise ConnectionError("cable pulled")
    with pytest.raises(Exception):
        await guest.put(f"/api/upload/{uid}?offset=20000", data=broken_body())
    st = await (await guest.get(f"/api/upload/{uid}")).json()
    assert 20_000 <= st["offset"] <= 25_000
    # same file picked again (e.g. after reload) → server offers to resume
    r = await guest.post("/api/upload/init", json={"path": "big.bin", "size": len(data), "fp": "big|50000|1"})
    d = await r.json()
    assert d["id"] == uid and d["resumed"] and d["offset"] == st["offset"]
    r = await guest.put(f"/api/upload/{uid}?offset={d['offset']}", data=data[d["offset"]:])
    assert (await r.json())["done"]
    assert (recv(settings) / "big.bin").read_bytes() == data


async def test_chunk_larger_than_declared_rejected(guest):
    r = await guest.post("/api/upload/init", json={"path": "x.bin", "size": 4})
    uid = (await r.json())["id"]
    r = await guest.put(f"/api/upload/{uid}?offset=0", data=b"123456")
    assert r.status == 400


async def test_cancel_upload(guest, settings):
    r = await guest.post("/api/upload/init", json={"path": "x.bin", "size": 10})
    uid = (await r.json())["id"]
    await guest.put(f"/api/upload/{uid}?offset=0", data=b"12345")
    await guest.delete(f"/api/upload/{uid}")
    assert (await guest.get(f"/api/upload/{uid}")).status == 404
    assert not list((Path(settings["storage_dir"]) / ".tmp").glob(f"{uid}*"))


async def test_not_enough_space(guest, monkeypatch):
    from drop import files
    monkeypatch.setattr(files, "free_space", lambda p: 1000)
    r = await guest.post("/api/upload/init", json={"path": "x.bin", "size": 10_000})
    assert r.status == 507
    r = await guest.post("/api/upload/check", json={"bytes": 10_000})
    assert (await r.json())["ok"] is False


async def test_batch_upload_and_retry_skips_done(guest, settings):
    def form(files):
        fd = aiohttp.FormData()
        fd.add_field("meta", json.dumps([{"path": p, "size": len(b)} for p, b in files]))
        for p, b in files:
            fd.add_field("f", io.BytesIO(b), filename=p.split("/")[-1])
        return fd
    files = [("s/one.txt", b"1"), ("s/two.txt", b"22"), ("s/three.txt", b"333")]
    r = await guest.post("/api/upload/batch?batch=b1", data=form(files))
    assert r.status == 200
    # retry of the same batch (e.g. response lost) must not create duplicates
    r = await guest.post("/api/upload/batch?batch=b1", data=form(files))
    assert all(x.get("skipped") for x in (await r.json())["files"])
    assert sorted(p.name for p in (recv(settings) / "s").iterdir()) == ["one.txt", "three.txt", "two.txt"]


async def test_download_headers_and_range(guest, settings):
    data = bytes(range(256)) * 40
    await upload(guest, "Отчёт 2024.bin", data, chunk=4096)
    r = await guest.get("/api/files/dl", params={"p": "Отчёт 2024.bin"})
    assert r.status == 200
    assert int(r.headers["Content-Length"]) == len(data)
    cd = r.headers["Content-Disposition"]
    assert cd.startswith("attachment;") and "filename*=UTF-8''%D0%9E%D1%82%D1%87%D1%91%D1%82%202024.bin" in cd
    assert r.headers.get("Accept-Ranges") == "bytes"
    assert await r.read() == data
    r = await guest.get("/api/files/dl", params={"p": "Отчёт 2024.bin"}, headers={"Range": "bytes=100-199"})
    assert r.status == 206
    assert r.headers["Content-Range"] == f"bytes 100-199/{len(data)}"
    assert await r.read() == data[100:200]
    r = await guest.get("/api/files/dl", params={"p": "Отчёт 2024.bin"}, headers={"Range": "bytes=-10"})
    assert await r.read() == data[-10:]


@pytest.mark.parametrize("bad", ["../settings.json", "..\\..\\x", "/etc/passwd", "C:/Windows/win.ini", "..", "a/../../.."])
async def test_download_traversal_blocked(guest, bad):
    r = await guest.get("/api/files/dl", params={"p": bad})
    assert r.status in (400, 404)


async def test_cannot_reach_internal_folders(guest, settings):
    (Path(settings["storage_dir"]) / ".tmp" / "secret.part").write_text("x")
    r = await guest.get("/api/files/dl", params={"p": "../.tmp/secret.part"})
    assert r.status == 400


async def test_html_preview_is_sandboxed(guest):
    await upload(guest, "page.html", b"<script>alert(1)</script>")
    r = await guest.get("/api/files/dl", params={"p": "page.html", "inline": "1"})
    assert r.headers["Content-Security-Policy"] == "sandbox"
    assert r.headers["Content-Type"].startswith("text/plain")


async def test_folder_zip_stream(guest, settings):
    await upload(guest, "Pics/a.txt", b"alpha")
    await upload(guest, "Pics/sub/b.txt", b"beta")
    await upload(guest, "Pics/ünï.txt", "ü".encode())
    (recv(settings) / "Pics" / "emptydir").mkdir()
    r = await guest.get("/api/files/zip", params={"p": "Pics"})
    assert r.status == 200
    assert r.headers["Content-Type"] == "application/zip"
    assert "Pics.zip" in r.headers["Content-Disposition"]
    z = zipfile.ZipFile(io.BytesIO(await r.read()))
    assert z.testzip() is None
    names = set(z.namelist())
    assert {"Pics/a.txt", "Pics/sub/b.txt", "Pics/ünï.txt", "Pics/emptydir/"} <= names
    assert z.read("Pics/sub/b.txt") == b"beta"
    assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())


async def test_multi_select_zip(guest):
    await upload(guest, "x.txt", b"x")
    await upload(guest, "F/y.txt", b"y")
    r = await guest.get("/api/files/zip?p=x.txt&p=F")
    z = zipfile.ZipFile(io.BytesIO(await r.read()))
    assert set(z.namelist()) >= {"x.txt", "F/", "F/y.txt"}


async def test_zip_traversal_blocked(guest):
    r = await guest.get("/api/files/zip", params={"p": "../"})
    assert r.status == 400


async def test_rename_delete_undo(guest, settings):
    await upload(guest, "a.txt", b"a")
    await upload(guest, "b.txt", b"b")
    r = await guest.post("/api/files/rename", json={"p": "a.txt", "name": "c.txt"})
    assert (await r.json())["path"] == "c.txt"
    r = await guest.post("/api/files/rename", json={"p": "c.txt", "name": "b.txt"})
    assert r.status == 409
    r = await guest.post("/api/files/rename", json={"p": "c.txt", "name": "../../evil.txt"})
    new = (await r.json())["path"]
    assert r.status == 200 and "/" not in new and (recv(settings) / new).exists()  # stays in the same folder
    r = await guest.post("/api/files/delete", json={"paths": ["b.txt"]})
    tok = (await r.json())["token"]
    assert not (recv(settings) / "b.txt").exists()
    r = await guest.post("/api/files/undo", json={"token": tok})
    assert r.status == 200
    assert (recv(settings) / "b.txt").read_bytes() == b"b"
    r = await guest.post("/api/files/undo", json={"token": tok})
    assert r.status == 410
    r = await guest.post("/api/files/delete", json={"paths": [""]})
    assert r.status == 400  # never delete the Received root


# ---------------------------------------------------------------- shared folder
@pytest.fixture
def shared(tmp_path, settings):
    d = tmp_path / "shared"
    (d / "Movies").mkdir(parents=True)
    (d / "Movies" / "film.mp4").write_bytes(b"M" * 1000)
    (d / "readme.txt").write_text("hi")
    settings.update({"shared_dir": str(d)})
    return d


async def test_shared_off_by_default(guest):
    r = await guest.get("/api/shared/list")
    assert r.status == 404


async def test_shared_browse_download_zip(guest, shared):
    lst = await (await guest.get("/api/shared/list")).json()
    assert [e["name"] for e in lst["entries"]] == ["Movies", "readme.txt"]
    r = await guest.get("/api/shared/dl", params={"p": "Movies/film.mp4"}, headers={"Range": "bytes=0-9"})
    assert r.status == 206 and await r.read() == b"M" * 10
    r = await guest.get("/api/shared/zip", params={"p": "Movies"})
    z = zipfile.ZipFile(io.BytesIO(await r.read()))
    assert z.read("Movies/film.mp4") == b"M" * 1000


async def test_shared_is_read_only(guest, shared):
    before = sorted(p.name for p in shared.rglob("*"))
    for method, url, body in [
        ("POST", "/api/shared/delete", {"paths": ["readme.txt"]}),
        ("POST", "/api/shared/rename", {"p": "readme.txt", "name": "x"}),
        ("POST", "/api/shared/upload", {}),
        ("PUT", "/api/shared/readme.txt", {}),
    ]:
        r = await guest.request(method, url, json=body)
        assert r.status in (404, 405), url
    # file endpoints for Received can't reach into the shared folder either
    r = await guest.post("/api/files/delete", json={"paths": [str(shared / "readme.txt")]})
    assert r.status == 400
    r = await guest.post("/api/upload/init", json={"path": str(shared / "new.txt"), "size": 1})
    assert r.status == 400
    assert sorted(p.name for p in shared.rglob("*")) == before


async def test_shared_traversal_blocked(guest, shared):
    r = await guest.get("/api/shared/dl", params={"p": "../config/settings.json"})
    assert r.status == 400


async def test_speed_test_endpoints(guest):
    r = await guest.get("/api/speed/down", params={"mb": "2"})
    assert len(await r.read()) == 2 * 1024 * 1024
    r = await guest.post("/api/speed/up", data=b"\0" * 1_000_000)
    assert (await r.json())["bytes"] == 1_000_000


async def test_thumbnail(guest, settings):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 30, 30)).save(buf, "PNG")
    await upload(guest, "pic.png", buf.getvalue(), chunk=1 << 20)
    r = await guest.get("/api/files/thumb", params={"p": "pic.png"})
    assert r.status == 200 and r.headers["Content-Type"] == "image/jpeg"
    im = Image.open(io.BytesIO(await r.read()))
    assert max(im.size) <= 320


async def test_auto_delete(tmp_path):
    import time
    from drop.files import auto_delete
    old = tmp_path / "d" / "old.txt"
    old.parent.mkdir()
    old.write_text("x")
    new = tmp_path / "new.txt"
    new.write_text("y")
    t = time.time() - 10 * 86400
    os.utime(old, (t, t))
    assert auto_delete(tmp_path, 5) == 1
    assert not old.exists() and not old.parent.exists() and new.exists()


async def test_stale_parts_cleaned(settings, make_client):
    import time
    tmp = Path(settings["storage_dir"]) / ".tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    stale = tmp / "abc.part"
    stale.write_bytes(b"x")
    t = time.time() - 2 * 86400
    os.utime(stale, (t, t))
    fresh = tmp / "def.part"
    fresh.write_bytes(b"x")
    await make_client()  # startup runs the cleanup
    assert not stale.exists() and fresh.exists()
