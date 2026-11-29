"""REST + SSE endpoints for the three views (/site, /pm, /console)."""

from __future__ import annotations

import asyncio
import json
import statistics
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.domain.models import (
    GRN,
    Approval,
    AuditEvent,
    GRNLine,
    Item,
    POLine,
    POSchedule,
    PurchaseOrder,
    Site,
    User,
    Vendor,
)
from app.services import approvals, photos
from app.services.events import bus

router = APIRouter(prefix="/api")


def _n(v: Any) -> Any:
    if v is None:
        return None
    d = Decimal(str(v))
    return int(d) if d == d.to_integral_value() else float(d)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


@router.get("/health")
async def health() -> dict[str, Any]:
    s = get_settings()
    async with session_factory()() as db:
        n = (await db.execute(select(func.count(Site.id)))).scalar_one()
    return {"ok": True, "sites": n, "live_model": s.live_model, "vision_model": s.vision_model,
            "vad_silence_ms": s.vad_silence_duration_ms, "vad_end_sensitivity": s.vad_end_sensitivity}


@router.get("/sites")
async def sites() -> list[dict[str, Any]]:
    async with session_factory()() as db:
        out = []
        for r in (await db.execute(select(Site))).scalars():
            sups = [u.name for u in (await db.execute(select(User).where(User.site_id == r.id,
                                                                          User.role == "supervisor"))).scalars()]
            out.append({"code": r.code, "name": r.name, "city": r.city, "language": r.language_pref,
                        "pm": await ledger.site_pm(db, r.id), "supervisors": sups})
        return out


@router.get("/users")
async def users(role: str | None = None, site: str | None = None) -> list[dict[str, Any]]:
    async with session_factory()() as db:
        q = select(User, Site).join(Site, User.site_id == Site.id, isouter=True).where(User.active.is_(True))
        if role:
            q = q.where(User.role == role)
        if site:
            q = q.where(Site.code == site)
        return [{"id": u.id, "name": u.name, "role": u.role, "site": s.code if s else None, "phone": u.phone}
                for u, s in (await db.execute(q.order_by(User.name))).all()]


class NewUser(BaseModel):
    name: str
    role: str = "supervisor"
    site: str = "PNQ-B"


@router.post("/users")
async def create_user(body: NewUser) -> dict[str, Any]:
    if body.role not in ("supervisor", "pm", "accounts"):
        raise HTTPException(400, "bad role")
    async with session_factory()() as db:
        site = await ledger.get_site(db, body.site)
        u = await ledger.get_or_create_user(db, body.name, body.role, site.id)
        await db.commit()
        return {"id": u.id, "name": u.name, "role": u.role, "site": body.site}


@router.post("/photos")
async def upload_photo(file: UploadFile = File(...), kind: str = Form("challan")) -> dict[str, Any]:
    data = await file.read()
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(413, "photo too large")
    pid = await photos.save_photo(data, file.content_type or "image/jpeg")
    return {"photo_id": pid, "kind": kind}


@router.get("/photos/{pid}")
async def get_photo(pid: str) -> Response:
    try:
        data, mime = await photos.load_photo(pid)
    except FileNotFoundError as e:
        raise HTTPException(404) from e
    return Response(data, media_type=mime, headers={"Cache-Control": "max-age=3600"})


async def _grn_card(db: Any, g: GRN, vendors: dict[int, Vendor]) -> dict[str, Any]:
    v = vendors[g.vendor_id]
    since = datetime.now(UTC) - timedelta(days=30)
    past_issues = (await db.execute(select(func.count(Approval.id)).join(GRN, Approval.grn_id == GRN.id).where(
        GRN.vendor_id == g.vendor_id, GRN.id != g.id, Approval.requested_at >= since))).scalar_one()
    return {
        "grn_id": g.id, "delivery_id": g.id, "grn_no": g.grn_no, "status": g.status,
        "approval_status": g.approval_status, "payment_hold": g.payment_hold, "vendor": v.name,
        "vendor_reliability": v.reliability_score, "vendor_issues_30d": past_issues,
        "challan_no": g.challan_no, "truck_no": g.truck_no, "photo_id": g.photo_id, "created_by": g.created_by,
        "posted_at": _iso(g.posted_at), "value_inr": _n(g.value_inr), "evidence": g.evidence,
        "lines": g.readback.get("lines", []),
        "item": (g.readback.get("lines") or [{}])[0].get("item"),
        "qty": (g.readback.get("lines") or [{}])[0].get("qty"),
        "uom": (g.readback.get("lines") or [{}])[0].get("uom"),
    }


@router.get("/approvals")
async def list_approvals(site: str | None = None, status: str = "all", limit: int = 40) -> list[dict[str, Any]]:
    async with session_factory()() as db:
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        sites_ = {s.id: s for s in (await db.execute(select(Site))).scalars()}
        q = select(Approval)
        if status == "pending":
            q = q.where(Approval.status == "pending")
        elif status == "decided":
            q = q.where(Approval.status.in_(["approved", "rejected"]))
        else:
            q = q.where(Approval.status != "void")
        if site:
            q = q.where(Approval.site_id == (await ledger.get_site(db, site)).id)
        out = []
        for ap in (await db.execute(q.order_by(desc(Approval.requested_at)).limit(limit))).scalars():
            g = await db.get(GRN, ap.grn_id)
            card = await _grn_card(db, g, vendors)
            out.append({**card, "approval_id": ap.id, "approval": {
                "status": ap.status, "reasons": ap.reasons, "summary": ap.summary,
                "value_at_risk_inr": _n(ap.value_at_risk_inr), "requested_by": ap.requested_by,
                "assigned_to": ap.assigned_to, "decided_by": ap.decided_by, "note": ap.note,
                "requested_at": _iso(ap.requested_at), "decided_at": _iso(ap.decided_at)},
                "site": sites_[ap.site_id].name, "site_code": sites_[ap.site_id].code})
        return out


