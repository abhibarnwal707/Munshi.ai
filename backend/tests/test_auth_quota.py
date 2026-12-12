import time

import httpx
import pytest

from app import auth
from app.config import get_settings
from app.db import base
from app.domain.relevance import is_on_topic

# ---------------------------------------------------------------- passwords + tokens


def test_password_hash_roundtrip() -> None:
    h = auth.hash_password("s3cret!")
    assert h.startswith("scrypt$") and auth.verify_password("s3cret!", h)
    assert not auth.verify_password("wrong", h) and not auth.verify_password("x", None)
    assert auth.hash_password("s3cret!") != h  # salted


def test_token_roundtrip_tamper_expiry() -> None:
    t = auth.make_token(7, "pm")
    p = auth.parse_token(t)
    assert p and p["uid"] == 7 and p["role"] == "pm"
    body, sig = t.rsplit(".", 1)
    assert auth.parse_token(body + "." + sig[:-2] + "AA") is None
    assert auth.parse_token("garbage") is None and auth.parse_token(None) is None
    old = auth.make_token(7, "pm", ttl_hours=-1)
    assert auth.parse_token(old) is None


def test_signup_rate_limit() -> None:
    ip = f"10.0.0.{int(time.time()) % 250}"
    allowed = [auth.allow_signup(ip) for _ in range(get_settings().signups_per_ip_per_hour + 2)]
    assert allowed.count(True) == get_settings().signups_per_ip_per_hour and allowed[-1] is False


# ---------------------------------------------------------------- relevance guard


@pytest.mark.parametrize(("text", "ok"), [
    ("2+2 kitna hota hai?", False), ("What is earth and how big is it?", False),
    ("Tell me a joke about cricket please", False), ("Write a python program for sorting", False),
    ("aaj mausam kaisa hai bhai batao", False),
    ("Ambuja ka truck aaya hai 380 bag cement", True), ("haan karo", True), ("ruko", True),
    ("challan 4 4 1 7 hai", True), ("Inniki 23 workers vandhaanga, 4 mason", True),
    ("aaj kya kya aaya hai site pe", True), ("Murugan aaj nahi aaya", True), ("chai ke liye 300 diye", True),
    ("अंबुजा का ट्रक आया है तीन सौ अस्सी बैग", True),
])
def test_relevance(text: str, ok: bool) -> None:
    assert is_on_topic(text, {"murugan", "ambuja", "ramesh"}) is ok


# ---------------------------------------------------------------- API + quotas (SQLite)


async def _signup(c: httpx.AsyncClient, email: str, role: str = "supervisor", code: str | None = None) -> httpx.Response:
    return await c.post("/api/auth/signup", json={"name": "Test User", "email": email, "password": "pass1234",
                                                  "role": role, "site": "PNQ-B", "pm_code": code})


