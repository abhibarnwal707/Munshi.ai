"""Per-user AI usage limits (server-enforced). Protects the GCP credits from any single account.

Limits (all config, see app/config.py):
- daily voice minutes per user (by role) and daily AI tokens per user
- one live session per user at a time; each session capped at SESSION_MAX_MINUTES; idle mic auto-disconnect
- daily photo (vision) reads per user
- a project-wide daily token ceiling across all users
Usage is persisted per user per day (usage_daily) so limits survive restarts and redeploys.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select

from app.config import get_settings
from app.db.base import session_factory
from app.domain import clock
from app.domain.models import UsageDaily, User

ACTIVE: dict[int, str] = {}  # user_id -> live session id (one at a time)


@dataclass
class Allowance:
    ok: bool
    reason: str = ""
    message: str = ""
    seconds_left: int = 0
    tokens_left: int = 0


def limits_for(role: str, email: str | None = None) -> dict[str, int]:
    s = get_settings()
    minutes = s.quota_pm_minutes_per_day if role == "pm" else s.quota_supervisor_minutes_per_day
    boosted = {e.strip().lower() for e in s.quota_boost_emails.split(",") if e.strip()}
    if email and email.lower() in boosted:
        minutes = max(minutes, s.quota_boost_minutes_per_day)
    return {"minutes_per_day": minutes, "tokens_per_day": s.quota_tokens_per_day, "photos_per_day": s.quota_photos_per_day,
            "sessions_per_day": s.quota_sessions_per_day, "session_max_minutes": s.session_max_minutes}


async def _row(db: Any, user_id: int, day: date) -> UsageDaily:
    r = (await db.execute(select(UsageDaily).where(UsageDaily.user_id == user_id, UsageDaily.day == day))).scalar_one_or_none()
    if r is None:
        r = UsageDaily(user_id=user_id, day=day)
        db.add(r)
        await db.flush()
    return r


async def usage_today(user: User) -> dict[str, Any]:
    async with session_factory()() as db:
        r = await _row(db, user.id, clock.today_in())
        await db.commit()
        lim = limits_for(user.role, user.email)
        return {"live_seconds": r.live_seconds, "tokens": r.tokens, "sessions": r.sessions, "photos": r.photos,
                "off_topic_turns": r.off_topic_turns, "limits": lim, "enabled": get_settings().quota_enabled,
                "minutes_left": max(0, round((lim["minutes_per_day"] * 60 - r.live_seconds) / 60, 1))}


async def can_start_session(user: User) -> Allowance:
    s = get_settings()
    if not s.quota_enabled:
        return Allowance(True, seconds_left=s.session_max_minutes * 60, tokens_left=10**9)
    if user.id in ACTIVE:
        return Allowance(False, "already_live", "You already have a live session open on another device or tab. "
                         "Close it first. / Aapka ek session pehle se chal raha hai.")
    lim = limits_for(user.role, user.email)
    async with session_factory()() as db:
        r = await _row(db, user.id, clock.today_in())
        total_tokens = (await db.execute(select(func.coalesce(func.sum(UsageDaily.tokens), 0))
                                         .where(UsageDaily.day == clock.today_in()))).scalar_one()
        await db.commit()
    if total_tokens >= s.quota_global_tokens_per_day:
        return Allowance(False, "global_limit", "Today's AI budget for the project is used up. Try tomorrow or contact "
                         "the admin. / Aaj ka AI budget khatam.")
    if r.sessions >= lim["sessions_per_day"]:
        return Allowance(False, "sessions_limit", f"Daily limit of {lim['sessions_per_day']} sessions reached.")
    secs_left = lim["minutes_per_day"] * 60 - r.live_seconds
    tok_left = lim["tokens_per_day"] - r.tokens
    if secs_left <= 15 or tok_left <= 0:
        return Allowance(False, "daily_limit", f"Your daily AI limit ({lim['minutes_per_day']} voice minutes) is used up. "
                         "It resets at midnight. / Aaj ki aapki AI limit khatam ho gayi.")
    return Allowance(True, seconds_left=int(min(secs_left, lim["session_max_minutes"] * 60)), tokens_left=int(tok_left))


async def record(user_id: int, *, live_seconds: float = 0, tokens: int = 0, sessions: int = 0, photos: int = 0,
                 off_topic: int = 0, analyst: int = 0) -> None:
    async with session_factory()() as db:
        r = await _row(db, user_id, clock.today_in())
        r.live_seconds += int(round(live_seconds))
        r.tokens += int(tokens)
        r.sessions += sessions
        r.photos += photos
        r.off_topic_turns += off_topic
        r.analyst_requests += analyst
        await db.commit()


async def can_read_photo(user: User) -> Allowance:
    s = get_settings()
    if not s.quota_enabled:
        return Allowance(True)
    async with session_factory()() as db:
        r = await _row(db, user.id, clock.today_in())
        await db.commit()
    if r.photos >= s.quota_photos_per_day:
        return Allowance(False, "photo_limit", f"Daily limit of {s.quota_photos_per_day} photo reads reached.")
    return Allowance(True)


async def can_ask_analyst(user: User) -> Allowance:
    s = get_settings()
    if not s.quota_enabled:
        return Allowance(True)
    async with session_factory()() as db:
        r = await _row(db, user.id, clock.today_in())
        await db.commit()
    if r.analyst_requests >= s.analyst_requests_per_day:
        return Allowance(False, "analyst_limit", f"Daily limit of {s.analyst_requests_per_day} questions reached.")
    return Allowance(True)
