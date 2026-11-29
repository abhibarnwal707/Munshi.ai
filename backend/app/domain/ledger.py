"""Transaction layer: match -> draft -> (read-back) -> guarded commit -> posted; undo; PM decisions.

State machine (server-side, never the model's judgment):

    match_delivery ─▶ draft ──(commit_entry: affirmative words AND affirmative user transcript, or tap)──▶ posted
                        └──(new match in same session / cancel)──▶ discarded
    posted ──(undo_last within UNDO window, same supervisor)──▶ reversed  (+ compensating ledger rows)
    posted + approval exceptions ─▶ approval_status=pending ─▶ approved | rejected(payment_hold)

Every public function returns a JSON-friendly dict, because tools hand it straight to the model and the UI.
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

from app.domain import matching
from app.domain.models import (
    Attendance,
    CashLedger,
    Delivery,
    Draft,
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
from app.domain.numbers import digits_readback, digits_spaced, final_digits, quantity_with_confidence
from app.domain.rules import (
    ChallanView,
    ExceptionType,
    NextAction,
    POLineView,
    RuleInput,
    evaluate,
    is_affirmative,
)
from app.domain.units import UnitError, canonical_uom, to_base

FIRST_GRN_NO = 1027


class CommitRejected(Exception):
    def __init__(self, code: str, en: str, hi: str, ta: str) -> None:
        super().__init__(en)
        self.code, self.en, self.hi, self.ta = code, en, hi, ta

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message_en": self.en, "message_hi": self.hi, "message_ta": self.ta}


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


def _n(v: Decimal | None) -> int | float | None:
    if v is None:
        return None
    v = Decimal(v)
    return int(v) if v == v.to_integral_value() else float(v)


def _ents(rows: list[Vendor] | list[Item] | list[Worker]) -> list[matching.Entity]:
    return [matching.Entity(r.id, r.name, tuple(r.aliases or ())) for r in rows]


# --------------------------------------------------------------------------- lookups


async def get_site(db: AsyncSession, code_or_id: str | int) -> Site:
    q = select(Site).where(Site.id == code_or_id) if isinstance(code_or_id, int) else \
        select(Site).where(Site.code == code_or_id)
    site = (await db.execute(q)).scalar_one()
    return site


async def _open_po_lines(db: AsyncSession, site_id: int, vendor_id: int | None = None
                         ) -> list[tuple[POLine, PurchaseOrder]]:
    q = (select(POLine, PurchaseOrder).join(PurchaseOrder, POLine.po_id == PurchaseOrder.id)
         .where(PurchaseOrder.site_id == site_id, PurchaseOrder.status == "open",
                POLine.qty_received < POLine.qty_ordered))
    if vendor_id is not None:
        q = q.where(PurchaseOrder.vendor_id == vendor_id)
    return [(r[0], r[1]) for r in (await db.execute(q)).all()]


async def stock_status(db: AsyncSession, site_id: int, item_id: int) -> dict[str, Any] | None:
    sp = (await db.execute(select(StockParam).where(StockParam.site_id == site_id, StockParam.item_id == item_id))
          ).scalar_one_or_none()
    if sp is None:
        return None
    moved = (await db.execute(select(func.coalesce(func.sum(InventoryLedger.delta), 0)).where(
        InventoryLedger.site_id == site_id, InventoryLedger.item_id == item_id))).scalar_one()
    stock = Decimal(sp.opening_stock) + Decimal(moved)
    days = (stock / Decimal(sp.avg_daily_use)) if sp.avg_daily_use else None
    return {"stock": _n(stock), "avg_daily_use": _n(sp.avg_daily_use),
            "days_left": round(float(days), 1) if days is not None else None,
            "low": days is not None and days < 4}


# --------------------------------------------------------------------------- match -> draft


def _item_compatible(text: str | None, item_id: int, items: list[matching.Entity]) -> bool | None:
    """Does the challan's item text fit the spoken item? Ties ("PPC Cement" ~ OPC/PPC via 'cement') count as yes."""
    m = matching.match(text, items)
    if not m.candidates or m.candidates[0].score < matching.MATCH_THRESHOLD:
        return None
    top = m.candidates[0].score
    near = {c.id for c in m.candidates if c.score >= top - matching.AMBIGUITY_MARGIN}
    return item_id in near


