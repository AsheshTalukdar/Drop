"""Known devices, sender names, delete + undo, download progress, targeted sends, links, pinned notes."""
import asyncio
import json
from pathlib import Path

import pytest
from aiohttp import CookieJar
from aiohttp.test_utils import TestClient

from drop import files as files_mod
from drop.config import Settings
from drop.server import create_app

from conftest import KEY
from test_files import recv, upload


async def _recv_type(ws, t, timeout=2):
    while True:
        msg = await asyncio.wait_for(ws.receive(), timeout)
        data = json.loads(msg.data)
        if data["type"] == t:
            return data


async def _no_message(ws, t, wait=0.3):
    try:
        while True:
            msg = await asyncio.wait_for(ws.receive(), wait)
            if json.loads(msg.data)["type"] == t:
                return False
    except asyncio.TimeoutError:
        return True


async def _join(ws, name, did):
    await ws.send_json({"type": "hello", "name": name, "kind": "phone", "did": did})
    return await _recv_type(ws, "welcome")


# ---------------------------------------------------------------- known devices
@pytest.fixture
async def two_guests(aiohttp_client, settings):
    """Guest A is unlocked as admin (with the host password); guest B is a second browser on the same server."""
    settings.update({"password": "pw"})
    app = create_app(settings, trust_loopback=False, native_picker=False)
    a = await aiohttp_client(app, cookie_jar=CookieJar(unsafe=True))
    b = TestClient(a.server, cookie_jar=CookieJar(unsafe=True))
    await b.start_server()
    for c in (a, b):
        c.session.headers["User-Agent"] = "Mozilla/5.0 (Linux; Android 15) Chrome/140" if c is b else "Windows Chrome/140"
    await a.get(f"/?k={KEY}")
    await a.post("/api/auth/password", data={"password": "pw"})
    assert (await a.post("/api/settings/unlock", json={"password": "pw"})).status == 200
    yield app, a, b
    await b.close()


async def _enter(c):
    await c.get(f"/?k={KEY}", allow_redirects=False)
    return await c.post("/api/auth/password", data={"password": "pw"}, allow_redirects=False)


async def test_device_is_listed_and_can_be_removed(two_guests):
    app, a, b = two_guests
    await _enter(b)
    assert (await b.get("/api/notes")).status == 200
    devs = (await (await a.get("/api/devices")).json())["devices"]
    phone = next(d for d in devs if "Android" in d["agent"])
    assert phone["status"] == "allowed" and "id" not in phone  # the cookie secret is never listed
    # guests without the host's OK can't see or change the list
    assert (await b.get("/api/devices")).status == 403
    assert (await b.post(f"/api/devices/{phone['pid']}/remove")).status == 403
    # remove it: its saved access stops working …
    assert (await a.post(f"/api/devices/{phone['pid']}/remove")).status == 200
    r = await b.get("/api/notes")
    assert r.status == 401 and (await r.json())["error"] == "removed"
    r = await b.get("/")
    assert r.status == 401 and "removed this device" in await r.text()
    # … until it opens the link (scans the QR code) again
    await _enter(b)
    assert (await b.get("/api/notes")).status == 200


async def test_approval_needed_for_new_devices(two_guests, settings):
    app, a, b = two_guests
    settings.update({"approve_new_devices": True})
    await _enter(b)
    r = await b.get("/")
    assert r.status == 403 and "Waiting for the host" in await r.text() and r.headers["Refresh"] == "3"
    r = await b.get("/api/notes")
    assert r.status == 403 and (await r.json())["error"] == "pending"
    boot = await (await a.get("/api/bootstrap")).json()
    assert len(boot["pending_devices"]) == 1
    pid = boot["pending_devices"][0]["pid"]
    assert (await a.post(f"/api/devices/{pid}/allow")).status == 200
    assert (await b.get("/api/notes")).status == 200
    # devices that were allowed before stay allowed
    assert (await a.get("/api/notes")).status == 200


async def test_refusing_a_waiting_device(two_guests, settings):
    app, a, b = two_guests
    settings.update({"approve_new_devices": True})
    await _enter(b)
    await b.get("/")
    pid = (await (await a.get("/api/bootstrap")).json())["pending_devices"][0]["pid"]
    assert (await a.post(f"/api/devices/{pid}/remove")).status == 200
    r = await b.get("/")
    assert r.status == 401 and "removed this device" in await r.text()


async def test_one_page_load_makes_one_device(two_guests):
    app, a, b = two_guests
    await _enter(b)
    # several requests at once before the first device cookie arrives
    await asyncio.gather(*(b.get("/api/bootstrap") for _ in range(5)))
    devs = (await (await a.get("/api/devices")).json())["devices"]
    assert sum("Android" in d["agent"] for d in devs) == 1


