"""REST + SSE endpoints for the three views (/site, /pm, /console)."""

from __future__ import annotations

import asyncio
import json
import statistics
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.domain.models import Delivery, ExceptionRecord, Item, Site, Vendor
from app.services import approvals, photos
from app.services.events import bus

router = APIRouter(prefix="/api")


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
        rows = (await db.execute(select(Site))).scalars()
        return [{"code": r.code, "name": r.name, "city": r.city, "language": r.language_pref,
                 "supervisor": r.supervisor, "pm": r.pm_name} for r in rows]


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


async def _delivery_card(db: Any, d: Delivery, vendors: dict[int, Vendor], items: dict[int, Item]) -> dict[str, Any]:
    exc = list((await db.execute(select(ExceptionRecord).where(ExceptionRecord.delivery_id == d.id))).scalars())
    v = vendors[d.vendor_id]
    since = datetime.now(UTC) - timedelta(days=30)
    past_short = (await db.execute(select(func.count(ExceptionRecord.id)).join(Delivery).where(
        Delivery.vendor_id == d.vendor_id, ExceptionRecord.type == "SHORTAGE", Delivery.id != d.id,
        ExceptionRecord.created_at >= since))).scalar_one()
    return {
        "delivery_id": d.id, "grn_no": d.grn_no, "status": d.status, "approval_status": d.approval_status,
        "payment_hold": d.payment_hold, "vendor": v.name, "vendor_reliability": v.reliability_score,
        "vendor_shortages_30d": past_short, "item": items[d.item_id].name, "uom": d.uom,
        "qty_accepted": float(d.qty_accepted), "qty_challan": float(d.qty_challan) if d.qty_challan else None,
        "po_expected": d.readback.get("po_expected_today"), "po_no": d.readback.get("po_no"),
        "challan_no": d.challan_no, "truck_no": d.truck_no, "photo_id": d.photo_id, "created_by": d.created_by,
        "posted_at": d.posted_at.isoformat() if d.posted_at else None, "evidence": d.evidence,
        "exceptions": [{"id": e.id, "type": e.type, "status": e.status, "message_en": e.details.get("message_en"),
                        "message_hi": e.details.get("message_hi"), "data": e.details.get("data", {}),
                        "decided_by": e.decided_by, "note": e.note} for e in exc],
    }


@router.get("/approvals")
async def list_approvals(site: str | None = None, include_decided: bool = True) -> list[dict[str, Any]]:
    async with session_factory()() as db:
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        statuses = ["pending", "approved", "rejected"] if include_decided else ["pending"]
        q = select(Delivery).where(Delivery.approval_status.in_(statuses), Delivery.session_id != "seed")
        if site:
            sid = (await ledger.get_site(db, site)).id
            q = q.where(Delivery.site_id == sid)
        rows = list((await db.execute(q.order_by(desc(Delivery.posted_at)).limit(30))).scalars())
        sites = {s.id: s for s in (await db.execute(select(Site))).scalars()}
        out = []
        for d in rows:
            card = await _delivery_card(db, d, vendors, items)
            card["site"] = sites[d.site_id].name
            out.append(card)
        return out


class Decision(BaseModel):
    decision: str
    by: str = "PM"
    note: str | None = None


@router.post("/approvals/{delivery_id}")
async def decide(delivery_id: int, body: Decision) -> dict[str, Any]:
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved|rejected")
    r = await approvals.decide(delivery_id, body.decision, body.by, body.note)
    if not r.get("ok"):
        raise HTTPException(409, r.get("code", "not_pending"))
    return r


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    k = max(0, min(len(vals) - 1, round(p / 100 * (len(vals) - 1))))
    return vals[k]


@router.get("/console/state")
async def console_state(site: str = "PNQ-B") -> dict[str, Any]:
    async with session_factory()() as db:
        st = await ledger.get_site(db, site)
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        dels = list((await db.execute(select(Delivery).where(Delivery.site_id == st.id,
                                                             Delivery.status.in_(["posted", "reversed"]))
                                      .order_by(desc(Delivery.posted_at)).limit(15))).scalars())
        cards = [await _delivery_card(db, d, vendors, items) for d in dels]
        stock = []
        for it in items.values():
            s = await ledger.stock_status(db, st.id, it.id)
            if s:
                stock.append({"item": it.name, "uom": it.uom, **s})
        summary = await ledger.today_summary(db, st.id)
    lat = [e["latency_ms"] for e in bus.history if e["kind"] == "latency" and e.get("latency_ms")]
    live_dels = [c for c in cards if c["evidence"] and not c["evidence"].get("seed")]
    exc_caught = sum(len(c["exceptions"]) for c in live_dels)
    commits = [e for e in bus.history if e["kind"] == "commit"]
    auto = sum(1 for c in live_dels if c["status"] == "posted" and c["approval_status"] in ("none", "auto_accepted"))
    return {
        "site": {"code": st.code, "name": st.name, "city": st.city},
        "deliveries": cards, "stock": stock, "today": summary,
        "kpis": {
            "entries_today": len(summary["deliveries"]),
            "auto_completed_pct": round(100 * auto / len(live_dels)) if live_dels else None,
            "exceptions_caught": exc_caught,
            "commit_attempts": len(commits),
            "commits_rejected": sum(1 for c in commits if not c.get("ok")),
            "latency_n": len(lat),
            "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
            "latency_mean_ms": round(statistics.mean(lat)) if lat else None,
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
