"""Approval routing: publish to Pub/Sub (munshi-exceptions) and the live event bus; route PM decisions back to the
supervisor's live session so Munshi speaks the outcome."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.agent.state import SESSIONS
from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.services.events import bus

log = logging.getLogger("munshi.approvals")
_publisher: Any = None


def _publish_pubsub(payload: dict[str, Any]) -> None:
    global _publisher
    s = get_settings()
    if not s.pubsub_enabled:
        return
    try:
        from google.cloud import pubsub_v1

        if _publisher is None:
            _publisher = pubsub_v1.PublisherClient()
        topic = _publisher.topic_path(s.google_cloud_project, s.pubsub_topic)
        _publisher.publish(topic, json.dumps(payload).encode(), kind=payload["kind"]).result(timeout=5)
    except Exception as e:  # pragma: no cover - never block the voice path
        log.warning("pubsub publish failed: %s", e)


async def request(grn_id: int, site_code: str, session_id: str) -> None:
    payload = {"kind": "approval_requested", "grn_id": grn_id, "site": site_code, "session_id": session_id}
    bus.publish("approval_requested", grn_id=grn_id, delivery_id=grn_id, site=site_code, session_id=session_id)
    await asyncio.to_thread(_publish_pubsub, payload)
    try:
        await alert_new(grn_id)  # Web Push to the site's PM(s): works with the tab closed
    except Exception as e:  # pragma: no cover - alerts never block the voice path
        log.warning("push alert failed: %s", e)


async def decide(approval_id: int, decision: str, by: str, note: str | None, by_id: int | None = None) -> dict[str, Any]:
    async with session_factory()() as db:
        r = await ledger.decide_approval(db, approval_id=approval_id, decision=decision, by=by, by_id=by_id, note=note)
    if not r.get("ok"):
        return r
    delivery_id = r["grn_id"]
    from app.domain.models import Site

    async with session_factory()() as db:
        site = await db.get(Site, r["site_id"])
    code = site.code if site else None
    bus.publish("human_decision", site=code, delivery_id=delivery_id, grn_id=delivery_id, grn_no=r["grn_no"],
                decision=decision, by=by, note=note)
    bus.publish("ledger_changed", site=code)
    await asyncio.to_thread(_publish_pubsub, {"kind": "approval_decided", **r})
    verdict = "APPROVED" if decision == "approved" else "REJECTED (vendor payment put on hold)"
    say = (f"PM {by} {verdict} the exception on GRN {r['grn_no']}" + (f" with note: {note}" if note else "")
           + ". Tell the supervisor in one short sentence.")
    for st in SESSIONS.values():
        if delivery_id in st.pending_approvals:
            st.pending_approvals.discard(delivery_id)
            st.say_system(say, urgent=False)  # waits for the end of Munshi's current sentence
            st.outbox.put_nowait({"type": "approval", **r})
    from app.live import resume

    for p in resume.RECENT.values():  # the supervisor's phone dropped: tell them as soon as it reconnects
        if delivery_id in p.pending_approvals:
            p.pending_approvals.discard(delivery_id)
            p.held.append(say)
    return r


# ---------------------------------------------------------------- alerts + escalation

async def approver_ids(db: Any, site_id: int, backup: bool = False) -> list[int]:
    from sqlalchemy import select

    from app.domain.models import Site, User

    if backup:
        site = await db.get(Site, site_id)
        return [site.backup_approver_id] if site and site.backup_approver_id else []
    return [u.id for u in (await db.execute(select(User).where(User.site_id == site_id, User.role == "pm",
                                                               User.active.is_(True)))).scalars()]


async def alert_payload(db: Any, ap: Any, stage: str) -> dict[str, Any]:
    from app.domain.models import GRN, Site, Vendor

    g = await db.get(GRN, ap.grn_id)
    v = await db.get(Vendor, g.vendor_id) if g else None
    site = await db.get(Site, ap.site_id)
    risk = int(ap.value_at_risk_inr or 0)
    head = {"new": "Approval needed", "remind": "Reminder: approval waiting", "backup": "Escalated to you"}[stage]
    return {"title": f"{head} · {site.name if site else ''}",
            "body": f"{', '.join(ap.reasons)} · {v.name if v else ''} · GRN {g.grn_no if g else ''}"
                    + (f" · ₹{risk:,} at risk" if risk else ""),
            "url": f"/pm?approval={ap.id}", "approval_id": ap.id, "stage": stage}


async def alert_new(grn_id: int) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import select

    from app.domain.models import Approval
    from app.services import push

    async with session_factory()() as db:
        ap = (await db.execute(select(Approval).where(Approval.grn_id == grn_id, Approval.status == "pending")
                               .order_by(Approval.id.desc()))).scalars().first()
        if ap is None:
            return
        payload = await alert_payload(db, ap, "new")
        ids = await approver_ids(db, ap.site_id)
        ap.last_notified_at = datetime.now(UTC)
        await db.commit()
    await push.notify(ids, payload)


async def escalation_sweep(now: Any = None) -> list[dict[str, Any]]:
    """Run by Cloud Scheduler every 5 min (survives instance restarts, unlike an in-process timer):
    pending > remind_minutes -> re-notify the PM; pending > backup_minutes -> backup approver + tell the supervisor."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.domain.models import GRN, Approval, Site, User
    from app.services import push

    s = get_settings()
    now = now or datetime.now(UTC)
    done: list[dict[str, Any]] = []
    async with session_factory()() as db:
        pend = list((await db.execute(select(Approval).where(Approval.status == "pending"))).scalars())
        for ap in pend:
            req = ap.requested_at if ap.requested_at.tzinfo else ap.requested_at.replace(tzinfo=UTC)
            age = now - req
            if ap.escalation_stage < 2 and age >= timedelta(minutes=s.escalate_backup_minutes):
                ids = await approver_ids(db, ap.site_id, backup=True)
                backup = await db.get(User, ids[0]) if ids else None
                ap.escalation_stage, ap.last_notified_at = 2, now
                if backup is not None:
                    ap.assigned_to = backup.name
                g = await db.get(GRN, ap.grn_id)
                site = await db.get(Site, ap.site_id)
                await ledger.audit(db, ap.site_id, "escalation", "approval_escalated", "approval", ap.id,
                                   f"No decision in {s.escalate_backup_minutes} min on GRN {g.grn_no if g else ''}; "
                                   + (f"escalated to {backup.name}" if backup else "no backup approver set"))
                done.append({"approval_id": ap.id, "stage": "backup", "to": ids, "site": site.code if site else None,
                             "grn_id": ap.grn_id, "payload": await alert_payload(db, ap, "backup")})
            elif ap.escalation_stage < 1 and age >= timedelta(minutes=s.escalate_remind_minutes):
                ap.escalation_stage, ap.last_notified_at = 1, now
                done.append({"approval_id": ap.id, "stage": "remind", "to": await approver_ids(db, ap.site_id),
                             "grn_id": ap.grn_id, "payload": await alert_payload(db, ap, "remind")})
        await db.commit()
    for d in done:
        await push.notify(d["to"], d["payload"])
        if d["stage"] == "backup":
            bus.publish("approval_escalated", site=d["site"], approval_id=d["approval_id"])
            for st in SESSIONS.values():  # tell the supervisor at their next turn
                if d["grn_id"] in st.pending_approvals:
                    st.say_system("The PM has not decided the exception on this delivery for a while; it was "
                                  "escalated to the backup approver. Tell the supervisor in one short sentence.",
                                  urgent=False)
    return [{k: v for k, v in d.items() if k != "payload"} for d in done]


