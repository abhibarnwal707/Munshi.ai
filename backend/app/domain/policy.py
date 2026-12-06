"""'Explain why' answers grounded in the records that drove the decision (rate contracts, PO lines and schedules,
approval limits), each with its source. Deterministic: the model only speaks what this returns."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import GRN, GRNLine, Item, POLine, POSchedule, PurchaseOrder, RateContract, Vendor

RULE_TEXT = {
    "SHORTAGE": ("Received less than this truck's scheduled quantity. Above the auto-accept limit the PM must "
                 "approve, and the shortfall becomes a claim on the vendor."),
    "OVER_RATE": "The challan rate is above the vendor's rate contract; the PM decides whether to pay it.",
    "EXCESS": "More than the open PO quantity plus its tolerance; it needs a PO amendment by the PM.",
    "DUPLICATE_CHALLAN": "This vendor's challan number is already posted on another GRN; it can't be posted twice.",
    "SUSPECTED_DUPLICATE": "Same truck, vendor, item and quantity within 24 h under a new challan: possible double "
                           "billing, so the PM verifies.",
    "DUPLICATE_PHOTO": "The challan photo is the exact image used for an earlier GRN: possible re-billing.",
    "TRUCK_MISMATCH": "The truck in the photo is not the truck on the challan.",
    "NO_OPEN_PO": "There is no open purchase order for this vendor and item.",
    "LOW_CONFIDENCE_FIELD": "A number was unclear or disagreed with the challan photo or the transcript; it is re-asked "
                            "digit by digit.",
}


async def explain_grn(db: AsyncSession, grn_id: int, auto_accept_inr: Decimal) -> dict[str, Any]:
    g = await db.get(GRN, grn_id)
    if g is None:
        return {"ok": False, "code": "not_found"}
    v = await db.get(Vendor, g.vendor_id)
    po = await db.get(PurchaseOrder, g.po_id) if g.po_id else None
    reasons = []
    for e in (g.evaluation or {}).get("exceptions", []):
        t = e["type"]
        r: dict[str, Any] = {"type": t, "rule": RULE_TEXT.get(t, e.get("message_en", "")), "facts": [], "sources": []}
        d = e.get("data", {})
        if t == "SHORTAGE":
            r["facts"].append(f"short by {d.get('short_qty')} {d.get('uom', '')}, worth about Rs {d.get('value_inr')}")
            r["facts"].append(f"auto-accept limit Rs {auto_accept_inr} (site policy)")
        if t == "OVER_RATE":
            r["facts"].append(f"challan rate Rs {d.get('challan_rate')} vs contract Rs {d.get('max_rate')}")
        if t in ("DUPLICATE_CHALLAN", "SUSPECTED_DUPLICATE", "DUPLICATE_PHOTO") and d.get("grn_no"):
            r["facts"].append(f"earlier GRN {d.get('grn_no')}")
        reasons.append(r)
    for ln in (await db.execute(select(GRNLine).where(GRNLine.grn_id == g.id))).scalars():
        it = await db.get(Item, ln.item_id)
        rc = (await db.execute(select(RateContract).where(RateContract.vendor_id == g.vendor_id,
                                                          RateContract.item_id == ln.item_id))).scalars().first()
        pl = await db.get(POLine, ln.po_line_id) if ln.po_line_id else None
        sc = await db.get(POSchedule, ln.schedule_id) if ln.schedule_id else None
        for r in reasons:
            if r["type"] == "OVER_RATE" and rc:
                r["sources"].append(f"Rate contract {v.name if v else ''} / {it.name if it else ''}: max Rs "
                                    f"{rc.max_rate} per {ln.uom}, valid {rc.valid_from} to {rc.valid_to}")
            if r["type"] in ("SHORTAGE", "EXCESS") and pl and po:
                r["sources"].append(f"{po.po_no} line: ordered {pl.qty_ordered} {ln.uom} at Rs {pl.rate}, tolerance "
                                    f"{pl.tolerance_pct}%" + (f"; this truck's instalment {sc.qty} {ln.uom} due "
                                                              f"{sc.due_date}" if sc else ""))
    return {"ok": True, "grn_no": g.grn_no, "draft_id": f"D-{g.id}" if g.status == "draft" else None,
            "vendor": v.name if v else None, "challan_no": g.challan_no, "next_action": g.next_action,
            "approval_status": g.approval_status, "reasons": reasons,
            "note": "No exception on this entry." if not reasons else None}
