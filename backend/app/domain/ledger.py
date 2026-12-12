"""Transaction layer v2: match -> draft GRN(s) -> read-back -> guarded commit -> posted; undo; PM approvals.

    match_delivery ─▶ draft GRN (header + lines) in the session BASKET
        · same vendor and (same challan or same items) as an open draft => it is a CORRECTION: replace that draft
        · otherwise it is ANOTHER delivery: add to the basket (several trucks / vendors in one breath)
    commit_entry("D-12" | "D-12,D-13" | "all") ─▶ affirmative user words + no conflicting numbers ─▶ posted
    posted ──(undo_last within the window, same supervisor)──▶ reversed (+ compensating ledger rows)
    posted + approval-type exceptions ─▶ approvals row (pending, assigned to the site PM) ─▶ approved | rejected

Every public function returns a JSON-friendly dict (tools hand it straight to the model and the UI).
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import clock, matching
from app.domain.models import (
    GRN,
    Approval,
    Attendance,
    AuditEvent,
    CashLedger,
    Counter,
    Draft,
    ExceptionRecord,
    GRNLine,
    InventoryLedger,
    Item,
    Photo,
    POLine,
    POSchedule,
    PurchaseOrder,
    RateContract,
    Site,
    User,
    Vendor,
    Worker,
)
from app.domain.numbers import (
    digits_readback,
    digits_spaced,
    final_digits,
    mentions_multiple_entries,
    quantity_with_confidence,
)
from app.domain.rules import (
    ChallanView,
    ExceptionType,
    NextAction,
    POLineView,
    RuleInput,
    evaluate_grn,
    is_affirmative,
)
from app.domain.units import UnitError, canonical_uom, to_base

FIRST_GRN_NO = 1027
_UNSET: Any = object()


class CommitRejected(Exception):
    def __init__(self, code: str, en: str, hi: str, ta: str, **data: Any) -> None:
        super().__init__(en)
        self.code, self.en, self.hi, self.ta, self.data = code, en, hi, ta, data

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message_en": self.en, "message_hi": self.hi, "message_ta": self.ta,
                **self.data}


async def next_number(db: AsyncSession, name: str = "grn", floor: int = 0) -> int:
    """Atomically take the next number. The counter row stays locked until this transaction ends, so two
    supervisors committing at once get consecutive numbers instead of a unique-constraint error."""
    from sqlalchemy import update

    r = await db.execute(update(Counter).where(Counter.name == name).values(value=Counter.value + 1)
                         .returning(Counter.value))
    v = r.scalar_one_or_none()
    if v is not None:
        return int(v)
    # first use (or a database created before counters existed): start after the highest number in use
    top = int((await db.execute(select(func.max(GRN.grn_no)))).scalar_one() or 0)
    start = max(top + 1, floor)
    try:
        async with db.begin_nested():
            db.add(Counter(name=name, value=start))
    except IntegrityError:  # another transaction created it first
        return await next_number(db, name, floor)
    return start


async def _duplicate_of(db: AsyncSession, posted_key: str) -> CommitRejected:
    orig = (await db.execute(select(GRN).where(GRN.posted_key == posted_key))).scalar_one_or_none()
    no = orig.grn_no if orig else None
    return CommitRejected(
        ExceptionType.DUPLICATE_CHALLAN.value,
        f"This challan was already posted as GRN {no}." if no else "This challan was just posted.",
        f"Ye challan GRN {no} mein pehle hi post ho chuka hai." if no else "Ye challan abhi post ho chuka hai.",
        f"Indha challan GRN {no}-la munnaadiye post aachu." if no else "Indha challan ippo thaan post aachu.",
        next_action=NextAction.BLOCK.name, original_grn_no=no)


@dataclass(frozen=True)
class Policy:
    undo_window_seconds: int = 120
    draft_stale_seconds: int = 300
    shortage_auto_accept_inr: Decimal = Decimal(2000)
    require_voice_transcript: bool = True


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _n(v: Decimal | float | int | None) -> int | float | None:
    if v is None:
        return None
    v = Decimal(str(v))
    return int(v) if v == v.to_integral_value() else float(v)


def _ents(rows: list[Vendor] | list[Item] | list[Worker]) -> list[matching.Entity]:
    return [matching.Entity(r.id, r.name, tuple(r.aliases or ())) for r in rows]


def _bad_draft() -> CommitRejected:
    return CommitRejected("bad_draft", "Unknown draft.", "Ye entry nahi mili.", "Indha entry illa.")


# --------------------------------------------------------------------------- lookups, users, audit


async def get_site(db: AsyncSession, code_or_id: str | int) -> Site:
    q = select(Site).where(Site.id == code_or_id) if isinstance(code_or_id, int) else \
        select(Site).where(Site.code == code_or_id)
    return (await db.execute(q)).scalar_one()


async def get_or_create_user(db: AsyncSession, name: str, role: str, site_id: int | None,
                             language: str = "hi") -> User:
    name = " ".join(name.split()).strip()[:64] or "Supervisor"
    u = (await db.execute(select(User).where(func.lower(User.name) == name.lower(), User.role == role))
         ).scalars().first()
    if u is None:
        u = User(name=name, role=role, site_id=site_id, language=language)
        db.add(u)
        await db.flush()
        await audit(db, site_id, name, "user_created", "user", u.id, f"New {role} {name}")
    return u


async def site_pm(db: AsyncSession, site_id: int) -> str:
    u = (await db.execute(select(User).where(User.site_id == site_id, User.role == "pm", User.active.is_(True))
                          .order_by(User.id))).scalars().first()
    return u.name if u else "Project Manager"


async def audit(db: AsyncSession, site_id: int | None, actor: str, action: str, entity: str, entity_id: int | None,
                summary: str, **details: Any) -> None:
    db.add(AuditEvent(site_id=site_id, actor=actor, action=action, entity=entity, entity_id=entity_id,
                      summary=summary, details=details))


async def _open_po_lines(db: AsyncSession, site_id: int, vendor_id: int | None = None
                         ) -> list[tuple[POLine, PurchaseOrder]]:
    q = (select(POLine, PurchaseOrder).join(PurchaseOrder, POLine.po_id == PurchaseOrder.id)
         .where(PurchaseOrder.site_id == site_id, PurchaseOrder.status == "open",
                POLine.qty_received < POLine.qty_ordered))
    if vendor_id is not None:
        q = q.where(PurchaseOrder.vendor_id == vendor_id)
    return [(r[0], r[1]) for r in (await db.execute(q.order_by(PurchaseOrder.created_at))).all()]


async def site_today(db: AsyncSession, site_id: int) -> date:
    """Today's date at the site (its own time zone), never the server's UTC date."""
    site = await db.get(Site, site_id)
    return clock.today_in(site.timezone if site else None)


async def due_schedule(db: AsyncSession, po_line_id: int, day: date | None = None) -> POSchedule | None:
    """Earliest instalment due on or before `day` that is not yet fulfilled (what this truck should bring)."""
    if day is None:
        pl = await db.get(POLine, po_line_id)
        po = await db.get(PurchaseOrder, pl.po_id) if pl else None
        day = await site_today(db, po.site_id) if po else clock.today_in()
    return (await db.execute(select(POSchedule).where(POSchedule.po_line_id == po_line_id,
                                                      POSchedule.status != "fulfilled", POSchedule.due_date <= day)
                             .order_by(POSchedule.due_date, POSchedule.id))).scalars().first()


async def stock_status(db: AsyncSession, site_id: int, item_id: int) -> dict[str, Any] | None:
    """Stock from the append-only ledger (opening + receipts - issues); daily use = issues over the last 14 days."""
    has_rows = (await db.execute(select(func.count(InventoryLedger.id)).where(
        InventoryLedger.site_id == site_id, InventoryLedger.item_id == item_id))).scalar_one()
    if not has_rows:
        return None
    stock = Decimal((await db.execute(select(func.coalesce(func.sum(InventoryLedger.delta), 0)).where(
        InventoryLedger.site_id == site_id, InventoryLedger.item_id == item_id))).scalar_one())
    since = _now() - timedelta(days=14)
    issued = (await db.execute(select(func.coalesce(func.sum(InventoryLedger.delta), 0)).where(
        InventoryLedger.site_id == site_id, InventoryLedger.item_id == item_id, InventoryLedger.ref_type == "issue",
        InventoryLedger.created_at >= since))).scalar_one()
    avg = -Decimal(issued) / 14
    days = (stock / avg) if avg > 0 else None
    return {"stock": _n(stock.quantize(Decimal("0.001"))), "avg_daily_use": _n(avg.quantize(Decimal("0.1"))),
            "days_left": round(float(days), 1) if days is not None else None, "low": days is not None and days < 4}


# --------------------------------------------------------------------------- match -> draft GRN


def _item_compatible(text: str | None, item_id: int, items: list[matching.Entity]) -> bool | None:
    """Does the challan's item text fit the spoken item? Ties ("PPC Cement" ~ OPC/PPC via 'cement') count as yes."""
    m = matching.match(text, items)
    if not m.candidates or m.candidates[0].score < matching.MATCH_THRESHOLD:
        return None
    top = m.candidates[0].score
    near = {c.id for c in m.candidates if c.score >= top - matching.AMBIGUITY_MARGIN}
    return item_id in near


