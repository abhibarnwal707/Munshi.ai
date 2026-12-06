"""Phase 0.3: single-use tickets, login throttling, invite-only supervisor signup, headers, photo cleaning."""

import io

import httpx
import pytest
from PIL import Image

from app import auth
from app.services import photos

PW = "test-demo-pw"


async def _tok(c: httpx.AsyncClient, email: str) -> str:
    return str((await c.post("/api/auth/login", json={"email": email, "password": PW})).json()["token"])


async def test_ticket_is_single_use_and_purpose_bound(client: httpx.AsyncClient) -> None:
    h = {"Authorization": f"Bearer {await _tok(client, 'ramesh@munshi.demo')}"}
    assert (await client.post("/api/ws-ticket", json={"purpose": "live"})).status_code == 401
    assert (await client.post("/api/ws-ticket", json={"purpose": "admin"}, headers=h)).status_code == 400
    t = (await client.post("/api/ws-ticket", json={"purpose": "events"}, headers=h)).json()["ticket"]
    assert await auth.redeem_ticket(t, "live") is None  # wrong purpose burns it
    t = (await client.post("/api/ws-ticket", json={"purpose": "live"}, headers=h)).json()["ticket"]
    got = await auth.redeem_ticket(t, "live")
    assert got is not None and got[0].email == "ramesh@munshi.demo"
    assert await auth.redeem_ticket(t, "live") is None  # second use fails
    assert (await client.get("/api/events?token=" + h["Authorization"][7:])).status_code == 401  # no token in URLs


async def test_ticket_expires(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    t = auth.issue_ticket(1, "live")
    real = auth.time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + auth.TICKET_TTL_S + 1)
    assert await auth.redeem_ticket(t, "live") is None


async def test_login_throttle(client: httpx.AsyncClient) -> None:
    auth._fails.clear()
    for _ in range(auth.LOGIN_MAX_FAILS - 1):
        r = await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "wrong"})
        assert r.status_code == 401
    r = await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "wrong"})
    assert r.status_code == 401
    blocked = await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": PW})
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers  # even the right password waits
    auth._fails.clear()
    assert (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": PW})).status_code == 200


async def test_supervisor_signup_needs_invite(client: httpx.AsyncClient) -> None:
    body = {"name": "Naya Supervisor", "email": "naya@site.in", "password": "pass1234", "role": "supervisor",
            "site": "PNQ-B"}
    assert (await client.post("/api/auth/signup", json=body)).status_code == 403
    assert (await client.post("/api/auth/signup", json={**body, "invite_code": "NOPE1234"})).status_code == 403
    sup = {"Authorization": f"Bearer {await _tok(client, 'ramesh@munshi.demo')}"}
    assert (await client.post("/api/invites", json={}, headers=sup)).status_code == 403
    pm = {"Authorization": f"Bearer {await _tok(client, 'priya@munshi.demo')}"}  # Chennai PM
    code = (await client.post("/api/invites", json={"uses": 1}, headers=pm)).json()["code"]
    r = await client.post("/api/auth/signup", json={**body, "invite_code": code.lower()})
    assert r.status_code == 200 and r.json()["user"]["site"] == "MAA-C"  # the invite decides the site
    again = await client.post("/api/auth/signup", json={**body, "email": "dusra@site.in", "invite_code": code})
    assert again.status_code == 403  # single use


async def test_security_headers(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/health")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] and r.headers["x-frame-options"] == "DENY"


def _jpeg_with_exif() -> bytes:
    im = Image.new("RGB", (8, 4), "white")
    ex = Image.Exif()
    ex[0x010F] = "PhoneMaker"  # Make
    ex[0x0112] = 6  # orientation: rotate 90
    gps = {1: "N", 2: (18.0, 31.0, 12.0), 3: "E", 4: (73.0, 51.0, 0.0)}
    ex[0x8825] = gps
    out = io.BytesIO()
    im.save(out, "JPEG", exif=ex.tobytes())
    return out.getvalue()


def test_exif_stripped_gps_kept() -> None:
    data, gps = photos.clean_image(_jpeg_with_exif(), "image/jpeg")
    im = Image.open(io.BytesIO(data))
    assert not im.getexif()  # no maker, timestamp or orientation left
    assert im.size == (4, 8)  # rotated upright before EXIF was dropped
    assert gps == {"lat": 18.52, "lng": 73.85}
    with pytest.raises(photos.BadImage):
        photos.clean_image(b"\xff\xd8\xff" + b"garbage", "image/jpeg")


def test_ws_rejects_token_or_bad_ticket() -> None:
    import json

    from starlette.testclient import TestClient

    from app.main import app

    tc = TestClient(app)  # no lifespan: the ticket check happens before any DB or model work
    for q in ("token=abc.def", "ticket=not-a-ticket", ""):
        with tc.websocket_connect(f"/ws/live?{q}") as ws:
            assert json.loads(ws.receive_text())["code"] == "auth_required"