def _challan_view(challan: dict[str, Any] | None, item: Item | None, items: list[matching.Entity]
                  ) -> tuple[ChallanView | None, dict[str, Any] | None]:
    """Turn the vision JSON into a ChallanView in the item's base uom."""
    if not challan:
        return None, None
    lines = challan.get("lines") or []
    line: dict[str, Any] | None = None
    if item is not None:
        for ln in lines:
            if _item_compatible(ln.get("item"), item.id, items) is True:
                line = ln
                break
    if line is None and lines:
        line = lines[0]
    qty = rate = None
    same: bool | None = None
    if line and item is not None:
        try:
            if line.get("qty") is not None:
                qty = to_base(Decimal(str(line["qty"])), line.get("uom"), item.uom, category=item.category)
        except UnitError:
            qty = None
        if line.get("rate") is not None:
            rate = Decimal(str(line["rate"]))
            if line.get("uom") and canonical_uom(line.get("uom")) not in (None, item.uom):
                with contextlib.suppress(UnitError):  # rate per ton -> per kg etc.
                    rate = rate / to_base(Decimal(1), line.get("uom"), item.uom, category=item.category)
        same = _item_compatible(line.get("item"), item.id, items)
    view = ChallanView(challan_no=(str(challan.get("challan_no")) if challan.get("challan_no") else None),
                       qty=qty, item_same_as_spoken=same, item_text=(line or {}).get("item"), rate=rate,
                       truck_no=challan.get("truck_no"), confidence=challan.get("confidence"))
    return view, line