def _challan_view(challan: dict[str, Any] | None, item: Item | None, items: list[matching.Entity]) -> ChallanView | None:
    """The vision JSON's line for this item, converted to the item's base uom."""
    if not challan:
        return None
    lines = challan.get("lines") or []
    line: dict[str, Any] | None = None
    if item is not None:
        line = next((ln for ln in lines if _item_compatible(ln.get("item"), item.id, items) is True), None)
    if line is None and len(lines) == 1:
        line = lines[0]
    qty = rate = None
    same: bool | None = None
    if line and item is not None:
        with contextlib.suppress(UnitError, ArithmeticError):
            if line.get("qty") is not None:
                qty = to_base(Decimal(str(line["qty"])), line.get("uom"), item.uom, category=item.category)
        if line.get("rate") is not None:
            rate = Decimal(str(line["rate"]))
            if line.get("uom") and canonical_uom(line.get("uom")) not in (None, item.uom):
                with contextlib.suppress(UnitError, ArithmeticError):
                    rate = rate / to_base(Decimal(1), line.get("uom"), item.uom, category=item.category)
        same = _item_compatible(line.get("item"), item.id, items)
    return ChallanView(challan_no=(str(challan.get("challan_no")) if challan.get("challan_no") else None),
                       qty=qty, item_same_as_spoken=same, item_text=(line or {}).get("item"), rate=rate,
                       truck_no=challan.get("truck_no"), confidence=challan.get("confidence"))


async def _photo_reused(db: AsyncSession, site_id: int, photo_id: str | None) -> dict[str, Any] | None:
    """Is this photo byte-identical to one that is the evidence of an earlier posted GRN at this site?"""
    if not photo_id:
        return None
    meta = await db.get(Photo, photo_id)
    if meta is None:
        return None
    same = select(Photo.id).where(Photo.sha256 == meta.sha256, Photo.site_id == site_id, Photo.id != photo_id)
    g = (await db.execute(select(GRN).where(GRN.photo_id.in_(same), GRN.status == "posted")
                          .order_by(GRN.posted_at.desc()))).scalars().first()
    return {"grn_no": g.grn_no, "challan_no": g.challan_no, "photo_id": g.photo_id} if g else None


async def _suspected_duplicate(db: AsyncSession, site_id: int, vendor_id: int, item_id: int, qty: Decimal,
                               truck: str | None, challan_no: str) -> dict[str, Any] | None:
    """Same vendor + item + quantity (+ same truck if known) within 24 h (3 h if no truck) under a NEW challan."""
    since = _now() - timedelta(hours=24 if truck else 3)
    rows = (await db.execute(
        select(GRN, GRNLine).join(GRNLine, GRNLine.grn_id == GRN.id)
        .where(GRN.site_id == site_id, GRN.vendor_id == vendor_id, GRN.status == "posted", GRN.posted_at >= since,
               GRNLine.item_id == item_id, GRN.challan_no != challan_no)
        .order_by(GRN.posted_at.desc()))).all()
    plate = matching.normalise_plate(truck) if truck else ""
    for g, ln in rows:
        if Decimal(ln.qty_accepted) != qty:
            continue
        if plate and matching.normalise_plate(g.truck_no) != plate:
            continue
        age = (_now() - (_aware(g.posted_at) or _now())).total_seconds() / 3600
        return {"grn_no": g.grn_no, "challan_no": g.challan_no, "truck_no": g.truck_no or "—", "qty": _n(qty),
                "hours_ago": round(age, 1)}
    return None


