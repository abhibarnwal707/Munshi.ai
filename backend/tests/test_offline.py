"""Offline queue (NEXT_PHASE 3.1): uploads are idempotent, become DRAFTS only, and are posted only after the
normal confirmation in the next live session."""

import io
import struct
import wave

import httpx
import pytest

from app.db import base
from app.domain import ledger
from app.domain.models import GRN, OfflineEntry
from app.services import offline

PW = "test-demo-pw"


def _wav(seconds: float = 0.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * int(16000 * seconds))
    return buf.getvalue()


@pytest.fixture
def fake_extract(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    async def fake(audio: bytes, mime: str, photo: bytes | None = None, pmime: str | None = None) -> dict:  # type: ignore[type-arg]
        calls.append(len(audio))
        return {"intent": "delivery", "transcript": "Ultratech 200 bag PPC, challan 9601", "vendor": "Ultratech",
                "challan_no": "9601", "truck_no": None, "lines": [{"item": "cement ppc", "qty": 200, "uom": "bag"}],
                "attendance": None, "expense": None, "confidence": 0.95}

    monkeypatch.setattr(offline, "extract", fake)
    monkeypatch.setattr(offline, "schedule", lambda eid: None)  # run process() explicitly in the test
    return calls


async def _hdr(c: httpx.AsyncClient, email: str = "ramesh@munshi.demo") -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def test_upload_is_idempotent_and_makes_drafts_only(client: httpx.AsyncClient, fake_extract: list[int]) -> None:
    h = await _hdr(client)
    files = {"audio": ("entry.wav", _wav(), "audio/wav")}
    r1 = await client.post("/api/offline/entries", headers=h, data={"client_id": "c-123"}, files=files)
    r2 = await client.post("/api/offline/entries", headers=h, data={"client_id": "c-123"},
                           files={"audio": ("entry.wav", _wav(), "audio/wav")})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["dup"] is True and r2.json()["id"] == r1.json()["id"]
    await offline.process(r1.json()["id"])
    await offline.process(r1.json()["id"])  # already processed: no second extraction
    assert len(fake_extract) == 1
    async with base.session_factory()() as db:
        e = await db.get(OfflineEntry, r1.json()["id"])
        assert e is not None and e.status == "needs_confirm" and len(e.draft_ids) == 1
        g = await db.get(GRN, int(e.draft_ids[0].split("-")[1]))
        assert g is not None and g.status == "draft" and g.session_id.startswith("OFF-u")  # NOT posted


async def test_bad_upload_rejected(client: httpx.AsyncClient, fake_extract: list[int]) -> None:
    h = await _hdr(client)
    bad = await client.post("/api/offline/entries", headers=h, data={"client_id": "x"},
                            files={"audio": ("a.webm", b"\x1a\x45\xdf\xa3junk", "audio/webm")})
    assert bad.status_code == 415
    pm = await _hdr(client, "anita@munshi.demo")
    assert (await client.post("/api/offline/entries", headers=pm, data={"client_id": "y"},
                              files={"audio": ("a.wav", _wav(), "audio/wav")})).status_code == 403


async def test_adopted_drafts_still_need_a_real_yes(client: httpx.AsyncClient, fake_extract: list[int]) -> None:
    h = await _hdr(client)
    r = await client.post("/api/offline/entries", headers=h, data={"client_id": "c-9"},
                          files={"audio": ("entry.wav", _wav(), "audio/wav")})
    await offline.process(r.json()["id"])
    async with base.session_factory()() as db:
        e = await db.get(OfflineEntry, r.json()["id"])
        assert e is not None
        did, uid = e.draft_ids[0], e.user_id
        n = await offline.adopt_into_session(db, uid, "S-live1")
        assert n == 1 and [d["draft_id"] for d in await ledger.basket(db, "S-live1")] == [did]
        no = await ledger.commit_entry(db, draft_id=did, session_id="S-live1", confirmation_text="haan",
                                       user_transcript="nahi, galat hai")
        assert not no["ok"]  # the guard applies to offline entries exactly as to live ones
        yes = await ledger.commit_entry(db, draft_id=did, session_id="S-live1", confirmation_text="haan",
                                        user_transcript="haan, post karo", created_by_id=uid)
        assert yes["ok"] and yes["status"] == "posted"
