"""Seed the mock ERP with fictional but realistic data. `--reset` drops everything first (make demo-reset).

Demo fixtures (see docs/demo-script.md):
- Ambuja OPC 53, PO-PNQ-0412: 400 bags expected today -> say 380 -> SHORTAGE 20 bags x ₹385 = ₹7,700 -> PM.
- UltraTech PPC, PO-PNQ-0418: contract max ₹370; the mock challan prints ₹395 -> OVER_RATE.
- UltraTech challan 6601 already posted (GRN 1024) -> DUPLICATE_CHALLAN. Re-posting 4417 after beat 1 also blocks.
- Ambuja short-supplied twice earlier this month -> the PM card note.
- Next GRN number is 1027, matching the deck wireframe.
- Cement stock is low after the delivery -> stock nudge (F4).
- Chennai Tower C: Murugan Aggregates jalli 300 cft expected today; Tamil roster for attendance.
All vendor names are used as fictional suppliers; no real documents or logos.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import base
from app.domain.models import (
    Delivery,
    ExceptionRecord,
    InventoryLedger,
    Item,
    POLine,
    PurchaseOrder,
    RateContract,
    Site,
    StockParam,
    Vendor,
    Worker,
)

VENDORS = [
    ("Ambuja Cement", ["Ambuja", "Ambuja cement", "ambuja wala", "अंबुजा", "अम्बुजा", "அம்புஜா"], "27AAACA1111A1Z1", 0.86),
    ("UltraTech Cement", ["UltraTech", "Ultra Tech", "Ultratech cement", "अल्ट्राटेक", "அல்ட்ராடெக்"], "27AAACU2222B1Z2", 0.95),
    ("Tata Tiscon", ["Tata", "Tata steel", "Tiscon", "Tata sariya", "टाटा", "டாடா"], "27AAACT3333C1Z3", 0.97),
    ("Shree Ganesh Sand Suppliers", ["Shree Ganesh", "Ganesh sand", "Ganesh wale", "श्री गणेश", "गणेश"], "27AAFCS4444D1Z4", 0.90),
    ("Balaji Bricks", ["Balaji", "Balaji bhatta", "बालाजी", "பாலாஜி"], "27AAFCB5555E1Z5", 0.93),
    ("Murugan Aggregates", ["Murugan", "Murugan blue metal", "முருகன்", "முருகன் அக்ரிகேட்ஸ்"], "33AAFCM6666F1Z6", 0.94),
]

ITEMS = [
    ("Cement OPC 53", ["OPC 53", "OPC", "OPC cement", "cement", "siment", "सीमेंट", "சிமெண்ட்"], "bag", "cement"),
    ("Cement PPC", ["PPC", "PPC cement", "cement", "siment", "सीमेंट", "சிமெண்ட்"], "bag", "cement"),
    ("TMT 12 mm", ["12 mm", "12mm", "12 mm sariya", "barah mm", "12 mm TMT", "12 mm kambi", "12 सूत"], "kg", "steel"),
    ("TMT 16 mm", ["16 mm", "16mm", "16 mm sariya", "solah mm", "16 mm TMT", "16 mm kambi"], "kg", "steel"),
    ("River sand", ["reti", "ret", "sand", "river sand", "रेत", "रेती", "manal", "மணல்"], "cft", "sand"),
    ("M-sand", ["M sand", "msand", "M-sand", "crushed sand", "எம் சாண்ட்"], "cft", "sand"),
    ("Red bricks", ["eent", "int", "bricks", "brick", "ईंट", "sengal", "செங்கல்"], "nos", "bricks"),
    ("20 mm aggregate", ["20 mm jalli", "jalli", "gitti", "aggregate", "20 mm", "ஜல்லி", "கிட்டி", "गिट्टी"], "cft", "aggregate"),
]

PUNE_WORKERS = [
    ("Ramesh Yadav", ["Ramesh", "Ramesh mistri", "रमेश"], "mistri", 900), ("Deepak Thorat", ["Deepak", "दीपक"], "mistri", 900),
    ("Sunil Pawar", ["Sunil", "सुनील"], "mason", 800), ("Santosh Gaikwad", ["Santosh", "संतोष"], "mason", 800),
    ("Anil Waghmare", ["Anil", "अनिल"], "mason", 800), ("Suresh Jadhav", ["Suresh", "सुरेश"], "mazdoor", 600),
    ("Mahesh Shinde", ["Mahesh", "महेश"], "mazdoor", 600), ("Raju Kamble", ["Raju", "राजू"], "mazdoor", 600),
    ("Vijay Salve", ["Vijay", "विजय"], "mazdoor", 600), ("Prakash Lokhande", ["Prakash", "प्रकाश"], "mazdoor", 600),
    ("Sunita Bhosale", ["Sunita", "सुनीता"], "mazdoor", 600), ("Ganesh More", ["Ganesh", "गणेश"], "helper", 550),
    ("Pooja Kale", ["Pooja", "पूजा"], "helper", 550),
]
CHENNAI_WORKERS = [
    ("Murugan", ["Murugan", "Murugan mestri", "முருகன்"], "mason", 850), ("Kannan", ["Kannan", "கண்ணன்"], "mason", 850),
    ("Ravi", ["Ravi", "ரவி"], "mason", 850), ("Saravanan", ["Saravanan", "சரவணன்"], "mason", 850),
    ("Selvi", ["Selvi", "செல்வி"], "helper", 600), ("Lakshmi", ["Lakshmi", "Lakshmi akka", "லட்சுமி"], "helper", 600),
    ("Anbu", ["Anbu", "அன்பு"], "mazdoor", 650), ("Muthu", ["Muthu", "முத்து"], "mazdoor", 650),
    ("Velu", ["Velu", "வேலு"], "mazdoor", 650), ("Ponni", ["Ponni", "பொன்னி"], "helper", 600),
    ("Arjun", ["Arjun", "அர்ஜுன்"], "mazdoor", 650), ("Karthik", ["Karthik", "கார்த்திக்"], "mazdoor", 650),
]

# (site, po_no, vendor, [(item, ordered, received, rate, tol, scheduled_today, max_rate)])
POS = [
    ("PNQ-B", "PO-PNQ-0412", "Ambuja Cement", [("Cement OPC 53", 1200, 800, 385, 0, 400, 390)]),
    ("PNQ-B", "PO-PNQ-0418", "UltraTech Cement", [("Cement PPC", 600, 200, 365, 0, 250, 370)]),
    ("PNQ-B", "PO-PNQ-0421", "Tata Tiscon", [("TMT 12 mm", 10000, 4000, 62, 0.5, None, 64),
                                             ("TMT 16 mm", 8000, 3000, 61, 0.5, None, 63)]),
    ("PNQ-B", "PO-PNQ-0425", "Shree Ganesh Sand Suppliers", [("River sand", 3000, 1000, 55, 3, None, 58)]),
    ("PNQ-B", "PO-PNQ-0430", "Balaji Bricks", [("Red bricks", 50000, 20000, 9, 1, None, D("9.5"))]),
    ("MAA-C", "PO-MAA-0107", "Murugan Aggregates", [("20 mm aggregate", 2000, 600, 48, 3, 300, 50),
                                                    ("M-sand", 3000, 1000, 52, 3, None, 55)]),
    ("MAA-C", "PO-MAA-0111", "UltraTech Cement", [("Cement PPC", 800, 300, 370, 0, 240, 375)]),
    ("MAA-C", "PO-MAA-0115", "Tata Tiscon", [("TMT 12 mm", 6000, 2000, 62, 0.5, None, 64)]),
]

# (site, item, current_stock_target, avg_daily_use)
STOCK = [
    ("PNQ-B", "Cement OPC 53", 40, 110), ("PNQ-B", "Cement PPC", 60, 45), ("PNQ-B", "TMT 12 mm", 1800, 400),
    ("PNQ-B", "TMT 16 mm", 1500, 300), ("PNQ-B", "River sand", 350, 120), ("PNQ-B", "Red bricks", 6000, 2500),
    ("MAA-C", "20 mm aggregate", 150, 90), ("MAA-C", "M-sand", 400, 110), ("MAA-C", "Cement PPC", 70, 60),
    ("MAA-C", "TMT 12 mm", 900, 250),
]

# Past GRNs 1017..1026: (grn, site, vendor, item, challan, qty, days_ago, shortage_vs)
HISTORY = [
    (1017, "PNQ-B", "Ambuja Cement", "Cement OPC 53", "4302", 380, 20, 400),
    (1018, "PNQ-B", "Tata Tiscon", "TMT 12 mm", "2988", 2000, 18, None),
    (1019, "PNQ-B", "Shree Ganesh Sand Suppliers", "River sand", "8790", 500, 15, None),
    (1020, "PNQ-B", "Ambuja Cement", "Cement OPC 53", "4355", 390, 12, 400),
    (1021, "MAA-C", "Murugan Aggregates", "20 mm aggregate", "5490", 300, 11, None),
    (1022, "PNQ-B", "Balaji Bricks", "Red bricks", "1250", 10000, 9, None),
    (1023, "MAA-C", "UltraTech Cement", "Cement PPC", "6580", 300, 7, None),
    (1024, "PNQ-B", "UltraTech Cement", "Cement PPC", "6601", 200, 5, None),
    (1025, "PNQ-B", "Tata Tiscon", "TMT 16 mm", "3001", 3000, 3, None),
    (1026, "PNQ-B", "Ambuja Cement", "Cement OPC 53", "4410", 400, 2, None),
]


async def seed(db: AsyncSession) -> None:
    sites = {
        "PNQ-B": Site(code="PNQ-B", name="Sunrise Residency – Tower B", city="Pune", language_pref="hi",
                      supervisor="Ramesh Kulkarni", pm_name="Anita Desai"),
        "MAA-C": Site(code="MAA-C", name="Sunrise Residency – Tower C", city="Chennai", language_pref="ta",
                      supervisor="Senthil Kumar", pm_name="Priya Raman"),
    }
    db.add_all(sites.values())
    vendors = {n: Vendor(name=n, aliases=a, gstin=g, reliability_score=r) for n, a, g, r in VENDORS}
    items = {n: Item(name=n, aliases=a, uom=u, category=c) for n, a, u, c in ITEMS}
    db.add_all([*vendors.values(), *items.values()])
    await db.flush()

    for code, rows in (("PNQ-B", PUNE_WORKERS), ("MAA-C", CHENNAI_WORKERS)):
        for name, aliases, role, rate in rows:
            db.add(Worker(site_id=sites[code].id, name=name, aliases=aliases, role=role, daily_rate=D(rate)))

    today = date.today()
    lines: dict[tuple[str, str, str], POLine] = {}
    for code, po_no, vname, plines in POS:
        po = PurchaseOrder(site_id=sites[code].id, vendor_id=vendors[vname].id, po_no=po_no,
                           created_at=datetime.now(UTC) - timedelta(days=30))
        db.add(po)
        await db.flush()
        for iname, ordered, received, rate, tol, sched, max_rate in plines:
            pl = POLine(po_id=po.id, item_id=items[iname].id, qty_ordered=D(ordered), qty_received=D(received),
                        rate=D(rate), tolerance_pct=D(str(tol)), scheduled_qty=D(sched) if sched else None,
                        scheduled_date=today if sched else None)
            db.add(pl)
            lines[(code, vname, iname)] = pl
            db.add(RateContract(vendor_id=vendors[vname].id, item_id=items[iname].id, max_rate=D(str(max_rate)),
                                valid_from=today - timedelta(days=90), valid_to=today + timedelta(days=275)))
    await db.flush()

    hist_delta: dict[tuple[str, str], D] = {}
    for grn, code, vname, iname, challan, qty, ago, short_vs in HISTORY:
        posted = datetime.now(UTC) - timedelta(days=ago, hours=3)
        pl = lines.get((code, vname, iname))
        d = Delivery(grn_no=grn, site_id=sites[code].id, vendor_id=vendors[vname].id, item_id=items[iname].id,
                     po_line_id=pl.id if pl else None, challan_no=challan, status="posted",
                     approval_status="approved" if short_vs else "none",
                     posted_key=f"{vendors[vname].id}:{challan}", session_id="seed",
                     created_by=sites[code].supervisor, uom=items[iname].uom, qty_spoken=D(qty),
                     qty_challan=D(short_vs or qty), qty_accepted=D(qty), rate=pl.rate if pl else None,
                     next_action="POST_WITH_APPROVAL" if short_vs else "PROCEED", readback={}, evaluation={},
                     evidence={"seed": True}, created_at=posted, posted_at=posted)
        db.add(d)
        await db.flush()
        db.add(InventoryLedger(site_id=d.site_id, item_id=d.item_id, delta=D(qty), ref_type="grn", ref_id=d.id,
                               created_at=posted))
        hist_delta[(code, iname)] = hist_delta.get((code, iname), D(0)) + D(qty)
        if short_vs:
            db.add(ExceptionRecord(delivery_id=d.id, type="SHORTAGE", severity="warn",
                                   details={"short_qty": short_vs - qty, "reference": "challan"},
                                   status="approved", decided_by=sites[code].pm_name,
                                   decided_at=posted + timedelta(hours=2), note="Debit note raised", created_at=posted))

    for code, iname, target, avg in STOCK:
        opening = D(target) - hist_delta.get((code, iname), D(0))  # so that stock = target today
        db.add(StockParam(site_id=sites[code].id, item_id=items[iname].id, opening_stock=opening,
                          avg_daily_use=D(avg)))
    await db.commit()


async def main(reset: bool, url: str | None) -> None:
    s = get_settings()
    factory = base.init_engine(url or s.database_url)
    if reset:
        await base.drop_all()
    await base.create_all()
    async with factory() as db:
        from sqlalchemy import func, select

        if (await db.execute(select(func.count(Site.id)))).scalar_one() and not reset:
            print("[seed] already seeded (use --reset)")
            return
        await seed(db)
    print("[seed] done: 2 sites, 6 vendors, 8 items, 8 POs, 10 past GRNs (next GRN 1027)")
    await base.engine().dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--url")
    a = ap.parse_args()
    asyncio.run(main(a.reset, a.url))