async def match_delivery(
    db: AsyncSession, *, site_id: int, session_id: str, created_by: str, vendor: str | None,
    challan_no: str | None, lines: list[dict[str, Any]] | None = None,
    item: str | None = None, qty: float | Decimal | None = None, uom: str | None = None,
    transcript: str | None = None, model_confidence: float | None = None, challan: dict[str, Any] | None = None,
    truck_no_photo: str | None = None, photo_id: str | None = None, qty_confirmed: bool = False,
    challan_confirmed: bool = False, created_by_id: int | None = None, policy: Policy = Policy(),
    newest_was_read_back: bool = True,
) -> dict[str, Any]:
    """Verify one delivery (one vendor + one challan, one or more item lines) and create/replace its draft GRN.
    newest_was_read_back: the session's newest draft has already been read back to the user, so a call with the same
    vendor + items but another challan is a CORRECTION of it ("ruko, challan 4417 hai"). False when the model calls
    match_delivery several times in a row for one sentence (two trucks of the same vendor): both drafts are kept."""
    if not lines:
        lines = [{"item": item, "qty": qty, "uom": uom}]
    vendors = list((await db.execute(select(Vendor))).scalars())
    items = list((await db.execute(select(Item))).scalars())
    v_ents, i_ents = _ents(vendors), _ents(items)
    vm = matching.match(vendor, v_ents)
    v_row = next((v for v in vendors if vm.best and v.id == vm.best.id), None) if vm.matched else None
    challan_no = "".join(ch for ch in (challan_no or "") if ch.isalnum()) or None
    open_lines = await _open_po_lines(db, site_id, v_row.id) if v_row else []
    po_items = {pl.item_id for pl, _ in open_lines}
    truck = (challan or {}).get("truck_no") or truck_no_photo

    dup_info = None
    if v_row and challan_no:
        d = (await db.execute(select(GRN).where(GRN.posted_key == f"{v_row.id}:{challan_no}"))).scalar_one_or_none()
        if d:
            dup_info = {"grn_no": d.grn_no, "date": (_aware(d.posted_at) or _now()).strftime("%d %b %H:%M"),
                        "by": d.created_by}

    single = len(lines) == 1 and not (transcript and mentions_multiple_entries(transcript))
    built: list[dict[str, Any]] = []
    inputs: list[RuleInput] = []
    photo_reuse: Any = _UNSET  # computed once per delivery (header-level)
    for ln in lines:
        im = matching.match(ln.get("item"), i_ents)
        inferred = False
        if v_row and not im.matched:  # resolve "cement" / infer the item from this vendor's open POs
            cand = {c.id for c in im.candidates if c.score >= matching.MATCH_THRESHOLD - 10} if ln.get("item") \
                else po_items
            hits = po_items & cand
            if len(hits) == 1:
                iid = hits.pop()
                it0 = next(i for i in items if i.id == iid)
                im = matching.MatchOutcome(matching.Candidate(it0.id, it0.name, 100.0),
                                           (matching.Candidate(it0.id, it0.name, 100.0),), False)
                inferred = not (ln.get("item") or "").strip()
        i_row = next((i for i in items if im.best and i.id == im.best.id), None) if im.matched else None
        q_raw = Decimal(str(ln["qty"])) if ln.get("qty") not in (None, "") else None
        q_base, unit_error = q_raw, None
        if q_raw is not None and i_row is not None:
            try:
                q_base = to_base(q_raw, ln.get("uom"), i_row.uom, category=i_row.category)
            except UnitError as e:
                unit_error = str(e)
        cview = _challan_view(challan, i_row, i_ents)
        po_view, pl_row, po_no, sched, max_rate = None, None, None, None, None
        if v_row and i_row:
            cands = [(pl, po) for pl, po in open_lines if pl.item_id == i_row.id]
            if cands:
                pl_row, po = cands[0]
                po_no = po.po_no
                sched = await due_schedule(db, pl_row.id)
                remaining = (Decimal(sched.qty) - Decimal(sched.qty_received)) if sched else None
                po_view = POLineView(po.po_no, pl_row.id, Decimal(pl_row.qty_ordered), Decimal(pl_row.qty_received),
                                     Decimal(pl_row.rate), Decimal(pl_row.tolerance_pct), remaining)
            rc = (await db.execute(select(RateContract).where(RateContract.vendor_id == v_row.id,
                                                              RateContract.item_id == i_row.id))).scalars().first()
            max_rate = Decimal(rc.max_rate) if rc else None
        suspect = None
        if photo_reuse is _UNSET:
            photo_reuse = await _photo_reused(db, site_id, photo_id)
        if v_row and i_row and q_base is not None and challan_no and not dup_info:
            suspect = await _suspected_duplicate(db, site_id, v_row.id, i_row.id, q_base, truck, challan_no)
        inputs.append(RuleInput(
            vendor=vm, item=im, qty=q_base, uom=i_row.uom if i_row else (ln.get("uom") or ""), challan_no=challan_no,
            qty_spoken_raw=q_raw, unit_error=unit_error, model_confidence=model_confidence,
            transcript=transcript if single else None, challan=cview, truck_no_photo=truck_no_photo,
            po_line=po_view, max_rate=max_rate, duplicate_of_grn=str(dup_info["grn_no"]) if dup_info else None,
            duplicate_info=dup_info, suspected_duplicate_of=suspect, qty_confirmed=qty_confirmed,
            photo_reused_from=photo_reuse,
            challan_confirmed=challan_confirmed, shortage_auto_accept_inr=policy.shortage_auto_accept_inr))
        built.append({"item_row": i_row, "pl_row": pl_row, "sched": sched, "q_raw": q_raw, "q_base": q_base,
                      "uom_spoken": ln.get("uom"), "cview": cview, "po_no": po_no, "po_view": po_view,
                      "inferred": inferred, "rate": (cview.rate if cview and cview.rate else
                                                     (po_view.rate if po_view else None))})

    ev = evaluate_grn(inputs)
    rb_lines = []
    for i, b in enumerate(built, start=1):
        it, pv = b["item_row"], b["po_view"]
        rb_lines.append({
            "line_no": i, "item": it.name if it else None, "item_inferred_from_po": b["inferred"],
            "qty": _n(b["q_base"]), "uom": it.uom if it else b["uom_spoken"],
            "qty_as_spoken": (f"{_n(b['q_raw'])} {b['uom_spoken']}" if b["q_raw"] is not None and b["uom_spoken"]
                              and it and canonical_uom(b["uom_spoken"]) != it.uom else None),
            "po_no": b["po_no"], "po_open_qty": _n(pv.open_qty) if pv else None,
            "po_expected_today": _n(pv.scheduled_qty) if pv else None,
            "challan_qty": _n(b["cview"].qty) if b["cview"] else None,
            "rate": _n(b["rate"]),
        })
    first = rb_lines[0]
    readback: dict[str, Any] = {
        "vendor": v_row.name if v_row else None, "challan_no": challan_no,
        "challan_digits": digits_spaced(challan_no) if challan_no else None,
        "challan_words_hi": digits_readback(challan_no, "hi") if challan_no else None,
        "challan_words_ta": digits_readback(challan_no, "ta") if challan_no else None,
        "challan_words_en": digits_readback(challan_no, "en") if challan_no else None,
        "truck_no": truck, "lines": rb_lines, "needs_pm": ev.next_action == NextAction.POST_WITH_APPROVAL,
        # single-line convenience (UI + eval back-compat)
        "item": first["item"], "qty": first["qty"], "uom": first["uom"], "po_no": first["po_no"],
        "po_open_qty": first["po_open_qty"], "po_expected_today": first["po_expected_today"],
        "challan_qty": first["challan_qty"], "qty_as_spoken": first["qty_as_spoken"],
        "item_inferred_from_po": first["item_inferred_from_po"],
    }
    out: dict[str, Any] = {"ok": True, **ev.as_dict(), "readback": readback,
                           "candidates": {"vendor": [c.__dict__ for c in vm.candidates[:2]]}}
    if dup_info:
        out["original_grn"] = str(dup_info["grn_no"])
        await audit(db, site_id, created_by, "duplicate_blocked", "grn", None,
                    f"Blocked re-entry of challan {challan_no} ({v_row.name if v_row else vendor}); "
                    f"original GRN {dup_info['grn_no']} on {dup_info['date']} by {dup_info['by']}", **dup_info)

    postable = ev.next_action in (NextAction.PROCEED, NextAction.POST_WITH_APPROVAL)
    if postable and v_row and challan_no and all(b["item_row"] and b["q_base"] for b in built):
        item_ids = sorted(b["item_row"].id for b in built)
        replaced = None
        olds = list((await db.execute(select(GRN).where(GRN.session_id == session_id, GRN.status == "draft")
                                      .order_by(GRN.id))).scalars())
        newest = olds[-1].id if olds else None
        for old in olds:
            old_items = sorted(r[0] for r in (await db.execute(
                select(GRNLine.item_id).where(GRNLine.grn_id == old.id))).all())
            corrects_newest = old.id == newest and newest_was_read_back and old_items == item_ids
            if old.vendor_id == v_row.id and (old.challan_no == challan_no or corrects_newest):
                old.status, replaced = "discarded", f"D-{old.id}"  # a correction of that draft
        value = sum((Decimal(b["q_base"]) * Decimal(b["rate"] or 0) for b in built), Decimal(0))
        g = GRN(site_id=site_id, vendor_id=v_row.id, po_id=built[0]["pl_row"].po_id if built[0]["pl_row"] else None,
                challan_no=challan_no, truck_no=truck, photo_id=photo_id, status="draft", session_id=session_id,
                created_by=created_by, created_by_id=created_by_id, next_action=ev.next_action.name,
                readback=readback, evaluation=ev.as_dict(), value_inr=value.quantize(Decimal("0.01")),
                evidence={"transcript_match": transcript, "photo_id": photo_id})
        db.add(g)
        await db.flush()
        for i, b in enumerate(built, start=1):
            db.add(GRNLine(grn_id=g.id, line_no=i, item_id=b["item_row"].id,
                           po_line_id=b["pl_row"].id if b["pl_row"] else None,
                           schedule_id=b["sched"].id if b["sched"] else None, uom=b["item_row"].uom,
                           qty_spoken=b["q_base"], qty_challan=b["cview"].qty if b["cview"] else None,
                           qty_accepted=b["q_base"], rate=b["rate"]))
        out["draft_id"] = f"D-{g.id}"
        if replaced:
            out["replaced_draft"] = replaced
    out["basket"] = await basket(db, session_id)
    await db.commit()
    return out