# ---------------------------------------------------------------- WhatsApp fallback (no API: a wa.me link the phone opens)

async def whatsapp_link(grn_id: int, base_url: str = "") -> str | None:
    """Pre-filled WhatsApp message to the site PM for a pending approval. Works without push, without any paid
    messaging API: the supervisor's phone opens WhatsApp and they press send."""
    from urllib.parse import quote

    from sqlalchemy import select

    from app.domain.models import GRN, Approval, User, Vendor

    async with session_factory()() as db:
        ap = (await db.execute(select(Approval).where(Approval.grn_id == grn_id, Approval.status == "pending")
                               .order_by(Approval.id.desc()))).scalars().first()
        if ap is None:
            return None
        g = await db.get(GRN, grn_id)
        v = await db.get(Vendor, g.vendor_id) if g else None
        pm = (await db.execute(select(User).where(User.site_id == ap.site_id, User.role == "pm",
                                                  User.active.is_(True)).order_by(User.id))).scalars().first()
    digits = "".join(ch for ch in (pm.phone if pm else "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits  # Indian mobile without country code
    risk = int(ap.value_at_risk_inr or 0)
    text = (f"AI Munshi: approval needed for GRN {g.grn_no if g else ''} ({v.name if v else ''}, challan "
            f"{g.challan_no if g else ''}): {', '.join(ap.reasons)}" + (f", Rs {risk:,} at risk" if risk else "")
            + f". Open: {base_url}/pm?approval={ap.id}")
    return f"https://wa.me/{digits}?text={quote(text)}" if digits else f"https://wa.me/?text={quote(text)}"