async def match_delivery(
    db: AsyncSession, *, site_id: int, session_id: str, created_by: str,
    vendor: str | None, item: str | None, qty: float | Decimal | None, uom: str | None, challan_no: str | None,
    transcript: str | None = None, model_confidence: float | None = None, challan: dict[str, Any] | None = None,
    truck_no_photo: str | None = None, photo_id: str | None = None, qty_confirmed: bool = False,
    challan_confirmed: bool = False, policy: Policy = Policy(),
) -> dict[str, Any]:
    vendors = list((await db.execute(select(Vendor))).scalars())
    items = list((await db.execute(select(Item))).scalars())
    v_ents, i_ents = _ents(vendors), _ents(items)

    vm = matching.match(vendor, v_ents)
    im = matching.match(item, i_ents)
    item_inferred = False
    # Use the vendor's open POs to resolve or infer the item ("Ambuja ka 380 bag" -> Cement OPC 53).
    if vm.matched and vm.best is not None and not im.matched:
        po_items = {pl.item_id for pl, _ in await _open_po_lines(db, site_id, vm.best.id)}
        cand_ids = {c.id for c in im.candidates if c.score >= matching.MATCH_THRESHOLD - 10} if item else po_items
        hits = po_items & cand_ids
        if len(hits) == 1:
            iid = hits.pop()
            it = next(i for i in items if i.id == iid)
            im = matching.MatchOutcome(matching.Candidate(it.id, it.name, 100.0),
                                       (matching.Candidate(it.id, it.name, 100.0),), False)
            item_inferred = item is None or not item.strip()

    v_row = next((v for v in vendors if vm.best and v.id == vm.best.id), None) if vm.matched else None
    i_row = next((i for i in items if im.best and i.id == im.best.id), None) if im.matched else None

    q_raw = Decimal(str(qty)) if qty is not None else None
    q_base: Decimal | None = None
    unit_error = None
    if q_raw is not None and i_row is not None:
        try:
            q_base = to_base(q_raw, uom, i_row.uom, category=i_row.category)
        except UnitError as e:
            unit_error = str(e)
    elif q_raw is not None:
        q_base = q_raw

    challan_no = "".join(ch for ch in (challan_no or "") if ch.isalnum()) or None
    cview, _ = _challan_view(challan, i_row, i_ents)

    po_view = None
    po_line_row: POLine | None = None
    po_no = None
    max_rate = None
    if v_row and i_row:
        lines = [(pl, po) for pl, po in await _open_po_lines(db, site_id, v_row.id) if pl.item_id == i_row.id]
        today = date.today()
        lines.sort(key=lambda t: (t[0].scheduled_date != today, t[0].id))
        if lines:
            po_line_row, po = lines[0]
            po_no = po.po_no
            po_view = POLineView(po.po_no, po_line_row.id, Decimal(po_line_row.qty_ordered),
                                 Decimal(po_line_row.qty_received), Decimal(po_line_row.rate),
                                 Decimal(po_line_row.tolerance_pct),
                                 Decimal(po_line_row.scheduled_qty) if po_line_row.scheduled_qty is not None else None)
        rc = (await db.execute(select(RateContract).where(RateContract.vendor_id == v_row.id,
                                                          RateContract.item_id == i_row.id))).scalars().first()
        max_rate = Decimal(rc.max_rate) if rc else None

    dup_grn = None
    if v_row and challan_no:
        d = (await db.execute(select(Delivery).where(Delivery.posted_key == f"{v_row.id}:{challan_no}"))
             ).scalar_one_or_none()
        dup_grn = str(d.grn_no) if d else None

    inp = RuleInput(vendor=vm, item=im, qty=q_base, uom=i_row.uom if i_row else (uom or ""),
                    challan_no=challan_no, qty_spoken_raw=q_raw, unit_error=unit_error,
                    model_confidence=model_confidence, transcript=transcript, challan=cview,
                    truck_no_photo=truck_no_photo, po_line=po_view, max_rate=max_rate, duplicate_of_grn=dup_grn,
                    qty_confirmed=qty_confirmed, challan_confirmed=challan_confirmed,
                    shortage_auto_accept_inr=policy.shortage_auto_accept_inr)
    ev = evaluate(inp)

    readback: dict[str, Any] = {
        "vendor": v_row.name if v_row else None,
        "item": i_row.name if i_row else None,
        "item_inferred_from_po": item_inferred,
        "qty": _n(q_base), "uom": inp.uom,
        "qty_as_spoken": f"{_n(q_raw)} {uom}" if q_raw is not None and uom and canonical_uom(uom) != inp.uom else None,
        "po_no": po_no,
        "po_open_qty": _n(po_view.open_qty) if po_view else None,
        "po_expected_today": _n(po_view.scheduled_qty) if po_view else None,
        "challan_qty": _n(cview.qty) if cview else None,
        "challan_no": challan_no,
        "challan_digits": digits_spaced(challan_no) if challan_no else None,
        "challan_words_hi": digits_readback(challan_no, "hi") if challan_no else None,
        "challan_words_ta": digits_readback(challan_no, "ta") if challan_no else None,
        "challan_words_en": digits_readback(challan_no, "en") if challan_no else None,
        "needs_pm": ev.next_action == NextAction.POST_WITH_APPROVAL,
    }
    out: dict[str, Any] = {"ok": True, **ev.as_dict(), "readback": readback,
                           "candidates": {"vendor": [c.__dict__ for c in vm.candidates[:2]],
                                          "item": [c.__dict__ for c in im.candidates[:2]]}}
    if dup_grn:
        out["original_grn"] = dup_grn

    if ev.next_action in (NextAction.PROCEED, NextAction.POST_WITH_APPROVAL) and v_row and i_row and q_base \
            and challan_no:
        for old in (await db.execute(select(Delivery).where(Delivery.session_id == session_id,
                                                            Delivery.status == "draft"))).scalars():
            old.status = "discarded"
        d = Delivery(site_id=site_id, vendor_id=v_row.id, item_id=i_row.id,
                     po_line_id=po_line_row.id if po_line_row else None, challan_no=challan_no,
                     truck_no=(cview.truck_no if cview else None) or truck_no_photo, photo_id=photo_id,
                     status="draft", session_id=session_id, created_by=created_by, uom=i_row.uom,
                     qty_spoken=q_base, qty_challan=cview.qty if cview else None,
                     qty_po_open=po_view.open_qty if po_view else None, qty_accepted=q_base,
                     rate=(cview.rate if cview and cview.rate else (po_view.rate if po_view else None)),
                     next_action=ev.next_action.name, readback=readback, evaluation=ev.as_dict(),
                     evidence={"transcript_match": transcript, "photo_id": photo_id})
        db.add(d)
        await db.flush()
        out["draft_id"] = f"D-{d.id}"
    await db.commit()
    return out


