"""In-process event bus: the live action log. Fans out to SSE subscribers (/console, /pm, /site cards) in <1 s.

Every tool call, rule result, transcript, latency mark and human decision is published here. A durable copy goes to
Firestore `action_log` when FIRESTORE_ENABLED=true (best effort, never blocks the voice path).
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import time
from collections import deque
from typing import Any

log = logging.getLogger("munshi.events")


class EventBus:
    def __init__(self, history: int = 1000) -> None:
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self.history: deque[dict[str, Any]] = deque(maxlen=history)
        self._ids = itertools.count(1)
        self._firestore: Any = None

    def enable_firestore(self, project: str) -> None:
        try:
            from google.cloud import firestore

            self._firestore = firestore.AsyncClient(project=project)
        except Exception as e:  # pragma: no cover - optional
            log.warning("firestore disabled: %s", e)

    def publish(self, kind: str, /, **data: Any) -> dict[str, Any]:
        evt = {"id": next(self._ids), "ts": time.time(), "kind": kind, **data}
        self.history.append(evt)
        for q in list(self._subs):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(evt)
        if self._firestore is not None:
            asyncio.get_running_loop().create_task(self._persist(evt))
        from app.services import analytics

        analytics.publish_event(evt)  # Pub/Sub -> BigQuery (no-op unless BIGQUERY_ENABLED)
        if kind in ("ledger_changed", "human_decision", "demo_reset"):
            with contextlib.suppress(RuntimeError):
                analytics.schedule_sync()
        return evt

    async def _persist(self, evt: dict[str, Any]) -> None:
        try:
            await self._firestore.collection("action_log").document(str(evt["id"]) + f"-{int(evt['ts'])}").set(evt)
        except Exception as e:  # pragma: no cover
            log.debug("firestore write failed: %s", e)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs.discard(q)


bus = EventBus()
