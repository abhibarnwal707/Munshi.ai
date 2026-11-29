from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.seed import seed
from app.domain import ledger
from app.domain.ledger import Policy
from app.domain.models import (
    GRN,
    Approval,
    AuditEvent,
    Base,
    ExceptionRecord,
    GRNLine,
    InventoryLedger,
    Item,
    POSchedule,
    User,
    Vendor,
)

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
    args: dict = dict(site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Ambuja", item="cement", qty=380,
                      uom="bag", challan_no="4417",
                      transcript="Ambuja ka truck aaya, 400 bag… nahi nahi, 380 bag. challan 4 4 1 7")
    args.update(kw)
    return await ledger.match_delivery(db, **args)


async def yes(db: AsyncSession, draft: str, session: str = SID, words: str = "haan karo") -> dict:  # type: ignore[type-arg]
    return await ledger.commit_entry(db, draft_id=draft, session_id=session, confirmation_text="haan",
                                     user_transcript=words)


# ---------------------------------------------------------------- seed sanity


async def test_seed_shape(db: AsyncSession) -> None:
    assert (await db.execute(select(func.max(GRN.grn_no)))).scalar_one() == 1026
    assert (await db.execute(select(func.count(User.id)))).scalar_one() == 7
    decided = list((await db.execute(select(Approval).where(Approval.status != "pending"))).scalars())
    assert decided and all(a.decided_by and a.decided_at and a.note for a in decided)
    assert any(a.status == "rejected" for a in decided)
    ctx = await ledger.site_context(db, await pune(db))
    assert {e["vendor"]: e["expected_today"] for e in ctx["expected_today"]}["Ambuja Cement"] == 400
    assert ctx["site"]["pm"] == "Anita Desai"


async def test_stock_from_ledger(db: AsyncSession) -> None:
    opc = (await db.execute(select(Item).where(Item.name == "Cement OPC 53"))).scalar_one()
    st = await ledger.stock_status(db, await pune(db), opc.id)
    assert st and st["stock"] == 420 and st["low"] is True and st["avg_daily_use"] > 50
    assert await ledger.stock_status(db, await pune(db), 999) is None


# ---------------------------------------------------------------- match / draft


async def test_beat1_shortage_draft(db: AsyncSession) -> None:
    r = await beat1(db)
    assert r["next_action"] == "POST_WITH_APPROVAL" and r["draft_id"].startswith("D-")
    rb = r["readback"]
    assert rb["vendor"] == "Ambuja Cement" and rb["item"] == "Cement OPC 53"
    assert rb["qty"] == 380 and rb["po_expected_today"] == 400 and rb["challan_digits"] == "4 4 1 7"
    assert rb["challan_words_hi"] == "chaar chaar ek saat"
    assert r["shortage_value_inr"] == 7700 and r["exceptions"][0]["type"] == "SHORTAGE"


async def test_item_inferred_from_single_po(db: AsyncSession) -> None:
    r = await beat1(db, item=None)
    assert r["readback"]["item"] == "Cement OPC 53" and r["readback"]["item_inferred_from_po"] is True


async def test_multi_line_challan_one_grn(db: AsyncSession) -> None:
    """One Tata truck with two items on one challan -> one GRN with two lines."""
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="Tata",
                                    challan_no="3017", lines=[{"item": "12 mm sariya", "qty": 3, "uom": "ton"},
                                                              {"item": "16 mm sariya", "qty": 2.5, "uom": "ton"}])
    assert r["next_action"] in ("PROCEED", "POST_WITH_APPROVAL"), r
    assert [ln["qty"] for ln in r["readback"]["lines"]] == [3000, 2500]
    c = await yes(db, r["draft_id"])
    assert c["ok"] and c["grn_no"] == 1027
    n = (await db.execute(select(func.count(GRNLine.id)).where(GRNLine.grn_id == c["grn_id"]))).scalar_one()
    assert n == 2


async def test_basket_two_vendors_one_confirmation(db: AsyncSession) -> None:
    r1 = await beat1(db, transcript=None)
    r2 = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="UltraTech",
                                    item="PPC", qty=250, uom="bag", challan_no="6620")
    assert r1["draft_id"] != r2["draft_id"] and len(r2["basket"]) == 2
    c = await yes(db, "all", words="haan dono save karo")
    assert c["ok"] and c["grn_nos"] == [1027, 1028] and c["pending_exceptions"] == ["SHORTAGE"]


async def test_correction_replaces_draft(db: AsyncSession) -> None:
    r1 = await beat1(db, challan_no="4471", transcript=None)
    r2 = await beat1(db, challan_no="4417", transcript="ruko, challan 4 4 1 7 hai")
    assert r2["replaced_draft"] == r1["draft_id"] and len(r2["basket"]) == 1
    assert (await yes(db, r1["draft_id"]))["code"] == "already_discarded"