def test_device_list_survives_restart(settings, tmp_path):
    from drop.devices import DeviceRegistry
    reg = DeviceRegistry(tmp_path / "devices.json")
    d = reg.add("allowed", "1.2.3.4", "Android · Chrome")
    reg.seen(d, name="Rahim's Phone", kind="phone")
    reg2 = DeviceRegistry(tmp_path / "devices.json")
    assert reg2.get(d["id"])["name"] == "Rahim's Phone"
    assert reg2.remove(d["pid"]) and reg2.get(d["id"]) is None


async def test_connect_info_has_local_name(host):
    boot = await (await host.get("/api/bootstrap")).json()
    url = boot["connect"]["local_url"]
    assert url == "" or (url.startswith("http://") and ".local:" in url and f"k={KEY}" in url)


# ---------------------------------------------------------------- who sent it
async def test_sender_name_is_shown_and_follows_renames(guest, settings):
    guest.session.headers["X-Drop-From"] = "Rahim%27s%20Phone"
    await upload(guest, "Trip/a.jpg", b"AAA")
    lst = await (await guest.get("/api/files/list", params={"p": "Trip"})).json()
    assert lst["entries"][0]["from"] == "Rahim's Phone"
    await guest.post("/api/files/rename", json={"p": "Trip", "name": "Holiday"})
    lst = await (await guest.get("/api/files/list", params={"p": "Holiday"})).json()
    assert lst["entries"][0]["from"] == "Rahim's Phone"
    # it survives a restart (saved next to Received)
    app_info = guest.server.app["finfo"]
    app_info.save()
    assert "Holiday/a.jpg" in json.loads((Path(settings["storage_dir"]) / ".drop-files.json").read_text())


async def test_sender_name_for_small_file_batches(guest):
    guest.session.headers["X-Drop-From"] = "Laptop"
    form = __import__("aiohttp").FormData()
    form.add_field("meta", json.dumps([{"path": "x.txt", "size": 1}]))
    form.add_field("f", b"x", filename="x.txt")
    assert (await guest.post("/api/upload/batch?batch=b1", data=form)).status == 200
    lst = await (await guest.get("/api/files/list")).json()
    assert lst["entries"][0]["from"] == "Laptop"


# ---------------------------------------------------------------- delete + undo
async def test_undo_brings_back_the_sender_name(guest, settings):
    guest.session.headers["X-Drop-From"] = "Phone"
    await upload(guest, "Folder/b.txt", b"bb")
    tok = (await (await guest.post("/api/files/delete", json={"paths": ["Folder"]})).json())["token"]
    assert (await guest.post("/api/files/undo", json={"token": tok})).status == 200
    lst = await (await guest.get("/api/files/list", params={"p": "Folder"})).json()
    assert lst["entries"][0]["from"] == "Phone"


async def test_undo_never_overwrites(guest, settings):
    await upload(guest, "a.txt", b"old")
    tok = (await (await guest.post("/api/files/delete", json={"paths": ["a.txt"]})).json())["token"]
    await upload(guest, "a.txt", b"new")
    assert (await guest.post("/api/files/undo", json={"token": tok})).status == 200
    assert (recv(settings) / "a.txt").read_bytes() == b"new"
    assert (recv(settings) / "a (1).txt").read_bytes() == b"old"


async def test_deleted_files_are_gone_after_the_undo_time(guest, settings, monkeypatch):
    monkeypatch.setattr(files_mod, "TRASH_SECONDS", 0.05)
    await upload(guest, "a.txt", b"a")
    tok = (await (await guest.post("/api/files/delete", json={"paths": ["a.txt"]})).json())["token"]
    await asyncio.sleep(0.3)
    assert (await guest.post("/api/files/undo", json={"token": tok})).status == 410
    assert list((Path(settings["storage_dir"]) / ".trash").iterdir()) == []


async def test_no_trash_or_storage_api(guest):
    for path in ("/api/trash", "/api/files/usage"):
        assert (await guest.get(path)).status == 404


# ---------------------------------------------------------------- download progress
async def test_download_progress_over_websocket(guest, monkeypatch):
    monkeypatch.setattr(files_mod, "PROGRESS_PIECE", 1000)
    monkeypatch.setattr(files_mod, "PROGRESS_EVERY", 0)
    data = bytes(range(256)) * 20  # 5120 bytes → several pieces
    await upload(guest, "big.bin", data, chunk=len(data))
    ws = await guest.ws_connect("/ws")
    me = (await _join(ws, "Phone", "dev1"))["id"]
    r = await guest.get("/api/files/dl", params={"p": "big.bin", "tid": "t1", "ws": me})
    assert await r.read() == data  # the file itself is untouched
    msgs = []
    while not msgs or not (msgs[-1]["done"] or msgs[-1]["error"]):
        msgs.append(await _recv_type(ws, "dl"))
    assert msgs[0]["sent"] == 0 and msgs[-1]["done"] and msgs[-1]["sent"] == msgs[-1]["total"] == len(data)
    assert len(msgs) >= 3 and all(m["tid"] == "t1" for m in msgs)
    # without tid/ws nothing is sent, and a bad ws id is ignored
    assert await (await guest.get("/api/files/dl", params={"p": "big.bin", "tid": "t2", "ws": "nobody"})).read() == data
    assert await _no_message(ws, "dl")
    await ws.close()


