"""Retention job: old transcripts are removed from GRN evidence; the rest of the evidence stays."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.db import base
from app.domain import ledger
from app.domain.models import GRN
from app.services import retention


async def test_old_transcripts_removed(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        d = await ledger.match_delivery(db, site_id=site.id, session_id="s", created_by="R", vendor="Ultratech",
                                        challan_no="9901", item="cement ppc", qty=200, uom="bag",
                                        transcript="Ultratech 200 bag challan 9901")
        c = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan karo")
    r_now = await retention.run()
    assert r_now["transcripts_redacted"] == 0  # recent: untouched
    r_later = await retention.run(datetime.now(UTC) + timedelta(days=91))
    assert r_later["transcripts_redacted"] >= 1
    async with base.session_factory()() as db:
        g = await db.get(GRN, c["grn_id"])
        assert g is not None and g.evidence["confirm_transcript"] == retention.REDACTED
        assert g.status == "posted" and g.evidence.get("confirmed_at")  # the posting and its proof remain


async def test_retention_endpoint_and_consent(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    assert (await client.post("/api/maintenance/retention")).status_code == 403
    monkeypatch.setattr(get_settings(), "cron_secret", "r-s3cret")
    assert (await client.post("/api/maintenance/retention", headers={"x-cron-secret": "r-s3cret"})).json()["ok"]
    tok = (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"})
           ).json()["token"]
    assert (await client.post("/api/me/consent", headers={"Authorization": f"Bearer {tok}"})).json()["notice"] == "v1"