# --------------------------------------------------------------------------- commit (improvement A)


def _check_confirmation(confirmation_text: str | None, user_transcript: str | None, tapped: bool,
                        policy: Policy) -> None:
    """Improvement A. The USER's own words (server-side transcript) must be a clear yes; the model's
    confirmation_text must not contain a negation. Without a transcript (text tests), the model text must be a yes."""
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
        if not is_affirmative(user_transcript):
            raise CommitRejected("transcript_not_affirmative", "Your words were not a clear yes. Not saved.",
                                 "Aapne saaf haan nahi bola. Entry save nahi hui.",
                                 "Neenga theliva aamaa sollala. Save aagala.")
    elif not is_affirmative(confirmation_text):
        raise CommitRejected("not_affirmative", "I need a clear yes before saving.",
                             "Save karne se pehle saaf 'haan' chahiye.", "Save panna 'aamaa' sollunga.")


def _has_negation(text: str) -> bool:
    from app.domain.rules import _NEGATE

    return any(w.strip(".,!?।") in _NEGATE for w in text.lower().split())


def _check_no_conflicting_numbers(user_transcript: str | None, d: Delivery, tapped: bool) -> None:
    """A 'yes' that carries a DIFFERENT number is a correction, not a confirmation ("haan... challan 2681")."""
    if tapped or not user_transcript:
        return
    digits = final_digits(user_transcript)
    if digits and len(digits) >= 3 and digits != d.challan_no:
        raise CommitRejected("conflicting_challan", f"You said challan {digits}, the entry has {d.challan_no}. Not saved.",
                             f"Aapne challan {digits} bola, entry mein {d.challan_no} hai. Save nahi kiya.",
                             f"Neenga challan {digits} sonneenga, entry-la {d.challan_no}. Save pannala.")
    q, confident = quantity_with_confidence(user_transcript)  # "kar do" is a verb, not 2: only unit-tagged counts
    spoken = str((d.readback or {}).get("qty_as_spoken") or "")
    if confident and q is not None and q not in (Decimal(d.qty_accepted), Decimal(d.qty_spoken)) \
            and not spoken.startswith(f"{q.normalize():f} "):
        raise CommitRejected("conflicting_qty", f"You said {q}, the entry has {d.qty_accepted}. Not saved.",
                             f"Aapne {q} bola, entry mein {d.qty_accepted} hai. Save nahi kiya.",
                             f"Neenga {q} sonneenga, entry-la {d.qty_accepted}. Save pannala.")


def _parse_draft_id(draft_id: str) -> tuple[str, int]:
    try:
        kind, num = draft_id.strip().upper().split("-", 1)
        return kind, int(num)
    except ValueError as e:
        raise CommitRejected("bad_draft", "Unknown draft.", "Ye entry nahi mili.", "Indha entry illa.") from e


async def commit_entry(db: AsyncSession, *, draft_id: str, session_id: str, confirmation_text: str | None,
                       user_transcript: str | None = None, tapped: bool = False,
                       geo: dict[str, Any] | None = None, policy: Policy = Policy()) -> dict[str, Any]:
    try:
        kind, num = _parse_draft_id(draft_id)
        if kind == "D":
            return await _commit_delivery(db, num, session_id, confirmation_text, user_transcript, tapped, geo, policy)
        if kind in ("A", "E"):
            return await _commit_simple(db, num, session_id, confirmation_text, user_transcript, tapped, policy)
        raise CommitRejected("bad_draft", "Unknown draft.", "Ye entry nahi mili.", "Indha entry illa.")
    except CommitRejected as r:
        await db.rollback()
        return r.as_dict()


