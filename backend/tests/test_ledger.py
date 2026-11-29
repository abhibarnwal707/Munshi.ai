from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.seed import seed
from app.domain import ledger
from app.domain.ledger import Policy
from app.domain.models import Base, Delivery, ExceptionRecord, InventoryLedger, POLine, Vendor

SID = "sess-1"
WHO = "Ramesh Kulkarni"


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    f = async_sessionmaker(eng, expire_on_commit=False)
    async with f() as s:
        await seed(s)
        yield s
    await eng.dispose()


async def pune(db: AsyncSession) -> int:
    return (await ledger.get_site(db, "PNQ-B")).id


async def beat1(db: AsyncSession, **kw: object) -> dict:  # type: ignore[type-arg]
    args = dict(site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Ambuja", item="cement", qty=380,
                uom="bag", challan_no="4417", transcript="Ambuja ka truck aaya, 400 bag… nahi nahi, 380 bag. challan 4 4 1 7")
    args.update(kw)
    return await ledger.match_delivery(db, **args)  # type: ignore[arg-type]


async def test_beat1_shortage_draft(db: AsyncSession) -> None:
    r = await beat1(db)
    assert r["next_action"] == "POST_WITH_APPROVAL"
    assert r["draft_id"].startswith("D-")
    rb = r["readback"]
    assert rb["vendor"] == "Ambuja Cement" and rb["item"] == "Cement OPC 53"  # "cement" resolved via Ambuja's PO
    assert rb["qty"] == 380 and rb["po_expected_today"] == 400 and rb["challan_digits"] == "4 4 1 7"
    assert rb["challan_words_hi"] == "chaar chaar ek saat"
    assert r["shortage_qty"] == 20 and r["shortage_value_inr"] == 7700
    assert r["exceptions"][0]["type"] == "SHORTAGE"


async def test_item_inferred_from_single_po(db: AsyncSession) -> None:
    r = await beat1(db, item=None)
    assert r["readback"]["item"] == "Cement OPC 53" and r["readback"]["item_inferred_from_po"] is True


async def test_nahi_never_posts(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="nahi, ruko",
                                  user_transcript="nahi ruko")
    assert c["ok"] is False and c["code"] == "not_affirmative"
    assert (await db.execute(select(func.count(Delivery.id)).where(Delivery.status == "posted",
                                                                    Delivery.session_id == SID))).scalar_one() == 0


async def test_model_cannot_fake_haan(db: AsyncSession) -> None:
    """Improvement A: model passes 'haan' but the user's transcript says no -> rejected."""
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="nahi galat hai")
    assert c["ok"] is False and c["code"] == "transcript_not_affirmative"
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript=None)
    assert c["ok"] is False and c["code"] == "no_voice_confirmation"


async def test_commit_posts_grn_1027_and_ledgers(db: AsyncSession) -> None:
    r = await beat1(db)
    pl_before = (await db.execute(select(POLine).where(POLine.id == (await db.get(Delivery, int(r["draft_id"][2:]))).po_line_id))).scalar_one().qty_received  # type: ignore[union-attr]
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan karo",
                                  user_transcript="Haan, karo.", geo={"lat": 18.52, "lng": 73.85})
    assert c["ok"] and c["grn_no"] == 1027 and c["approval_status"] == "pending"
    assert c["pending_exceptions"] == ["SHORTAGE"]
    assert c["stock"]["low"] is True and c["stock"]["stock"] == 420  # 40 + 380 -> 3.8 days at 110/day
    d = await db.get(Delivery, c["delivery_id"])
    assert d and d.evidence["geo"]["lat"] == 18.52 and d.evidence["confirm_transcript"] == "Haan, karo."
    pl = await db.get(POLine, d.po_line_id)  # type: ignore[arg-type]
    assert pl and Decimal(pl.qty_received) == Decimal(pl_before) + 380
    amb = (await db.execute(select(Vendor).where(Vendor.name == "Ambuja Cement"))).scalar_one()
    assert amb.reliability_score == pytest.approx(0.81)
    # double commit is refused
    c2 = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                   user_transcript="haan")
    assert c2["ok"] is False and c2["code"] == "already_posted"


async def test_tap_confirm(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text=None, tapped=True)
    assert c["ok"]


