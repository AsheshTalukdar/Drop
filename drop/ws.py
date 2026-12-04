"""WebSocket hub: presence, note sync, file-change events and toasts."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from dataclasses import dataclass, field

from aiohttp import WSMsgType, web

log = logging.getLogger("drop.ws")


@dataclass
class Client:
    ws: web.WebSocketResponse
    id: str
    ip: str
    is_host: bool
    name: str = "Device"
    kind: str = "desktop"  # desktop | phone | tablet
    did: str = ""  # stable id per browser (localStorage): several tabs count as one device
    pid: str = ""  # public id of the device record (devices.py); empty for the host
    since: float = field(default_factory=time.time)

    def public(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "host": self.is_host, "did": self.did}


def _clean_url(url) -> str | None:
    if not isinstance(url, str):
        return None
    url = url.strip()
    if len(url) > 2000 or not url.startswith(("http://", "https://")) or any(ch.isspace() for ch in url):
        return None
    return url


class Hub:
    def __init__(self, app: web.Application):
        self.app = app
        self.clients: dict[str, Client] = {}

    # -- sending -----------------------------------------------------------
    async def _send(self, c: Client, data: str):
        try:
            await c.ws.send_str(data)
        except Exception:  # closed socket; cleanup happens in the handler
            pass

    async def broadcast(self, msg: dict, exclude: str | None = None):
        data = json.dumps(msg)
        targets = [c for cid, c in self.clients.items() if cid != exclude and not c.ws.closed]
        if targets:
            await asyncio.gather(*(self._send(c, data) for c in targets))

    def broadcast_soon(self, msg: dict, exclude: str | None = None):
        asyncio.get_event_loop().create_task(self.broadcast(msg, exclude))

    async def send(self, cid: str, msg: dict):
        c = self.clients.get(cid)
        if c:
            await self._send(c, json.dumps(msg))

    def send_soon(self, cid: str, msg: dict):
        asyncio.get_event_loop().create_task(self.send(cid, msg))

    async def send_to(self, targets: list[Client], msg: dict):
        data = json.dumps(msg)
        if targets:
            await asyncio.gather(*(self._send(c, data) for c in targets if not c.ws.closed))

    def send_to_hosts_soon(self, msg: dict):
        asyncio.get_event_loop().create_task(self.send_to([c for c in self.clients.values() if c.is_host], msg))

    def targets(self, sender: Client, to) -> list[Client]:
        """Everyone except the sender, or only the tabs of one device (to = its did)."""
        if to:
            return [c for c in self.clients.values() if c.did == to and c.id != sender.id]
        return [c for c in self.clients.values() if c.id != sender.id]

    def online_pids(self) -> set[str]:
        return {c.pid for c in self.clients.values() if c.pid}

    async def disconnect_device(self, pid: str):
        for c in list(self.clients.values()):
            if c.pid == pid:
                await c.ws.close(code=4003, message=b"removed by the host")

    def devices(self):
        """One entry per browser; several tabs of the same browser are grouped."""
        groups: dict[str, dict] = {}
        for c in sorted(self.clients.values(), key=lambda c: (not c.is_host, c.since)):
            key = c.did or c.id
            g = groups.get(key)
            if g is None:
                g = groups[key] = {**c.public(), "ids": [], "tabs": 0,
                                   "where": "This PC (the host)" if c.is_host else c.ip}
            g["ids"].append(c.id)
            g["tabs"] += 1
            g["name"] = c.name  # latest name wins
        return list(groups.values())

    async def presence(self):
        await self.broadcast({"type": "presence", "devices": self.devices()})

    def name_of(self, cid: str | None) -> str:
        c = self.clients.get(cid or "")
        return c.name if c else "Someone"

    async def disconnect_guests(self, code: int = 4001, reason: str = "key changed"):
        for c in list(self.clients.values()):
            if not c.is_host:
                await c.ws.close(code=code, message=reason.encode())

    async def close_all(self):
        for c in list(self.clients.values()):
            await c.ws.close(code=1001, message=b"server shutdown")

    # -- handler -----------------------------------------------------------
    async def handle(self, request: web.Request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=8 * 1024 * 1024, compress=False)
        await ws.prepare(request)
        cid = secrets.token_hex(6)
        dev = request.get("device")
        c = Client(ws=ws, id=cid, ip=request.remote or "", is_host=request.get("is_host", False),
                   pid=dev["pid"] if dev else "")
        self.clients[cid] = c
        notes = self.app["notes"]
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    t = m.get("type")
                except Exception:
                    continue
                if t == "hello":
                    c.name = str(m.get("name") or "Device").strip()[:40] or "Device"
                    c.kind = m.get("kind") if m.get("kind") in ("desktop", "phone", "tablet") else "desktop"
                    did = str(m.get("did") or "")[:40]
                    first = not c.did
                    c.did = did if did.isalnum() else ""
                    if dev:
                        self.app["devices"].seen(dev, c.ip, name=c.name, kind=c.kind)
                    if first:
                        log.info("device connected: %s (%s, %s)", c.name, c.kind, c.ip)
                    if first and not c.is_host:  # the connection log is about *other* devices
                        from .server import note_event
                        note_event(self.app, c.ip, 'Connected as "%s"' % c.name, True,
                                   request.headers.get("User-Agent", ""))
                    await ws.send_json({
                        "type": "welcome",
                        "id": cid,
                        "notes": notes.full_state(),
                        "devices": self.devices(),
                    })
                    await self.presence()
                elif t == "note":
                    nid, text = m.get("id"), m.get("text")
                    if not isinstance(text, str) or len(text) > 4 * 1024 * 1024:
                        continue
                    rev = notes.set_text(nid, text)
                    if rev is None:
                        continue
                    await ws.send_json({"type": "note_ack", "id": nid, "rev": rev, "seq": m.get("seq")})
                    await self.broadcast({"type": "note", "id": nid, "text": text, "rev": rev,
                                          "by": cid, "name": c.name}, exclude=cid)
                elif t == "typing":
                    await self.broadcast({"type": "typing", "id": m.get("id"), "by": cid, "name": c.name},
                                         exclude=cid)
                elif t == "sent":
                    # a device finished sending a batch of files, to everyone or to one device
                    count = int(m.get("count") or 0)
                    to = str(m.get("to") or "")[:40]
                    paths = [p for p in (m.get("paths") or []) if isinstance(p, str) and len(p) < 1000][:500]
                    if count > 0:
                        plural = "s" if count != 1 else ""
                        targets = self.targets(c, to)
                        text = f"{c.name} sent you {count} file{plural}" if to else f"{c.name} sent {count} file{plural}"
                        await self.send_to(targets, {"type": "toast", "text": text, "kind": "received", "by": cid,
                                                     "paths": paths if to else []})
                        notify = self.app.get("notify")
                        to_host = not to or any(x.is_host for x in targets)
                        if notify and to_host and not c.is_host and self.app["settings"]["notifications"]:
                            try:
                                notify(text)
                            except Exception:
                                log.exception("notify failed")
                elif t == "link":
                    url = _clean_url(m.get("url"))
                    if url:
                        to = str(m.get("to") or "")[:40]
                        targets = self.targets(c, to)
                        await self.send_to(targets, {"type": "link", "url": url, "name": c.name})
                        await ws.send_json({"type": "link_sent", "count": len({x.did or x.id for x in targets})})
                elif t == "ping":
                    await ws.send_json({"type": "pong"})
        finally:
            self.clients.pop(cid, None)
            await self.presence()
        return ws
