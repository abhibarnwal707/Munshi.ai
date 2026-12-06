"""PM alerts + escalation (NEXT_PHASE 3.2): a new approval alerts the site PM; undecided approvals are re-notified,
then escalated to the backup approver, who can see and decide that approval and only that."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.config import get_settings
from app.db import base
from app.domain import ledger
from app.domain.models import Approval, PushSubscription, User
from app.services import approvals, push

PW = "test-demo-pw"


async def _hdr(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, dict]]:  # type: ignore[type-arg]
    out: list[tuple[int, dict]] = []  # type: ignore[type-arg]
    s = get_settings()
    monkeypatch.setattr(s, "vapid_public_key", "pub")
    monkeypatch.setattr(s, "vapid_private_key", "priv")
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: out.append((sub.user_id, payload)) or 201)
    return out


async def _shortage() -> tuple[int, int]:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        r = await ledger.match_delivery(db, site_id=site.id, session_id="s", created_by="Ramesh Kulkarni",
                                        vendor="Ambuja", challan_no="4417", item="cement", qty=380, uom="bag")
        c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan karo")
    return int(c["approval_id"]), int(c["grn_id"])


async def test_subscribe_and_new_approval_alert(client: httpx.AsyncClient, sent: list) -> None:  # type: ignore[type-arg]
    pm = await _hdr(client, "anita@munshi.demo")
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}
    assert (await client.post("/api/push/subscribe", headers=pm, json=sub)).status_code == 200
    assert (await client.post("/api/push/subscribe", headers=await _hdr(client, "ramesh@munshi.demo"),
                              json=sub)).status_code == 403
    assert (await client.get("/api/push/vapid-key", headers=pm)).json() == {"enabled": True, "key": "pub"}
    ap_id, grn_id = await _shortage()
    await approvals.alert_new(grn_id)
    assert len(sent) == 1
    uid, payload = sent[0]
    assert payload["url"] == f"/pm?approval={ap_id}" and "SHORTAGE" in payload["body"] and "₹" in payload["body"]


async def test_gone_subscription_is_removed(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch,
                                            sent: list) -> None:  # type: ignore[type-arg]
    pm = await _hdr(client, "anita@munshi.demo")
    await client.post("/api/push/subscribe", headers=pm,
                      json={"endpoint": "https://push.example/old", "keys": {"p256dh": "k", "auth": "a"}})
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: 410)
    async with base.session_factory()() as db:
        uid = (await db.execute(__import__("sqlalchemy").select(User).where(User.email == "anita@munshi.demo"))
               ).scalar_one().id
    await push.notify([uid], {"title": "x"})
    async with base.session_factory()() as db:
        left = (await db.execute(__import__("sqlalchemy").select(PushSubscription))).scalars().all()
    assert left == []


async def test_remind_then_escalate_to_backup(client: httpx.AsyncClient, sent: list) -> None:  # type: ignore[type-arg]
    for who in ("anita@munshi.demo", "priya@munshi.demo"):
        await client.post("/api/push/subscribe", headers=await _hdr(client, who),
                          json={"endpoint": f"https://push.example/{who}", "keys": {"p256dh": "k", "auth": "a"}})
    ap_id, _ = await _shortage()
    priya = await _hdr(client, "priya@munshi.demo")  # Chennai PM = Pune's backup approver
    assert (await client.post(f"/api/approvals/{ap_id}", headers=priya, json={"decision": "approved"})).status_code == 403
    t0 = datetime.now(UTC)
    assert await approvals.escalation_sweep(t0 + timedelta(minutes=5)) == []
    r1 = await approvals.escalation_sweep(t0 + timedelta(minutes=16))
    assert [x["stage"] for x in r1] == ["remind"]
    assert await approvals.escalation_sweep(t0 + timedelta(minutes=20)) == []  # no repeat reminder
    r2 = await approvals.escalation_sweep(t0 + timedelta(minutes=46))
    assert [x["stage"] for x in r2] == ["backup"]
    async with base.session_factory()() as db:
        ap = await db.get(Approval, ap_id)
        assert ap is not None and ap.assigned_to == "Priya Raman" and ap.escalation_stage == 2
    listed = (await client.get("/api/approvals?status=pending", headers=priya)).json()
    assert ap_id in [a["approval_id"] for a in listed]  # escalated approval visible to the backup
    assert (await client.get("/api/audit?site=PNQ-B", headers=priya)).status_code == 403  # nothing else of Pune
    ok = await client.post(f"/api/approvals/{ap_id}", headers=priya, json={"decision": "approved"})
    assert ok.status_code == 200 and ok.json()["by"] == "Priya Raman"
    stages = [p["stage"] for _, p in sent]
    assert stages.count("remind") == 1 and stages.count("backup") == 1


async def test_sweep_endpoint_needs_secret(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await client.post("/api/approvals/escalation-sweep")).status_code == 403
    monkeypatch.setattr(get_settings(), "cron_secret", "c-s3cret")
    r = await client.post("/api/approvals/escalation-sweep", headers={"x-cron-secret": "c-s3cret"})
    assert r.status_code == 200 and r.json()["ok"]


async def test_whatsapp_fallback_link(client: httpx.AsyncClient) -> None:
    from urllib.parse import unquote

    ap_id, grn_id = await _shortage()
    url = await approvals.whatsapp_link(grn_id, "https://munshi.example")
    assert url is not None and url.startswith("https://wa.me/91")  # the site PM's number
    text = unquote(url.split("text=", 1)[1])
    assert "SHORTAGE" in text and f"/pm?approval={ap_id}" in text and "Rs" in text
