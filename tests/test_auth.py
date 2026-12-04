from conftest import KEY


async def test_no_key_shows_locked_page(make_client):
    c = await make_client()
    r = await c.get("/")
    assert r.status == 401
    assert "private" in (await r.text())
    r = await c.get("/api/notes")
    assert r.status == 401 and (await r.json())["error"] == "locked"


async def test_static_assets_are_public(make_client):
    c = await make_client()
    for path in ("/static/app.css", "/favicon.svg", "/manifest.webmanifest",
                 *(f"/static/{n}.js" for n in ("core", "notes", "files", "uploads", "settings", "main"))):
        r = await c.get(path)
        assert r.status == 200, path


async def test_static_is_gzipped_and_cacheable(make_client):
    c = await make_client()
    r = await c.get("/static/main.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip"
    assert r.headers["Content-Type"].startswith("text/javascript")
    etag = r.headers["ETag"]
    r2 = await c.get("/static/main.js", headers={"If-None-Match": etag})
    assert r2.status == 304


async def test_key_sets_httponly_cookie_and_redirects(make_client):
    c = await make_client()
    r = await c.get(f"/?k={KEY}", allow_redirects=False)
    # not a 302: browsers drop SameSite=Strict cookies on redirects that began on another site
    # (link from a chat app / QR scanner). The page moves to the clean URL itself instead.
    assert r.status == 200
    body = await r.text()
    assert 'location.replace("/")' in body and 'http-equiv="refresh" content="0;url=/"' in body
    assert KEY not in body
    sc = r.headers["Set-Cookie"]
    assert "HttpOnly" in sc and "SameSite=Strict" in sc
    assert KEY not in sc  # cookie holds an HMAC, not the raw key
    r = await c.get("/api/notes")
    assert r.status == 200


async def test_wrong_key(make_client):
    c = await make_client()
    r = await c.get("/?k=wrong")
    assert r.status == 401


async def test_lockout_after_10_wrong_keys(make_client):
    c = await make_client()
    for _ in range(10):
        await c.get("/?k=nope")
    r = await c.get(f"/?k={KEY}", allow_redirects=False)
    assert r.status == 429  # even the right key is refused during lockout


async def test_cookie_invalid_after_key_change(guest, settings):
    assert (await guest.get("/api/notes")).status == 200
    settings.update({"access_key": "AnotherKey9"})
    assert (await guest.get("/api/notes")).status == 401


async def test_password_flow(make_client, settings):
    settings.update({"password": "s3cret"})
    c = await make_client()
    await c.get(f"/?k={KEY}")
    r = await c.get("/")
    assert r.status == 200 and "Enter password" in await r.text()
    assert (await c.get("/api/notes")).status == 401
    r = await c.post("/api/auth/password", data={"password": "bad"})
    assert r.status == 401
    r = await c.post("/api/auth/password", data={"password": "s3cret"}, allow_redirects=False)
    assert r.status == 302
    assert (await c.get("/api/notes")).status == 200


async def test_password_lockout(make_client, settings):
    settings.update({"password": "s3cret"})
    c = await make_client()
    await c.get(f"/?k={KEY}")
    for _ in range(10):
        await c.post("/api/auth/password", data={"password": "x"})
    r = await c.post("/api/auth/password", data={"password": "s3cret"}, allow_redirects=False)
    assert r.status == 429


async def test_password_endpoint_needs_key(make_client, settings):
    settings.update({"password": "s3cret"})
    c = await make_client()
    r = await c.post("/api/auth/password", data={"password": "s3cret"}, allow_redirects=False)
    assert r.status == 401


async def test_websocket_requires_auth(make_client):
    c = await make_client()
    r = await c.get("/ws")
    assert r.status == 401


async def test_host_is_trusted(host):
    r = await host.get("/api/bootstrap")
    d = await r.json()
    assert d["is_host"] is True and d["admin"] is True


async def test_key_redirect_cannot_inject_script(make_client):
    c = await make_client()
    r = await c.get(f"/x%3C/script%3E%3Cscript%3Ealert(1)%3C/script%3E%22?k={KEY}", allow_redirects=False)
    body = await r.text()
    assert "<script>alert" not in body and "</script><script>" not in body
    assert body.count("<script>") == 1  # only our own redirect script


def test_key_redirect_never_leaves_the_site():
    from drop.server import enter_page
    for bad in ("//evil.example/", "https://evil.example/", "evil.example"):
        assert "evil.example" not in enter_page(bad).text
    assert 'location.replace("/files")' in enter_page("/files").text


async def test_locked_page_explains_why(make_client, settings):
    c = await make_client()
    assert "has no access key" in await (await c.get("/")).text()
    assert "wrong or out of date" in await (await c.get("/?k=nope")).text()
    await c.get(f"/?k={KEY}")
    settings.update({"access_key": "BrandNew12"})  # host regenerated the key
    assert "saved access is out of date" in await (await c.get("/")).text()


async def test_typed_key_opens_drop(make_client):
    c = await make_client()
    r = await c.post("/api/auth/key", data={"key": f"  {KEY} "})
    assert r.status == 200 and "location.replace" in await r.text()
    assert (await c.get("/api/notes")).status == 200


async def test_pasted_full_link_as_key(make_client):
    c = await make_client()
    await c.post("/api/auth/key", data={"key": f"192.168.0.239:8000/?k={KEY}"})
    assert (await c.get("/api/notes")).status == 200


async def test_wrong_typed_key_and_lockout(make_client):
    c = await make_client()
    r = await c.post("/api/auth/key", data={"key": "wrong"})
    assert r.status == 401 and "Check it on the host" in await r.text()
    for _ in range(10):
        await c.post("/api/auth/key", data={"key": "wrong"})
    r = await c.post("/api/auth/key", data={"key": KEY})
    assert r.status == 429


async def test_refusals_are_logged_without_the_key(make_client, caplog):
    import logging
    c = await make_client()
    with caplog.at_level(logging.INFO, logger="drop.server"):
        await c.get("/")
        await c.get("/?k=WrongKey99")
        await c.get(f"/?k={KEY}")
    text = caplog.text
    assert "no key in link" in text and "wrong key in link" in text and "opened Drop with the access key" in text
    assert KEY not in text and "WrongKey99" not in text