async def basket(db: AsyncSession, session_id: str) -> list[dict[str, Any]]:
    """Open drafts in this session (several deliveries can wait for one confirmation)."""
    vendors = {v.id: v.name for v in (await db.execute(select(Vendor))).scalars()}
    out = []
    for g in (await db.execute(select(GRN).where(GRN.session_id == session_id, GRN.status == "draft")
                               .order_by(GRN.id))).scalars():
        out.append({"draft_id": f"D-{g.id}", "vendor": vendors.get(g.vendor_id), "challan_no": g.challan_no,
                    "lines": [{"item": ln["item"], "qty": ln["qty"], "uom": ln["uom"]}
                              for ln in g.readback.get("lines", [])],
                    "next_action": g.next_action})
    return out


# --------------------------------------------------------------------------- commit


def _has_negation(text: str) -> bool:
    from app.domain.rules import _NEGATE

    return any(w.strip(".,!?।") in _NEGATE for w in text.lower().split())


def _check_confirmation(confirmation_text: str | None, user_transcript: str | None, tapped: bool,
                        policy: Policy, agent_last: str | None = None) -> None:
    """The USER's own words (server-side transcript) must be a clear yes; the model's words must not be a no.
    Without a transcript requirement (text tests), the model's words must be a yes."""
    if tapped:
        return
    if confirmation_text and not is_affirmative(confirmation_text) and _has_negation(confirmation_text):
        raise CommitRejected("not_affirmative", "I need a clear yes before saving.",
                             "Save karne se pehle saaf 'haan' chahiye.", "Save panna 'aamaa' sollunga.")
    if policy.require_voice_transcript:
        if not user_transcript:
            raise CommitRejected("no_voice_confirmation", "I did not hear your confirmation. Please say yes.",
                                 "Aapka 'haan' sunai nahi diya. Dobara boliye.",
                                 "Ungal 'aamaa' kekkala. Thirumba sollunga.")
        if not is_affirmative(user_transcript, echo_of=agent_last):
            raise CommitRejected("transcript_not_affirmative", "Your words were not a clear yes. Not saved.",
                                 "Aapne saaf haan nahi bola. Entry save nahi hui.",
                                 "Neenga theliva aamaa sollala. Save aagala.")
    elif not is_affirmative(confirmation_text):
        raise CommitRejected("not_affirmative", "I need a clear yes before saving.",
                             "Save karne se pehle saaf 'haan' chahiye.", "Save panna 'aamaa' sollunga.")


def _check_no_conflicting_numbers(user_transcript: str | None, grns: list[GRN], tapped: bool) -> None:
    """A 'yes' that carries a DIFFERENT number is a correction, not a confirmation ("theek hai... challan 2681")."""
    if tapped or not user_transcript or not grns:
        return
    challans = {g.challan_no for g in grns}
    digits = final_digits(user_transcript)
    if digits and len(digits) >= 3 and digits not in challans:
        lst = ", ".join(sorted(challans))
        raise CommitRejected("conflicting_challan", f"You said challan {digits}; the entry has {lst}. Not saved.",
                             f"Aapne challan {digits} bola, entry mein {lst} hai. Save nahi kiya.",
                             f"Neenga challan {digits} sonneenga, entry-la {lst}. Save pannala.")
    q, confident = quantity_with_confidence(user_transcript)  # "kar do" is a verb, not 2: only unit-tagged counts
    if not confident or q is None:
        return
    allowed: set[Decimal] = set()
    spoken: list[str] = []
    for g in grns:
        for ln in g.readback.get("lines", []):
            if ln.get("qty") is not None:
                allowed.add(Decimal(str(ln["qty"])))
            spoken.append(str(ln.get("qty_as_spoken") or ""))
    if q not in allowed and not any(s.startswith(f"{q.normalize():f} ") for s in spoken):
        raise CommitRejected("conflicting_qty", f"You said {q}; that is not in the entry. Not saved.",
                             f"Aapne {q} bola, entry mein ye nahi hai. Save nahi kiya.",
                             f"Neenga {q} sonneenga, entry-la idhu illa. Save pannala.")


def _parse_ids(draft_ids: str) -> list[tuple[str, int]]:
    out = []
    for part in draft_ids.replace(" ", ",").split(","):
        part = part.strip().upper()
        if not part:
            continue
        try:
            kind, num = part.split("-", 1)
            out.append((kind, int(num)))
        except ValueError as e:
            raise _bad_draft() from e
    if not out:
        raise _bad_draft()
    return out


async def commit_entry(db: AsyncSession, *, draft_id: str, session_id: str, confirmation_text: str | None,
                       user_transcript: str | None = None, tapped: bool = False, geo: dict[str, Any] | None = None,
                       created_by_id: int | None = None, policy: Policy = Policy(),
                       agent_last: str | None = None) -> dict[str, Any]:
    """Post one or several drafts ("D-12", "D-12,D-13", "all"). One confirmation covers the whole read-back."""
    try:
        if draft_id.strip().lower() in ("all", "*"):
            ids = [("D", g.id) for g in (await db.execute(select(GRN).where(
                GRN.session_id == session_id, GRN.status == "draft").order_by(GRN.id))).scalars()]
            ids += [("A" if d.kind == "attendance" else "E", d.id) for d in (await db.execute(select(Draft).where(
                Draft.session_id == session_id, Draft.status == "draft"))).scalars()]
            if not ids:
                raise CommitRejected("nothing_to_commit", "Nothing is waiting to be saved.",
                                     "Save karne ko kuch nahi hai.", "Save panna onnum illa.")
        else:
            ids = _parse_ids(draft_id)
        commit_all = draft_id.strip().lower() in ("all", "*")
        grns: list[GRN] = []
        stale: list[GRN] = []
        for kind, num in ids:
            if kind == "D":
                g = await db.get(GRN, num)
                if g is None or g.session_id != session_id:
                    raise _bad_draft()
                created = _aware(g.created_at)
                if g.status == "draft" and created and _now() - created > timedelta(seconds=policy.draft_stale_seconds):
                    stale.append(g)
                else:
                    grns.append(g)
            elif kind not in ("A", "E", "I"):
                raise _bad_draft()
        # staleness is decided for EVERY draft before anything is posted: never post some and report "not saved".
        # "all" quietly drops a forgotten old draft; named ids that are stale reject the whole confirmation.
        if stale and (not commit_all or not grns and all(k == "D" for k, _ in ids)):
            for g in stale:
                g.status = "discarded"
            await db.commit()
            raise CommitRejected("stale", "That read-back is too old. Let's do it again.",
                                 "Ye entry purani ho gayi, dobara bataiye.", "Indha entry pazhasu, thirumba sollunga.")
        if stale:
            for g in stale:
                g.status = "discarded"
            dropped = {g.id for g in stale}
            ids = [(k, n) for k, n in ids if not (k == "D" and n in dropped)]
        _check_confirmation(confirmation_text, user_transcript, tapped, policy, agent_last)
        _check_no_conflicting_numbers(user_transcript, grns, tapped)
        results = []
        for kind, num in ids:
            if kind == "D":
                results.append(await _post_grn(db, num, session_id, confirmation_text, user_transcript, tapped, geo,
                                               policy))
            else:
                results.append(await _commit_simple(db, num, session_id, created_by_id))
        keys = [f"{g.vendor_id}:{g.challan_no}" for g in grns]  # read before a rollback expires the objects
        try:
            await db.commit()
        except IntegrityError as e:
            await db.rollback()
            if keys:
                raise await _duplicate_of(db, keys[0]) from e
            raise CommitRejected("conflict", "Please try again.", "Dobara koshish kijiye.",
                                 "Thirumba try pannunga.") from e
        if len(results) == 1:
            return results[0]
        return {"ok": True, "status": "posted", "count": len(results), "results": results,
                "grn_nos": [r.get("grn_no") for r in results if r.get("grn_no")],
                "pending_exceptions": sorted({t for r in results for t in r.get("pending_exceptions", [])})}
    except CommitRejected as r:
        await db.rollback()
        return r.as_dict()


