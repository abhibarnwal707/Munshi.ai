"""ERP export of posted goods receipts (Tally Prime and SAP), so site entries reach accounts the same day.

- Tally Prime: XML import envelope with one "Receipt Note" voucher per GRN (Gateway of Tally → Import → Vouchers).
- SAP: CSV with the fields of a goods receipt against a PO (movement type 101, as used by MIGO /
  BAPI_GOODSMVT_CREATE / LSMW uploads). Material and plant codes are Munshi ids unless a mapping is configured.
Only POSTED GRNs are exported (reversed ones are left out); approval status and payment hold travel along so
accounts don't pay a disputed delivery.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import clock
from app.domain.models import GRN, GRNLine, Item, PurchaseOrder, Site, Vendor


async def posted_grns(db: AsyncSession, site: Site, start: date, end: date) -> list[dict[str, Any]]:
    t0, _ = clock.day_bounds(start, site.timezone)
    _, t1 = clock.day_bounds(end, site.timezone)
    vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
    items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
    out = []
    for g in (await db.execute(select(GRN).where(GRN.site_id == site.id, GRN.status == "posted",
                                                 GRN.posted_at >= t0, GRN.posted_at < t1)
                               .order_by(GRN.grn_no))).scalars():
        po = await db.get(PurchaseOrder, g.po_id) if g.po_id else None
        lines = list((await db.execute(select(GRNLine).where(GRNLine.grn_id == g.id).order_by(GRNLine.line_no)))
                     .scalars())
        posted = g.posted_at
        out.append({"grn_no": g.grn_no, "date": posted.astimezone(clock.ZoneInfo(site.timezone)).date()
                    if posted and posted.tzinfo else (posted.date() if posted else start),
                    "vendor": vendors[g.vendor_id], "challan_no": g.challan_no, "truck_no": g.truck_no or "",
                    "po_no": po.po_no if po else "", "approval": g.approval_status, "payment_hold": g.payment_hold,
                    "lines": [{"line_no": ln.line_no, "item": items[ln.item_id], "qty": Decimal(ln.qty_accepted),
                               "uom": ln.uom, "rate": Decimal(ln.rate) if ln.rate is not None else None}
                              for ln in lines]})
    return out


def _amt(q: Decimal, r: Decimal | None) -> str:
    return f"{(q * r):.2f}" if r is not None else "0.00"


def tally_xml(site: Site, grns: list[dict[str, Any]], company: str = "") -> str:
    company = company or site.name
    v = []
    for g in grns:
        inv = "".join(
            "<ALLINVENTORYENTRIES.LIST>"
            f"<STOCKITEMNAME>{escape(ln['item'].name)}</STOCKITEMNAME>"
            "<ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>"
            f"<RATE>{ln['rate'] or 0}/{escape(ln['uom'])}</RATE>"
            f"<AMOUNT>-{_amt(ln['qty'], ln['rate'])}</AMOUNT>"
            f"<ACTUALQTY> {ln['qty']} {escape(ln['uom'])}</ACTUALQTY>"
            f"<BILLEDQTY> {ln['qty']} {escape(ln['uom'])}</BILLEDQTY>"
            f"<BATCHALLOCATIONS.LIST><GODOWNNAME>{escape(site.name)}</GODOWNNAME>"
            f"<ORDERNO>{escape(g['po_no'])}</ORDERNO>"
            f"<AMOUNT>-{_amt(ln['qty'], ln['rate'])}</AMOUNT>"
            f"<ACTUALQTY> {ln['qty']} {escape(ln['uom'])}</ACTUALQTY></BATCHALLOCATIONS.LIST>"
            "</ALLINVENTORYENTRIES.LIST>" for ln in g["lines"])
        total = sum((ln["qty"] * (ln["rate"] or 0) for ln in g["lines"]), Decimal(0))
        note = (f"Munshi GRN {g['grn_no']} · challan {g['challan_no']} · truck {g['truck_no']} · approval "
                f"{g['approval']}" + (" · PAYMENT ON HOLD" if g["payment_hold"] else ""))
        v.append(
            '<TALLYMESSAGE xmlns:UDF="TallyUDF">'
            f'<VOUCHER VCHTYPE="Receipt Note" ACTION="Create">'
            f"<DATE>{g['date'].strftime('%Y%m%d')}</DATE>"
            "<VOUCHERTYPENAME>Receipt Note</VOUCHERTYPENAME>"
            f"<VOUCHERNUMBER>GRN-{g['grn_no']}</VOUCHERNUMBER>"
            f"<REFERENCE>{escape(g['challan_no'])}</REFERENCE>"
            f"<PARTYLEDGERNAME>{escape(g['vendor'].name)}</PARTYLEDGERNAME>"
            f"<PARTYGSTIN>{escape(g['vendor'].gstin)}</PARTYGSTIN>"
            f"<NARRATION>{escape(note)}</NARRATION>"
            f"{inv}"
            "<LEDGERENTRIES.LIST>"
            f"<LEDGERNAME>{escape(g['vendor'].name)}</LEDGERNAME><ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>"
            f"<AMOUNT>{total:.2f}</AMOUNT></LEDGERENTRIES.LIST>"
            "</VOUCHER></TALLYMESSAGE>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>'
            "<BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME><STATICVARIABLES>"
            f"<SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY></STATICVARIABLES></REQUESTDESC>"
            f"<REQUESTDATA>{''.join(v)}</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>\n")


SAP_COLUMNS = ["posting_date", "document_date", "movement_type", "po_number", "po_item", "vendor", "vendor_gstin",
               "material", "material_text", "plant", "storage_location", "quantity", "unit", "delivery_note",
               "bill_of_lading", "header_text", "amount_inr", "payment_block"]


def sap_csv(site: Site, grns: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SAP_COLUMNS)
    for g in grns:
        for ln in g["lines"]:
            d = g["date"].strftime("%Y%m%d")
            w.writerow([d, d, "101", g["po_no"], f"{ln['line_no'] * 10:05d}", g["vendor"].name, g["vendor"].gstin,
                        f"MUN-{ln['item'].id:05d}", ln["item"].name, site.code, "0001", f"{ln['qty']}",
                        ln["uom"].upper(), g["challan_no"], g["truck_no"], f"Munshi GRN {g['grn_no']}",
                        _amt(ln["qty"], ln["rate"]), "X" if g["payment_hold"] or g["approval"] == "pending" else ""])
    return buf.getvalue()
