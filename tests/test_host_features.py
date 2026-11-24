"""Host-only conveniences (show in folder, connection log) and device grouping."""
import asyncio
import json

import pytest

from drop import tray


@pytest.fixture
def revealed(monkeypatch):
    calls = []
    monkeypatch.setattr(tray, "reveal_path", lambda p: calls.append(str(p)))
    return calls


async def _upload(c, path, data=b"x"):
    r = await c.post("/api/upload/init", json={"path": path, "size": len(data)})
    uid = (await r.json())["id"]
    await c.put(f"/api/upload/{uid}?offset=0", data=data)


async def test_host_show_in_folder(host, revealed):
    await _upload(host, "a.txt")
    r = await host.post("/api/files/reveal", json={"p": "a.txt"})
    assert r.status == 200 and revealed[-1].endswith("a.txt")
    r = await host.post("/api/files/reveal", json={"p": "../../etc"})
    assert r.status == 400


async def test_guest_cannot_open_explorer_on_host(guest, revealed):
    await _upload(guest, "a.txt")
    assert (await guest.post("/api/files/reveal", json={"p": "a.txt"})).status == 403
    nid = (await (await guest.get("/api/notes")).json())["order"][0]["id"]
    assert (await guest.post(f"/api/notes/{nid}/reveal")).status == 403
    assert revealed == []


async def test_host_note_reveal_saves_first(host, revealed, settings):
    from pathlib import Path
    nid = (await (await host.get("/api/notes")).json())["order"][0]["id"]
    await host.put(f"/api/notes/{nid}", json={"text": "unsaved yet"})
    r = await host.post(f"/api/notes/{nid}/reveal")
    path = Path((await r.json())["path"])
    assert path.read_text(encoding="utf-8") == "unsaved yet" and revealed[-1] == str(path)


async def test_connection_log_host_only(make_client, settings):
    from conftest import KEY
    c = await make_client()  # a guest
    await c.get("/")  # refused: no key
    await c.get(f"/?k={KEY}")  # opened
    assert (await c.get("/api/diag")).status == 403
    app = c.server.app
    texts = [e["text"] for e in app["rt"]["events"]]
    assert any("Refused" in t for t in texts) and any("Opened Drop" in t for t in texts)


async def test_tabs_of_one_browser_are_one_device(guest):
    async def hello(ws, name, did):
        await ws.send_json({"type": "hello", "name": name, "kind": "desktop", "did": did})
        while True:
            m = json.loads((await asyncio.wait_for(ws.receive(), 2)).data)
            if m["type"] == "welcome":
                return m
    a1 = await guest.ws_connect("/ws")
    a2 = await guest.ws_connect("/ws")
    b = await guest.ws_connect("/ws")
    await hello(a1, "Laptop", "browserA")
    await hello(a2, "Laptop", "browserA")
    w = await hello(b, "Phone", "browserB")
    devices = w["devices"]
    assert len(devices) == 2
    lap = next(d for d in devices if d["name"] == "Laptop")
    assert lap["tabs"] == 2 and len(lap["ids"]) == 2 and lap["where"] == "127.0.0.1"
    for ws in (a1, a2, b):
        await ws.close()
