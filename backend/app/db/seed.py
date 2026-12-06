"""Seed the mock ERP with 30 days of realistic, fictional site operations. `--reset` wipes first (make demo-reset).

What the data models (use cases):
- Big POs delivered in dated instalments (po_schedules). Past instalments were delivered (GRNs) on their due dates by
  two supervisors per site; a few were short, one over-rate, one rejected (payment on hold), all decided by the PM
  with notes (approvals + audit trail). TODAY's instalments are open: Ambuja 400 bags + UltraTech 250 bags at Pune,
  Murugan 300 cft jalli + UltraTech 240 bags at Chennai.
- Stock is real: opening balance 30 days ago + receipts - daily site issues (consumption). Cement OPC ends low.
- Duplicate demo: UltraTech challan 6601 (GRN posted 5 days ago). A second Ambuja truck today with a NEW challan is a
  normal delivery; the same truck + same qty with a new challan within 24 h is flagged SUSPECTED_DUPLICATE.
- Daily attendance (14 days) and petty cash; users with roles (supervisor / pm / accounts).
- Next GRN number is 1027 (matches the deck wireframe).
All vendor names are used as fictional suppliers; no real documents or logos.
"""

from __future__ import annotations

import argparse
import asyncio
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import base
from app.domain.models import (
    GRN,
    Approval,
    Attendance,
    AuditEvent,
    CashLedger,
    Counter,
    ExceptionRecord,
    GRNLine,
    InventoryLedger,
    Item,
    POLine,
    POSchedule,
    PurchaseOrder,
    RateContract,
    Site,
    User,
    Vendor,
    Worker,
)

R = random.Random(1027)