async def _post_grn(db: AsyncSession, gid: int, session_id: str, confirmation_text: str | None,
                    user_transcript: str | None, tapped: bool, geo: dict[str, Any] | None,
                    policy: Policy) -> dict[str, Any]:
    g = await db.get(GRN, gid)
    if g is None or g.session_id != session_id:
        raise _bad_draft()
    if g.status != "draft":
        raise CommitRejected(f"already_{g.status}", f"Entry D-{gid} is already {g.status}.",
                             f"Entry D-{gid} pehle se {g.status} hai.", f"Entry D-{gid} already {g.status}.")
    created = _aware(g.created_at)
    if created and _now() - created > timedelta(seconds=policy.draft_stale_seconds):
        g.status = "discarded"
        await db.commit()
        raise CommitRejected("stale", "That read-back is too old. Let's do it again.",
                             "Ye entry purani ho gayi, dobara bataiye.", "Indha entry pazhasu, thirumba sollunga.")
    if g.next_action not in (NextAction.PROCEED.name, NextAction.POST_WITH_APPROVAL.name):
        raise CommitRejected("not_postable", "This entry cannot be posted.", "Ye entry post nahi ho sakti.",
                             "Indha entry post panna mudiyaadhu.")

    key = f"{g.vendor_id}:{g.challan_no}"
    g.grn_no = await next_number(db, "grn", FIRST_GRN_NO)
    g.posted_key = key
    g.status, g.posted_at = "posted", _now()
    try:
        await db.flush()  # claim the vendor+challan key now, before any other query autoflushes it
    except IntegrityError as e:  # the same vendor + challan was posted by someone else a moment ago
        await db.rollback()
        raise await _duplicate_of(db, key) from e
    g.evidence = {**(g.evidence or {}), "confirmation_text": confirmation_text, "confirm_transcript": user_transcript,
                  "tapped": tapped, "geo": geo, "confirmed_at": g.posted_at.isoformat()}
    lines = list((await db.execute(select(GRNLine).where(GRNLine.grn_id == g.id).order_by(GRNLine.line_no))).scalars())
    for ln in lines:
        db.add(InventoryLedger(site_id=g.site_id, item_id=ln.item_id, delta=ln.qty_accepted, ref_type="grn",
                               ref_id=g.id, note=f"GRN {g.grn_no}"))
        if ln.po_line_id:
            pl = await db.get(POLine, ln.po_line_id)
            if pl:
                pl.qty_received = Decimal(pl.qty_received) + Decimal(ln.qty_accepted)
        if ln.schedule_id:
            sc = await db.get(POSchedule, ln.schedule_id)
            if sc:
                sc.qty_received = Decimal(sc.qty_received) + Decimal(ln.qty_accepted)
                sc.status = "fulfilled"  # one truck closes its instalment; any shortfall is a separate claim

    pending: list[str] = []
    value_at_risk = Decimal(0)
    vendor = await db.get(Vendor, g.vendor_id)
    for exc in (g.evaluation or {}).get("exceptions", []):
        auto = bool(exc.get("data", {}).get("auto_accepted"))
        if exc["next_action"] == NextAction.POST_WITH_APPROVAL.name or auto:
            db.add(ExceptionRecord(grn_id=g.id, line_no=exc.get("line_no"), type=exc["type"], severity=exc["severity"],
                                   details=exc, status="auto_accepted" if auto else "open"))
            if not auto:
                pending.append(exc["type"])
                value_at_risk += Decimal(str(exc.get("data", {}).get("value_inr") or 0))
            if exc["type"] == ExceptionType.SHORTAGE.value and vendor:
                vendor.reliability_score = round(max(0.0, vendor.reliability_score - 0.03), 2)
    pending = sorted(set(pending))
    g.approval_status = "pending" if pending else ("auto_accepted" if (g.evaluation or {}).get("auto_accepted")
                                                   else "none")
    approval_id = None
    if pending:
        msgs = [e.get("message_en", "") for e in g.evaluation.get("exceptions", [])
                if e["next_action"] == NextAction.POST_WITH_APPROVAL.name]
        ap = Approval(grn_id=g.id, site_id=g.site_id, reasons=pending, summary=" ".join(msgs),
                      value_at_risk_inr=value_at_risk, requested_by=g.created_by,
                      assigned_to=await site_pm(db, g.site_id))
        db.add(ap)
        await db.flush()
        approval_id = ap.id
        await audit(db, g.site_id, g.created_by, "approval_requested", "approval", ap.id,
                    f"GRN {g.grn_no}: {', '.join(pending)} sent to {ap.assigned_to}", grn_no=g.grn_no)
    try:
        await db.flush()
    except IntegrityError as e:  # the same vendor + challan was posted by someone else a moment ago
        await db.rollback()
        raise await _duplicate_of(db, key) from e
    stock_info = []
    for ln in lines:
        st = await stock_status(db, g.site_id, ln.item_id)
        if st:
            it = await db.get(Item, ln.item_id)
            stock_info.append({"item": it.name if it else "", "uom": ln.uom, **st})
    await audit(db, g.site_id, g.created_by, "grn_posted", "grn", g.id,
                f"GRN {g.grn_no} · {vendor.name if vendor else ''} · challan {g.challan_no} · "
                + ", ".join(f"{_n(ln.qty_accepted)} {ln.uom}" for ln in lines)
                + (f" · PM: {', '.join(pending)}" if pending else ""),
                grn_no=g.grn_no, value_inr=_n(g.value_inr), confirmed_by_words=user_transcript, tapped=tapped)
    low = [s for s in stock_info if s.get("low")]
    return {"ok": True, "status": "posted", "grn_no": g.grn_no, "grn_id": g.id, "delivery_id": g.id,
            "approval_status": g.approval_status, "approval_id": approval_id, "pending_exceptions": pending,
            "undo_window_seconds": policy.undo_window_seconds,
            "stock": low[0] if low else (stock_info[0] if stock_info else None), "stock_all": stock_info}