async def test_second_truck_same_vendor_new_challan_is_normal(db: AsyncSession) -> None:
    assert (await yes(db, (await beat1(db, qty=400, transcript=None))["draft_id"]))["ok"]
    r = await beat1(db, session_id="s2", challan_no="4425", qty=400, transcript=None, truck_no_photo="MH14DT6650")
    assert r["next_action"] == "PROCEED" and r["exceptions"] == []  # today's instalment met -> no stale shortage


async def test_suspected_duplicate_same_truck_new_challan(db: AsyncSession) -> None:
    await yes(db, (await beat1(db, truck_no_photo="MH12AB4321", transcript=None))["draft_id"])
    r = await beat1(db, session_id="s2", challan_no="4999", truck_no_photo="MH 12 AB 4321", transcript=None)
    assert r["next_action"] == "POST_WITH_APPROVAL"
    assert any(e["type"] == "SUSPECTED_DUPLICATE" for e in r["exceptions"])


async def test_duplicate_challan_blocks_with_details(db: AsyncSession) -> None:
    await yes(db, (await beat1(db, transcript=None))["draft_id"])
    again = await beat1(db, session_id="s2", transcript=None)
    assert again["next_action"] == "BLOCK" and again["original_grn"] == "1027" and "draft_id" not in again
    dup = next(e for e in again["exceptions"] if e["type"] == "DUPLICATE_CHALLAN")
    assert dup["data"]["by"] == WHO
    n = (await db.execute(select(func.count(AuditEvent.id)).where(AuditEvent.action == "duplicate_blocked"))).scalar_one()
    assert n == 1


async def test_seeded_duplicate_6601(db: AsyncSession) -> None:
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="UltraTech",
                                    item="PPC", qty=250, uom="bag", challan_no="6601")
    assert r["next_action"] == "BLOCK"


async def test_over_rate_from_challan(db: AsyncSession) -> None:
    challan = {"challan_no": "6620", "truck_no": "MH14QW7788",
               "lines": [{"item": "PPC Cement", "qty": 250, "uom": "bags", "rate": 395}]}
    r = await ledger.match_delivery(db, site_id=await pune(db), session_id=SID, created_by=WHO, vendor="UltraTech",
                                    item="PPC", qty=250, uom="bag", challan_no="6620", challan=challan)
    assert r["next_action"] == "POST_WITH_APPROVAL" and {e["type"] for e in r["exceptions"]} == {"OVER_RATE"}


async def test_photo_and_item_mismatch(db: AsyncSession) -> None:
    challan = {"challan_no": "4471", "lines": [{"item": "OPC 53", "qty": 400, "uom": "bag", "rate": 385}]}
    r = await beat1(db, challan=challan, transcript=None)
    assert r["next_action"] == "CLARIFY" and "challan_no" in r["clarify_fields"] and "draft_id" not in r
    challan = {"challan_no": "4417", "lines": [{"item": "PPC Cement", "qty": 400, "uom": "bag", "rate": 385}]}
    r = await beat1(db, challan=challan, transcript=None)
    assert r["next_action"] == "CLARIFY" and any(e["type"] == "ITEM_MISMATCH" for e in r["exceptions"])


async def test_units_and_ambiguity(db: AsyncSession) -> None:
    p = await pune(db)
    r = await ledger.match_delivery(db, site_id=p, session_id=SID, created_by=WHO, vendor="Tata",
                                    item="12 mm sariya", qty=1.5, uom="ton", challan_no="3017")
    assert r["readback"]["qty"] == 1500 and r["readback"]["qty_as_spoken"] == "1.5 ton"
    r = await ledger.match_delivery(db, site_id=p, session_id=SID, created_by=WHO, vendor="Tata",
                                    item="sariya", qty=2, uom="ton", challan_no="3024")
    assert r["next_action"] == "CLARIFY"
    r = await ledger.match_delivery(db, site_id=p, session_id=SID, created_by=WHO, vendor="Shree Ganesh wale",
                                    item="reti", qty=2, uom="brass", challan_no="8805")
    assert r["readback"]["qty"] == 200 and r["next_action"] == "PROCEED"


async def test_unknown_vendor_and_no_po(db: AsyncSession) -> None:
    p = await pune(db)
    r = await ledger.match_delivery(db, site_id=p, session_id=SID, created_by=WHO, vendor="Sharma Traders",
                                    item="cement", qty=100, uom="bag", challan_no="1111")
    assert r["next_action"] == "CLARIFY" and r["exceptions"][0]["type"] == "UNKNOWN_VENDOR"
    r = await ledger.match_delivery(db, site_id=p, session_id=SID, created_by=WHO, vendor="Balaji",
                                    item="OPC 53", qty=100, uom="bag", challan_no="1300")
    assert r["next_action"] == "ESCALATE"


