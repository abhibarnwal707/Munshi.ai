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
    for st in SESSIONS.values():
        if delivery_id in st.pending_approvals:
            st.pending_approvals.discard(delivery_id)
            verdict = "APPROVED" if decision == "approved" else "REJECTED (vendor payment put on hold)"
            st.say_system(f"PM {by} {verdict} the exception on GRN {r['grn_no']}"
                          + (f" with note: {note}" if note else "") + ". Tell the supervisor in one short sentence.")
            st.outbox.put_nowait({"type": "approval", **r})
    return r
