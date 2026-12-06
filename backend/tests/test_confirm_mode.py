"""Confirmation mode: after a read-back the client gets await_confirm with the draft ids; if no answer is heard the
server asks one short question (not the whole read-back) at most confirm_reask_max times; NAHI tap discards."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from app.config import get_settings
from app.live import resume
from app.live import ws as live_ws

CTRL: dict[str, Any] = {}


def _ev(**kw: Any) -> SimpleNamespace:
    base = dict(error_code=None, input_transcription=None, output_transcription=None, content=None,
                interrupted=False, turn_complete=False, usage_metadata=None, partial=False,
                live_session_resumption_update=None)
    return SimpleNamespace(**{**base, **kw})


class ScriptedRunner:
    def __init__(self, **_: Any) -> None:
        pass

    async def run_live(self, **kw: Any):  # type: ignore[no-untyped-def]
        CTRL["queue"] = kw["live_request_queue"]
        CTRL["turn_ev"] = ev = asyncio.Event()
        while True:
            await ev.wait()
            ev.clear()
            yield _ev(turn_complete=True)


def _turn(tc: TestClient, readback: bool = False) -> None:
    """The agent finished speaking (set on the app's event loop). readback=True: that turn read back a draft
    (in production a match/prepare tool sets this)."""
    if readback:
        from app.agent.state import SESSIONS

        for st in SESSIONS.values():
            st.fresh_readback = True
    tc.portal.call(CTRL["turn_ev"].set)  # type: ignore[union-attr]


@pytest.fixture
def tc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    s = get_settings()
    monkeypatch.setattr(s, "database_url", f"sqlite+aiosqlite:///{tmp_path / 'c.db'}")
    monkeypatch.setattr(s, "demo_mode", True)
    monkeypatch.setattr(s, "demo_pin", "test-pin-xyz")
    monkeypatch.setattr(s, "confirm_reask_seconds", 0.4)
    monkeypatch.setattr(s, "confirm_reask_max", 2)
    monkeypatch.setattr(live_ws, "Runner", ScriptedRunner)
    resume.RECENT.clear()
    CTRL.clear()
    from app.main import app

    with TestClient(app) as c:
        yield c


def _open(tc: TestClient) -> Any:
    tok = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    t = tc.post("/api/ws-ticket", json={"purpose": "live"}, headers={"Authorization": f"Bearer {tok}"}).json()["ticket"]
    return tc.websocket_connect(f"/ws/live?greet=false&ticket={t}")


def _until(ws: Any, kind: str) -> dict[str, Any]:
    for _ in range(80):
        m = json.loads(ws.receive_text())
        if m.get("type") == kind:
            return m
    raise AssertionError(kind)


def _finished(sid: str) -> None:
    """Wait until the server handler has run its cleanup (it parks the session last), so the test client's
    shutdown never cancels a cleanup DB write half-way."""
    for _ in range(100):
        if sid in resume.RECENT:
            return
        time.sleep(0.05)


def _sent_texts() -> list[str]:
    q = CTRL["queue"]
    items = list(q._queue._queue)  # LiveRequestQueue internals: pending requests
    return [p.text for r in items if getattr(r, "content", None) for p in r.content.parts if p.text]


def _draft(tc: TestClient, sid: str) -> str:
    async def mk() -> str:
        from app.db import base
        from app.domain import ledger

        async with base.session_factory()() as db:
            site = await ledger.get_site(db, "PNQ-B")
            r = await ledger.match_delivery(db, site_id=site.id, session_id=sid, created_by="Ramesh Kulkarni",
                                            vendor="Ultratech", challan_no="9411", item="cement ppc", qty=200,
                                            uom="bag")
        return str(r["draft_id"])

    return tc.portal.call(mk)  # type: ignore[union-attr, no-any-return]


def test_await_confirm_and_one_word_reask(tc: TestClient) -> None:
    with _open(tc) as ws:
        sid = _until(ws, "status")["session_id"]
        did = _draft(tc, sid)
        _turn(tc, readback=True)  # the agent finished speaking the read-back
        assert _until(ws, "await_confirm")["draft_ids"] == [did]
        time.sleep(2.2)  # nobody answers (lost in noise); the watchdog ticks once a second
        reasks = [t for t in _sent_texts() if "Haan ya nahi?" in t]
        assert len(reasks) == 1 and "Do not repeat the read-back" in reasks[0]
        _turn(tc)  # agent asked; still silence -> second (last) re-ask
        _until(ws, "await_confirm")
        time.sleep(2.2)  # the watchdog ticks once a second
        assert len([t for t in _sent_texts() if "Haan ya nahi?" in t]) == 2
        _turn(tc)
        _until(ws, "await_confirm")
        time.sleep(2.2)
        assert len([t for t in _sent_texts() if "Haan ya nahi?" in t]) == 2  # capped at confirm_reask_max
    _finished(sid)


def test_reject_tap_discards(tc: TestClient) -> None:
    with _open(tc) as ws:
        sid = _until(ws, "status")["session_id"]
        _draft(tc, sid)
        _turn(tc, readback=True)
        _until(ws, "await_confirm")
        ws.send_text(json.dumps({"type": "reject_tap"}))
        _until(ws, "cleared")
        assert any("tapped NAHI" in t for t in _sent_texts())

        async def left() -> int:
            from app.db import base
            from app.domain import ledger

            async with base.session_factory()() as db:
                return len(await ledger.basket(db, sid))

        assert tc.portal.call(left) == 0  # type: ignore[union-attr]  # the read-back draft was discarded
    _finished(sid)


def test_no_reask_after_a_clarifying_question(tc: TestClient) -> None:
    with _open(tc) as ws:
        sid = _until(ws, "status")["session_id"]
        _draft(tc, sid)
        _turn(tc, readback=False)  # the agent asked "kitne mistri?" while a draft exists: not a read-back
        _until(ws, "turn_complete")
        time.sleep(2.2)
        assert not [t for t in _sent_texts() if "Haan ya nahi?" in t]
    _finished(sid)