async def test_zip_download_progress(guest):
    await upload(guest, "F/a.txt", b"a" * 3000)
    ws = await guest.ws_connect("/ws")
    me = (await _join(ws, "Phone", "dev1"))["id"]
    r = await guest.get("/api/files/zip", params={"p": "F", "tid": "z1", "ws": me})
    body = await r.read()
    assert body[:2] == b"PK"
    last = None
    while last is None or not last["done"]:
        last = await _recv_type(ws, "dl")
    assert last["done"] and last["sent"] == len(body)
    await ws.close()


# ---------------------------------------------------------------- send to one device, send a link
async def test_files_sent_to_one_device(guest):
    a = await guest.ws_connect("/ws")
    b = await guest.ws_connect("/ws")
    c = await guest.ws_connect("/ws")
    await _join(a, "Laptop", "devA")
    await _join(b, "Phone B", "devB")
    await _join(c, "Phone C", "devC")
    await a.send_json({"type": "sent", "count": 2, "to": "devB", "paths": ["x.jpg", "y.jpg"]})
    t = await _recv_type(b, "toast")
    assert t["text"] == "Laptop sent you 2 files" and t["paths"] == ["x.jpg", "y.jpg"]
    assert await _no_message(c, "toast")
    # to everyone: the old message, no download list
    await a.send_json({"type": "sent", "count": 1})
    t = await _recv_type(c, "toast")
    assert t["text"] == "Laptop sent 1 file" and t["paths"] == []
    for ws in (a, b, c):
        await ws.close()


async def test_send_a_link(guest):
    a = await guest.ws_connect("/ws")
    b = await guest.ws_connect("/ws")
    await _join(a, "Laptop", "devA")
    await _join(b, "Phone", "devB")
    await a.send_json({"type": "link", "url": "https://example.com/a?b=1", "to": "devB"})
    got = await _recv_type(b, "link")
    assert got == {"type": "link", "url": "https://example.com/a?b=1", "name": "Laptop"}
    assert (await _recv_type(a, "link_sent"))["count"] == 1
    for bad in ("javascript:alert(1)", "file:///C:/x", "https://a b", "x" * 3000):
        await a.send_json({"type": "link", "url": bad})
    assert await _no_message(b, "link")
    await a.close()
    await b.close()


# ---------------------------------------------------------------- notes: pin, one version
async def test_pinned_notes_come_first(guest):
    ids = []
    for name in ("A", "B", "C"):
        ids.append((await (await guest.post("/api/notes", json={"name": name})).json())["id"])
    await guest.put(f"/api/notes/{ids[2]}", json={"pinned": True})
    order = (await (await guest.get("/api/notes")).json())["order"]
    assert order[0]["id"] == ids[2] and order[0]["pinned"] is True
    # reordering can't put an unpinned note before a pinned one
    await guest.post("/api/notes/order", json={"order": [o["id"] for o in reversed(order)]})
    order = (await (await guest.get("/api/notes")).json())["order"]
    assert order[0]["id"] == ids[2]
    await guest.put(f"/api/notes/{ids[2]}", json={"pinned": False})
    assert all(not o["pinned"] for o in (await (await guest.get("/api/notes")).json())["order"])


def test_pins_survive_restart(tmp_path):
    from drop.notes import NoteStore
    s = NoteStore(tmp_path / "Notes", tmp_path / "Notes" / ".history")
    n = s.create("Shopping")
    s.set_pinned(n.id, True)
    s2 = NoteStore(tmp_path / "Notes", tmp_path / "Notes" / ".history")
    assert s2.order[0] == n.id and s2.get(n.id).pinned


async def test_read_one_history_version(guest):
    nid = (await (await guest.get("/api/notes")).json())["order"][0]["id"]
    await guest.put(f"/api/notes/{nid}", json={"text": "line one\nline two"})
    sid = (await (await guest.post(f"/api/notes/{nid}/snapshot")).json())["id"]
    v = await (await guest.get(f"/api/notes/{nid}/history/{sid}")).json()
    assert v["text"] == "line one\nline two"
    assert (await guest.get(f"/api/notes/{nid}/history/..%2Fx")).status == 404
