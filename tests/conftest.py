import json

import pytest
from aiohttp import CookieJar

from drop import autostart
from drop.config import Settings
from drop.server import create_app

KEY = "TestKey123"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    """Never touch the real %APPDATA% or the Windows registry during tests."""
    monkeypatch.setenv("DROP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(autostart, "supported", lambda: False)


@pytest.fixture
def settings(tmp_path):
    cfg = tmp_path / "config" / "settings.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"storage_dir": str(tmp_path / "store"), "access_key": KEY, "port": 8000}))
    return Settings(cfg)


@pytest.fixture
def make_client(aiohttp_client, settings):
    """make_client(host=False) → a client that is a guest (needs key) or the host machine."""
    async def factory(host=False, **kw):
        app = create_app(settings, trust_loopback=host, native_picker=False, **kw)
        return await aiohttp_client(app, cookie_jar=CookieJar(unsafe=True))
    return factory


@pytest.fixture
async def guest(make_client):
    c = await make_client(host=False)
    r = await c.get(f"/?k={KEY}", allow_redirects=False)
    assert r.status == 200 and "drop_k=" in r.headers["Set-Cookie"]
    return c


@pytest.fixture
async def host(make_client):
    return await make_client(host=True)
