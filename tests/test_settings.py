import json

import pytest

from drop.config import Settings, SettingsError, validate


def test_defaults_created(tmp_path):
    s = Settings(tmp_path / "s.json")
    assert s.first_run
    data = json.loads((tmp_path / "s.json").read_text())
    assert data["port"] == 8000 and len(data["access_key"]) == 8 and data["password"] == ""
    assert data["max_parallel_uploads"] == 3 and data["auto_delete_days"] == 0


def test_corrupt_file_falls_back(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{this is not json")
    s = Settings(p)
    assert s["port"] == 8000
    assert (tmp_path / "s.corrupt.json").exists()


def test_invalid_values_fall_back_individually(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"port": "abc", "max_parallel_uploads": 99, "device_name": "PC-1",
                             "storage_dir": "relative/path", "access_key": "../../x", "start_with_windows": "yes"}))
    s = Settings(p)
    assert s["port"] == 8000
    assert s["max_parallel_uploads"] == 3
    assert s["device_name"] == "PC-1"
    assert s["start_with_windows"] is False
    assert len(s["access_key"]) == 8 and s["access_key"].isalnum()


def test_non_object_root(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("[1,2,3]")
    assert Settings(p)["port"] == 8000


@pytest.mark.parametrize("key,value", [
    ("port", 80), ("port", 70000), ("port", True), ("max_parallel_uploads", 0), ("auto_delete_days", -1),
    ("access_key", "short"), ("access_key", "has space!"), ("device_name", "   "), ("storage_dir", ""),
    ("storage_dir", "not/absolute"), ("start_with_windows", 1),
])
def test_validate_rejects(key, value):
    with pytest.raises(ValueError):
        validate(key, value)


def test_update_is_all_or_nothing(tmp_path):
    s = Settings(tmp_path / "s.json")
    with pytest.raises(SettingsError) as e:
        s.update({"port": 9000, "max_parallel_uploads": 100})
    assert "max_parallel_uploads" in e.value.errors
    assert s["port"] == 8000


async def test_guest_cannot_change_host_settings(guest):
    r = await guest.post("/api/settings", json={"changes": {"port": 9000}})
    assert r.status == 403
    d = await (await guest.get("/api/settings")).json()
    assert d["can_edit"] is False and "password" not in d["settings"]


async def test_host_can_change_settings(host, settings):
    r = await host.post("/api/settings", json={"changes": {"max_parallel_uploads": 5, "port": 9123}})
    d = await r.json()
    assert r.status == 200 and d["settings"]["max_parallel_uploads"] == 5
    assert d["restart_needed"] is True
    assert settings["port"] == 9123
    r = await host.post("/api/settings", json={"changes": {"port": 1}})
    assert r.status == 400 and "port" in (await r.json())["fields"]


async def test_guest_unlock_with_password(guest, settings):
    r = await guest.post("/api/settings/unlock", json={"password": "x"})
    assert r.status == 403  # no password set → host only
    settings.update({"password": "pw123"})
    # guest must now pass the password screen first
    await guest.post("/api/auth/password", data={"password": "pw123"})
    r = await guest.post("/api/settings/unlock", json={"password": "wrong"})
    assert r.status == 401
    r = await guest.post("/api/settings/unlock", json={"password": "pw123"})
    assert r.status == 200
    r = await guest.post("/api/settings", json={"changes": {"auto_delete_days": 7}})
    assert r.status == 200 and settings["auto_delete_days"] == 7


async def test_regen_key_disconnects_guests(make_client, settings, monkeypatch):
    """One server: requests with X-Test-Guest act as a LAN guest, others as the host."""
    from drop import server
    from conftest import KEY
    real = server.is_host_request
    monkeypatch.setattr(server, "is_host_request",
                        lambda req: False if req.headers.get("X-Test-Guest") else real(req))
    c = await make_client(host=True)
    g = {"X-Test-Guest": "1"}
    await c.get(f"/?k={KEY}", headers=g, allow_redirects=False)
    ws = await c.ws_connect("/ws", headers=g)
    await ws.send_json({"type": "hello", "name": "phone"})
    old = settings["access_key"]
    r = await c.post("/api/settings/regen_key")
    assert r.status == 200 and settings["access_key"] != old
    closed = False
    for _ in range(5):
        msg = await ws.receive(timeout=2)
        if msg.type.name in ("CLOSE", "CLOSING", "CLOSED"):
            closed = True
            break
    assert closed and ws.close_code == 4001
    assert (await c.get("/api/notes", headers=g)).status == 401
    assert (await c.get("/api/notes")).status == 200  # the host itself keeps working


async def test_storage_move(host, settings, tmp_path):
    from pathlib import Path
    old = Path(settings["storage_dir"])
    (old / "Received" / "keep.txt").write_text("k")
    new = tmp_path / "newstore"
    r = await host.post("/api/settings", json={"changes": {"storage_dir": str(new)}, "move_files": True})
    assert r.status == 200
    assert (new / "Received" / "keep.txt").read_text() == "k"
    lst = await (await host.get("/api/files/list")).json()
    assert [e["name"] for e in lst["entries"]] == ["keep.txt"]
    notes = await (await host.get("/api/notes")).json()
    assert notes["order"]  # notes reloaded from the new folder


async def test_browse_not_available_to_guests(guest):
    r = await guest.post("/api/settings/browse", json={})
    assert r.status == 403


async def test_quit_only_from_host(guest, make_client):
    r = await guest.post("/api/quit")
    assert r.status == 403  # a guest can never shut the host down
    calls = []
    host = await make_client(host=True)
    host.server.app["quit"] = lambda: calls.append(1)
    r = await host.post("/api/quit")
    assert r.status == 200
    import asyncio
    await asyncio.sleep(0.5)
    assert calls == [1]
