import asyncio
import json

import pytest
from aiohttp import web

from drop import notes as notes_mod
from drop.notes import NoteStore


def make_store(tmp_path, **kw):
    return NoteStore(tmp_path / "Notes", tmp_path / "Notes" / ".history", **kw)


def test_default_note_and_persistence(tmp_path):
    s = make_store(tmp_path)
    assert [n["name"] for n in s.meta()] == ["Clipboard"]
    nid = s.order[0]
    s.set_text(nid, "hello\nworld ✓")  # no running loop → saved immediately
    assert (tmp_path / "Notes" / "Clipboard.txt").read_text(encoding="utf-8") == "hello\nworld ✓"
    s2 = make_store(tmp_path)
    assert s2.get(nid).text == "hello\nworld ✓"


def test_create_rename_delete_reorder(tmp_path):
    s = make_store(tmp_path)
    a = s.create("Links", "x")
    b = s.create("Work")
    s.rename(a.id, "My Links")
    assert (tmp_path / "Notes" / "My Links.txt").exists()
    assert not (tmp_path / "Notes" / "Links.txt").exists()
    s.reorder([b.id, a.id, s.order[0]])
    assert s.order[0] == b.id
    with pytest.raises(ValueError):
        s.reorder([b.id])
    s.delete(a.id)
    assert not (tmp_path / "Notes" / "My Links.txt").exists()
    s2 = make_store(tmp_path)
    assert [n["name"] for n in s2.meta()] == ["Work", "Clipboard"]


def test_unsafe_note_names_become_safe_files(tmp_path):
    s = make_store(tmp_path)
    n = s.create("../../evil:name")
    p = (tmp_path / "Notes" / n.file).resolve()
    assert p.parent == (tmp_path / "Notes").resolve()
    n2 = s.create("CON")
    assert n2.file == "_CON.txt"


def test_hand_added_txt_is_picked_up(tmp_path):
    make_store(tmp_path)
    (tmp_path / "Notes" / "Shopping.txt").write_text("milk", encoding="utf-8")
    s = make_store(tmp_path)
    assert "Shopping" in [n["name"] for n in s.meta()]


def test_corrupt_meta_rebuilds(tmp_path):
    s = make_store(tmp_path)
    s.set_text(s.order[0], "keep me")
    (tmp_path / "Notes" / ".drop-notes.json").write_text("{not json", encoding="utf-8")
    s2 = make_store(tmp_path)
    assert any(n.text == "keep me" for n in s2.notes.values())