async def _commit_delivery(db: AsyncSession, did: int, session_id: str, confirmation_text: str | None,
                           user_transcript: str | None, tapped: bool, geo: dict[str, Any] | None,
                           policy: Policy) -> dict[str, Any]:
    d = await db.get(Delivery, did)
    if d is None or d.session_id != session_id:
        raise CommitRejected("bad_draft", "Unknown draft.", "Ye entry nahi mili.", "Indha entry illa.")
    if d.status != "draft":
        raise CommitRejected(f"already_{d.status}", f"This entry is already {d.status}.",
                             f"Ye entry pehle se {d.status} hai.", f"Indha entry already {d.status}.")
    created = _aware(d.created_at)
    if created and _now() - created > timedelta(seconds=policy.draft_stale_seconds):
        d.status = "discarded"
        await db.commit()
        raise CommitRejected("stale", "That read-back is too old. Let's do it again.",
                             "Ye entry purani ho gayi, dobara bataiye.", "Indha entry pazhasu, thirumba sollunga.")
    if d.next_action not in (NextAction.PROCEED.name, NextAction.POST_WITH_APPROVAL.name):
        raise CommitRejected("not_postable", "This entry cannot be posted.", "Ye entry post nahi ho sakti.",
                             "Indha entry post panna mudiyaadhu.")
    _check_confirmation(confirmation_text, user_transcript, tapped, policy)
    _check_no_conflicting_numbers(user_transcript, d, tapped)

    grn = (await db.execute(select(func.max(Delivery.grn_no)))).scalar_one()
    d.grn_no = max(int(grn or 0) + 1, FIRST_GRN_NO)
    d.posted_key = f"{d.vendor_id}:{d.challan_no}"
    d.status = "posted"
    d.posted_at = _now()
    d.evidence = {**(d.evidence or {}), "confirmation_text": confirmation_text, "confirm_transcript": user_transcript,
                  "tapped": tapped, "geo": geo, "confirmed_at": d.posted_at.isoformat()}
    db.add(InventoryLedger(site_id=d.site_id, item_id=d.item_id, delta=d.qty_accepted, ref_type="grn", ref_id=d.id))
    if d.po_line_id:
        pl = await db.get(POLine, d.po_line_id)
        if pl:
            pl.qty_received = Decimal(pl.qty_received) + Decimal(d.qty_accepted)

    pending = []
    for exc in (d.evaluation or {}).get("exceptions", []):
        auto = bool(exc.get("data", {}).get("auto_accepted"))
        if exc["next_action"] == NextAction.POST_WITH_APPROVAL.name or auto:
            rec = ExceptionRecord(delivery_id=d.id, type=exc["type"], severity=exc["severity"], details=exc,
                                  status="auto_accepted" if auto else "open")
            db.add(rec)
            if not auto:
                pending.append(exc["type"])
            if exc["type"] == ExceptionType.SHORTAGE.value:
                v = await db.get(Vendor, d.vendor_id)
                if v:
                    v.reliability_score = round(max(0.0, v.reliability_score - 0.05), 2)
    d.approval_status = "pending" if pending else ("auto_accepted" if (d.evaluation or {}).get("auto_accepted")
                                                   else "none")
    try:
        await db.flush()
    except IntegrityError as e:
        await db.rollback()
        raise CommitRejected("duplicate", "This challan was just posted.", "Ye challan abhi post ho chuka hai.",
                             "Indha challan ippo thaan post aachu.") from e
    stock = await stock_status(db, d.site_id, d.item_id)
    await db.commit()
    return {"ok": True, "status": "posted", "grn_no": d.grn_no, "delivery_id": d.id,
            "approval_status": d.approval_status, "pending_exceptions": pending,
            "undo_window_seconds": policy.undo_window_seconds, "stock": stock}