SITES = {
    "PNQ-B": dict(name="Sunrise Residency – Tower B", city="Pune", address="Survey 41, Baner Road, Pune 411045",
                  language_pref="hi", lat=18.5590, lng=73.7868),
    "MAA-C": dict(name="Sunrise Residency – Tower C", city="Chennai", address="OMR, Thoraipakkam, Chennai 600097",
                  language_pref="ta", lat=12.9406, lng=80.2350),
}
USERS = [  # (name, role, site, language, phone)
    ("Ramesh Kulkarni", "supervisor", "PNQ-B", "hi", "98220 11001"), ("Imran Shaikh", "supervisor", "PNQ-B", "hi", "98220 11002"),
    ("Anita Desai", "pm", "PNQ-B", "en", "98220 11010"), ("Vikram Joshi", "accounts", "PNQ-B", "en", "98220 11020"),
    ("Senthil Kumar", "supervisor", "MAA-C", "ta", "94440 22001"), ("Kavitha Raman", "supervisor", "MAA-C", "ta", "94440 22002"),
    ("Priya Raman", "pm", "MAA-C", "en", "94440 22010"),
]
VENDORS = [  # name, aliases, gstin, category, truck pool, challan base
    ("Ambuja Cement", ["Ambuja", "Ambuja cement", "ambuja wala", "अंबुजा", "अम्बुजा", "அம்புஜா"], "27AAACA1111A1Z1", "cement",
     ["MH12AB4321", "MH12KQ1180", "MH14DT6650"], 4300),
    ("UltraTech Cement", ["UltraTech", "Ultra Tech", "Ultratech cement", "अल्ट्राटेक", "அல்ட்ராடெக்"], "27AAACU2222B1Z2", "cement",
     ["MH14QW7788", "MH12PL3021", "TN07CB4410"], 6560),
    ("Tata Tiscon", ["Tata", "Tata steel", "Tiscon", "Tata sariya", "टाटा", "டாடா"], "27AAACT3333C1Z3", "steel",
     ["MH12KT5502", "MH04GH8812", "TN09AK2207"], 2960),
    ("Shree Ganesh Sand Suppliers", ["Shree Ganesh", "Ganesh sand", "Ganesh wale", "श्री गणेश", "गणेश"], "27AAFCS4444D1Z4",
     "sand", ["MH12SG0099", "MH12SG0144"], 8760),
    ("Balaji Bricks", ["Balaji", "Balaji bhatta", "बालाजी", "பாலாஜி"], "27AAFCB5555E1Z5", "bricks", ["MH12BB7001"], 1220),
    ("Murugan Aggregates", ["Murugan", "Murugan blue metal", "முருகன்", "முருகன் அக்ரிகேட்ஸ்"], "33AAFCM6666F1Z6",
     "aggregate", ["TN09BX1001", "TN09BX1145"], 5460),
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
# site, po_no, vendor, [(item, ordered, rate, tol, instalment, every_n_days, max_rate, first_due_offset)]
POS = [
    ("PNQ-B", "PO-PNQ-0412", "Ambuja Cement", [("Cement OPC 53", 9600, 385, 0, 400, 3, 390, -27)]),
    ("PNQ-B", "PO-PNQ-0418", "UltraTech Cement", [("Cement PPC", 5000, 365, 0, 250, 4, 370, -28)]),
    ("PNQ-B", "PO-PNQ-0421", "Tata Tiscon", [("TMT 12 mm", 30000, 62, 0.5, 3000, 7, 64, -28),
                                             ("TMT 16 mm", 24000, 61, 0.5, 2500, 7, 63, -25)]),
    ("PNQ-B", "PO-PNQ-0425", "Shree Ganesh Sand Suppliers", [("River sand", 20000, 55, 3, 400, 2, 58, -27)]),
    ("PNQ-B", "PO-PNQ-0430", "Balaji Bricks", [("Red bricks", 300000, 9, 1, 10000, 3, 9.5, -26)]),
    ("MAA-C", "PO-MAA-0107", "Murugan Aggregates", [("20 mm aggregate", 15000, 48, 3, 300, 2, 50, -28),
                                                    ("M-sand", 15000, 52, 3, 300, 2, 55, -27)]),
    ("MAA-C", "PO-MAA-0111", "UltraTech Cement", [("Cement PPC", 5000, 370, 0, 240, 3, 375, -27)]),
    ("MAA-C", "PO-MAA-0115", "Tata Tiscon", [("TMT 12 mm", 18000, 62, 0.5, 2000, 7, 64, -26)]),
]
# daily issue (consumption) per site/item, and target stock right now
CONSUMPTION = {
    ("PNQ-B", "Cement OPC 53"): (125, 420), ("PNQ-B", "Cement PPC"): (55, 380), ("PNQ-B", "TMT 12 mm"): (420, 4200),
    ("PNQ-B", "TMT 16 mm"): (330, 3100), ("PNQ-B", "River sand"): (190, 700), ("PNQ-B", "Red bricks"): (3200, 9000),
    ("MAA-C", "20 mm aggregate"): (140, 360), ("MAA-C", "M-sand"): (135, 520), ("MAA-C", "Cement PPC"): (75, 260),
    ("MAA-C", "TMT 12 mm"): (270, 2100),
}
# Scripted history events by (po_no, instalment index): shortage / over-rate / reject
SPECIAL = {
    ("PO-PNQ-0412", 2): ("short", 380, "approved", "Debit note raised on Ambuja for 20 bags"),
    ("PO-PNQ-0412", 5): ("short", 390, "approved", "Accepted; vendor to adjust next invoice"),
    ("PO-PNQ-0412", 7): ("short", 360, "rejected", "Repeated short supply; hold payment until replacement"),
    ("PO-PNQ-0418", 3): ("overrate", 395, "approved", "Price increase accepted for this lot only"),
    ("PO-MAA-0107", 6): ("short", 270, "approved", "Moisture loss; accepted"),
}


def _dt(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


async def seed(db: AsyncSession) -> None:
    R.seed(1027)  # deterministic on every reseed (tests, demo reset)
    from app.domain import clock

    today = clock.today_in()  # IST: the demo sites are in Pune and Chennai
    sites = {code: Site(code=code, **kw) for code, kw in SITES.items()}
    db.add_all(sites.values())
    await db.flush()
    import secrets

    from app.auth import hash_password

    # demo-account password comes from config (Secret Manager on Cloud Run); never from the repo
    demo_hash = hash_password(get_settings().demo_password or secrets.token_urlsafe(16))
    users = {n: User(name=n, role=r, site_id=sites[s].id, language=lang, phone=ph,
                     email=f"{n.split()[0].lower()}@munshi.demo", password_hash=demo_hash)
             for n, r, s, lang, ph in USERS}
    db.add_all(users.values())
    vendors = {v[0]: Vendor(name=v[0], aliases=v[1], gstin=v[2], category=v[3], phone=f"020-6600{i:04d}")
               for i, v in enumerate(VENDORS)}
    trucks = {v[0]: v[4] for v in VENDORS}
    challan_seq = {v[0]: v[5] for v in VENDORS}
    items = {n: Item(name=n, aliases=a, uom=u, category=c) for n, a, u, c in ITEMS}
    db.add_all([*vendors.values(), *items.values()])
    await db.flush()
    for code, rows in (("PNQ-B", PUNE_WORKERS), ("MAA-C", CHENNAI_WORKERS)):
        for name, aliases, role, rate in rows:
            db.add(Worker(site_id=sites[code].id, name=name, aliases=aliases, role=role, daily_rate=D(rate)))

    supervisors = {"PNQ-B": ["Ramesh Kulkarni", "Imran Shaikh"], "MAA-C": ["Senthil Kumar", "Kavitha Raman"]}
    pms = {"PNQ-B": "Anita Desai", "MAA-C": "Priya Raman"}

    # ---- POs, lines, schedules, rate contracts; collect past instalments to deliver
    history: list[dict] = []
    for code, po_no, vname, plines in POS:
        po = PurchaseOrder(site_id=sites[code].id, vendor_id=vendors[vname].id, po_no=po_no, approved_by=pms[code],
                           created_at=_dt(today - timedelta(days=35), 11), valid_till=today + timedelta(days=60))
        db.add(po)
        await db.flush()
        for iname, ordered, rate, tol, inst, every, max_rate, first in plines:
            pl = POLine(po_id=po.id, item_id=items[iname].id, qty_ordered=D(ordered), qty_received=D(0), rate=D(rate),
                        tolerance_pct=D(str(tol)))
            db.add(pl)
            await db.flush()
            db.add(RateContract(vendor_id=vendors[vname].id, item_id=items[iname].id, max_rate=D(str(max_rate)),
                                valid_from=today - timedelta(days=90), valid_to=today + timedelta(days=275)))
            k, due = 0, today + timedelta(days=first)
            planned = D(0)
            while planned + inst <= ordered:
                sc = POSchedule(po_line_id=pl.id, due_date=due, qty=D(inst))
                db.add(sc)
                await db.flush()
                if due < today:
                    history.append({"site": code, "po": po, "pl": pl, "sc": sc, "vendor": vname, "item": iname,
                                    "k": k, "due": due, "rate": D(rate), "inst": D(inst)})
                planned += inst
                k += 1
                due += timedelta(days=every)

    # ---- deliver the past instalments (chronological), with scripted exceptions
    history.sort(key=lambda h: (h["due"], h["po"].po_no))
    first_no = 1027 - len(history)
    await db.merge(Counter(name="grn", value=first_no + len(history) - 1))  # next live GRN is 1027
    receipts: dict[tuple[str, str], D] = {}
    for n, h in enumerate(history):
        code, vname, iname = h["site"], h["vendor"], h["item"]
        special = SPECIAL.get((h["po"].po_no, h["k"]))
        qty, rate, approval = h["inst"], h["rate"], None
        if special and special[0] == "short":
            qty = D(special[1])
        if special and special[0] == "overrate":
            rate = D(special[1])
        posted = _dt(h["due"], R.randint(8, 16), R.choice([0, 10, 20, 30, 40, 50]))
        challan_seq[vname] += R.randint(3, 9)
        challan = "6601" if (h["po"].po_no == "PO-PNQ-0418" and h["due"] >= today - timedelta(days=6)
                             and "6601" not in {x.get("challan") for x in history}) else str(challan_seq[vname])
        h["challan"] = challan
        by = supervisors[code][n % 2]
        truck = R.choice(trucks[vname])
        item = items[iname]
        rb_line = {"line_no": 1, "item": iname, "qty": int(qty), "uom": item.uom, "po_no": h["po"].po_no,
                   "po_expected_today": int(h["inst"]), "rate": float(rate), "qty_as_spoken": None,
                   "item_inferred_from_po": False, "challan_qty": int(h["inst"]), "po_open_qty": None}
        g = GRN(grn_no=first_no + n, site_id=sites[code].id, vendor_id=vendors[vname].id, po_id=h["po"].id,
                challan_no=challan, truck_no=truck, status="posted", posted_key=f"{vendors[vname].id}:{challan}",
                session_id="seed", created_by=by, created_by_id=users[by].id,
                next_action="POST_WITH_APPROVAL" if special else "PROCEED",
                readback={"vendor": vname, "challan_no": challan, "truck_no": truck, "lines": [rb_line], **rb_line},
                evaluation={}, value_inr=(qty * rate).quantize(D("0.01")),
                evidence={"seed": True, "confirm_transcript": "haan, karo" if code == "PNQ-B" else "seri, podu",
                          "geo": {"lat": SITES[code]["lat"], "lng": SITES[code]["lng"]}},
                created_at=posted, posted_at=posted)
        db.add(g)
        await db.flush()
        db.add(GRNLine(grn_id=g.id, line_no=1, item_id=item.id, po_line_id=h["pl"].id, schedule_id=h["sc"].id,
                       uom=item.uom, qty_spoken=qty, qty_challan=h["inst"], qty_accepted=qty, rate=rate))
        db.add(InventoryLedger(site_id=g.site_id, item_id=item.id, delta=qty, ref_type="grn", ref_id=g.id,
                               note=f"GRN {g.grn_no}", created_at=posted))
        receipts[(code, iname)] = receipts.get((code, iname), D(0)) + qty
        h["pl"].qty_received = D(h["pl"].qty_received) + qty
        h["sc"].qty_received = qty
        h["sc"].status = "fulfilled"  # one truck closes its instalment; shortfall handled via the approval
        db.add(AuditEvent(site_id=g.site_id, actor=by, action="grn_posted", entity="grn", entity_id=g.id,
                          summary=f"GRN {g.grn_no} · {vname} · challan {challan} · {int(qty)} {item.uom}",
                          details={"grn_no": g.grn_no}, created_at=posted))
        if special:
            kind, _, decision, note = special
            short = h["inst"] - qty
            etype = "SHORTAGE" if kind == "short" else "OVER_RATE"
            msg = (f"{int(short)} {item.uom} short (challan: {int(h['inst'])}, received {int(qty)}), worth ₹{int(short * rate)}."
                   if kind == "short" else f"Challan rate ₹{int(rate)} is above the contract rate.")
            decided = posted + timedelta(hours=R.randint(1, 4), minutes=R.randint(0, 50))
            db.add(ExceptionRecord(grn_id=g.id, line_no=1, type=etype, severity="warn",
                                   details={"type": etype, "message_en": msg, "next_action": "POST_WITH_APPROVAL",
                                            "data": {"short_qty": int(short)} if kind == "short" else {}},
                                   status=decision, created_at=posted))
            approval = Approval(grn_id=g.id, site_id=g.site_id, reasons=[etype], summary=msg,
                                value_at_risk_inr=(short * rate) if kind == "short" else qty * (rate - h["rate"]),
                                requested_by=by, assigned_to=pms[code], status=decision, decided_by=pms[code],
                                decided_by_id=users[pms[code]].id, note=note, requested_at=posted, decided_at=decided)
            db.add(approval)
            g.approval_status, g.payment_hold = decision, decision == "rejected"
            v = vendors[vname]
            v.reliability_score = round(v.reliability_score - (0.08 if decision == "rejected" else 0.04), 2)
            db.add(AuditEvent(site_id=g.site_id, actor=pms[code], action=f"approval_{decision}", entity="grn",
                              entity_id=g.id, summary=f"{pms[code]} {decision} GRN {g.grn_no} ({etype}): {note}",
                              details={"grn_no": g.grn_no}, created_at=decided))

    # ---- stock: opening balance 30 days ago + daily issues so that stock ends at the target today
    for (code, iname), (daily, target) in CONSUMPTION.items():
        item = items[iname]
        issues_total = D(0)
        for d in range(29, 0, -1):
            day = today - timedelta(days=d)
            if day.weekday() == 6:  # Sunday: no work
                continue
            q = D(round(daily * R.uniform(0.7, 1.3)))
            issues_total += q
            db.add(InventoryLedger(site_id=sites[code].id, item_id=item.id, delta=-q, ref_type="issue",
                                   note="issued to site", created_at=_dt(day, 18)))
        opening = D(target) - receipts.get((code, iname), D(0)) + issues_total
        db.add(InventoryLedger(site_id=sites[code].id, item_id=item.id, delta=opening, ref_type="opening",
                               note="opening balance", created_at=_dt(today - timedelta(days=30), 6)))

    # ---- attendance (14 days) and petty cash
    rosters = {"PNQ-B": PUNE_WORKERS, "MAA-C": CHENNAI_WORKERS}
    for code, roster in rosters.items():
        for d in range(14, 0, -1):
            day = today - timedelta(days=d)
            if day.weekday() == 6:
                continue
            absent = R.sample([w[0] for w in roster], R.randint(0, 2))
            base_n = 38 if code == "PNQ-B" else 24
            db.add(Attendance(site_id=sites[code].id, day=day, total=base_n + R.randint(-5, 6),
                              role_counts={"mason" if code == "MAA-C" else "mistri": R.randint(3, 7)}, absent=absent,
                              session_id="seed", created_by=supervisors[code][d % 2], created_at=_dt(day, 9, 15)))
            if R.random() < 0.6:
                cat, amt = R.choice([("tea", 300), ("food", 650), ("transport", 400), ("tools", 850), ("repairs", 1200)])
                db.add(CashLedger(site_id=sites[code].id, amount=-D(amt), category=cat, note="", session_id="seed",
                                  created_by=supervisors[code][d % 2], created_at=_dt(day, 13)))
    # backup approvers for escalation: each site's PM covers the other site
    pms = {u.site_id: u for u in (await db.execute(select(User).where(User.role == "pm"))).scalars()}
    sites["PNQ-B"].backup_approver_id = pms[sites["MAA-C"].id].id if sites["MAA-C"].id in pms else None
    sites["MAA-C"].backup_approver_id = pms[sites["PNQ-B"].id].id if sites["PNQ-B"].id in pms else None
    await db.commit()


async def main(reset: bool, url: str | None) -> None:
    s = get_settings()
    factory = base.init_engine(url or s.database_url)
    if reset:
        await base.drop_all()
    await base.create_all()
    async with factory() as db:
        if (await db.execute(select(func.count(Site.id)))).scalar_one() and not reset:
            print("[seed] already seeded (use --reset)")
            return
        await seed(db)
        from app.domain.models import SCHEMA_VERSION, AppMeta

        db.add(AppMeta(key="schema_version", value=SCHEMA_VERSION))
        await db.commit()
        n = (await db.execute(select(func.count(GRN.id)))).scalar_one()
        mx = (await db.execute(select(func.max(GRN.grn_no)))).scalar_one()
    print(f"[seed] done: 2 sites, {len(USERS)} users, {n} past GRNs (last #{mx}, next #1027), "
          f"30 days of stock movements, 14 days attendance")
    await base.engine().dispose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--url")
    a = ap.parse_args()
    asyncio.run(main(a.reset, a.url))
