"""Undo is matched by user id (not display name) and covers deliveries, attendance and petty cash."""

from decimal import Decimal

import httpx
from sqlalchemy import select

from app.db import base
from app.domain import ledger
from app.domain.models import GRN, Attendance, CashLedger


async def _site(db):  # type: ignore[no-untyped-def]
    return await ledger.get_site(db, "PNQ-B")


async def _post_delivery(db, sid: str, challan: str, uid: int, name: str = "Ramesh") -> dict:  # type: ignore[no-untyped-def, type-arg]
    site = await _site(db)
    d = await ledger.match_delivery(db, site_id=site.id, session_id=sid, created_by=name, vendor="Ultratech",
                                    challan_no=challan, item="cement ppc", qty=200, uom="bag", created_by_id=uid)
    return await ledger.commit_entry(db, draft_id=d["draft_id"], session_id=sid, confirmation_text="haan",
                                     user_transcript="haan karo", created_by_id=uid)


async def test_two_users_with_the_same_name_undo_only_their_own(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        a = await _post_delivery(db, "sa", "8101", uid=1)
        b = await _post_delivery(db, "sb", "8102", uid=2)  # a second "Ramesh", posted later
        site = await _site(db)
        r = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=1)
        assert r["ok"] and r["grn_no"] == a["grn_no"]
        assert (await db.get(GRN, b["grn_id"])).status == "posted"  # type: ignore[union-attr]


async def test_undo_attendance(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await _site(db)
        d = await ledger.prepare_attendance(db, site_id=site.id, session_id="s", created_by="Ramesh", total=22,
                                            role_counts={"mason": 4}, absent_names=[])
        c = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan", created_by_id=7)
        assert c["ok"]
        assert (await ledger.today_summary(db, site.id))["attendance"] is not None
        r = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=7)
        assert r["ok"] and r["kind"] == "attendance"
        att = await db.get(Attendance, c["id"])
        assert att is not None and att.status == "reversed"
        assert (await ledger.today_summary(db, site.id))["attendance"] is None


async def test_undo_petty_cash_appends_compensating_row(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await _site(db)
        d = await ledger.prepare_expense(db, site_id=site.id, session_id="s", created_by="Ramesh", amount=450,
                                         category="tea", note="chai")
        c = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id="s", confirmation_text="haan",
                                      user_transcript="haan", created_by_id=7)
        r = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=7)
        assert r["ok"] and r["kind"] == "expense" and r["compensating_amount"] == 450
        rows = list((await db.execute(select(CashLedger).where(CashLedger.site_id == site.id,
                                                                CashLedger.created_by_id == 7))).scalars())
        assert sum(Decimal(x.amount) for x in rows) == 0 and len(rows) == 2  # original kept, net zero
        assert any(x.reverses_id == c["id"] for x in rows)
        again = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=7)
        assert not again["ok"]  # nothing left to undo


async def test_most_recent_kind_wins(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await _site(db)
        await _post_delivery(db, "s9", "8201", uid=9)
        d = await ledger.prepare_expense(db, site_id=site.id, session_id="s9", created_by="Ramesh", amount=100,
                                         category="tea")
        await ledger.commit_entry(db, draft_id=d["draft_id"], session_id="s9", confirmation_text="haan",
                                  user_transcript="haan", created_by_id=9)
        r = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=9)
        assert r["kind"] == "expense"
        r2 = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=9)
        assert r2["status"] == "reversed" and r2.get("grn_no")
