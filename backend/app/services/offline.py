"""Offline entries (NEXT_PHASE 3.1): audio (+ challan photo) recorded with no network, uploaded later.

Gemini Flash turns the recording into structured JSON; the SAME deterministic rules (match_delivery,
prepare_attendance, prepare_expense) then create DRAFTS under a per-user holding session ("OFF-u<id>"). Nothing is
posted here. When the supervisor next opens a live session, the drafts move into it and Munshi reads them back for
a spoken or tapped yes, so the read-back guarantee holds for offline entries too.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from google.genai import types
from pydantic import BaseModel, Field

from app.config import get_settings

log = logging.getLogger("munshi.offline")
TASKS: set[asyncio.Task[None]] = set()


def holding_session(user_id: int) -> str:
    return f"OFF-u{user_id}"


class OffLine(BaseModel):
    item: str
    qty: float | None = None
    uom: str | None = None


class OffAttendance(BaseModel):
    total: int | None = None
    role_counts: dict[str, int] = Field(default_factory=dict)
    absent_names: list[str] = Field(default_factory=list)


class OffExpense(BaseModel):
    amount: float | None = None
    category: str | None = None
    note: str | None = None


class OfflineExtract(BaseModel):
    intent: str = Field(description="delivery | attendance | expense | unclear")
    transcript: str = Field(description="What the speaker said, verbatim, in the language they used")
    vendor: str | None = None
    challan_no: str | None = Field(None, description="digits/letters only; the LAST value if they corrected themselves")
    truck_no: str | None = None
    lines: list[OffLine] = Field(default_factory=list)
    attendance: OffAttendance | None = None
    expense: OffExpense | None = None
    confidence: float = Field(description="0..1 that every number is heard correctly")


PROMPT = (
    "This is a voice note from a construction-site supervisor in India (Hindi, Tamil, English or a mix), recorded "
    "with no network. It records ONE of: a material delivery (vendor, items with quantity and unit, challan number), "
    "today's labour attendance, or a petty-cash expense. Users correct themselves mid-sentence ('400... nahi nahi, "
    "380'): always use the LAST stated value. Do not guess numbers you did not clearly hear; lower confidence "
    "instead. If a challan photo is attached, it is the same delivery; still report what was SPOKEN."
)


def _cfg() -> types.GenerateContentConfig:
    from app.services.vision import _cfg as vcfg

    return vcfg(OfflineExtract)


async def extract(audio: bytes, audio_mime: str, photo: bytes | None = None,
                  photo_mime: str | None = None) -> dict[str, Any]:
    from app.services.vision import _client

    s = get_settings()
    parts: list[Any] = [types.Part.from_bytes(data=audio, mime_type=audio_mime)]
    if photo:
        parts.append(types.Part.from_bytes(data=photo, mime_type=photo_mime or "image/jpeg"))
    parts.append(PROMPT)
    resp = await _client().aio.models.generate_content(model=s.vision_model, contents=parts, config=_cfg())
    parsed = resp.parsed if isinstance(resp.parsed, OfflineExtract) else \
        OfflineExtract.model_validate_json(resp.text or "{}")
    out = parsed.model_dump()
    um = resp.usage_metadata
    out["_usage"] = {"in": getattr(um, "prompt_token_count", None), "out": getattr(um, "candidates_token_count", None)}
    return out


# ---------------------------------------------------------------- audio storage (same backend as photos)

def sniff_audio(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    raise ValueError("offline audio must be 16-bit WAV")


async def save_audio(client_id: str, data: bytes, prefix: str = "offline") -> str:
    s = get_settings()
    key = f"{prefix}/{client_id}.wav"
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _up() -> None:
            storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket).blob(key).upload_from_string(
                data, content_type="audio/wav")

        await asyncio.to_thread(_up)
    else:
        p = Path(s.local_media_dir) / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return key


async def load_audio(key: str) -> bytes:
    s = get_settings()
    if s.photo_store == "gcs":
        from google.cloud import storage

        def _down() -> bytes:
            return storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket).blob(key).download_as_bytes()

        return await asyncio.to_thread(_down)
    return (Path(s.local_media_dir) / key).read_bytes()


# ---------------------------------------------------------------- processing: extract -> same rules -> DRAFTS only

async def process(entry_id: int) -> None:
    from app.db.base import session_factory
    from app.domain import ledger
    from app.domain.models import OfflineEntry, Site, User
    from app.services import photos, vision
    from app.services.events import bus

    async with session_factory()() as db:
        e = await db.get(OfflineEntry, entry_id)
        if e is None or e.status not in ("received", "failed"):
            return
        e.status = "processing"
        await db.commit()
        user, site = await db.get(User, e.user_id), await db.get(Site, e.site_id)
        assert user is not None and site is not None
        try:
            audio = await load_audio(e.audio_key)
            photo, pmime, challan = None, None, None
            if e.photo_id:
                photo, pmime = await photos.load_photo(e.photo_id)
                challan = await vision.read_challan(photo, pmime)
            x = await extract(audio, "audio/wav", photo, pmime)
            e.extract = x
            sid = holding_session(user.id)
            intent = x.get("intent")
            if intent == "delivery" and x.get("lines"):
                r = await ledger.match_delivery(
                    db, site_id=site.id, session_id=sid, created_by=user.name, created_by_id=user.id,
                    vendor=x.get("vendor"), challan_no=x.get("challan_no"),
                    lines=[{"item": ln["item"], "qty": ln.get("qty"), "uom": ln.get("uom")} for ln in x["lines"]],
                    transcript=x.get("transcript"), model_confidence=x.get("confidence"), challan=challan,
                    photo_id=e.photo_id, policy=ledger.Policy())
            elif intent == "attendance" and x.get("attendance") and x["attendance"].get("total") is not None:
                a = x["attendance"]
                r = await ledger.prepare_attendance(db, site_id=site.id, session_id=sid, created_by=user.name,
                                                    total=int(a["total"]), role_counts=a.get("role_counts") or {},
                                                    absent_names=a.get("absent_names") or [])
            elif intent == "expense" and x.get("expense") and x["expense"].get("amount"):
                ex = x["expense"]
                r = await ledger.prepare_expense(db, site_id=site.id, session_id=sid, created_by=user.name,
                                                 amount=float(ex["amount"]), category=ex.get("category") or "other",
                                                 note=ex.get("note") or "", photo_id=e.photo_id)
            else:
                r = {"ok": False, "next_action": "CLARIFY", "code": "unclear"}
            e.result = {k: v for k, v in r.items() if k in ("ok", "next_action", "draft_id", "readback", "exceptions",
                                                           "clarify_fields", "code")}
            e.draft_ids = [r["draft_id"]] if r.get("draft_id") else []
            e.status = "needs_confirm" if e.draft_ids else "unclear"
        except Exception as ex:  # keep the entry; it can be retried
            log.exception("offline entry %s failed", entry_id)
            e.status, e.error = "failed", f"{type(ex).__name__}: {ex}"[:500]
        await db.commit()
        bus.publish("offline_entry", site=site.code, entry_id=e.id, user=user.name, status=e.status,
                    draft_ids=e.draft_ids)


def schedule(entry_id: int) -> None:
    t = asyncio.create_task(process(entry_id))
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)


async def adopt_into_session(db: Any, user_id: int, session_id: str) -> int:
    """Move this user's offline drafts into the live session, so the normal read-back + confirm flow applies.
    The read-back happens now, so the drafts' age restarts now (the staleness check is about the read-back)."""
    from sqlalchemy import update

    from app.domain.ledger import _now
    from app.domain.models import GRN, Draft

    hold = holding_session(user_id)
    n = 0
    for model in (GRN, Draft):
        res = await db.execute(update(model).where(model.session_id == hold, model.status == "draft")
                               .values(session_id=session_id, created_at=_now()))
        n += res.rowcount or 0
    await db.commit()
    return n
