"""Web Push (VAPID) to PMs: approval alerts arrive with the tab closed or the phone locked (NEXT_PHASE 3.2).

Standard Web Push (RFC 8030/8292) via pywebpush: the browser vendor's push service delivers it; no Firebase project
is needed. Keys: VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY from Secret Manager (`infra/push.sh`). Without keys, push is
off and the in-app realtime card is the fallback.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import delete, select

from app.config import get_settings
from app.db.base import session_factory
from app.domain.models import PushSubscription

log = logging.getLogger("munshi.push")
SENT: list[dict[str, Any]] = []  # last payloads (tests / console)


def enabled() -> bool:
    s = get_settings()
    return bool(s.vapid_public_key and s.vapid_private_key)


def _send_one(sub: PushSubscription, payload: dict[str, Any]) -> int | None:
    from pywebpush import WebPushException, webpush

    s = get_settings()
    try:
        webpush(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=json.dumps(payload), vapid_private_key=s.vapid_private_key,
                vapid_claims={"sub": s.vapid_subject}, ttl=3600, timeout=10)
        return 201
    except WebPushException as e:
        return e.response.status_code if e.response is not None else None


async def notify(user_ids: list[int], payload: dict[str, Any]) -> int:
    """Send to every subscription of these users; drop subscriptions the push service says are gone."""
    SENT.append({"users": user_ids, **payload})
    del SENT[:-50]
    if not enabled() or not user_ids:
        return 0
    async with session_factory()() as db:
        subs = list((await db.execute(select(PushSubscription).where(PushSubscription.user_id.in_(user_ids))))
                    .scalars())
    sent, gone = 0, []
    for sub in subs:
        code = await asyncio.to_thread(_send_one, sub, payload)
        if code in (404, 410):
            gone.append(sub.id)
        elif code and code < 300:
            sent += 1
        else:
            log.warning("push to user %s failed: %s", sub.user_id, code)
    if gone:
        async with session_factory()() as db:
            await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
            await db.commit()
    return sent
