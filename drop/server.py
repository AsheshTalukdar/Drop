"""aiohttp application: auth middleware, pages, notes and settings APIs."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import html
import json
import logging
import os
import shutil
import socket
import sys
from pathlib import Path

import segno
from aiohttp import web

from . import __version__, autostart, files, netinfo
from .config import RESTART_KEYS, Settings, SettingsError, new_access_key, storage_paths
from .devices import DeviceRegistry
from .notes import NoteStore
from .security import RateLimiter, secret_equal, token
from .ws import Hub

log = logging.getLogger("drop.server")

STATIC = Path(__file__).parent / "static"
PUBLIC_PATHS = {"/favicon.svg", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
                "/favicon.ico", "/api/auth/password", "/api/auth/key"}
COOKIE_KEY, COOKIE_PW, COOKIE_ADMIN, COOKIE_DEV = "drop_k", "drop_p", "drop_a", "drop_d"


# ------------------------------------------------------------------ helpers
def is_host_request(request: web.Request) -> bool:
    app = request.app
    if not app["trust_loopback"]:
        return False
    remote = request.remote or ""
    if remote in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return True
    return remote in set(current_ips(app)) - {"127.0.0.1"}


def current_ips(app) -> list[str]:
    """LAN addresses, re-checked every few seconds: at Windows login Wi-Fi often connects after Drop starts."""
    import time
    rt = app["rt"]
    now = time.monotonic()
    if now - rt.get("ips_at", -99) > 5:
        ips = netinfo.lan_ips()
        if ips != rt.get("ips"):
            log.info("network addresses: %s", ", ".join(ips))
        rt["ips"], rt["ips_at"] = ips, now
    return rt["ips"]


def _cookie(resp: web.StreamResponse, name: str, value: str):
    resp.set_cookie(name, value, httponly=True, samesite="Strict", max_age=400 * 86400, path="/")


def key_token(app):
    return token(app["settings"]["access_key"], "key")


def pw_token(app):
    s = app["settings"]
    return token(s["access_key"], "pw", s["password"])


def admin_token(app):
    s = app["settings"]
    return token(s["access_key"], "admin", s["password"])


def page(title: str, body: str, status: int = 200) -> web.Response:
    """Small self-contained page for locked / password screens (no external assets)."""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)} · Drop</title>
<link rel="icon" href="/favicon.svg"><style>
:root{{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--fg:#14161a;--mut:#5d6470;--bd:#e3e6eb;--ac:#4f5bd5}}
@media(prefers-color-scheme:dark){{:root{{--bg:#0f1115;--card:#171a20;--fg:#eceef2;--mut:#9aa1ad;--bd:#262a33;--ac:#8b93ff}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100dvh;display:grid;place-items:center;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:16px}}
.c{{background:var(--card);border:1px solid var(--bd);border-radius:16px;padding:32px;max-width:380px;width:100%;text-align:center;
box-shadow:0 8px 30px rgba(0,0,0,.08)}}h1{{font-size:20px;margin:12px 0 4px}}p{{color:var(--mut);margin:0 0 16px}}
input{{width:100%;font:inherit;padding:12px 14px;border-radius:10px;border:1px solid var(--bd);background:var(--bg);color:var(--fg)}}
input:focus{{outline:2px solid var(--ac);outline-offset:1px}}
button{{width:100%;margin-top:12px;font:inherit;font-weight:600;padding:12px;border:0;border-radius:10px;background:var(--ac);color:#fff;cursor:pointer}}
.e{{color:#e5484d;font-size:14px;margin-top:10px}}svg{{color:var(--ac)}}</style></head><body><main class="c">
<svg width="44" height="44" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2.5c3.6 4.3 6.5 7.9 6.5 11.5a6.5 6.5 0 0 1-13 0c0-3.6 2.9-7.2 6.5-11.5z"/></svg>
{body}</main></body></html>"""
    return web.Response(text=doc, content_type="text/html", status=status,
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


def enter_page(path: str) -> web.Response:
    """Store the key cookie, then move to the clean URL from *inside* our own page.

    A plain 302 redirect does not work here: when the link was opened from another app or site
    (chat, email, QR scanner), the browser treats the whole redirect chain as cross-site and
    withholds our SameSite=Strict cookie, so the guest would land on the locked page.
    A same-origin navigation started by this page is same-site, so the cookie is sent.
    """
    clean = path if path.startswith("/") and not path.startswith("//") else "/"
    target = json.dumps(clean).replace("<", "\\u003c").replace(">", "\\u003e")  # can't close the <script>
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Drop</title>
<meta http-equiv="refresh" content="0;url={html.escape(clean)}">
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;font:16px system-ui,sans-serif;color:#646b77}}
@media(prefers-color-scheme:dark){{body{{background:#0d0f13;color:#8c93a0}}}}</style></head>
<body><p>Opening Drop…</p><script>location.replace({target})</script></body></html>"""
    return web.Response(text=doc, content_type="text/html",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


LOCK_REASONS = {
    "no_key": "This address has no access key in it.",
    "bad_key": "That access key is wrong or out of date. The host may have made a new one.",
    "old_cookie": "This device's saved access is out of date. The host may have made a new key.",
    "removed": "The host removed this device, or didn't allow it to join.",
}


def locked_page(wait: float = 0, reason: str = "no_key", error: str = ""):
    if wait:
        return page("Locked", f"<h1>Too many tries</h1><p>Wait {int(wait) + 1} seconds and try again.</p>", 429)
    why = html.escape(LOCK_REASONS.get(reason, LOCK_REASONS["no_key"]))
    err = f'<div class="e" role="alert">{html.escape(error)}</div>' if error else ""
    return page("Locked", f"""<h1>This Drop is private</h1><p>{why}</p>
<p>Scan the QR code on the host computer, or type the access key (the part after <b>k=</b> in the link).</p>
<form method="post" action="/api/auth/key"><label for="key" style="position:absolute;left:-9999px">Access key</label>
<input id="key" name="key" type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"
 placeholder="Access key, e.g. Ab3dEf7h" required>
<button type="submit">Open Drop</button>{err}</form>""", 401)


def note_event(app, ip: str, text: str, ok: bool, ua: str = ""):
    """Remember recent connection events for Settings -> Connection log (host only)."""
    import time
    events = app["rt"].setdefault("events", [])
    events.append({"t": time.time(), "ip": ip, "text": text, "ok": ok, "device": short_ua(ua)})
    del events[:-60]


def short_ua(ua: str) -> str:
    """'Android · Chrome' style label from a User-Agent."""
    if not ua:
        return ""
    os_ = ("Android" if "Android" in ua else "iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua
           else "Windows" if "Windows" in ua else "Mac" if "Mac OS" in ua else "Linux" if "Linux" in ua else "")
    br = ("Samsung Internet" if "SamsungBrowser" in ua else "Edge" if "Edg/" in ua else "Firefox" if "Firefox" in ua
          else "Opera" if "OPR/" in ua else "Chrome" if "Chrome" in ua else "Safari" if "Safari" in ua else "")
    return " · ".join(x for x in (os_, br) if x)


def refused(request, json_body, page_resp, reason):
    """Refuse a guest and leave a line in drop.log so connection problems can be diagnosed."""
    if not request.path.startswith("/api/") or request.path == "/api/bootstrap":
        ua = request.headers.get("User-Agent", "")
        log.info("refused %s %s %s: %s [%s]", request.remote, request.method, request.path, reason, ua[:80])
        if request.path in ("/", "/ws"):
            note_event(request.app, request.remote or "?", "Refused: " + reason, False, ua)
    return api_or_page(request, json_body, page_resp)


def password_page(error: str = "", status: int = 200):
    err = f'<div class="e" role="alert">{html.escape(error)}</div>' if error else ""
    return page("Password", f"""<h1>Enter password</h1><p>This Drop is protected with a password.</p>
<form method="post" action="/api/auth/password"><label for="pw" style="position:absolute;left:-9999px">Password</label>
<input id="pw" name="password" type="password" autocomplete="current-password" autofocus required>
<button type="submit">Unlock</button>{err}</form>""", status)


def api_or_page(request, json_body, page_resp):
    if request.path.startswith("/api/") or request.path == "/ws":
        return web.json_response(json_body, status=page_resp.status)
    return page_resp


# ------------------------------------------------------------------ middleware
@web.middleware
async def auth_middleware(request: web.Request, handler):
    app = request.app
    path = request.path
    request["is_host"] = host = is_host_request(request)
    if path.startswith("/static/") or path in PUBLIC_PATHS:
        return await handler(request)
    ip = request.remote or "?"
    limiter: RateLimiter = app["limiter"]
    s = app["settings"]

    if host:
        request["authed"] = request["admin"] = True
        if "k" in request.query and request.method == "GET" and not path.startswith("/api/"):
            raise web.HTTPFound(path)
        return await handler(request)

    key_ok = False
    k = request.query.get("k")
    if k is not None:
        wait = limiter.locked(ip)
        if wait:
            return refused(request, {"error": "locked", "retry": wait}, locked_page(wait), "too many tries")
        if secret_equal(k.strip(), s["access_key"]):
            limiter.success(ip)
            key_ok = True
            if request.method == "GET" and not path.startswith("/api/") and path != "/ws":
                log.info("guest %s opened Drop with the access key", ip)
                note_event(app, ip, "Opened Drop with the link's key", True, request.headers.get("User-Agent", ""))
                resp = enter_page(path)
                _cookie(resp, COOKIE_KEY, key_token(app))
                resp.del_cookie(COOKIE_DEV, path="/")
                return resp
        else:
            limiter.fail(ip)
            return refused(request, {"error": "bad key"}, locked_page(limiter.locked(ip), "bad_key"), "wrong key in link")
    if not key_ok and not secret_equal(request.cookies.get(COOKIE_KEY, ""), key_token(app)):
        reason = "old_cookie" if request.cookies.get(COOKIE_KEY) else "no_key"
        return refused(request, {"error": "locked"}, locked_page(reason=reason),
                       "saved access out of date" if reason == "old_cookie" else "no key in link and no saved access")

    if s["password"] and not secret_equal(request.cookies.get(COOKIE_PW, ""), pw_token(app)):
        if path == "/":
            return password_page()
        return api_or_page(request, {"error": "password required"}, password_page(status=401))

    # which device is this? (one record per browser; see devices.py)
    reg: DeviceRegistry = app["devices"]
    dev_cookie = request.cookies.get(COOKIE_DEV, "")
    dev = reg.get(dev_cookie)
    new_dev = False
    if dev is None:
        if dev_cookie and not key_ok:
            return refused(request, {"error": "removed"}, locked_page(reason="removed"), "device was removed by the host")
        agent = short_ua(request.headers.get("User-Agent", "")) or "Browser"
        dev = reg.recent(ip, agent)
        if dev is None:
            dev = reg.add("pending" if s["approve_new_devices"] else "allowed", ip, agent)
            if dev is None:
                return api_or_page(request, {"error": "too many waiting"},
                                   page("Busy", "<h1>Too many devices are waiting</h1><p>Ask the host to allow or "
                                        "remove the devices that are waiting, then try again.</p>", 429))
            if dev["status"] == "pending":
                ask_host_to_allow(app, dev)
        new_dev = True
    if dev["status"] == "pending":
        resp = api_or_page(request, {"error": "pending"}, waiting_page())
        if new_dev:
            _cookie(resp, COOKIE_DEV, dev["id"])
        return resp
    reg.seen(dev, ip)
    request["device"] = dev

    request["authed"] = True
    request["admin"] = bool(s["password"]) and secret_equal(request.cookies.get(COOKIE_ADMIN, ""), admin_token(app))
    resp = await handler(request)
    if isinstance(resp, web.StreamResponse) and not resp.prepared:
        if key_ok:
            _cookie(resp, COOKIE_KEY, key_token(app))
        if new_dev:
            _cookie(resp, COOKIE_DEV, dev["id"])
    return resp


def waiting_page():
    resp = page("Waiting", """<h1>Waiting for the host</h1>
<p>The host PC has to allow this device first. A message has appeared on the host: click <b>Allow</b> there.</p>
<p>This page opens Drop by itself as soon as you're allowed.</p>""", 403)
    resp.headers["Refresh"] = "3"
    return resp


def ask_host_to_allow(app, dev: dict):
    """A new device is waiting: tell the host's open Drop pages, and pop up a Windows notification."""
    log.info("device waiting for approval: %s from %s", dev["agent"], dev["ip"])
    app["hub"].send_to_hosts_soon({"type": "approve", "device": DeviceRegistry.public(dev)})
    notify = app.get("notify")
    if notify:
        try:
            notify(f"A new device wants to join Drop: {dev['agent']} ({dev['ip']}). Open Drop to allow it.")
        except Exception:
            log.exception("notify failed")


@web.middleware
async def headers_middleware(request, handler):
    resp = await handler(request)
    if isinstance(resp, web.StreamResponse) and not resp.prepared:
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    return resp


# ------------------------------------------------------------------ handlers
async def h_key(request: web.Request):
    """Typed access key from the locked page (works even when the link lost its ?k= part)."""
    app = request.app
    ip = request.remote or "?"
    limiter: RateLimiter = app["limiter"]
    wait = limiter.locked(ip)
    if wait:
        return locked_page(wait)
    form = await request.post()
    key = str(form.get("key", "")).strip()
    if "k=" in key:  # a whole pasted link
        key = key.split("k=", 1)[1].split("&", 1)[0].strip()
    if key and secret_equal(key, app["settings"]["access_key"]):
        limiter.success(ip)
        log.info("guest %s opened Drop with a typed access key", ip)
        note_event(app, ip, "Opened Drop with a typed key", True, request.headers.get("User-Agent", ""))
        resp = enter_page("/")
        _cookie(resp, COOKIE_KEY, key_token(app))
        resp.del_cookie(COOKIE_DEV, path="/")
        return resp
    limiter.fail(ip)
    log.info("refused %s: wrong typed access key", ip)
    note_event(app, ip, "Refused: wrong typed key", False, request.headers.get("User-Agent", ""))
    wait = limiter.locked(ip)
    return locked_page(wait) if wait else locked_page(reason="bad_key", error="That key didn't match. Check it on the host.")


async def h_password(request: web.Request):
    app = request.app
    s = app["settings"]
    ip = request.remote or "?"
    limiter: RateLimiter = app["limiter"]
    if not secret_equal(request.cookies.get(COOKIE_KEY, ""), key_token(app)) and not request["is_host"]:
        return locked_page()
    wait = limiter.locked(ip)
    if wait:
        return password_page(f"Too many tries. Wait {int(wait) + 1} seconds.", 429)
    form = await request.post()
    if s["password"] and secret_equal(str(form.get("password", "")), s["password"]):
        limiter.success(ip)
        resp = web.HTTPFound("/")
        _cookie(resp, COOKIE_PW, pw_token(app))
        raise resp
    limiter.fail(ip)
    return password_page("Wrong password", 401)


MIME = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
        ".png": "image/png", ".webmanifest": "application/manifest+json"}
_static_cache: dict[str, tuple] = {}


def serve_static(request: web.Request, name: str, cache_control: str = "no-cache") -> web.Response:
    """Serve a bundled asset from memory, gzip-compressed, with ETag revalidation."""
    p = STATIC / name
    if "/" in name or "\\" in name or not p.is_file():
        raise web.HTTPNotFound()
    mtime = p.stat().st_mtime_ns
    entry = _static_cache.get(name)
    if not entry or entry[0] != mtime:
        raw = p.read_bytes()
        compress = p.suffix in (".html", ".css", ".js", ".svg", ".webmanifest")
        gz = gzip.compress(raw, 9) if compress else None
        etag = '"' + hashlib.sha1(raw).hexdigest()[:16] + '"'
        entry = (mtime, raw, gz, etag)
        _static_cache[name] = entry
    _, raw, gz, etag = entry
    headers = {"ETag": etag, "Cache-Control": cache_control, "Vary": "Accept-Encoding"}
    if request.headers.get("If-None-Match") == etag:
        return web.Response(status=304, headers=headers)
    ctype = MIME.get(p.suffix, "application/octet-stream")
    if gz is not None and "gzip" in request.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return web.Response(body=gz, headers=headers, content_type=ctype, charset="utf-8" if ctype.startswith("text") else None)
    return web.Response(body=raw, headers=headers, content_type=ctype)


async def h_index(request):
    return serve_static(request, "index.html")


async def h_static(request):
    return serve_static(request, request.match_info["name"])


def connect_info(app, request=None):
    s = app["settings"]
    port = app["port"]
    ips = current_ips(app)
    host_hdr = request.host.split(":")[0] if request is not None else None
    local = netinfo.local_name()
    return {
        "ips": ips,
        "port": port,
        "key": s["access_key"],
        "urls": {ip: netinfo.make_url(ip, port, s["access_key"]) for ip in ips},
        "current_host": host_hdr,
        # Windows answers "<pc name>.local" on the home network by itself: an address that survives
        # the router handing out a new IP. Not every phone can look these names up, so it's the extra option.
        "local_url": netinfo.make_url(local, port, s["access_key"]) if local else "",
    }


async def h_bootstrap(request):
    app = request.app
    s = app["settings"]
    return web.json_response({
        "version": __version__,
        "is_host": request["is_host"],
        "admin": request["admin"],
        "host_name": s["device_name"],
        "max_parallel_uploads": s["max_parallel_uploads"],
        "has_shared": bool(s["shared_dir"]) and Path(s["shared_dir"]).is_dir(),
        "first_run": app["first_run"],
        "connect": connect_info(app, request),
        "pending_devices": [DeviceRegistry.public(d) for d in app["devices"].pending()] if request["admin"] else [],
    })


async def h_qr(request):
    text = request.query.get("text", "")
    if not text.startswith("http://") or len(text) > 300:
        return files.jerr(400, "bad text")
    qr = segno.make(text, error="m")
    svg = qr.svg_inline(scale=1, border=2, dark="#111111", light="#ffffff", omitsize=True)
    return web.Response(text=svg, content_type="image/svg+xml", headers={"Cache-Control": "no-store"})


# ---- notes ----
def _notes_meta_broadcast(app):
    app["hub"].broadcast_soon({"type": "notes_meta", "order": app["notes"].meta()})


async def h_notes_list(request):
    return web.json_response(request.app["notes"].full_state())


async def h_note_get(request):
    n = request.app["notes"].get(request.match_info["nid"])
    if not n:
        return files.jerr(404, "no such note")
    return web.json_response({"id": n.id, "name": n.name, "text": n.text, "rev": n.rev})


async def h_note_create(request):
    data = await files._read_json(request)
    n = request.app["notes"].create(str(data.get("name") or "Note"), str(data.get("text") or ""))
    _notes_meta_broadcast(request.app)
    if n.text:
        request.app["hub"].broadcast_soon({"type": "note", "id": n.id, "text": n.text, "rev": n.rev})
    return web.json_response({"id": n.id, "name": n.name, "rev": n.rev})


async def h_note_put(request):
    """Rename and/or set text over plain HTTP (the UI uses the WebSocket for text)."""
    app = request.app
    nid = request.match_info["nid"]
    store = app["notes"]
    if not store.get(nid):
        return files.jerr(404, "no such note")
    data = await files._read_json(request)
    if "name" in data:
        try:
            store.rename(nid, str(data["name"]))
        except ValueError as e:
            return files.jerr(400, str(e))
        _notes_meta_broadcast(app)
    if isinstance(data.get("pinned"), bool):
        store.set_pinned(nid, data["pinned"])
        _notes_meta_broadcast(app)
    if "text" in data and isinstance(data["text"], str):
        rev = store.set_text(nid, data["text"])
        app["hub"].broadcast_soon({"type": "note", "id": nid, "text": data["text"], "rev": rev})
    n = store.get(nid)
    return web.json_response({"id": n.id, "name": n.name, "rev": n.rev})


async def h_note_delete(request):
    app = request.app
    nid = request.match_info["nid"]
    if not app["notes"].get(nid):
        return files.jerr(404, "no such note")
    app["notes"].delete(nid)
    st = app["notes"].full_state()
    app["hub"].broadcast_soon({"type": "notes_full", "notes": st})
    return web.json_response({"ok": True})


async def h_note_order(request):
    data = await files._read_json(request)
    try:
        request.app["notes"].reorder([str(i) for i in data.get("order", [])])
    except ValueError as e:
        return files.jerr(400, str(e))
    _notes_meta_broadcast(request.app)
    return web.json_response({"ok": True})


async def h_note_history(request):
    nid = request.match_info["nid"]
    if not request.app["notes"].get(nid):
        return files.jerr(404, "no such note")
    return web.json_response({"history": request.app["notes"].history(nid)})


async def h_note_version(request):
    """One saved version's full text (History → see what changed)."""
    nid = request.match_info["nid"]
    if not request.app["notes"].get(nid):
        return files.jerr(404, "no such note")
    try:
        text = request.app["notes"].snapshot_text(nid, request.match_info["sid"])
    except (ValueError, FileNotFoundError):
        return files.jerr(404, "no such snapshot")
    return web.json_response({"id": request.match_info["sid"], "text": text})


async def h_note_history_clear(request):
    nid = request.match_info["nid"]
    if not request.app["notes"].get(nid):
        return files.jerr(404, "no such note")
    return web.json_response({"ok": True, "count": request.app["notes"].clear_history(nid)})


async def h_note_history_delete(request):
    nid = request.match_info["nid"]
    if not request.app["notes"].get(nid):
        return files.jerr(404, "no such note")
    try:
        request.app["notes"].delete_snapshot(nid, request.match_info["sid"])
    except (ValueError, FileNotFoundError):
        return files.jerr(404, "no such snapshot")
    return web.json_response({"ok": True})


async def h_note_snapshot(request):
    nid = request.match_info["nid"]
    if not request.app["notes"].get(nid):
        return files.jerr(404, "no such note")
    return web.json_response({"id": request.app["notes"].snapshot(nid)})


async def h_note_restore(request):
    app = request.app
    nid = request.match_info["nid"]
    store = app["notes"]
    if not store.get(nid):
        return files.jerr(404, "no such note")
    data = await files._read_json(request)
    try:
        rev, undo = store.restore(nid, str(data.get("snapshot", "")))
    except (ValueError, FileNotFoundError):
        return files.jerr(404, "no such snapshot")
    n = store.get(nid)
    app["hub"].broadcast_soon({"type": "note", "id": nid, "text": n.text, "rev": rev})
    return web.json_response({"ok": True, "rev": rev, "undo": undo, "text": n.text})


async def h_note_send(request):
    """Save a note into Received/ as a .txt file."""
    app = request.app
    n = app["notes"].get(request.match_info["nid"])
    if not n:
        return files.jerr(404, "no such note")
    tmp = app["rt"]["paths"]["tmp"] / f"note-{n.id}.txt"
    tmp.write_text(n.text, encoding="utf-8", newline="")
    dest = await app["uploads"].finalize({"path": n.file, "from": files.sender(request)}, tmp)
    return web.json_response({"ok": True, "path": dest})


# ---- devices ----
async def h_devices(request):
    if not request["admin"]:
        return files.jerr(403, "Only the host can see the device list")
    app = request.app
    online = app["hub"].online_pids()
    devs = sorted(app["devices"].devices.values(), key=lambda d: (d["status"] != "pending", -d["last_seen"]))
    return web.json_response({"devices": [DeviceRegistry.public(d, d["pid"] in online) for d in devs],
                              "approve_new_devices": app["settings"]["approve_new_devices"]})


async def h_device_allow(request):
    if not request["admin"]:
        return files.jerr(403, "Only the host can allow devices")
    d = request.app["devices"].allow(request.match_info["pid"])
    if not d:
        return files.jerr(404, "No such device")
    log.info("device allowed: %s (%s)", d.get("name") or d["agent"], d["ip"])
    request.app["hub"].send_to_hosts_soon({"type": "devices"})
    return web.json_response({"ok": True})


async def h_device_remove(request):
    """Remove (or refuse) a device: it must open the link / scan the QR code again to come back."""
    if not request["admin"]:
        return files.jerr(403, "Only the host can remove devices")
    app = request.app
    pid = request.match_info["pid"]
    d = app["devices"].remove(pid)
    if not d:
        return files.jerr(404, "No such device")
    log.info("device removed: %s (%s)", d.get("name") or d["agent"], d["ip"])
    await app["hub"].disconnect_device(pid)
    app["hub"].send_to_hosts_soon({"type": "devices"})
    return web.json_response({"ok": True})


# ---- settings ----
def public_settings(app, request):
    s = app["settings"].snapshot()
    pw = bool(s.pop("password"))
    s["has_password"] = pw
    s["start_with_windows"] = autostart.is_enabled() if autostart.supported() else s["start_with_windows"]
    return {
        "settings": s,
        "is_host": request["is_host"],
        "can_edit": request["admin"],
        "autostart_supported": autostart.supported(),
        "native_picker": request["is_host"] and app["native_picker"],
        "restart_needed": app["rt"]["restart_needed"],
        "actual_port": app["port"],
        "storage_paths": {k: str(v) for k, v in app["rt"]["paths"].items()},
        "connect": connect_info(app, request),
        "version": __version__,
        "platform": sys.platform,
    }


async def h_settings_get(request):
    return web.json_response(public_settings(request.app, request))


def _move_storage(old: Path, new: Path):
    for sub in ("Received", "Notes"):
        src = old / sub
        if not src.exists():
            continue
        dst = new / sub
        dst.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            target = dst / item.name
            if target.exists():
                from .security import unique_path
                target = unique_path(dst, item.name)
            shutil.move(str(item), str(target))


async def h_settings_post(request):
    app = request.app
    if not request["admin"]:
        return files.jerr(403, "Host settings can only be changed on the host computer or after unlocking with the password")
    data = await files._read_json(request)
    changes = data.get("changes") or {}
    move = bool(data.get("move_files"))
    s: Settings = app["settings"]
    old = s.snapshot()
    changes = {k: v for k, v in changes.items() if k in old and v != old[k]}
    if "start_with_windows" in changes and autostart.supported():
        try:
            autostart.set_enabled(bool(changes["start_with_windows"]))
        except OSError as e:
            return files.jerr(500, f"Could not change Windows startup: {e}")
    try:
        cleaned = s.update(changes)
    except SettingsError as e:
        return web.json_response({"error": "Some values are not valid", "fields": e.errors}, status=400)

    if "storage_dir" in cleaned:
        app["notes"].flush_all()
        old_root, new_root = Path(old["storage_dir"]), Path(cleaned["storage_dir"])
        try:
            new_paths = storage_paths(new_root)
            if move and old_root.resolve() != new_root.resolve():
                await asyncio.get_running_loop().run_in_executor(None, _move_storage, old_root, new_root)
        except OSError as e:
            s.update({"storage_dir": old["storage_dir"]})
            return files.jerr(500, f"Could not use that folder: {e}")
        app["rt"]["paths"] = new_paths
        app["notes"].load(new_paths["notes"], new_paths["history"])
        app["hub"].broadcast_soon({"type": "notes_full", "notes": app["notes"].full_state()})
        app["hub"].broadcast_soon({"type": "files", "scope": "received"})
    if RESTART_KEYS & cleaned.keys() and cleaned.get("port") != app["port"]:
        app["rt"]["restart_needed"] = True
    if "shared_dir" in cleaned:
        app["hub"].broadcast_soon({"type": "files", "scope": "shared"})
    if "max_parallel_uploads" in cleaned or "shared_dir" in cleaned or "device_name" in cleaned:
        app["hub"].broadcast_soon({"type": "config"})
    if "access_key" in cleaned or "password" in cleaned:
        await app["hub"].disconnect_guests()
    resp = web.json_response(public_settings(app, request))
    if request["admin"] and not request["is_host"] and ("access_key" in cleaned or "password" in cleaned):
        _cookie(resp, COOKIE_KEY, key_token(app))
        if s["password"]:
            _cookie(resp, COOKIE_PW, pw_token(app))
            _cookie(resp, COOKIE_ADMIN, admin_token(app))
    if app.get("on_settings_changed"):
        app["on_settings_changed"](cleaned)
    return resp


async def h_regen_key(request):
    if not request["admin"]:
        return files.jerr(403, "Not allowed")
    app = request.app
    app["settings"].update({"access_key": new_access_key()})
    await app["hub"].disconnect_guests()
    resp = web.json_response(public_settings(app, request))
    if not request["is_host"]:
        _cookie(resp, COOKIE_KEY, key_token(app))
        _cookie(resp, COOKIE_PW, pw_token(app))
        _cookie(resp, COOKIE_ADMIN, admin_token(app))
    if app.get("on_settings_changed"):
        app["on_settings_changed"]({"access_key": app["settings"]["access_key"]})
    return resp


async def h_unlock(request):
    app = request.app
    s = app["settings"]
    ip = request.remote or "?"
    limiter: RateLimiter = app["limiter"]
    if request["is_host"]:
        return web.json_response({"ok": True})
    if not s["password"]:
        return files.jerr(403, "No password is set on the host, so settings can only be changed on the host computer")
    wait = limiter.locked(ip)
    if wait:
        return files.jerr(429, f"Too many tries. Wait {int(wait) + 1} seconds.")
    data = await files._read_json(request)
    if not secret_equal(str(data.get("password", "")), s["password"]):
        limiter.fail(ip)
        return files.jerr(401, "Wrong password")
    limiter.success(ip)
    resp = web.json_response({"ok": True})
    _cookie(resp, COOKIE_ADMIN, admin_token(app))
    return resp


async def h_lock(request):
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE_ADMIN, path="/")
    return resp


def _pick_folder(initial: str) -> str:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory(initialdir=initial or str(Path.home()), mustexist=False,
                                       title="Choose a folder for Drop") or ""
    finally:
        root.destroy()


async def h_browse(request):
    if not request["is_host"] or not request.app["native_picker"]:
        return files.jerr(403, "The folder picker only works on the host computer")
    data = await files._read_json(request)
    path = await asyncio.get_running_loop().run_in_executor(None, _pick_folder, str(data.get("initial") or ""))
    return web.json_response({"path": os.path.normpath(path) if path else ""})


async def h_restart(request):
    if not request["is_host"] and not request["admin"]:
        return files.jerr(403, "Not allowed")
    cb = request.app.get("restart")
    if not cb:
        return files.jerr(501, "Restart is not available in this mode; please restart Drop manually")
    asyncio.get_running_loop().call_later(0.3, cb)
    return web.json_response({"ok": True})


async def h_quit(request):
    """Stop Drop. Only from the host PC itself: a guest must never be able to shut the host down."""
    if not request["is_host"]:
        return files.jerr(403, "Drop can only be quit on the host computer")
    cb = request.app.get("quit")
    if not cb:
        return files.jerr(501, "Quit is not available in this mode; close the window or press Ctrl+C")
    asyncio.get_running_loop().call_later(0.3, cb)
    return web.json_response({"ok": True})


async def h_diag(request):
    """Host-only: recent connection attempts, newest first (Settings -> Connection log)."""
    if not request["is_host"]:
        return files.jerr(403, "Only on the host")
    return web.json_response({"events": list(reversed(request.app["rt"].get("events", []))),
                              "ips": current_ips(request.app), "port": request.app["port"]})


async def h_note_reveal(request):
    """Host-only: notes already live in the storage folder; show the .txt in Explorer."""
    if not request["is_host"]:
        return files.jerr(403, "Only on the host")
    app = request.app
    n = app["notes"].get(request.match_info["nid"])
    if not n:
        return files.jerr(404, "no such note")
    app["notes"].save_now(n.id)
    path = app["notes"].dir / n.file
    from .tray import reveal_path
    reveal_path(path)
    return web.json_response({"ok": True, "path": str(path)})


async def h_open_storage(request):
    if not request["is_host"]:
        return files.jerr(403, "Only on the host")
    from .tray import open_path
    open_path(request.app["rt"]["paths"]["root"])
    return web.json_response({"ok": True})


# ------------------------------------------------------------------ app
async def _periodic(app):
    try:
        while True:
            days = app["settings"]["auto_delete_days"]
            if days:
                n = await asyncio.get_running_loop().run_in_executor(
                    None, files.auto_delete, app["rt"]["paths"]["received"], days)
                if n:
                    log.info("auto-delete removed %d old files", n)
                    app["hub"].broadcast_soon({"type": "files", "scope": "received"})
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        pass


async def _on_startup(app):
    app["uploads"].cleanup_stale()
    files.purge_trash(app["rt"]["paths"]["trash"])
    app["finfo"].bind(app["rt"]["paths"]["root"]).prune(app["rt"]["paths"]["received"])
    app["bg"] = asyncio.get_running_loop().create_task(_periodic(app))


async def _on_shutdown(app):
    app["notes"].flush_all()
    await app["hub"].close_all()


async def _on_cleanup(app):
    app["bg"].cancel()
    app["notes"].flush_all()
    app["finfo"].save()


def create_app(settings: Settings, *, trust_loopback: bool = True, port: int | None = None,
               native_picker: bool = True) -> web.Application:
    app = web.Application(middlewares=[headers_middleware, auth_middleware], client_max_size=8 * 1024 * 1024)
    app["settings"] = settings
    app["trust_loopback"] = trust_loopback
    app["limiter"] = RateLimiter()
    app["port"] = port or settings["port"]
    app["rt"] = {"restart_needed": False}  # mutable runtime state (app keys are frozen once started)
    app["first_run"] = settings.first_run
    app["native_picker"] = native_picker
    app["rt"]["paths"] = storage_paths(settings["storage_dir"])
    app["devices"] = DeviceRegistry(Path(settings.path).parent / "devices.json")
    hub = Hub(app)
    app["hub"] = hub

    def on_saved(nid, rev):
        hub.broadcast_soon({"type": "saved", "id": nid, "rev": rev})

    app["notes"] = NoteStore(app["rt"]["paths"]["notes"], app["rt"]["paths"]["history"], on_saved=on_saved)

    r = app.router
    r.add_get("/", h_index)
    r.add_get("/ws", hub.handle)
    r.add_post("/api/auth/password", h_password)
    r.add_post("/api/auth/key", h_key)
    r.add_get("/api/bootstrap", h_bootstrap)
    r.add_get("/api/qr.svg", h_qr)
    r.add_get("/api/notes", h_notes_list)
    r.add_post("/api/notes", h_note_create)
    r.add_post("/api/notes/order", h_note_order)
    r.add_get("/api/notes/{nid}", h_note_get)
    r.add_put("/api/notes/{nid}", h_note_put)
    r.add_delete("/api/notes/{nid}", h_note_delete)
    r.add_get("/api/notes/{nid}/history", h_note_history)
    r.add_delete("/api/notes/{nid}/history", h_note_history_clear)
    r.add_delete("/api/notes/{nid}/history/{sid}", h_note_history_delete)
    r.add_get("/api/notes/{nid}/history/{sid}", h_note_version)
    r.add_post("/api/notes/{nid}/snapshot", h_note_snapshot)
    r.add_post("/api/notes/{nid}/restore", h_note_restore)
    r.add_post("/api/notes/{nid}/send", h_note_send)
    r.add_get("/api/settings", h_settings_get)
    r.add_post("/api/settings", h_settings_post)
    r.add_post("/api/settings/regen_key", h_regen_key)
    r.add_post("/api/settings/unlock", h_unlock)
    r.add_post("/api/settings/lock", h_lock)
    r.add_post("/api/settings/browse", h_browse)
    r.add_post("/api/restart", h_restart)
    r.add_post("/api/open_storage", h_open_storage)
    r.add_post("/api/quit", h_quit)
    r.add_get("/api/diag", h_diag)
    r.add_get("/api/devices", h_devices)
    r.add_post("/api/devices/{pid}/allow", h_device_allow)
    r.add_post("/api/devices/{pid}/remove", h_device_remove)
    r.add_post("/api/notes/{nid}/reveal", h_note_reveal)
    files.setup_routes(app)

    for name in ("favicon.svg", "manifest.webmanifest", "icon-192.png", "icon-512.png"):
        async def h(request, _n=name):
            return serve_static(request, _n, "public, max-age=86400")
        r.add_get(f"/{name}", h)
    r.add_get("/static/{name}", h_static)

    app.on_startup.append(_on_startup)
    app.on_shutdown.append(_on_shutdown)
    app.on_cleanup.append(_on_cleanup)
    return app


# ------------------------------------------------------------------ running
def make_socket(port: int, tries: int = 20) -> tuple[socket.socket, int]:
    """Bind 0.0.0.0 on `port` or the next free one. Large buffers + TCP_NODELAY for speed."""
    last = None
    for p in range(port, min(port + tries, 65536)):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", -5), 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            for opt in (socket.SO_RCVBUF, socket.SO_SNDBUF):
                try:
                    s.setsockopt(socket.SOL_SOCKET, opt, 4 * 1024 * 1024)
                except OSError:
                    pass
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.bind((os.environ.get("DROP_BIND", "0.0.0.0"), p))
            s.listen(128)
            s.setblocking(False)
            return s, p
        except OSError as e:
            last = e
            s.close()
    raise OSError(f"No free port from {port} to {port + tries - 1}: {last}")


async def serve(settings: Settings, *, ready=None, stop_event: asyncio.Event | None = None,
                restart=None, notify=None, on_settings_changed=None, quit=None):
    sock, port = make_socket(settings["port"])
    app = create_app(settings, port=port, trust_loopback=os.environ.get("DROP_TRUST_LOOPBACK", "1") != "0")
    app["restart"] = restart
    app["quit"] = quit
    app["notify"] = notify
    app["on_settings_changed"] = on_settings_changed
    runner = web.AppRunner(app, access_log=None, read_bufsize=4 * 1024 * 1024, handle_signals=False)
    await runner.setup()
    site = web.SockSite(runner, sock)
    await site.start()
    if port != settings["port"]:
        log.warning("port %s was busy; using %s", settings["port"], port)
    log.info("Drop %s listening on port %s (%s)", __version__, port, ", ".join(current_ips(app)))
    if ready:
        ready(app, port)
    stop_event = stop_event or asyncio.Event()
    try:
        await stop_event.wait()
    finally:
        await runner.cleanup()
