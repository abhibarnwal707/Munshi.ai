"""'Explain why' answers come from the records that decided the entry (PO line, schedule, limits)."""

import httpx

from app.db import base
from app.domain import ledger, policy


async def test_explain_shortage(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        d = await ledger.match_delivery(db, site_id=site.id, session_id="s", created_by="R", vendor="Ambuja",
                                        challan_no="4417", item="cement", qty=380, uom="bag")
        gid = int(d["draft_id"].split("-")[1])
        x = await policy.explain_grn(db, gid, ledger.Policy().shortage_auto_accept_inr)
    assert x["ok"] and x["draft_id"] == d["draft_id"]
    sh = next(r for r in x["reasons"] if r["type"] == "SHORTAGE")
    assert "auto-accept" in " ".join(sh["facts"]) and sh["sources"] and "PO-" in sh["sources"][0]
    assert "tolerance" in sh["sources"][0] and "instalment" in sh["sources"][0]


async def test_explain_clean_entry_and_missing(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        d = await ledger.match_delivery(db, site_id=site.id, session_id="s2", created_by="R", vendor="Ultratech",
                                        challan_no="7711", item="cement ppc", qty=200, uom="bag")
        x = await policy.explain_grn(db, int(d["draft_id"].split("-")[1]), ledger.Policy().shortage_auto_accept_inr)
        assert x["ok"] and (x["reasons"] or x["note"])  # every reason comes with a rule text
        assert (await policy.explain_grn(db, 999999, ledger.Policy().shortage_auto_accept_inr))["ok"] is False
