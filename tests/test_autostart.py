"""Start with Windows: registry entry handling, with a fake winreg (never touches the real registry)."""
import sys
import types

import pytest

from drop import autostart


@pytest.fixture
def fake_winreg(monkeypatch):
    values = {}

    class Key:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def query(k, name):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], 1

    def delete(k, name):
        if name not in values:
            raise FileNotFoundError(name)
        del values[name]

    mod = types.SimpleNamespace(
        HKEY_CURRENT_USER=1, KEY_SET_VALUE=2, REG_SZ=1,
        OpenKey=lambda *a: Key(), QueryValueEx=query,
        SetValueEx=lambda k, name, _r, _t, v: values.__setitem__(name, v), DeleteValue=delete)
    monkeypatch.setitem(sys.modules, "winreg", mod)
    monkeypatch.setattr(autostart, "supported", lambda: True)
    return values


def test_enable_disable(fake_winreg):
    assert autostart.is_enabled() is False
    autostart.set_enabled(True)
    assert autostart.is_enabled() is True
    assert fake_winreg["Drop"].endswith("--minimized")
    autostart.set_enabled(False)
    assert autostart.is_enabled() is False
    autostart.set_enabled(False)  # disabling twice is fine


def test_command_for_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\Drop.exe")
    assert autostart.command() == r'"C:\Apps\Drop.exe" --minimized'


def test_command_from_source():
    cmd = autostart.command()
    assert "run.py" in cmd and cmd.endswith("--minimized")


async def test_ips_refresh_when_network_appears(host, monkeypatch):
    from drop import netinfo
    from drop.server import current_ips
    app = host.server.app
    monkeypatch.setattr(netinfo, "lan_ips", lambda: ["127.0.0.1"])
    app["rt"]["ips_at"] = -99
    assert current_ips(app) == ["127.0.0.1"]
    monkeypatch.setattr(netinfo, "lan_ips", lambda: ["192.168.1.50"])
    app["rt"]["ips_at"] = -99  # skip the 5 s cache
    d = await (await host.get("/api/bootstrap")).json()
    assert d["connect"]["ips"] == ["192.168.1.50"]
    assert d["connect"]["urls"]["192.168.1.50"].startswith("http://192.168.1.50:")