# ---------------------------------------------------------------- commit guard


async def test_nahi_never_posts(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="nahi, ruko",
                                  user_transcript="nahi ruko")
    assert c["ok"] is False
    assert (await db.execute(select(func.count(GRN.id)).where(GRN.status == "posted",
                                                               GRN.session_id == SID))).scalar_one() == 0


async def test_model_cannot_fake_haan(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="nahi galat hai")
    assert c["code"] == "transcript_not_affirmative"
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript=None)
    assert c["code"] == "no_voice_confirmation"


async def test_conflicting_numbers_and_kar_do(db: AsyncSession) -> None:
    r = await beat1(db, challan_no="268", transcript=None)
    assert (await yes(db, r["draft_id"], words="theek hai, challan 2 6 8 1"))["code"] == "conflicting_challan"
    assert (await yes(db, r["draft_id"], words="हाँ, कर दो।"))["ok"] is True


async def test_commit_posts_ledgers_schedule_approval_audit(db: AsyncSession) -> None:
    r = await beat1(db)
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="haan karo",
                                  user_transcript="Haan, karo.", geo={"lat": 18.52, "lng": 73.85})
    assert c["ok"] and c["grn_no"] == 1027 and c["approval_status"] == "pending" and c["approval_id"]
    assert c["stock"]["stock"] == 800
    g = await db.get(GRN, c["grn_id"])
    assert g and g.evidence["geo"]["lat"] == 18.52 and g.value_inr == Decimal("146300.00")
    ln = (await db.execute(select(GRNLine).where(GRNLine.grn_id == g.id))).scalar_one()
    sc = await db.get(POSchedule, ln.schedule_id)
    assert sc and sc.status == "fulfilled" and Decimal(sc.qty_received) == 380
    ap = await db.get(Approval, c["approval_id"])
    assert ap and ap.assigned_to == "Anita Desai" and ap.reasons == ["SHORTAGE"] and ap.value_at_risk_inr == 7700
    acts = {a.action for a in (await db.execute(select(AuditEvent).where(AuditEvent.entity_id.in_([g.id, ap.id])))).scalars()}
    assert {"grn_posted", "approval_requested"} <= acts
    assert (await yes(db, r["draft_id"]))["code"] == "already_posted"


async def test_tap_and_bad_ids(db: AsyncSession) -> None:
    r = await beat1(db)
    for did, sess, code in ((r["draft_id"], "other", "bad_draft"), ("X-99", SID, "bad_draft"),
                            ("garbage", SID, "bad_draft"), ("all", "empty", "nothing_to_commit")):
        assert (await ledger.commit_entry(db, draft_id=did, session_id=sess, confirmation_text="haan",
                                          user_transcript="haan"))["code"] == code
    assert (await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text=None,
                                      tapped=True))["ok"]


async def test_stale_draft(db: AsyncSession) -> None:
    r = await beat1(db)
    g = await db.get(GRN, int(r["draft_id"][2:]))
    assert g
    g.created_at = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    assert (await yes(db, r["draft_id"]))["code"] == "stale"


# ---------------------------------------------------------------- undo / approvals


async def test_undo_compensates_and_reopens_schedule(db: AsyncSession) -> None:
    c = await yes(db, (await beat1(db))["draft_id"])
    u = await ledger.undo_last(db, site_id=await pune(db), created_by=WHO)
    assert u["ok"] and u["grn_no"] == c["grn_no"] and u["compensating_delta"] == -380
    rows = list((await db.execute(select(InventoryLedger).where(InventoryLedger.ref_id == c["grn_id"],
                                                                InventoryLedger.ref_type.in_(["grn", "grn_reversal"])))).scalars())
    assert sorted(Decimal(r.delta) for r in rows) == [Decimal(-380), Decimal(380)]
    assert all(e.status == "void" for e in (await db.execute(select(ExceptionRecord).where(
        ExceptionRecord.grn_id == c["grn_id"]))).scalars())
    ap = await db.get(Approval, c["approval_id"])
    assert ap and ap.status == "void"
    again = await beat1(db)  # challan and today's instalment released
    assert again["next_action"] == "POST_WITH_APPROVAL" and again["readback"]["po_expected_today"] == 400
    assert (await ledger.undo_last(db, site_id=await pune(db), created_by=WHO))["code"] == "undo_window_passed"


async def test_undo_window_and_nothing(db: AsyncSession) -> None:
    c = await yes(db, (await beat1(db))["draft_id"])
    g = await db.get(GRN, c["grn_id"])
    assert g
    g.posted_at = datetime.now(UTC) - timedelta(seconds=200)
    await db.commit()
    assert (await ledger.undo_last(db, site_id=await pune(db), created_by=WHO,
                                   policy=Policy(undo_window_seconds=120)))["code"] == "undo_window_passed"
    assert (await ledger.undo_last(db, site_id=await pune(db), created_by="Nobody"))["code"] == "nothing_to_undo"