async def test_signup_login_me(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", True)  # open supervisor self-signup is a demo-mode feature
    r = await _signup(client, "Asha@Site.in")
    assert r.status_code == 200 and r.json()["user"]["role"] == "supervisor"
    assert (await _signup(client, "asha@site.in")).status_code == 409
    bad = await client.post("/api/auth/login", json={"email": "asha@site.in", "password": "nope"})
    assert bad.status_code == 401
    ok = await client.post("/api/auth/login", json={"email": "ASHA@site.in", "password": "pass1234"})
    tok = ok.json()["token"]
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.json()["name"] == "Test User" and me.json()["usage"]["limits"]["minutes_per_day"] == 20


async def test_pm_signup_needs_code(client: httpx.AsyncClient) -> None:
    assert (await _signup(client, "pm1@site.in", "pm")).status_code == 403
    assert (await _signup(client, "pm2@site.in", "pm", "wrong")).status_code == 403
    r = await _signup(client, "pm3@site.in", "pm", "test-pm-code")
    assert r.status_code == 200 and r.json()["user"]["role"] == "pm"


async def test_validation(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json={"name": "x", "email": "bad", "password": "pass1234"})
    assert r.status_code == 400
    r = await client.post("/api/auth/signup", json={"name": "x", "email": "a@b.co", "password": "123"})
    assert r.status_code == 400


async def test_protected_routes_and_pm_only_decisions(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/console/state")).status_code == 401
    assert (await client.get("/api/approvals")).status_code == 401
    sup = (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"})).json()
    pm = (await client.post("/api/auth/login", json={"email": "anita@munshi.demo", "password": "test-demo-pw"})).json()
    hs, hp = {"Authorization": f"Bearer {sup['token']}"}, {"Authorization": f"Bearer {pm['token']}"}
    assert (await client.get("/api/console/state", headers=hs)).status_code == 200
    # create a pending approval through the domain layer
    from app.domain import ledger

    async with base.session_factory()() as db:
        r = await ledger.match_delivery(db, site_id=1, session_id="s", created_by="Ramesh Kulkarni", vendor="Ambuja",
                                        challan_no="4417", item="cement", qty=380, uom="bag")
        c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan karo")
    ap = c["approval_id"]
    body = {"decision": "approved", "by": "Somebody Else", "note": "ok"}
    assert (await client.post(f"/api/approvals/{ap}", json=body, headers=hs)).status_code == 403
    d = await client.post(f"/api/approvals/{ap}", json=body, headers=hp)
    assert d.status_code == 200 and d.json()["by"] == "Anita Desai"  # decider = logged-in PM, not the body


async def test_quota_session_rules(client: httpx.AsyncClient) -> None:
    from sqlalchemy import select

    from app.domain.models import User
    from app.services import quota

    async with base.session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == "ramesh@munshi.demo"))).scalar_one()
    a = await quota.can_start_session(u)
    assert a.ok and a.seconds_left == get_settings().session_max_minutes * 60
    quota.ACTIVE[u.id] = "S-x"
    assert (await quota.can_start_session(u)).reason == "already_live"
    quota.ACTIVE.pop(u.id)
    await quota.record(u.id, live_seconds=19 * 60)
    a = await quota.can_start_session(u)
    assert a.ok and a.seconds_left <= 60  # only the remaining daily minute
    await quota.record(u.id, live_seconds=60)
    assert (await quota.can_start_session(u)).reason == "daily_limit"
    usage = await quota.usage_today(u)
    assert usage["minutes_left"] == 0 and usage["sessions"] == 0


async def test_photo_quota(client: httpx.AsyncClient) -> None:
    from sqlalchemy import select

    from app.domain.models import User
    from app.services import quota

    async with base.session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == "anita@munshi.demo"))).scalar_one()
    assert (await quota.can_read_photo(u)).ok
    await quota.record(u.id, photos=get_settings().quota_photos_per_day)
    assert (await quota.can_read_photo(u)).reason == "photo_limit"


def test_relevance_number_words_alone_are_not_site_talk() -> None:
    assert is_on_topic("Ek joke sunao cricket ke baare mein.") is False
    assert is_on_topic("challan chaar chaar ek saat hai bhai") is True


async def test_ask_is_pm_only(client: httpx.AsyncClient) -> None:
    sup = (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"})).json()
    r = await client.post("/api/ask", json={"question": "which vendor?"}, headers={"Authorization": f"Bearer {sup['token']}"})
    assert r.status_code == 403
    assert (await client.post("/api/ask", json={"question": "x"})).status_code == 401


def test_quota_boost_only_for_listed_emails(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.config import get_settings
    from app.services.quota import limits_for

    s = get_settings()
    monkeypatch.setattr(s, "quota_boost_emails", "Owner@Example.com, rec@example.com")
    monkeypatch.setattr(s, "quota_boost_minutes_per_day", 90)
    assert limits_for("supervisor", "owner@example.com")["minutes_per_day"] == 90
    assert limits_for("supervisor", "ramesh@munshi.demo")["minutes_per_day"] == s.quota_supervisor_minutes_per_day
    assert limits_for("supervisor", None)["minutes_per_day"] == s.quota_supervisor_minutes_per_day
