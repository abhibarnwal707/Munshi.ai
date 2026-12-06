"""GRN numbers come from an atomic counter; a challan posted twice in a race returns DUPLICATE_CHALLAN naming the
original GRN instead of a generic error."""

import asyncio

import httpx

from app.db import base
from app.domain import ledger


async def _draft(db, sid: str, challan: str, vendor: str = "Ultratech", item: str = "cement ppc"):  # type: ignore[no-untyped-def]
    site = await ledger.get_site(db, "PNQ-B")
    return await ledger.match_delivery(db, site_id=site.id, session_id=sid, created_by="Ramesh Kulkarni",
                                       vendor=vendor, challan_no=challan, item=item, qty=200, uom="bag")


async def test_numbers_are_consecutive_from_1027(client: httpx.AsyncClient) -> None:
    nos = []
    for i, ch in enumerate(["5101", "5102", "5103"]):
        async with base.session_factory()() as db:
            d = await _draft(db, f"s{i}", ch)
            r = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id=f"s{i}", confirmation_text="haan",
                                          user_transcript="haan karo")
        nos.append(r["grn_no"])
    assert nos == [1027, 1028, 1029]


async def test_concurrent_commits_get_distinct_numbers(client: httpx.AsyncClient) -> None:
    drafts = []
    for i, ch in enumerate(["6201", "6202", "6203", "6204"]):
        async with base.session_factory()() as db:
            drafts.append(((await _draft(db, f"c{i}", ch))["draft_id"], f"c{i}"))

    async def commit(did: str, sid: str) -> dict:  # type: ignore[type-arg]
        async with base.session_factory()() as db:
            return await ledger.commit_entry(db, draft_id=did, session_id=sid, confirmation_text="haan",
                                             user_transcript="haan karo")

    rs = await asyncio.gather(*(commit(d, s) for d, s in drafts))
    nos = [r.get("grn_no") for r in rs]
    assert all(r.get("ok") for r in rs), rs
    assert len(set(nos)) == 4 and sorted(nos) == list(range(min(nos), min(nos) + 4))


async def test_race_on_same_challan_names_the_original(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        a = await _draft(db, "x1", "7301")
        b = await _draft(db, "x2", "7301")  # both read back before either posted
    async with base.session_factory()() as db:
        first = await ledger.commit_entry(db, draft_id=a["draft_id"], session_id="x1", confirmation_text="haan",
                                          user_transcript="haan karo")
    async with base.session_factory()() as db:
        second = await ledger.commit_entry(db, draft_id=b["draft_id"], session_id="x2", confirmation_text="haan",
                                           user_transcript="haan karo")
    assert first["ok"] and not second["ok"]
    assert second["code"] == "DUPLICATE_CHALLAN" and second["original_grn_no"] == first["grn_no"]
    assert str(first["grn_no"]) in second["message_en"] and second["next_action"] == "BLOCK"


async def test_counter_created_when_missing(client: httpx.AsyncClient) -> None:
    from sqlalchemy import delete, func, select

    from app.domain.models import GRN, Counter

    async with base.session_factory()() as db:
        await db.execute(delete(Counter))
        await db.commit()
        top = (await db.execute(select(func.max(GRN.grn_no)))).scalar_one()
        assert await ledger.next_number(db, "grn", 1027) == max(top + 1, 1027)
        assert await ledger.next_number(db, "grn", 1027) == max(top + 1, 1027) + 1