async def test_pm_decisions_are_recorded(db: AsyncSession) -> None:
    c = await yes(db, (await beat1(db))["draft_id"])
    assert (await ledger.check_approval(db, grn_id=c["grn_id"]))["approval_status"] == "pending"
    a = await ledger.decide_approval(db, grn_id=c["grn_id"], decision="approved", by="Anita Desai",
                                     note="Debit note to Ambuja")
    assert a["ok"] and a["payment_hold"] is False
    ap = await db.get(Approval, c["approval_id"])
    assert ap and ap.decided_by == "Anita Desai" and ap.decided_at and ap.note == "Debit note to Ambuja"
    st = await ledger.check_approval(db, grn_id=c["grn_id"])
    assert st["approval_status"] == "approved" and st["decisions"][0]["by"] == "Anita Desai"
    assert (await ledger.decide_approval(db, grn_id=c["grn_id"], decision="rejected", by="x"))["ok"] is False
    with pytest.raises(ValueError):
        await ledger.decide_approval(db, grn_id=c["grn_id"], decision="maybe", by="x")
    assert (await ledger.check_approval(db, grn_id=99999))["ok"] is False
    n = (await db.execute(select(func.count(AuditEvent.id)).where(AuditEvent.action == "approval_approved",
                                                                   AuditEvent.actor == "Anita Desai"))).scalar_one()
    assert n >= 1


async def test_pm_reject_holds_payment_and_lowers_reliability(db: AsyncSession) -> None:
    amb = (await db.execute(select(Vendor).where(Vendor.name == "Ambuja Cement"))).scalar_one()
    before = amb.reliability_score
    c = await yes(db, (await beat1(db))["draft_id"])
    assert (await ledger.decide_approval(db, grn_id=c["grn_id"], decision="rejected", by="Anita Desai"))["payment_hold"]
    await db.refresh(amb)
    assert amb.reliability_score < before


async def test_small_shortage_auto_accepted(db: AsyncSession) -> None:
    r = await beat1(db, qty=396, transcript=None)
    assert r["next_action"] == "PROCEED" and r["auto_accepted"] == ["SHORTAGE"]
    c = await yes(db, r["draft_id"])
    assert c["approval_status"] == "auto_accepted" and c["pending_exceptions"] == [] and c["approval_id"] is None


# ---------------------------------------------------------------- attendance, expense, users, summary


async def test_attendance_and_expense(db: AsyncSession) -> None:
    maa = (await ledger.get_site(db, "MAA-C")).id
    r = await ledger.prepare_attendance(db, site_id=maa, session_id=SID, created_by="Senthil Kumar", total=23,
                                        role_counts={"Mason": 4}, absent_names=["Murugan"])
    assert r["next_action"] == "PROCEED" and r["readback"]["absent"] == ["Murugan"]
    c = await ledger.commit_entry(db, draft_id=r["draft_id"], session_id=SID, confirmation_text="seri podu",
                                  user_transcript="Seri, podu.")
    assert c["ok"] and c["kind"] == "attendance" and c["total"] == 23
    assert (await ledger.today_summary(db, maa))["attendance"]["total"] == 23
    bad = await ledger.prepare_attendance(db, site_id=maa, session_id=SID, created_by="x", total=20,
                                          absent_names=["Zzyzx Qwerty"])
    assert bad["next_action"] == "CLARIFY"
    p = await pune(db)
    assert (await ledger.prepare_expense(db, site_id=p, session_id=SID, created_by=WHO, amount=0,
                                         category="x"))["next_action"] == "CLARIFY"
    e = await ledger.prepare_expense(db, site_id=p, session_id=SID, created_by=WHO, amount=450, category="tea")
    assert (await yes(db, e["draft_id"]))["amount"] == 450
    assert (await ledger.today_summary(db, p))["petty_cash_spent"] == 450


async def test_users_created_once(db: AsyncSession) -> None:
    u1 = await ledger.get_or_create_user(db, "  Asha  Patil ", "supervisor", await pune(db))
    u2 = await ledger.get_or_create_user(db, "asha patil", "supervisor", await pune(db))
    assert u1.id == u2.id and u1.name == "Asha Patil"
    assert (await ledger.get_or_create_user(db, "Ramesh Kulkarni", "supervisor", 1)).phone


async def test_discard_and_summary(db: AsyncSession) -> None:
    p = await pune(db)
    await beat1(db)
    assert await ledger.discard_draft(db, session_id=SID) == 1
    await yes(db, (await beat1(db, transcript=None))["draft_id"])
    s = await ledger.today_summary(db, p)
    assert s["deliveries"][0]["grn_no"] == 1027 and s["exceptions_pending"] == 1 and s["value_received_inr"] == 146300