async def _commit_simple(db: AsyncSession, did: int, session_id: str, confirmation_text: str | None,
                         user_transcript: str | None, tapped: bool, policy: Policy) -> dict[str, Any]:
    dr = await db.get(Draft, did)
    if dr is None or dr.session_id != session_id or dr.status != "draft":
        raise CommitRejected("bad_draft", "Unknown draft.", "Ye entry nahi mili.", "Indha entry illa.")
    _check_confirmation(confirmation_text, user_transcript, tapped, policy)
    p = dr.payload
    if dr.kind == "attendance":
        row: Attendance | CashLedger = Attendance(site_id=dr.site_id, day=date.fromisoformat(p["day"]),
                                                  total=p["total"], role_counts=p["role_counts"],
                                                  absent=p["absent"], session_id=session_id)
    else:
        row = CashLedger(site_id=dr.site_id, amount=-Decimal(str(p["amount"])), category=p["category"],
                         note=p.get("note", ""), photo_id=p.get("photo_id"), session_id=session_id)
    db.add(row)
    await db.flush()
    dr.status, dr.ref_id = "posted", row.id
    await db.commit()
    return {"ok": True, "status": "posted", "kind": dr.kind, "id": row.id, **p}


async def discard_draft(db: AsyncSession, *, session_id: str) -> int:
    n = 0
    for d in (await db.execute(select(Delivery).where(Delivery.session_id == session_id,
                                                      Delivery.status == "draft"))).scalars():
        d.status, n = "discarded", n + 1
    for dr in (await db.execute(select(Draft).where(Draft.session_id == session_id,
                                                    Draft.status == "draft"))).scalars():
        dr.status, n = "discarded", n + 1
    await db.commit()
    return n


# --------------------------------------------------------------------------- undo


async def undo_last(db: AsyncSession, *, site_id: int, created_by: str, policy: Policy = Policy()) -> dict[str, Any]:
    d = (await db.execute(select(Delivery).where(Delivery.site_id == site_id, Delivery.created_by == created_by,
                                                 Delivery.status == "posted")
                          .order_by(Delivery.posted_at.desc(), Delivery.id.desc()).limit(1))).scalar_one_or_none()
    if d is None:
        return CommitRejected("nothing_to_undo", "There is no recent entry to undo.", "Undo karne ko koi entry nahi.",
                              "Undo panna entry illa.").as_dict()
    posted = _aware(d.posted_at)
    age = (_now() - posted).total_seconds() if posted else 1e9
    if age > policy.undo_window_seconds:
        return CommitRejected("undo_window_passed",
                              f"GRN {d.grn_no} is older than {policy.undo_window_seconds // 60} minutes; ask the PM.",
                              f"GRN {d.grn_no} {policy.undo_window_seconds // 60} minute se purana hai, PM se boliye.",
                              f"GRN {d.grn_no} {policy.undo_window_seconds // 60} nimisham munnaadi, PM-kitta sollunga.",
                              ).as_dict()
    d.status, d.reversed_at, d.posted_key = "reversed", _now(), None
    db.add(InventoryLedger(site_id=d.site_id, item_id=d.item_id, delta=-Decimal(d.qty_accepted),
                           ref_type="grn_reversal", ref_id=d.id))
    if d.po_line_id:
        pl = await db.get(POLine, d.po_line_id)
        if pl:
            pl.qty_received = Decimal(pl.qty_received) - Decimal(d.qty_accepted)
    for e in (await db.execute(select(ExceptionRecord).where(ExceptionRecord.delivery_id == d.id))).scalars():
        if e.status in ("open", "auto_accepted"):
            e.status = "void"
    if d.approval_status == "pending":
        d.approval_status = "void"
    await db.commit()
    return {"ok": True, "status": "reversed", "grn_no": d.grn_no, "delivery_id": d.id,
            "compensating_delta": -_n(Decimal(d.qty_accepted)) if d.qty_accepted is not None else None,  # type: ignore[operator]
            "age_seconds": round(age, 1)}


# --------------------------------------------------------------------------- PM approvals


async def decide_approval(db: AsyncSession, *, delivery_id: int, decision: str, by: str,
                          note: str | None = None) -> dict[str, Any]:
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be approved|rejected")
    d = await db.get(Delivery, delivery_id)
    if d is None or d.approval_status != "pending":
        return {"ok": False, "code": "not_pending"}
    now = _now()
    for e in (await db.execute(select(ExceptionRecord).where(ExceptionRecord.delivery_id == d.id,
                                                             ExceptionRecord.status == "open"))).scalars():
        e.status, e.decided_by, e.decided_at, e.note = decision, by, now, note
    d.approval_status = decision
    d.payment_hold = decision == "rejected"
    await db.commit()
    return {"ok": True, "delivery_id": d.id, "grn_no": d.grn_no, "decision": decision, "by": by, "note": note,
            "payment_hold": d.payment_hold}