async def _commit_simple(db: AsyncSession, did: int, session_id: str,
                         created_by_id: int | None = None) -> dict[str, Any]:
    dr = await db.get(Draft, did)
    if dr is None or dr.session_id != session_id or dr.status != "draft":
        raise _bad_draft()
    p = dr.payload
    if dr.kind == "issue":  # material handed to a contractor/gang: stock goes down
        row: Attendance | CashLedger | InventoryLedger = InventoryLedger(
            site_id=dr.site_id, item_id=p["item_id"], delta=-Decimal(str(p["qty"])), ref_type="issue", ref_id=dr.id,
            note=f"issued to {p['to']}" + (f" · {p['note']}" if p.get("note") else ""))
        summary = f"Issued {p['qty']} {p['uom']} {p['item']} to {p['to']}"
    elif dr.kind == "attendance":
        row = Attendance(site_id=dr.site_id, day=date.fromisoformat(p["day"]),
                                                  total=p["total"], role_counts=p["role_counts"], absent=p["absent"],
                                                  session_id=session_id, created_by=dr.created_by,
                                                  created_by_id=created_by_id)
        summary = f"Attendance {p['total']} present" + (f", absent: {', '.join(p['absent'])}" if p["absent"] else "")
    else:
        row = CashLedger(site_id=dr.site_id, amount=-Decimal(str(p["amount"])), category=p["category"],
                         note=p.get("note", ""), photo_id=p.get("photo_id"), session_id=session_id,
                         created_by=dr.created_by, created_by_id=created_by_id)
        summary = f"Petty cash ₹{p['amount']} · {p['category']}"
    db.add(row)
    await db.flush()
    dr.status, dr.ref_id, dr.posted_at, dr.created_by_id = "posted", row.id, _now(), created_by_id
    await audit(db, dr.site_id, dr.created_by, f"{dr.kind}_posted", dr.kind, row.id, summary)
    return {"ok": True, "status": "posted", "kind": dr.kind, "id": row.id, **p}


async def open_simple_drafts(db: AsyncSession, session_id: str) -> list[str]:
    """Attendance / petty-cash drafts in this session that are waiting for a yes."""
    rows = (await db.execute(select(Draft).where(Draft.session_id == session_id, Draft.status == "draft")
                             .order_by(Draft.id))).scalars()
    return [f"{ {'attendance': 'A', 'issue': 'I'}.get(d.kind, 'E') }-{d.id}" for d in rows]


async def discard_draft(db: AsyncSession, *, session_id: str, draft_ids: list[str] | None = None) -> int:
    """Discard this session's open drafts; with draft_ids only those ("D-12", "A-3"), e.g. the card the NAHI tap
    was on, so other entries waiting in the basket survive."""
    only: set[tuple[str, int]] | None = None
    if draft_ids:
        only = set()
        for part in draft_ids:
            with contextlib.suppress(ValueError):
                k, num = str(part).strip().upper().split("-", 1)
                only.add((k, int(num)))
    n = 0
    for g in (await db.execute(select(GRN).where(GRN.session_id == session_id, GRN.status == "draft"))).scalars():
        if only is None or ("D", g.id) in only:
            g.status, n = "discarded", n + 1
    for dr in (await db.execute(select(Draft).where(Draft.session_id == session_id,
                                                    Draft.status == "draft"))).scalars():
        key = ({"attendance": "A", "expense": "E", "issue": "I"}.get(dr.kind, "E"), dr.id)
        if only is None or key in only:
            dr.status, n = "discarded", n + 1
    await db.commit()
    return n


async def refresh_drafts(db: AsyncSession, session_id: str) -> int:
    """A resumed session reads its waiting drafts back again: restart their 5-minute staleness clock."""
    from sqlalchemy import update

    r = await db.execute(update(GRN).where(GRN.session_id == session_id, GRN.status == "draft").values(created_at=_now()))
    await db.commit()
    return int(r.rowcount or 0)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- undo


async def _undo_simple(db: AsyncSession, dr: Draft, actor: str, policy: Policy, reason: str) -> dict[str, Any]:
    """Undo attendance (mark the record reversed) or petty cash (append a compensating cash row)."""
    posted = _aware(dr.posted_at)
    age = (_now() - posted).total_seconds() if posted else 1e9
    if age > policy.undo_window_seconds:
        mins = policy.undo_window_seconds // 60
        return CommitRejected("undo_window_passed", f"That entry is older than {mins} minutes; ask the PM.",
                              f"Ye entry {mins} minute se purani hai, P.M. se boliye.",
                              f"Indha entry {mins} nimisham munnaadi, P.M.-kitta sollunga.").as_dict()
    out: dict[str, Any] = {"ok": True, "status": "reversed", "kind": dr.kind, "age_seconds": round(age, 1)}
    if dr.kind == "issue":
        orig = await db.get(InventoryLedger, dr.ref_id)
        if orig is None:
            raise _bad_draft()
        db.add(InventoryLedger(site_id=orig.site_id, item_id=orig.item_id, delta=-Decimal(orig.delta),
                               ref_type="issue_reversal", ref_id=dr.id, note=f"reversal of issue #{orig.id}"))
        summary = f"Material issue #{orig.id} reversed within {round(age)} s ({reason}); compensating stock entry"
    elif dr.kind == "attendance":
        att = await db.get(Attendance, dr.ref_id)
        if att is not None:
            att.status, att.reversed_at = "reversed", _now()
        summary = f"Attendance #{dr.ref_id} reversed within {round(age)} s ({reason})"
    else:
        cash = await db.get(CashLedger, dr.ref_id)
        if cash is None:
            raise _bad_draft()
        comp = CashLedger(site_id=cash.site_id, amount=-Decimal(cash.amount), category=cash.category,
                          note=f"reversal of #{cash.id}", session_id=cash.session_id, created_by=actor,
                          created_by_id=cash.created_by_id, reverses_id=cash.id)
        db.add(comp)
        await db.flush()
        out["compensating_amount"] = _n(comp.amount)
        summary = f"Petty cash #{cash.id} reversed within {round(age)} s ({reason}); compensating entry #{comp.id}"
    dr.status = "reversed"
    await audit(db, dr.site_id, actor, f"{dr.kind}_reversed", dr.kind, dr.ref_id or dr.id, summary)
    await db.commit()
    return out


