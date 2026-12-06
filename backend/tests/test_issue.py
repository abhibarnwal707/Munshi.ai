"""Material issue: lowers stock only after a confirmed draft, refuses more than in stock, undo restores it."""

import httpx

from app.db import base
from app.domain import ledger


async def _stock(db, site_id: int, item_id: int) -> float:  # type: ignore[no-untyped-def]
    return float((await ledger.stock_status(db, site_id, item_id))["stock"])


async def test_issue_flow(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        sid_ = (await ledger.get_site(db, "PNQ-B")).id  # plain int: a refused commit rolls back and expires objects
        site = type("S", (), {"id": sid_})
        r = await ledger.prepare_issue(db, site_id=site.id, session_id="s", created_by="Ramesh", item="OPC 53",
                                       qty=30, uom="bag", to="Ramesh mistri")
        assert r["next_action"] == "PROCEED" and r["draft_id"].startswith("I-")
        item_id = r["readback"]["item_id"]
        before = await _stock(db, site.id, item_id)
        no = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="s", confirmation_text="haan",
                                       user_transcript="nahi")
        assert not no["ok"] and await _stock(db, site.id, item_id) == before  # nothing moves without a yes
        ok = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="s", confirmation_text="haan",
                                       user_transcript="haan, de diya", created_by_id=5)
        assert ok["ok"] and await _stock(db, site.id, item_id) == before - 30
        u = await ledger.undo_last(db, site_id=site.id, created_by="Ramesh", created_by_id=5)
        assert u["ok"] and u["kind"] == "issue" and await _stock(db, site.id, item_id) == before


async def test_issue_refuses_more_than_stock_and_unknown_item(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        big = await ledger.prepare_issue(db, site_id=site.id, session_id="s", created_by="R", item="OPC 53",
                                         qty=999999, uom="bag", to="Sunil")
        assert big["next_action"] == "CLARIFY" and big["code"] == "insufficient_stock"
        unk = await ledger.prepare_issue(db, site_id=site.id, session_id="s", created_by="R", item="glass panes",
                                         qty=5, uom="nos", to="Sunil")
        assert unk["next_action"] == "CLARIFY" and unk["clarify_fields"] == ["item"]


async def test_ambiguous_item_is_asked(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        r = await ledger.prepare_issue(db, site_id=site.id, session_id="s", created_by="R", item="cement", qty=10,
                                       uom="bag", to="Sunil")
        assert r["next_action"] == "CLARIFY" and len(r["candidates"]) == 2  # OPC 53 or PPC?