async def check_approval(db: AsyncSession, *, delivery_id: int) -> dict[str, Any]:
    d = await db.get(Delivery, delivery_id)
    if d is None:
        return {"ok": False, "code": "not_found"}
    recs = list((await db.execute(select(ExceptionRecord).where(ExceptionRecord.delivery_id == d.id))).scalars())
    return {"ok": True, "grn_no": d.grn_no, "approval_status": d.approval_status, "payment_hold": d.payment_hold,
            "decisions": [{"type": r.type, "status": r.status, "by": r.decided_by, "note": r.note} for r in recs]}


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
    payload = {"day": (day or date.today()).isoformat(), "total": int(total), "role_counts": roles,
               "absent": absent, "roster_size": len(workers)}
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


# --------------------------------------------------------------------------- context + summaries


async def site_context(db: AsyncSession, site_id: int) -> dict[str, Any]:
    site = await db.get(Site, site_id)
    assert site is not None
    vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
    items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
    today = date.today()
    pos = []
    for pl, po in await _open_po_lines(db, site_id):
        v, it = vendors[po.vendor_id], items[pl.item_id]
        pos.append({"po_no": po.po_no, "vendor": v.name, "item": it.name, "uom": it.uom,
                    "open_qty": _n(Decimal(pl.qty_ordered) - Decimal(pl.qty_received)), "rate": _n(pl.rate),
                    "expected_today": _n(pl.scheduled_qty) if pl.scheduled_date == today else None})
    used_vendor_ids = {vendors_id for vendors_id in {v.id for v in vendors.values()}}
    workers = list((await db.execute(select(Worker).where(Worker.site_id == site_id))).scalars())
    return {
        "site": {"id": site.id, "code": site.code, "name": site.name, "city": site.city,
                 "language": site.language_pref, "supervisor": site.supervisor, "pm": site.pm_name},
        "vendors": [{"name": vendors[i].name, "aliases": vendors[i].aliases} for i in sorted(used_vendor_ids)],
        "items": [{"name": i.name, "uom": i.uom, "aliases": i.aliases} for i in items.values()],
        "open_po_lines": pos,
        "expected_today": [p for p in pos if p["expected_today"]],
        "workers": [{"name": w.name, "role": w.role, "aliases": w.aliases} for w in workers],
    }


async def today_summary(db: AsyncSession, site_id: int, day: date | None = None) -> dict[str, Any]:
    day = day or date.today()
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    end = start + timedelta(days=1)
    vendors = {v.id: v.name for v in (await db.execute(select(Vendor))).scalars()}
    items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
    dels = list((await db.execute(select(Delivery).where(Delivery.site_id == site_id,
                                                         Delivery.status.in_(["posted", "reversed"]),
                                                         Delivery.posted_at >= start, Delivery.posted_at < end)
                                  .order_by(Delivery.posted_at))).scalars())
    att = (await db.execute(select(Attendance).where(Attendance.site_id == site_id, Attendance.day == day)
                            .order_by(Attendance.id.desc()))).scalars().first()
    cash = list((await db.execute(select(CashLedger).where(CashLedger.site_id == site_id,
                                                           CashLedger.created_at >= start,
                                                           CashLedger.created_at < end))).scalars())
    return {
        "day": day.isoformat(),
        "deliveries": [{"grn_no": d.grn_no, "vendor": vendors[d.vendor_id], "item": items[d.item_id].name,
                        "qty": _n(d.qty_accepted), "uom": d.uom, "status": d.status,
                        "approval_status": d.approval_status} for d in dels],
        "exceptions_pending": sum(1 for d in dels if d.approval_status == "pending" and d.status == "posted"),
        "attendance": {"total": att.total, "role_counts": att.role_counts, "absent": att.absent} if att else None,
        "petty_cash_spent": _n(-sum((Decimal(c.amount) for c in cash), Decimal(0))),
    }