async def test_other_session_cannot_commit(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id="other", confirmation_text="haan",
                                  user_transcript="haan")
    assert c["ok"] is False and c["code"] == "bad_draft"
    c = await ledger.commit_entry(db, draft_id="X-99", session_id=SID, confirmation_text="haan", user_transcript="haan")
    assert c["code"] == "bad_draft"
    c = await ledger.commit_entry(db, draft_id="garbage", session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert c["code"] == "bad_draft"


async def test_stale_draft(db: AsyncSession) -> None:
    r = await beat1(db)
    d = await db.get(Delivery, int(r["draft_id"][2:]))
    assert d
    d.created_at = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert c["code"] == "stale"


async def test_new_match_discards_old_draft(db: AsyncSession) -> None:
    r1 = await beat1(db, challan_no="4471", transcript=None)
    r2 = await beat1(db, challan_no="4417", transcript="ruko, challan 4 4 1 7 hai")
    assert r1["draft_id"] != r2["draft_id"]
    c = await ledger.commit_entry(db, draft_id=r1["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert c["code"] == "already_discarded"


async def test_duplicate_blocks_after_post(db: AsyncSession) -> None:
    r = await beat1(db)
    await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                              user_transcript="haan")
    again = await beat1(db, session_id="sess-2")
    assert again["next_action"] == "BLOCK" and again["original_grn"] == "1027" and "draft_id" not in again


async def test_seeded_duplicate_6601(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="UltraTech",
                                    item="PPC", qty=250, uom="bag", challan_no="6601")
    assert r["next_action"] == "BLOCK" and r["original_grn"] == "1024"


async def test_over_rate_from_challan(db: AsyncSession) -> None:
    challan = {"vendor_name": "UltraTech Cement", "challan_no": "6620", "truck_no": "MH12QW7788",
               "lines": [{"item": "PPC Cement", "qty": 250, "uom": "bags", "rate": 395}], "confidence": 0.93}
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="UltraTech",
                                    item="PPC", qty=250, uom="bag", challan_no="6620", challan=challan,
                                    truck_no_photo="MH 12 QW 7788")
    assert r["next_action"] == "POST_WITH_APPROVAL"
    assert {e["type"] for e in r["exceptions"]} == {"OVER_RATE"}


async def test_photo_disagrees_clarifies(db: AsyncSession) -> None:
    challan = {"challan_no": "4471", "lines": [{"item": "OPC 53", "qty": 400, "uom": "bag", "rate": 385}]}
    r = await beat1(db, challan=challan, transcript=None)
    assert r["next_action"] == "CLARIFY" and "challan_no" in r["clarify_fields"] and "draft_id" not in r


async def test_units_ton_to_kg(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Tata",
                                    item="12 mm sariya", qty=1.5, uom="ton", challan_no="3017")
    assert r["readback"]["qty"] == 1500 and r["readback"]["uom"] == "kg" and r["next_action"] == "PROCEED"
    assert r["readback"]["qty_as_spoken"] == "1.5 ton"


async def test_ambiguous_sariya_clarifies(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Tata",
                                    item="sariya", qty=2, uom="ton", challan_no="3024")
    assert r["next_action"] == "CLARIFY"


async def test_brass_sand(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO,
                                    vendor="Shree Ganesh wale", item="reti", qty=2, uom="brass", challan_no="8805")
    assert r["readback"]["qty"] == 200 and r["next_action"] == "PROCEED"


async def test_unknown_vendor(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO,
                                    vendor="Sharma Traders", item="cement", qty=100, uom="bag", challan_no="1111")
    assert r["next_action"] == "CLARIFY" and r["exceptions"][0]["type"] == "UNKNOWN_VENDOR"


async def test_no_po_escalates(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Balaji",
                                    item="OPC 53", qty=100, uom="bag", challan_no="1300")
    assert r["next_action"] == "ESCALATE"


async def test_undo_within_window_and_compensating_rows(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    u = await ledger.undo_last(db, site_id=await pune(db), created_by=WHO)
    assert u["ok"] and u["status"] == "reversed" and u["grn_no"] == c["grn_no"] and u["compensating_delta"] == -380
    rows = list((await db.execute(select(InventoryLedger).where(InventoryLedger.ref_id == c["delivery_id"],
                                                                InventoryLedger.ref_type.in_(["grn", "grn_reversal"]))
                                  )).scalars())
    assert sorted(Decimal(r.delta) for r in rows) == [Decimal(-380), Decimal(380)]  # append-only, net zero
    ex = list((await db.execute(select(ExceptionRecord).where(ExceptionRecord.delivery_id == c["delivery_id"]))).scalars())
    assert all(e.status == "void" for e in ex)
    # challan can be re-entered after undo (posted_key released)
    again = await beat1(db)
    assert again["next_action"] == "POST_WITH_APPROVAL"
    # second undo: nothing left in window for this supervisor? The seeded GRNs are old -> refused
    u2 = await ledger.undo_last(db, site_id=await pune(db), created_by=WHO)
    assert u2["ok"] is False and u2["code"] == "undo_window_passed"


async def test_undo_window_expired(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    d = await db.get(Delivery, c["delivery_id"])
    assert d
    d.posted_at = datetime.now(UTC) - timedelta(seconds=200)
    await db.commit()
    u = await ledger.undo_last(db, site_id=await pune(db), created_by=WHO, policy=Policy(undo_window_seconds=120))
    assert u["ok"] is False and u["code"] == "undo_window_passed"


async def test_nothing_to_undo(db: AsyncSession) -> None:
    u = await ledger.undo_last(db, site_id=await pune(db), created_by="Nobody")
    assert u["code"] == "nothing_to_undo"


async def test_pm_approve_and_reject(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    st = await ledger.check_approval(db, delivery_id=c["delivery_id"])
    assert st["approval_status"] == "pending"
    a = await ledger.decide_approval(db, delivery_id=c["delivery_id"], decision="approved", by="Anita Desai",
                                     note="Debit note to Ambuja")
    assert a["ok"] and a["payment_hold"] is False
    st = await ledger.check_approval(db, delivery_id=c["delivery_id"])
    assert st["approval_status"] == "approved" and st["decisions"][0]["by"] == "Anita Desai"
    again = await ledger.decide_approval(db, delivery_id=c["delivery_id"], decision="rejected", by="x")
    assert again["ok"] is False
    with pytest.raises(ValueError):
        await ledger.decide_approval(db, delivery_id=c["delivery_id"], decision="maybe", by="x")
    assert (await ledger.check_approval(db, delivery_id=99999))["ok"] is False


async def test_pm_reject_holds_payment(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    a = await ledger.decide_approval(db, delivery_id=c["delivery_id"], decision="rejected", by="Anita Desai")
    assert a["payment_hold"] is True


async def test_small_shortage_auto_accepted(db: AsyncSession) -> None:
    r = await beat1(db, qty=396, transcript=None)
    assert r["next_action"] == "PROCEED" and r["auto_accepted"] == ["SHORTAGE"]
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert c["approval_status"] == "auto_accepted" and c["pending_exceptions"] == []


async def test_attendance_tamil(db: AsyncSession) -> None:
    maa = (await ledger.get_site(db, "MAA-C")).id
    r = await ledger.prepare_attendance(db, site_id=maa, session_id=SID, created_by="Senthil Kumar", total=23,
                                        role_counts={"Mason": 4}, absent_names=["Murugan"])
    assert r["next_action"] == "PROCEED" and r["readback"]["absent"] == ["Murugan"]
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="seri podu",
                                  user_transcript="Seri, podu.")
    assert c["ok"] and c["kind"] == "attendance" and c["total"] == 23
    s = await ledger.today_summary(db, maa)
    assert s["attendance"]["total"] == 23 and s["attendance"]["role_counts"] == {"mason": 4}


async def test_attendance_unknown_name(db: AsyncSession) -> None:
    maa = (await ledger.get_site(db, "MAA-C")).id
    r = await ledger.prepare_attendance(db, site_id=maa, session_id=SID, created_by="x", total=20,
                                        absent_names=["Zzyzx Qwerty"])
    assert r["next_action"] == "CLARIFY" and r["unknown_names"] == ["Zzyzx Qwerty"]


async def test_expense(db: AsyncSession) -> None:
    p = await pune(db)
    assert (await ledger.prepare_expense(db, site_id=p, session_id=SID, created_by=WHO, amount=0,
                                         category="x"))["next_action"] == "CLARIFY"
    r = await ledger.prepare_expense(db, site_id=p, session_id=SID, created_by=WHO, amount=450,
                                     category="refreshment", note="chai-paani")
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert c["ok"] and c["amount"] == 450
    s = await ledger.today_summary(db, p)
    assert s["petty_cash_spent"] == 450


async def test_discard_and_context_and_summary(db: AsyncSession) -> None:
    p = await pune(db)
    await beat1(db)
    assert await ledger.discard_draft(db, session_id=SID) == 1
    ctx = await ledger.site_context(db, p)
    assert ctx["site"]["name"].startswith("Sunrise Residency")
    assert {e["vendor"] for e in ctx["expected_today"]} == {"Ambuja Cement", "UltraTech Cement"}
    assert len(ctx["workers"]) == 13
    r = await beat1(db, transcript=None)
    await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                              user_transcript="haan")
    s = await ledger.today_summary(db, p)
    assert s["deliveries"][0]["grn_no"] == 1027 and s["exceptions_pending"] == 1
    assert await ledger.stock_status(db, p, 999) is None


async def test_challan_item_mismatch_ppc_vs_opc(db: AsyncSession) -> None:
    challan = {"challan_no": "4417", "lines": [{"item": "PPC Cement", "qty": 400, "uom": "bag", "rate": 385}]}
    r = await beat1(db, challan=challan, transcript=None)
    assert r["next_action"] == "CLARIFY" and any(e["type"] == "ITEM_MISMATCH" for e in r["exceptions"])


async def test_yes_with_conflicting_challan_is_refused(db: AsyncSession) -> None:
    r = await beat1(db, challan_no="268", transcript=None)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="theek hai",
                                  user_transcript="theek hai, challan 2 6 8 1")
    assert c["ok"] is False and c["code"] == "conflicting_challan"
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan 380 bag hai")
    assert c["ok"] is True


async def test_kar_do_is_not_a_number(db: AsyncSession) -> None:
    r = await beat1(db, transcript=None)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan kar do",
                                  user_transcript="हाँ, कर दो।")
    assert c["ok"] is True, c
