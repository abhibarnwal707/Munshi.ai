"""Site isolation: a Chennai account must not see or change Pune data through any API or the event stream."""

import struct
import zlib

import httpx

from app.access import event_visible, scope_for
from app.db import base
from app.domain import ledger

PW = "test-demo-pw"


async def _hdr(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _png() -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))


async def _pune_approval() -> int:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        r = await ledger.match_delivery(db, site_id=site.id, session_id="s", created_by="Ramesh Kulkarni",
                                        vendor="Ambuja", challan_no="4417", item="cement", qty=380, uom="bag")
        c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan karo")
    return int(c["approval_id"])


async def test_read_endpoints_are_site_scoped(client: httpx.AsyncClient) -> None:
    maa_sup = await _hdr(client, "senthil@munshi.demo")
    for path in ("/api/approvals?site=PNQ-B", "/api/audit?site=PNQ-B", "/api/console/state?site=PNQ-B",
                 "/api/users?site=PNQ-B"):
        assert (await client.get(path, headers=maa_sup)).status_code == 403, path
    own = await client.get("/api/console/state", headers=maa_sup)
    assert own.status_code == 200 and own.json()["site"]["code"] == "MAA-C"
    users = (await client.get("/api/users", headers=maa_sup)).json()
    assert users and all(u["site"] == "MAA-C" for u in users)
    audit = await client.get("/api/audit", headers=await _hdr(client, "ramesh@munshi.demo"))
    assert audit.status_code == 200


async def test_pm_cannot_decide_other_sites_approval(client: httpx.AsyncClient) -> None:
    ap = await _pune_approval()
    maa_pm = await _hdr(client, "priya@munshi.demo")
    r = await client.post(f"/api/approvals/{ap}", json={"decision": "approved"}, headers=maa_pm)
    assert r.status_code == 403
    pending = (await client.get("/api/approvals?status=pending", headers=maa_pm)).json()
    assert all(a["site_code"] == "MAA-C" for a in pending)
    ok = await client.post(f"/api/approvals/{ap}", json={"decision": "approved"},
                           headers=await _hdr(client, "anita@munshi.demo"))
    assert ok.status_code == 200 and ok.json()["by"] == "Anita Desai"


async def test_photos_are_site_scoped_and_validated(client: httpx.AsyncClient) -> None:
    pnq = await _hdr(client, "ramesh@munshi.demo")
    up = await client.post("/api/photos", headers=pnq, files={"file": ("c.png", _png(), "image/png")},
                           data={"kind": "challan"})
    assert up.status_code == 200
    pid = up.json()["photo_id"]
    assert len(pid) > 20  # long, unguessable id
    assert (await client.get(f"/api/photos/{pid}", headers=await _hdr(client, "senthil@munshi.demo"))).status_code == 403
    assert (await client.get(f"/api/photos/{pid}", headers=await _hdr(client, "anita@munshi.demo"))).status_code == 200
    bad = await client.post("/api/photos", headers=pnq, files={"file": ("x.jpg", b"<script>no</script>", "image/jpeg")})
    assert bad.status_code == 415


async def test_event_stream_filter(client: httpx.AsyncClient) -> None:
    from sqlalchemy import select

    from app.domain.models import User

    async with base.session_factory()() as db:
        senthil = (await db.execute(select(User).where(User.email == "senthil@munshi.demo"))).scalar_one()
        anita = (await db.execute(select(User).where(User.email == "anita@munshi.demo"))).scalar_one()
    s_maa, s_pnq = await scope_for(senthil), await scope_for(anita)
    pune_evt = {"kind": "user_turn", "site": "PNQ-B", "text": "Ambuja 380 bag"}
    no_site = {"kind": "ledger_changed"}
    assert not event_visible(pune_evt, s_maa) and event_visible(pune_evt, s_pnq)
    assert not event_visible(no_site, s_maa) and not event_visible(no_site, s_pnq)
    assert event_visible({"kind": "demo_reset"}, s_maa)
    assert (await client.get("/api/events")).status_code == 401


async def test_check_approval_restricted_to_site(client: httpx.AsyncClient) -> None:
    await _pune_approval()
    async with base.session_factory()() as db:
        from sqlalchemy import select

        from app.domain.models import GRN

        g = (await db.execute(select(GRN).where(GRN.grn_no == 1027))).scalar_one()
        maa = await ledger.get_site(db, "MAA-C")
        assert (await ledger.check_approval(db, grn_id=g.id, site_id=maa.id))["ok"] is False
        assert (await ledger.check_approval(db, grn_id=g.id, site_id=g.site_id))["ok"] is True