class Decision(BaseModel):
    decision: str
    by: str = "PM"
    note: str | None = None


@router.post("/approvals/{approval_id}")
async def decide(approval_id: int, body: Decision) -> dict[str, Any]:
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved|rejected")
    async with session_factory()() as db:
        u = (await db.execute(select(User).where(User.name == body.by))).scalars().first()
    r = await approvals.decide(approval_id, body.decision, body.by, body.note, by_id=u.id if u else None)
    if not r.get("ok"):
        raise HTTPException(409, r.get("code", "not_pending"))
    return r


@router.get("/audit")
async def audit_feed(site: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    async with session_factory()() as db:
        q = select(AuditEvent)
        if site:
            q = q.where(AuditEvent.site_id == (await ledger.get_site(db, site)).id)
        rows = (await db.execute(q.order_by(desc(AuditEvent.created_at), desc(AuditEvent.id)).limit(limit))).scalars()
        return [{"id": a.id, "at": _iso(a.created_at), "actor": a.actor, "action": a.action, "summary": a.summary}
                for a in rows]


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return vals[max(0, min(len(vals) - 1, round(p / 100 * (len(vals) - 1))))]


@router.get("/console/state")
async def console_state(site: str = "PNQ-B") -> dict[str, Any]:
    async with session_factory()() as db:
        st = await ledger.get_site(db, site)
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        grns = list((await db.execute(select(GRN).where(GRN.site_id == st.id, GRN.status.in_(["posted", "reversed"]))
                                      .order_by(desc(GRN.grn_no)).limit(12))).scalars())
        cards = [await _grn_card(db, g, vendors) for g in grns]
        stock = []
        for it in items.values():
            s = await ledger.stock_status(db, st.id, it.id)
            if s:
                stock.append({"item": it.name, "uom": it.uom, **s})
        summary = await ledger.today_summary(db, st.id)
        # today's delivery plan: instalments due today vs received
        plan = []
        rows = (await db.execute(select(POSchedule, POLine, PurchaseOrder).join(POLine, POSchedule.po_line_id == POLine.id)
                                 .join(PurchaseOrder, POLine.po_id == PurchaseOrder.id)
                                 .where(PurchaseOrder.site_id == st.id, POSchedule.due_date == date.today()))).all()
        for sc, pl, po in rows:
            plan.append({"vendor": vendors[po.vendor_id].name, "item": items[pl.item_id].name, "uom": items[pl.item_id].uom,
                         "due": _n(sc.qty), "received": _n(sc.qty_received), "status": sc.status, "po_no": po.po_no})
        pending = (await db.execute(select(func.count(Approval.id)).where(Approval.site_id == st.id,
                                                                          Approval.status == "pending"))).scalar_one()
        month_ago = datetime.now(UTC) - timedelta(days=30)
        caught = list((await db.execute(select(Approval).where(Approval.site_id == st.id,
                                                              Approval.requested_at >= month_ago))).scalars())
        saved = sum((Decimal(a.value_at_risk_inr) for a in caught if a.status in ("approved", "rejected")), Decimal(0))
        lines_today = (await db.execute(select(func.count(GRNLine.id)).join(GRN).where(
            GRN.site_id == st.id, GRN.session_id != "seed", GRN.status == "posted"))).scalar_one()
    lat = [e["latency_ms"] for e in bus.history if e["kind"] == "latency" and e.get("latency_ms")]
    commits = [e for e in bus.history if e["kind"] == "commit"]
    return {
        "site": {"code": st.code, "name": st.name, "city": st.city},
        "grns": cards, "deliveries": cards, "stock": stock, "today": summary, "plan": plan,
        "kpis": {
            "entries_today": len([d for d in summary["deliveries"] if d["status"] == "posted"]),
            "value_today_inr": summary["value_received_inr"],
            "pending_approvals": pending,
            "exceptions_30d": len(caught), "value_flagged_30d_inr": _n(saved),
            "voice_lines_posted": lines_today,
            "commit_attempts": len(commits), "commits_refused": sum(1 for c in commits if not c.get("ok")),
            "latency_n": len(lat), "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
            "latency_mean_ms": round(statistics.mean(lat)) if lat else None,
            "latencies": lat[-40:],
        },
    }


@router.get("/events")
async def events(request: Request, replay: int = 200) -> StreamingResponse:
    q = bus.subscribe()

    async def gen() -> AsyncIterator[str]:
        try:
            for e in list(bus.history)[-replay:]:
                yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    e = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ResetBody(BaseModel):
    pin: str


@router.post("/demo/reset")
async def demo_reset(body: ResetBody) -> dict[str, Any]:
    if body.pin != get_settings().demo_pin:
        raise HTTPException(403, "bad pin")
    from app.db import base
    from app.db.seed import seed

    await base.drop_all()
    await base.create_all()
    async with session_factory()() as db:
        await seed(db)
    bus.history.clear()
    bus.publish("demo_reset")
    return {"ok": True}