async def undo_last(db: AsyncSession, *, site_id: int, created_by: str, created_by_id: int | None = None,
                    policy: Policy = Policy(), reason: str = "undo by supervisor") -> dict[str, Any]:
    """Reverse this user's most recent posting (delivery, attendance or petty cash) within the undo window.

    Matched by user id, never by display name (two supervisors can both be "Ramesh"). Callers without an id
    (old scripts) fall back to the name."""
    gq = select(GRN).where(GRN.site_id == site_id, GRN.status == "posted")
    dq = select(Draft).where(Draft.site_id == site_id, Draft.status == "posted",
                             Draft.kind.in_(["attendance", "expense", "issue"]))
    if created_by_id is not None:
        gq, dq = gq.where(GRN.created_by_id == created_by_id), dq.where(Draft.created_by_id == created_by_id)
    else:
        gq, dq = gq.where(GRN.created_by == created_by), dq.where(Draft.created_by == created_by)
    g = (await db.execute(gq.order_by(GRN.posted_at.desc(), GRN.id.desc()).limit(1))).scalar_one_or_none()
    dr = (await db.execute(dq.order_by(Draft.posted_at.desc(), Draft.id.desc()).limit(1))).scalar_one_or_none()
    g_at, d_at = _aware(g.posted_at) if g else None, _aware(dr.posted_at) if dr else None
    if dr is not None and d_at is not None and (g_at is None or d_at > g_at):
        return await _undo_simple(db, dr, created_by, policy, reason)
    if g is None:
        return CommitRejected("nothing_to_undo", "There is no recent entry to undo.", "Undo karne ko koi entry nahi.",
                              "Undo panna entry illa.").as_dict()
    posted = _aware(g.posted_at)
    age = (_now() - posted).total_seconds() if posted else 1e9
    if age > policy.undo_window_seconds:
        mins = policy.undo_window_seconds // 60
        return CommitRejected("undo_window_passed", f"GRN {g.grn_no} is older than {mins} minutes; ask the PM.",
                              f"GRN {g.grn_no} {mins} minute se purana hai, P.M. se boliye.",
                              f"GRN {g.grn_no} {mins} nimisham munnaadi, P.M.-kitta sollunga.").as_dict()
    g.status, g.reversed_at, g.posted_key, g.reversal_reason = "reversed", _now(), None, reason
    deltas = []
    for ln in (await db.execute(select(GRNLine).where(GRNLine.grn_id == g.id))).scalars():
        db.add(InventoryLedger(site_id=g.site_id, item_id=ln.item_id, delta=-Decimal(ln.qty_accepted),
                               ref_type="grn_reversal", ref_id=g.id, note=f"reversal of GRN {g.grn_no}"))
        deltas.append(-Decimal(ln.qty_accepted))
        if ln.po_line_id:
            pl = await db.get(POLine, ln.po_line_id)
            if pl:
                pl.qty_received = Decimal(pl.qty_received) - Decimal(ln.qty_accepted)
        if ln.schedule_id:
            sc = await db.get(POSchedule, ln.schedule_id)
            if sc:
                sc.qty_received = Decimal(sc.qty_received) - Decimal(ln.qty_accepted)
                sc.status = "open"
    for e in (await db.execute(select(ExceptionRecord).where(ExceptionRecord.grn_id == g.id))).scalars():
        if e.status in ("open", "auto_accepted"):
            e.status = "void"
    for ap in (await db.execute(select(Approval).where(Approval.grn_id == g.id, Approval.status == "pending"))).scalars():
        ap.status, ap.note = "void", "GRN reversed by supervisor"
    if g.approval_status == "pending":
        g.approval_status = "void"
    await audit(db, g.site_id, created_by, "grn_reversed", "grn", g.id,
                f"GRN {g.grn_no} reversed within {round(age)} s ({reason}); compensating entries written",
                grn_no=g.grn_no)
    await db.commit()
    return {"ok": True, "status": "reversed", "grn_no": g.grn_no, "grn_id": g.id, "delivery_id": g.id,
            "compensating_delta": _n(deltas[0]) if len(deltas) == 1 else [_n(d) for d in deltas],
            "age_seconds": round(age, 1)}


# --------------------------------------------------------------------------- PM approvals


async def decide_approval(db: AsyncSession, *, grn_id: int | None = None, approval_id: int | None = None,
                          decision: str, by: str, by_id: int | None = None, note: str | None = None,
                          delivery_id: int | None = None) -> dict[str, Any]:
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be approved|rejected")
    grn_id = grn_id or delivery_id
    q = select(Approval).where(Approval.status == "pending")
    q = q.where(Approval.id == approval_id) if approval_id else q.where(Approval.grn_id == grn_id)
    ap = (await db.execute(q)).scalars().first()
    if ap is None:
        return {"ok": False, "code": "not_pending"}
    g = await db.get(GRN, ap.grn_id)
    assert g is not None
    ap.status, ap.decided_by, ap.decided_by_id, ap.decided_at, ap.note = decision, by, by_id, _now(), note
    for e in (await db.execute(select(ExceptionRecord).where(ExceptionRecord.grn_id == g.id,
                                                             ExceptionRecord.status == "open"))).scalars():
        e.status = decision
    g.approval_status = decision
    g.payment_hold = decision == "rejected"
    if decision == "rejected":
        v = await db.get(Vendor, g.vendor_id)
        if v:
            v.reliability_score = round(max(0.0, v.reliability_score - 0.05), 2)
    await audit(db, g.site_id, by, f"approval_{decision}", "approval", ap.id,
                f"{by} {decision} GRN {g.grn_no} ({', '.join(ap.reasons)})" + (f": {note}" if note else "")
                + (" · vendor payment on hold" if decision == "rejected" else ""), grn_no=g.grn_no)
    await db.commit()
    return {"ok": True, "approval_id": ap.id, "grn_id": g.id, "delivery_id": g.id, "grn_no": g.grn_no,
            "decision": decision, "by": by, "note": note, "payment_hold": g.payment_hold, "site_id": g.site_id}


async def check_approval(db: AsyncSession, *, grn_id: int | None = None,
                         delivery_id: int | None = None, site_id: int | None = None) -> dict[str, Any]:
    gid = grn_id or delivery_id
    g = await db.get(GRN, gid) if gid else None
    if g is None or (site_id is not None and g.site_id != site_id):
        return {"ok": False, "code": "not_found"}
    aps = list((await db.execute(select(Approval).where(Approval.grn_id == g.id).order_by(Approval.id))).scalars())
    return {"ok": True, "grn_no": g.grn_no, "approval_status": g.approval_status, "payment_hold": g.payment_hold,
            "decisions": [{"status": a.status, "by": a.decided_by, "note": a.note, "reasons": a.reasons,
                           "assigned_to": a.assigned_to} for a in aps]}


# --------------------------------------------------------------------------- attendance / expense drafts


async def prepare_attendance(db: AsyncSession, *, site_id: int, session_id: str, created_by: str, total: int,
                             role_counts: dict[str, int] | None = None, absent_names: list[str] | None = None,
                             day: date | None = None) -> dict[str, Any]:
    workers = list((await db.execute(select(Worker).where(Worker.site_id == site_id))).scalars())
    ents = _ents(workers)
    absent, unknown = [], []
    for name in absent_names or []:
        m = matching.match(name, ents)
        (absent.append(m.best.name) if m.matched and m.best else unknown.append(name))
    roles = {k.lower(): int(v) for k, v in (role_counts or {}).items()}
    if unknown:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["absent_names"], "unknown_names": unknown,
                "candidates": {n: [c.__dict__ for c in matching.match(n, ents).candidates[:2]] for n in unknown}}
    role_sum = sum(roles.values())
    if role_sum > int(total):  # "42 mazdoor, 6 mistri": 42 in all, or 48? Never guess a head count (real-voice pilot)
        parts = ", ".join(f"{v} {k}" for k, v in roles.items())
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["total"], "total": int(total),
                "role_sum": role_sum,
                "message_hi": f"{parts} milakar {role_sum} hote hain, aapne kul {int(total)} bola. Kul kitne log aaye?",
                "message_ta": f"{parts} serthu {role_sum}, neenga {int(total)} sonneenga. Mottham ethana per?",
                "message_en": f"{parts} adds up to {role_sum}, but you said {int(total)} in all. How many in total?"}
    others = int(total) - role_sum
    split = ", ".join([f"{v} {k}" for k, v in roles.items()] + ([f"{others} other"] if roles and others else []))
    payload = {"day": (day or await site_today(db, site_id)).isoformat(), "total": int(total), "role_counts": roles,
               "absent": absent, "roster_size": len(workers),
               # read back the TOTAL first and the split after it, so "42 total" vs "42 + 6" is never ambiguous
               "say_total_hi": f"kul {int(total)} log" + (f": {split}" if split else ""),
               "say_total_ta": f"mottham {int(total)} per" + (f": {split}" if split else ""),
               "say_total_en": f"{int(total)} in total" + (f": {split}" if split else "")}
    dr = Draft(kind="attendance", site_id=site_id, session_id=session_id, created_by=created_by, payload=payload)
    db.add(dr)
    await db.commit()
    return {"ok": True, "next_action": "PROCEED", "draft_id": f"A-{dr.id}", "readback": payload}


