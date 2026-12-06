"""Generate the (fictional) contract documents that Vertex AI Search indexes for "explain why" answers.

One rate-contract document per vendor (clauses built from the SAME seed data the rules engine enforces: contract
rates, PO tolerances, instalments, the auto-accept limit) plus the site's goods-receipt rules. Every document is
marked SAMPLE - NOT A REAL DOCUMENT and uses only the fictional seed parties.
    uv run python scripts/contract_docs.py out_dir/
"""

import asyncio
import sys
import tempfile
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select  # noqa: E402

from app.db import base  # noqa: E402
from app.db.seed import seed  # noqa: E402
from app.domain.ledger import Policy  # noqa: E402
from app.domain.models import Item, POLine, POSchedule, PurchaseOrder, RateContract, Site, Vendor  # noqa: E402

SAMPLE = "SAMPLE – NOT A REAL DOCUMENT. Fictional parties for the AI Munshi prototype."


def page(title: str, doc_id: str, body: str) -> str:
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{escape(title)}</title>"
            f"<meta name='doc-id' content='{doc_id}'></head><body><p><b>{SAMPLE}</b></p><h1>{escape(title)}</h1>"
            f"<p>Document {doc_id}</p>{body}</body></html>")


async def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    db_path = Path(tempfile.mkdtemp()) / "docs.db"
    base.init_engine(f"sqlite+aiosqlite:///{db_path}")
    await base.create_all()
    limit = Policy().shortage_auto_accept_inr
    async with base.session_factory()() as db:
        await seed(db)
        sites = {s.id: s for s in (await db.execute(select(Site))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        for v in (await db.execute(select(Vendor))).scalars():
            rcs = list((await db.execute(select(RateContract).where(RateContract.vendor_id == v.id))).scalars())
            pos = list((await db.execute(select(PurchaseOrder).where(PurchaseOrder.vendor_id == v.id))).scalars())
            if not rcs and not pos:
                continue
            doc_id = f"RC-{v.name.split()[0].upper()}-2026"
            rate_rows = "".join(f"<li>{escape(items[r.item_id].name)}: at most Rs {r.max_rate} per "
                                f"{escape(items[r.item_id].uom)}, valid {r.valid_from} to {r.valid_to}.</li>" for r in rcs)
            po_rows = ""
            for po in pos:
                for pl in (await db.execute(select(POLine).where(POLine.po_id == po.id))).scalars():
                    n = len(list((await db.execute(select(POSchedule).where(POSchedule.po_line_id == pl.id))).scalars()))
                    po_rows += (f"<li>{po.po_no} ({escape(sites[po.site_id].name)}): {escape(items[pl.item_id].name)}, "
                                f"{pl.qty_ordered} {escape(items[pl.item_id].uom)} at Rs {pl.rate}, delivered in {n} "
                                f"scheduled truck instalments, quantity tolerance {pl.tolerance_pct}%.</li>")
            body = f"""
<h2>Clause 1. Parties and scope</h2><p>Between Sunrise Residency Developers (the Buyer) and {escape(v.name)}
(GSTIN {escape(v.gstin)}, the Vendor) for the supply of construction materials to the Buyer's sites.</p>
<h2>Clause 2. Contract rates</h2><ul>{rate_rows or '<li>Rates as per each purchase order.</li>'}</ul>
<p>A challan or invoice above the contract rate is payable only at the contract rate unless the Buyer's project
manager approves the higher rate in writing; the difference is withheld until then.</p>
<h2>Clause 3. Purchase orders and delivery schedule</h2><ul>{po_rows or '<li>As per purchase orders issued.</li>'}</ul>
<p>Each truck delivers one scheduled instalment. A truck that brings less than its instalment does not carry the
balance forward automatically; the balance is a separate delivery or a claim.</p>
<h2>Clause 4. Shortage</h2><p>Where the quantity received is less than the instalment beyond the tolerance in
clause 3, the receipt is recorded at the quantity actually received. Shortages worth up to Rs {limit} are accepted at
site with a debit note; larger shortages require the approval of the Buyer's project manager before payment, and the
shortfall is recovered or re-supplied at the Vendor's cost.</p>
<h2>Clause 5. Excess</h2><p>Quantities above the open purchase order plus its tolerance are not accepted without a
purchase-order amendment approved by the project manager.</p>
<h2>Clause 6. Challans and duplicate billing</h2><p>Each delivery challan number may be billed once. The same truck
delivering the same item and quantity within 24 hours under a new challan number is verified by the project
manager before payment. Photographs of challans must be of the challan for that delivery.</p>
<h2>Clause 7. Vehicle</h2><p>The vehicle registration on the challan must match the vehicle at the gate; a mismatch
is referred to the project manager.</p>
<h2>Clause 8. Payment</h2><p>Payment is due 30 days after the goods receipt note (GRN). Payment for a GRN whose
exception the project manager rejects is put on hold until the dispute is settled.</p>"""
            (out / f"{doc_id}.html").write_text(page(f"Rate contract: {v.name}", doc_id, body))
        rules = f"""
<h2>Rule 1. Read-back before posting</h2><p>Every voice entry is read back to the supervisor (challan numbers digit
by digit) and posted only after a clear spoken yes or a tap on the read-back card.</p>
<h2>Rule 2. Approval limits</h2><p>Shortages worth up to Rs {limit} are accepted at site with a note; anything above,
any rate above contract, any excess, any vehicle mismatch and any suspected duplicate needs the project manager.</p>
<h2>Rule 3. Escalation</h2><p>An approval not decided in 15 minutes is re-notified; after 45 minutes it goes to the
site's backup approver.</p>
<h2>Rule 4. Corrections</h2><p>A posted entry can be undone by the same supervisor within 2 minutes; undo writes
compensating entries and never deletes records.</p>
<h2>Rule 5. Evidence</h2><p>Each GRN keeps the challan photo, GPS, time and the confirmation; spoken transcripts are
removed after 90 days.</p>"""
        (out / "SITE-RULES-2026.html").write_text(page("Site goods-receipt rules", "SITE-RULES-2026", rules))
    await base.engine().dispose()
    print("\n".join(sorted(p.name for p in out.iterdir())))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1] if len(sys.argv) > 1 else "../eval/contracts")))
