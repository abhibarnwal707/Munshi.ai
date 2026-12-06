"""Data retention (NEXT_PHASE Phase 5, DPDP Act 2023 basics: purpose limitation, storage limitation).

- Voice transcripts kept as GRN evidence: removed after TRANSCRIPT_DAYS (the GRN itself, the photo, GPS and the
  fact that it was confirmed by voice or tap stay, because they are needed for disputes and audit).
- Offline voice notes: audio deleted after OFFLINE_AUDIO_DAYS (their drafts are confirmed or expired long before).
- Photos stay as dispute evidence; Cloud Storage lifecycle rules (infra/retention.json) delete old objects.
Run daily by Cloud Scheduler (POST /api/maintenance/retention).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db.base import session_factory
from app.domain.models import GRN, OfflineEntry

TRANSCRIPT_DAYS = 90
OFFLINE_AUDIO_DAYS = 30
REDACTED = "[removed after 90 days]"


async def run(now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    cut_t, cut_a = now - timedelta(days=TRANSCRIPT_DAYS), now - timedelta(days=OFFLINE_AUDIO_DAYS)
    redacted = deleted = 0
    async with session_factory()() as db:
        for g in (await db.execute(select(GRN).where(GRN.created_at < cut_t))).scalars():
            ev = dict(g.evidence or {})
            changed = False
            for k in ("transcript_match", "confirm_transcript", "confirmation_text"):
                if ev.get(k) not in (None, REDACTED):
                    ev[k] = REDACTED
                    changed = True
            if changed:
                g.evidence = ev
                redacted += 1
        for e in (await db.execute(select(OfflineEntry).where(OfflineEntry.created_at < cut_a,
                                                              OfflineEntry.audio_key != ""))).scalars():
            await _delete_audio(e.audio_key)
            e.audio_key = ""
            if e.extract and e.extract.get("transcript"):
                e.extract = {**e.extract, "transcript": REDACTED}
            deleted += 1
        await db.commit()
    return {"transcripts_redacted": redacted, "offline_audio_deleted": deleted,
            "transcript_days": TRANSCRIPT_DAYS, "offline_audio_days": OFFLINE_AUDIO_DAYS}


async def _delete_audio(key: str) -> None:
    import asyncio

    s = get_settings()
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _rm() -> None:
            b = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket).blob(key)
            if b.exists():
                b.delete()

        await asyncio.to_thread(_rm)
    else:
        p = Path(s.local_media_dir) / key
        p.unlink(missing_ok=True)
