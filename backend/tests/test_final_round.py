"""Final-round fixes: stale confirmations, attendance totals, partial posts, draft replacement, NAHI scope,
resume refresh, PM decisions for dropped sessions, held server events, photo failures, quota boost."""

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent import tools
from app.agent.state import SessionState
from app.db.seed import seed
from app.domain import ledger
from app.domain.models import GRN, Base

SID = "sess-f"
WHO = "Ramesh Kulkarni"


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    f = async_sessionmaker(eng, expire_on_commit=False)
    async with f() as s:
        await seed(s)
        yield s
    await eng.dispose()


async def _draft(db: AsyncSession, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = dict(site_id=(await ledger.get_site(db, "PNQ-B")).id, session_id=SID, created_by=WHO,
                                vendor="Ambuja", item="cement", qty=380, uom="bag", challan_no="4417")
    args.update(kw)
    return await ledger.match_delivery(db, **args)


def _st() -> SessionState:
    return SessionState(session_id=SID, site_id=1, site_code="PNQ-B", site_name="x", created_by=WHO, lang="hi")


# ---------------------------------------------------------------- 3. stale "haan"

def test_haan_before_the_draft_never_confirms_it() -> None:
    st = _st()
    st.on_user_text("haan, challan 4417")  # answer to a clarifying question
    st.on_new_draft()  # model calls match_delivery...
    assert st.confirmation_words() == ""  # ...then commit_entry in the same turn: no read-back yet
    st.on_agent_speaking()  # the read-back starts
    assert st.confirmation_words() == ""  # the old "haan" still does not count
    time.sleep(0.001)
    st.on_user_text("haan")
    assert st.confirmation_words() == "haan"


def test_haan_said_during_the_read_back_counts_after_the_agent_speaks_again() -> None:
    st = _st()
    st.on_new_draft()
    st.on_agent_speaking()  # read-back
    time.sleep(0.001)
    st.on_user_text("haan haan")  # barge-in
    st.on_agent_speaking()  # model says "theek hai" before calling commit_entry
    assert st.confirmation_words() == "haan haan"  # the latest user turn after the read-back


def test_new_draft_resets_the_window_and_the_tap_requirement() -> None:
    st = _st()
    st.on_new_draft()
    st.on_agent_speaking()
    time.sleep(0.001)
    st.on_user_text("haan")
    st.tap_required = True
    st.on_new_draft()  # "ruko, 370 hi lenge" -> a corrected draft
    assert st.confirmation_words() == "" and not st.tap_required


async def test_wait_for_user_words_waits_for_late_transcript() -> None:
    st = _st()
    st.on_new_draft()
    st.on_agent_speaking()

    async def late() -> None:
        await asyncio.sleep(0.2)
        st.on_user_text("haan ji")

    t = asyncio.create_task(late())
    assert await tools._wait_for_user_words(st, timeout=1.0) == "haan ji"
    await t
    st2 = _st()
    st2.on_user_text("haan")  # before any draft
    st2.on_new_draft()
    assert await tools._wait_for_user_words(st2, timeout=0.1) == ""


# ---------------------------------------------------------------- held server events

def test_pm_decision_waits_for_the_end_of_the_sentence() -> None:
    st = _st()
    sent: list[str] = []
    st.queue = type("Q", (), {"closed": False, "send_content": lambda self, c: sent.append(c.parts[0].text)})()
    st.agent_busy = True
    st.say_system("PM approved", urgent=False)
    assert sent == [] and st.pending_system == ["PM approved"]
    st.say_system("re-ask", urgent=True)
    assert len(sent) == 1
    st.agent_busy = False
    st.flush_system()
    assert len(sent) == 2 and sent[1].endswith("PM approved") and st.pending_system == []


# ---------------------------------------------------------------- 4. attendance total

async def test_attendance_roles_exceeding_total_is_clarified(db: AsyncSession) -> None:
    site = (await ledger.get_site(db, "PNQ-B")).id
    r = await ledger.prepare_attendance(db, site_id=site, session_id=SID, created_by=WHO, total=42,
                                        role_counts={"mistri": 6, "helper": 42})
    assert r["next_action"] == "CLARIFY" and r["clarify_fields"] == ["total"] and r["role_sum"] == 48
    ok = await ledger.prepare_attendance(db, site_id=site, session_id=SID, created_by=WHO, total=48,
                                         role_counts={"mistri": 6, "helper": 42})
    assert ok["next_action"] == "PROCEED"
    assert ok["readback"]["say_total_hi"] == "kul 48 log: 6 mistri, 42 helper"
    part = await ledger.prepare_attendance(db, site_id=site, session_id=SID, created_by=WHO, total=23,
                                           role_counts={"mason": 4})
    assert part["readback"]["say_total_en"] == "23 in total: 4 mason, 19 other"


# ---------------------------------------------------------------- 7. partial posts / replacement / refresh

async def test_all_skips_a_forgotten_stale_draft_and_posts_the_fresh_one(db: AsyncSession) -> None:
    old = await _draft(db, vendor="UltraTech", item="PPC", qty=250, challan_no="6620")
    g = await db.get(GRN, int(old["draft_id"][2:]))
    assert g
    g.created_at = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    await _draft(db)
    r = await ledger.commit_entry(db, draft_id="all", session_id=SID, confirmation_text="haan", user_transcript="haan")
    assert r["ok"] and r["status"] == "posted" and r["grn_no"]
    await db.refresh(g)
    assert g.status == "discarded"


async def test_named_stale_draft_rejects_before_posting_anything(db: AsyncSession) -> None:
    old = await _draft(db, vendor="UltraTech", item="PPC", qty=250, challan_no="6620")
    fresh = await _draft(db)
    g = await db.get(GRN, int(old["draft_id"][2:]))
    assert g
    g.created_at = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    r = await ledger.commit_entry(db, draft_id=f'{fresh["draft_id"]},{old["draft_id"]}', session_id=SID,
                                  confirmation_text="haan", user_transcript="haan")
    assert r["code"] == "stale"
    f = await db.get(GRN, int(fresh["draft_id"][2:]))
    assert f and f.status == "draft"  # nothing was posted behind the user's back


async def test_two_trucks_same_vendor_in_one_sentence_keep_both_drafts(db: AsyncSession) -> None:
    a = await _draft(db, qty=200, challan_no="4417")
    b = await _draft(db, qty=180, challan_no="4418", newest_was_read_back=False)
    assert "replaced_draft" not in b and len(b["basket"]) == 2
    c = await _draft(db, qty=180, challan_no="4419")  # read back, then "ruko, challan 4419 hai"
    assert c["replaced_draft"] == b["draft_id"] and len(c["basket"]) == 2 and a["draft_id"] in {
        x["draft_id"] for x in c["basket"]}


async def test_nahi_tap_discards_only_its_card(db: AsyncSession) -> None:
    a = await _draft(db)
    b = await _draft(db, vendor="UltraTech", item="PPC", qty=250, challan_no="6620")
    assert await ledger.discard_draft(db, session_id=SID, draft_ids=[b["draft_id"]]) == 1
    assert [x["draft_id"] for x in await ledger.basket(db, SID)] == [a["draft_id"]]
    assert await ledger.discard_draft(db, session_id=SID) == 1


async def test_resume_refreshes_draft_clock(db: AsyncSession) -> None:
    d = await _draft(db)
    g = await db.get(GRN, int(d["draft_id"][2:]))
    assert g
    g.created_at = datetime.now(UTC) - timedelta(minutes=4, seconds=50)
    await db.commit()
    assert await ledger.refresh_drafts(db, SID) == 1
    r = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id=SID, confirmation_text="haan",
                                  user_transcript="haan")
    assert r["ok"]


