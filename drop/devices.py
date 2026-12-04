"""Known guest devices: one record per browser, so the host can see, approve and remove them.

Each guest browser gets a random device cookie. The record behind it says whether the device
is allowed or still waiting for the host's OK. Removing a device deletes its record: its cookie
then points at nothing, and it has to open the link (scan the QR code) again to come back.

The cookie value is a secret: lists and URLs only ever show a separate public id ("pid").
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import time
from pathlib import Path

log = logging.getLogger("drop.devices")

MAX_DEVICES = 200     # oldest (by last visit) are forgotten beyond this
MAX_PENDING = 20      # a flood of join requests can't fill the list
SAVE_EVERY = 30.0     # "last seen" is written to disk at most this often


class DeviceRegistry:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.devices: dict[str, dict] = {}
        self._saved_at = 0.0
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for d in data.get("devices", []):
                if isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("pid"), str):
                    d.setdefault("status", "allowed")
                    self.devices[d["id"]] = d
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("devices file unreadable (%s); starting empty", e)

    # -- storage -----------------------------------------------------------
    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"devices": list(self.devices.values())}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self._saved_at = time.monotonic()

    # -- lookups -----------------------------------------------------------
    def get(self, dev_id: str) -> dict | None:
        return self.devices.get(dev_id) if dev_id else None

    def by_pid(self, pid: str) -> dict | None:
        return next((d for d in self.devices.values() if d["pid"] == pid), None)

    def recent(self, ip: str, agent: str, within: float = 15.0) -> dict | None:
        """A record made moments ago for the same browser: a page fires several requests at once
        before the first device cookie comes back, and they must not each make a new device."""
        now = time.time()
        return next((d for d in self.devices.values()
                     if d["ip"] == ip and d["agent"] == agent[:60] and now - d["first_seen"] < within), None)

    def pending(self) -> list[dict]:
        return [d for d in self.devices.values() if d["status"] == "pending"]

    # -- changes -----------------------------------------------------------
    def add(self, status: str, ip: str, agent: str) -> dict | None:
        if status == "pending" and len(self.pending()) >= MAX_PENDING:
            return None
        now = time.time()
        d = {"id": secrets.token_hex(16), "pid": secrets.token_hex(5), "status": status,
             "name": "", "kind": "", "agent": agent[:60], "ip": ip, "first_seen": now, "last_seen": now}
        self.devices[d["id"]] = d
        if len(self.devices) > MAX_DEVICES:
            oldest = sorted(self.devices.values(), key=lambda x: x["last_seen"])
            for old in oldest[: len(self.devices) - MAX_DEVICES]:
                self.devices.pop(old["id"], None)
        self.save()
        return d

    def seen(self, d: dict, ip: str | None = None, name: str | None = None, kind: str | None = None):
        """Note a visit. Names are saved at once; plain visits at most every SAVE_EVERY seconds."""
        changed = False
        if name and name != d.get("name"):
            d["name"], changed = name, True
        if kind and kind != d.get("kind"):
            d["kind"], changed = kind, True
        if ip and ip != d.get("ip"):
            d["ip"], changed = ip, True
        d["last_seen"] = time.time()
        if changed or time.monotonic() - self._saved_at > SAVE_EVERY:
            self.save()

    def allow(self, pid: str) -> dict | None:
        d = self.by_pid(pid)
        if d:
            d["status"] = "allowed"
            self.save()
        return d

    def remove(self, pid: str) -> dict | None:
        d = self.by_pid(pid)
        if d:
            self.devices.pop(d["id"], None)
            self.save()
        return d

    @staticmethod
    def public(d: dict, online: bool = False) -> dict:
        return {k: d.get(k) for k in ("pid", "name", "kind", "agent", "ip", "status", "first_seen", "last_seen")} | {
            "online": online}
