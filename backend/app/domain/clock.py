"""Site-local calendar days. Cloud Run runs in UTC; an Indian site's "today" starts at 00:00 IST (18:30 UTC)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Asia/Kolkata"


def now_utc() -> datetime:
    """The one clock everything reads (tests monkeypatch this)."""
    return datetime.now(UTC)


def today_in(tz: str | None = None) -> date:
    return now_utc().astimezone(ZoneInfo(tz or DEFAULT_TZ)).date()


def day_bounds(day: date, tz: str | None = None) -> tuple[datetime, datetime]:
    """[start, end) of a site-local calendar day, in UTC, for timestamp range queries."""
    z = ZoneInfo(tz or DEFAULT_TZ)
    start = datetime(day.year, day.month, day.day, tzinfo=z)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)