async def prepare_expense(db: AsyncSession, *, site_id: int, session_id: str, created_by: str, amount: float,
                          category: str, note: str = "", photo_id: str | None = None) -> dict[str, Any]:
    if amount is None or amount <= 0:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["amount"]}
    payload = {"amount": _n(Decimal(str(amount))), "category": category, "note": note, "photo_id": photo_id}
    dr = Draft(kind="expense", site_id=site_id, session_id=session_id, created_by=created_by, payload=payload)
    db.add(dr)
    await db.commit()
    return {"ok": True, "next_action": "PROCEED", "draft_id": f"E-{dr.id}", "readback": payload}


async def prepare_issue(db: AsyncSession, *, site_id: int, session_id: str, created_by: str, item: str,
                        qty: float, uom: str | None, to: str, note: str = "") -> dict[str, Any]:
    """Material ISSUE to a contractor / gang ("Ramesh mistri ko 30 bag cement diya"): a draft that, once confirmed,
    takes stock down, so days-of-stock reflects real use. Refuses to issue more than the ledger says is in stock."""
    items = list((await db.execute(select(Item))).scalars())
    m = matching.match(item, _ents(items))
    if not m.matched or m.best is None:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["item"],
                "candidates": [c.__dict__ for c in m.candidates[:2]]}
    it = next(i for i in items if i.id == m.best.id)
    if qty is None or qty <= 0:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["qty"]}
    try:
        q = to_base(Decimal(str(qty)), uom, it.uom, category=it.category)
    except UnitError as e:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["uom"], "message_en": str(e)}
    if not (to or "").strip():
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["to"]}
    st = await stock_status(db, site_id, it.id)
    if st is not None and Decimal(str(st["stock"])) < q:
        return {"ok": True, "next_action": "CLARIFY", "clarify_fields": ["qty"], "code": "insufficient_stock",
                "stock": st["stock"], "uom": it.uom,
                "message_en": f"Only {st['stock']} {it.uom} of {it.name} in stock.",
                "message_hi": f"Stock mein sirf {st['stock']} {it.uom} {it.name} hai."}
    workers = list((await db.execute(select(Worker).where(Worker.site_id == site_id))).scalars())
    wm = matching.match(to, _ents(workers))
    who = wm.best.name if wm.matched and wm.best else " ".join(to.split())[:64]
    payload = {"item": it.name, "item_id": it.id, "qty": _n(q), "uom": it.uom, "to": who, "note": note,
               "stock_after": _n(Decimal(str(st["stock"])) - q) if st else None}
    dr = Draft(kind="issue", site_id=site_id, session_id=session_id, created_by=created_by, payload=payload)
    db.add(dr)
    await db.commit()
    return {"ok": True, "next_action": "PROCEED", "draft_id": f"I-{dr.id}", "readback": payload}


# --------------------------------------------------------------------------- context + summaries


async def site_context(db: AsyncSession, site_id: int) -> dict[str, Any]:
    site = await db.get(Site, site_id)
    assert site is not None
    vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
    items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
    pos = []
    today = clock.today_in(site.timezone)
    for pl, po in await _open_po_lines(db, site_id):
        v, it = vendors[po.vendor_id], items[pl.item_id]
        sc = await due_schedule(db, pl.id, today)
        due = (Decimal(sc.qty) - Decimal(sc.qty_received)) if sc and sc.due_date == today else None
        pos.append({"po_no": po.po_no, "vendor": v.name, "item": it.name, "uom": it.uom,
                    "open_qty": _n(Decimal(pl.qty_ordered) - Decimal(pl.qty_received)), "rate": _n(pl.rate),
                    "expected_today": _n(due) if due and due > 0 else None})
    site_vendor_ids = {po.vendor_id for po in (await db.execute(select(PurchaseOrder).where(
        PurchaseOrder.site_id == site_id))).scalars()}
    workers = list((await db.execute(select(Worker).where(Worker.site_id == site_id))).scalars())
    return {
        "site": {"id": site.id, "code": site.code, "name": site.name, "city": site.city,
                 "language": site.language_pref, "pm": await site_pm(db, site_id)},
        "vendors": [{"name": vendors[i].name, "aliases": vendors[i].aliases} for i in sorted(site_vendor_ids)],
        "items": [{"name": i.name, "uom": i.uom, "aliases": i.aliases} for i in items.values()],
        "open_po_lines": pos,
        "expected_today": [p for p in pos if p["expected_today"]],
        "workers": [{"name": w.name, "role": w.role, "aliases": w.aliases} for w in workers],
    }


async def today_summary(db: AsyncSession, site_id: int, day: date | None = None) -> dict[str, Any]:
    site = await db.get(Site, site_id)
    tz = site.timezone if site else None
    day = day or clock.today_in(tz)
    start, end = clock.day_bounds(day, tz)
    vendors = {v.id: v.name for v in (await db.execute(select(Vendor))).scalars()}
    grns = list((await db.execute(select(GRN).where(GRN.site_id == site_id, GRN.status.in_(["posted", "reversed"]),
                                                    GRN.posted_at >= start, GRN.posted_at < end)
                                  .order_by(GRN.posted_at))).scalars())
    att = (await db.execute(select(Attendance).where(Attendance.site_id == site_id, Attendance.day == day,
                                                     Attendance.status == "posted")
                            .order_by(Attendance.id.desc()))).scalars().first()
    cash = list((await db.execute(select(CashLedger).where(CashLedger.site_id == site_id,
                                                           CashLedger.created_at >= start,
                                                           CashLedger.created_at < end))).scalars())

    def first(g: GRN, k: str) -> Any:
        return (g.readback.get("lines") or [{}])[0].get(k)

    return {
        "day": day.isoformat(),
        "deliveries": [{"grn_no": g.grn_no, "vendor": vendors[g.vendor_id], "challan_no": g.challan_no,
                        "lines": [{"item": ln["item"], "qty": ln["qty"], "uom": ln["uom"]}
                                  for ln in g.readback.get("lines", [])],
                        "item": first(g, "item"), "qty": first(g, "qty"), "uom": first(g, "uom"),
                        "status": g.status, "approval_status": g.approval_status, "by": g.created_by,
                        "value_inr": _n(g.value_inr)} for g in grns],
        "value_received_inr": _n(sum((Decimal(g.value_inr) for g in grns if g.status == "posted"), Decimal(0))),
        "exceptions_pending": sum(1 for g in grns if g.approval_status == "pending" and g.status == "posted"),
        "attendance": {"total": att.total, "role_counts": att.role_counts, "absent": att.absent} if att else None,
        "petty_cash_spent": _n(-sum((Decimal(c.amount) for c in cash), Decimal(0))),
    }