# ---------------------------------------------------------------- 9. PM decision for a dropped session

def test_decision_for_parked_session_is_spoken_on_resume() -> None:
    from app.live import resume

    st = _st()
    st.user_id = 7
    st.pending_approvals.add(11)
    resume.park(st)
    p = resume.RECENT[SID]
    p.pending_approvals.discard(11)
    p.held.append("PM Anita APPROVED the exception on GRN 1027.")
    st2 = _st()
    resume.restore(st2, resume.claim(SID, 7, 1))  # type: ignore[arg-type]
    assert st2.pending_system == ["PM Anita APPROVED the exception on GRN 1027."]


# ---------------------------------------------------------------- 6. photo failure

@pytest.fixture
def engine(tmp_path: Any) -> None:
    from app.db import base

    base.init_engine(f"sqlite+aiosqlite:///{tmp_path / 't.db'}")


async def test_vision_timeout_asks_for_another_photo(engine: None) -> None:
    st = _st()
    st.photos.append("P-1")

    async def boom() -> dict[str, Any]:
        raise TimeoutError

    st.vision_tasks["P-1"] = asyncio.create_task(boom())
    read = next(t for t in tools.build_tools(st) if t.name == "read_challan")
    r = await read.func(photo_id="P-1")
    assert r["code"] == "photo_read_failed" and "photo" in r["message_hi"].lower()


async def test_tap_required_blocks_voice_commit(engine: None) -> None:
    st = _st()
    st.tap_required = True
    commit = next(t for t in tools.build_tools(st) if t.name == "commit_entry")
    r = await commit.func(draft_ids="all", confirmation_text="haan")
    assert r["code"] == "tap_required"


# ---------------------------------------------------------------- 5. alerts never delay the spoken confirmation

async def test_after_commit_does_not_wait_for_pm_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import approvals

    done: list[int] = []

    async def slow_request(grn_id: int, site: str, sid: str) -> None:
        await asyncio.sleep(0.5)
        done.append(grn_id)

    async def link(grn_id: int, base: str = "") -> str:
        return "https://wa.me/?text=x"

    monkeypatch.setattr(approvals, "request", slow_request)
    monkeypatch.setattr(approvals, "whatsapp_link", link)
    st = _st()
    t0 = time.perf_counter()
    await tools.after_commit(st, {"ok": True, "grn_no": 1027, "grn_id": 5, "pending_exceptions": ["SHORTAGE"]})
    assert time.perf_counter() - t0 < 0.3 and done == []
    posted = [m for m in [st.outbox.get_nowait() for _ in range(st.outbox.qsize())] if m["type"] == "posted"]
    assert posted[0]["whatsapp_url"].startswith("https://wa.me/")
    await tools.drain_background()
    assert done == [5]
