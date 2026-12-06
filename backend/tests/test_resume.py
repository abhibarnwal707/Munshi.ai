"""A dropped socket must not orphan the basket: reconnect with ?resume -> same ledger session, drafts still there,
the Live resumption handle is passed back to the model, and a confirm posts the GRN."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from app.config import get_settings
from app.live import resume
from app.live import ws as live_ws

SEEN_HANDLES: list[str | None] = []


class FakeRunner:
    """Stands in for ADK: offers a resumption handle, then idles until the socket closes."""

    def __init__(self, **_: Any) -> None:
        pass

    async def run_live(self, **kw: Any):  # type: ignore[no-untyped-def]
        SEEN_HANDLES.append(kw["run_config"].session_resumption.handle)
        none = dict(error_code=None, input_transcription=None, output_transcription=None, content=None,
                    interrupted=False, turn_complete=False, usage_metadata=None, partial=False)
        yield SimpleNamespace(**none, live_session_resumption_update=SimpleNamespace(new_handle=f"h{len(SEEN_HANDLES)}"))
        await asyncio.Event().wait()


@pytest.fixture
def app_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    s = get_settings()
    monkeypatch.setattr(s, "database_url", f"sqlite+aiosqlite:///{tmp_path / 'r.db'}")
    monkeypatch.setattr(s, "demo_mode", True)  # lifespan migrates + seeds the temp DB
    monkeypatch.setattr(s, "demo_pin", "test-pin-xyz")
    monkeypatch.setattr(live_ws, "Runner", FakeRunner)
    resume.RECENT.clear()
    SEEN_HANDLES.clear()
    from app.main import app

    with TestClient(app) as tc:
        yield tc


def _ticket(tc: TestClient, tok: str, resume_sid: str | None = None) -> str:
    body: dict[str, Any] = {"purpose": "live", **({"resume": resume_sid} if resume_sid else {})}
    return str(tc.post("/api/ws-ticket", json=body, headers={"Authorization": f"Bearer {tok}"}).json()["ticket"])


def _until(ws: Any, kind: str) -> dict[str, Any]:
    for _ in range(50):
        m = json.loads(ws.receive_text())
        if m.get("type") == kind:
            return m
    raise AssertionError(f"no {kind}")


def test_reconnect_keeps_basket_and_posts(app_client: TestClient) -> None:
    tc = app_client
    tok = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, tok)}") as ws:
        sid = _until(ws, "status")["session_id"]

        async def make_draft() -> str:
            from app.db import base
            from app.domain import ledger

            async with base.session_factory()() as db:
                site = await ledger.get_site(db, "PNQ-B")
                r = await ledger.match_delivery(db, site_id=site.id, session_id=sid, created_by="Ramesh Kulkarni",
                                                vendor="Ultratech", challan_no="9911", item="cement ppc", qty=200,
                                                uom="bag")
            return str(r["draft_id"])

        draft = tc.portal.call(make_draft)  # type: ignore[union-attr]
    # socket dropped; the session is parked with its handle
    for _ in range(50):
        if sid in resume.RECENT:
            break
        tc.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]
    assert resume.RECENT[sid].handle == "h1"

    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, tok, sid)}") as ws:
        st = _until(ws, "status")
        assert st["session_id"] == sid and st["resumed"] is True
        basket = _until(ws, "basket")["basket"]
        assert [d["draft_id"] for d in basket] == [draft]
        assert SEEN_HANDLES[-1] == "h1"  # the model session resumes with the saved handle
        ws.send_text(json.dumps({"type": "confirm_tap", "draft_id": draft}))

        async def status() -> str:

            from app.db import base
            from app.domain.models import GRN

            for _ in range(40):
                async with base.session_factory()() as db:
                    g = await db.get(GRN, int(draft.split("-")[1]))
                    if g is not None and g.status != "draft":
                        return str(g.status)
                await asyncio.sleep(0.05)
            return "draft"

        assert tc.portal.call(status) == "posted"  # type: ignore[union-attr]


def test_resume_refused_for_other_user(app_client: TestClient) -> None:
    tc = app_client
    t1 = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, t1)}") as ws:
        sid = _until(ws, "status")["session_id"]
    t2 = tc.post("/api/auth/login", json={"email": "imran@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, t2, sid)}") as ws:
        st = _until(ws, "status")
        assert st["session_id"] != sid and st["resumed"] is False


def test_tap_confirm_needs_explicit_ids(app_client: TestClient) -> None:
    tc = app_client
    tok = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, tok)}") as ws:
        _until(ws, "status")
        for frame in ({"type": "confirm_tap"}, {"type": "confirm_tap", "draft_id": "all"}):
            ws.send_text(json.dumps(frame))
            assert _until(ws, "error")["code"] == "confirm_needs_ids"


class EndingRunner:
    """The Live connection closes cleanly after one event (what ADK does when the server drops the stream)."""
    calls: list[str | None] = []

    def __init__(self, **_: Any) -> None:
        pass

    async def run_live(self, **kw: Any):  # type: ignore[no-untyped-def]
        EndingRunner.calls.append(kw["run_config"].session_resumption.handle)
        none = dict(error_code=None, input_transcription=None, output_transcription=None, content=None,
                    interrupted=False, turn_complete=False, usage_metadata=None, partial=False)
        yield SimpleNamespace(**none, live_session_resumption_update=SimpleNamespace(new_handle="h-end"))
        if len(EndingRunner.calls) >= 2:
            await asyncio.Event().wait()  # second stream stays up


def test_model_stream_end_is_resumed_not_hung_up(app_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tc = app_client
    EndingRunner.calls = []
    monkeypatch.setattr(live_ws, "Runner", EndingRunner)
    tok = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, tok)}") as ws:
        sid = _until(ws, "status")["session_id"]
        for _ in range(40):
            if len(EndingRunner.calls) >= 2:
                break
            tc.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]
        assert EndingRunner.calls[:2] == [None, "h-end"]  # resumed with the handle the first stream gave
        ws.send_text(json.dumps({"type": "confirm_tap"}))  # the socket is still alive and answering
        assert _until(ws, "error")["code"] == "confirm_needs_ids"
    for _ in range(50):
        if sid in resume.RECENT:
            break
        tc.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]


class DroppingRunner:
    """The first Live connection drops with a network error; the resumed one stays up."""
    calls: list[str | None] = []

    def __init__(self, **_: Any) -> None:
        pass

    async def run_live(self, **kw: Any):  # type: ignore[no-untyped-def]
        DroppingRunner.calls.append(kw["run_config"].session_resumption.handle)
        none = dict(error_code=None, input_transcription=None, output_transcription=None, content=None,
                    interrupted=False, turn_complete=False, usage_metadata=None, partial=False)
        yield SimpleNamespace(**none, live_session_resumption_update=SimpleNamespace(new_handle="h-drop"))
        if len(DroppingRunner.calls) == 1:
            raise ConnectionResetError("no close frame received or sent")
        await asyncio.Event().wait()


def test_network_drop_is_resumed(app_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tc = app_client
    DroppingRunner.calls = []
    monkeypatch.setattr(live_ws, "Runner", DroppingRunner)
    tok = tc.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"}).json()["token"]
    with tc.websocket_connect(f"/ws/live?greet=false&ticket={_ticket(tc, tok)}") as ws:
        sid = _until(ws, "status")["session_id"]
        for _ in range(40):
            if len(DroppingRunner.calls) >= 2:
                break
            tc.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]
        assert DroppingRunner.calls[:2] == [None, "h-drop"]
        ws.send_text(json.dumps({"type": "confirm_tap"}))
        assert _until(ws, "error")["code"] == "confirm_needs_ids"  # still connected
    for _ in range(50):
        if sid in resume.RECENT:
            break
        tc.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]