def test_atomic_write_leaves_no_temp_files(tmp_path):
    s = make_store(tmp_path)
    for i in range(5):
        s.set_text(s.order[0], f"v{i}")
    leftovers = [p.name for p in (tmp_path / "Notes").iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_history_limits_and_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(notes_mod, "SNAPSHOT_EVERY", 0)
    monkeypatch.setattr(notes_mod, "KEEP_SNAPSHOTS", 5)
    s = make_store(tmp_path)
    nid = s.order[0]
    for i in range(8):
        s.set_text(nid, f"version {i}")
    hist = s.history(nid)
    assert len(hist) == 5
    assert hist[0]["preview"] == "version 7"
    oldest = hist[-1]
    rev, undo = s.restore(nid, oldest["id"])
    assert s.get(nid).text == oldest["preview"]
    # restoring is undoable
    s.restore(nid, undo)
    assert s.get(nid).text == "version 7"


def test_history_at_most_once_per_minute(tmp_path):
    s = make_store(tmp_path)
    nid = s.order[0]
    for i in range(10):
        s.set_text(nid, f"v{i}")
    assert len(s.history(nid)) == 1


async def test_debounced_save(tmp_path, monkeypatch):
    monkeypatch.setattr(notes_mod, "SAVE_DELAY", 0.05)
    saved = []
    s = make_store(tmp_path, on_saved=lambda nid, rev: saved.append(rev))
    nid = s.order[0]
    s.set_text(nid, "a")
    s.set_text(nid, "ab")
    s.set_text(nid, "abc")
    assert (tmp_path / "Notes" / "Clipboard.txt").read_text() == ""
    await asyncio.sleep(0.15)
    assert (tmp_path / "Notes" / "Clipboard.txt").read_text() == "abc"
    assert saved == [3]  # one write for the burst


async def test_flush_on_shutdown(tmp_path):
    s = make_store(tmp_path)
    s.set_text(s.order[0], "unsaved")
    s.flush_all()
    assert (tmp_path / "Notes" / "Clipboard.txt").read_text() == "unsaved"


# ---------------------------------------------------------------- HTTP + WebSocket
async def test_notes_api(guest):
    r = await guest.post("/api/notes", json={"name": "Links", "text": "https://x"})
    nid = (await r.json())["id"]
    d = await (await guest.get(f"/api/notes/{nid}")).json()
    assert d["text"] == "https://x"
    r = await guest.put(f"/api/notes/{nid}", json={"name": "Web"})
    assert (await r.json())["name"] == "Web"
    r = await guest.post(f"/api/notes/{nid}/send")
    path = (await r.json())["path"]
    assert path == "Web.txt"
    d = await (await guest.get("/api/files/list")).json()
    assert [e["name"] for e in d["entries"]] == ["Web.txt"]
    assert (await guest.delete(f"/api/notes/{nid}")).status == 200
    assert (await guest.get(f"/api/notes/{nid}")).status == 404


async def _recv_type(ws, t, timeout=2):
    while True:
        msg = await asyncio.wait_for(ws.receive(), timeout)
        data = json.loads(msg.data)
        if data["type"] == t:
            return data


async def test_two_clients_live_sync(guest, make_client):
    other = guest  # two websockets on the same server = two devices
    ws1 = await guest.ws_connect("/ws")
    ws2 = await other.ws_connect("/ws")
    await ws1.send_json({"type": "hello", "name": "Laptop", "kind": "desktop"})
    w1 = await _recv_type(ws1, "welcome")
    await ws2.send_json({"type": "hello", "name": "Rahim's Phone", "kind": "phone"})
    await _recv_type(ws2, "welcome")
    for _ in range(5):  # presence events arrive as each device says hello
        pres = await _recv_type(ws1, "presence")
        names = {d["name"] for d in pres["devices"]}
        if {"Laptop", "Rahim's Phone"} <= names:
            break
    assert {"Laptop", "Rahim's Phone"} <= names

    nid = w1["notes"]["order"][0]["id"]
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await ws2.send_json({"type": "typing", "id": nid})
    typing = await _recv_type(ws1, "typing")
    assert typing["name"] == "Rahim's Phone"
    await ws2.send_json({"type": "note", "id": nid, "text": "hello from phone", "seq": 1})
    ack = await _recv_type(ws2, "note_ack")
    got = await _recv_type(ws1, "note")
    assert got["text"] == "hello from phone" and got["rev"] == ack["rev"] and got["name"] == "Rahim's Phone"
    assert loop.time() - t0 < 0.15  # well under the 150 ms target on loopback
    await ws1.close()
    await ws2.close()


async def test_ws_toast_when_files_sent(guest):
    ws1 = await guest.ws_connect("/ws")
    ws2 = await guest.ws_connect("/ws")
    await ws1.send_json({"type": "hello", "name": "A"})
    await ws2.send_json({"type": "hello", "name": "Rahim's Phone"})
    await _recv_type(ws1, "welcome")
    await _recv_type(ws2, "welcome")
    await ws2.send_json({"type": "sent", "count": 3})
    t = await _recv_type(ws1, "toast")
    assert t["text"] == "Rahim's Phone sent 3 files"
    await ws1.close()
    await ws2.close()


async def test_history_api_restore(guest, monkeypatch):
    monkeypatch.setattr(notes_mod, "SNAPSHOT_EVERY", 0)
    nid = (await (await guest.get("/api/notes")).json())["order"][0]["id"]
    await guest.put(f"/api/notes/{nid}", json={"text": "first"})
    snap = (await (await guest.post(f"/api/notes/{nid}/snapshot")).json())["id"]
    await guest.put(f"/api/notes/{nid}", json={"text": "second"})
    r = await guest.post(f"/api/notes/{nid}/restore", json={"snapshot": snap})
    body = await r.json()
    assert body["text"] == "first" and body["undo"]
    r = await guest.post(f"/api/notes/{nid}/restore", json={"snapshot": "../../etc"})
    assert r.status == 404


def test_delete_one_snapshot_and_clear_history(tmp_path, monkeypatch):
    monkeypatch.setattr(notes_mod, "SNAPSHOT_EVERY", 0)
    s = make_store(tmp_path)
    nid = s.order[0]
    for i in range(4):
        s.set_text(nid, f"v{i}")
    hist = s.history(nid)
    assert len(hist) == 4
    s.delete_snapshot(nid, hist[1]["id"])
    assert [h["preview"] for h in s.history(nid)] == ["v3", "v1", "v0"]
    with pytest.raises(FileNotFoundError):
        s.delete_snapshot(nid, hist[1]["id"])
    with pytest.raises(ValueError):
        s.delete_snapshot(nid, "../x")
    assert s.clear_history(nid) == 3
    assert s.history(nid) == []
    # the note itself is untouched, and a new edit starts a fresh history right away
    assert s.get(nid).text == "v3"
    monkeypatch.setattr(notes_mod, "SNAPSHOT_EVERY", 60)
    s.set_text(nid, "after clear")
    assert [h["preview"] for h in s.history(nid)] == ["after clear"]


async def test_history_api_delete_and_clear(guest, monkeypatch):
    monkeypatch.setattr(notes_mod, "SNAPSHOT_EVERY", 0)
    nid = (await (await guest.get("/api/notes")).json())["order"][0]["id"]
    snaps = []
    for t in ("one", "two", "three"):
        await guest.put(f"/api/notes/{nid}", json={"text": t})
        snaps.append((await (await guest.post(f"/api/notes/{nid}/snapshot")).json())["id"])
    n = len((await (await guest.get(f"/api/notes/{nid}/history")).json())["history"])
    r = await guest.delete(f"/api/notes/{nid}/history/{snaps[0]}")
    assert r.status == 200
    hist = (await (await guest.get(f"/api/notes/{nid}/history")).json())["history"]
    assert len(hist) == n - 1 and snaps[0] not in [h["id"] for h in hist]
    assert (await guest.delete(f"/api/notes/{nid}/history/{snaps[0]}")).status == 404
    assert (await guest.delete(f"/api/notes/{nid}/history/..%2F..%2Fsettings")).status == 404
    assert (await guest.delete("/api/notes/nope/history")).status == 404
    r = await guest.delete(f"/api/notes/{nid}/history")
    assert (await r.json())["count"] == n - 1
    assert (await (await guest.get(f"/api/notes/{nid}/history")).json())["history"] == []
    assert (await (await guest.get(f"/api/notes/{nid}")).json())["text"] == "three"


async def test_history_api_needs_access_key(make_client):
    c = await make_client(host=False)
    assert (await c.delete("/api/notes/abc/history")).status == 401
