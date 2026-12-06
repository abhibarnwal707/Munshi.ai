"""'Today' is the site's local day: 01:00 IST on 7 Dec is still 6 Dec in UTC, but it is 7 Dec at the site."""

from datetime import UTC, date, datetime

import httpx
import pytest

from app.db import base
from app.domain import clock, ledger
from app.services import quota

FROZEN = datetime(2026, 12, 6, 19, 30, tzinfo=UTC)  # = 2026-12-07 01:00 IST


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now_utc", lambda: FROZEN)


def test_clock_helpers(frozen: None) -> None:
    assert clock.today_in("Asia/Kolkata") == date(2026, 12, 7)
    assert clock.today_in("UTC") == date(2026, 12, 6)
    start, end = clock.day_bounds(date(2026, 12, 7), "Asia/Kolkata")
    assert start == datetime(2026, 12, 6, 18, 30, tzinfo=UTC) and (end - start).total_seconds() == 86400


async def test_site_today_and_summary(client: httpx.AsyncClient, frozen: None) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        assert site.timezone == "Asia/Kolkata"
        assert await ledger.site_today(db, site.id) == date(2026, 12, 7)
        assert (await ledger.today_summary(db, site.id))["day"] == "2026-12-07"
        r = await ledger.prepare_attendance(db, site_id=site.id, session_id="s", created_by="Ramesh Kulkarni",
                                            total=20, role_counts={"mason": 4}, absent_names=[])
        assert r["readback"]["day"] == "2026-12-07"


async def test_quota_day_is_ist(client: httpx.AsyncClient, frozen: None) -> None:
    from sqlalchemy import select

    from app.domain.models import UsageDaily, User

    async with base.session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == "ramesh@munshi.demo"))).scalar_one()
    await quota.record(u.id, photos=1)
    async with base.session_factory()() as db:
        days = {r.day for r in (await db.execute(select(UsageDaily).where(UsageDaily.user_id == u.id))).scalars()}
    assert date(2026, 12, 7) in days
