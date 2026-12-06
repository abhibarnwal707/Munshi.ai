"""Real-voice pilot: the /record link needs the pilot code and consent; clips land as importable WAVs."""

import io
import struct
import wave
from pathlib import Path

import httpx
import pytest

from app.config import get_settings


def _wav() -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * 8000)
    return b.getvalue()


async def test_pilot_flow(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "local_media_dir", str(tmp_path))
    assert (await client.get("/api/pilot/prompts?k=x")).status_code == 403  # off without a code
    monkeypatch.setattr(s, "pilot_code", "pilot-123")
    prompts = (await client.get("/api/pilot/prompts?k=pilot-123")).json()
    assert len(prompts) == 30 and {"id", "lang", "text"} <= set(prompts[0]) and "truth" not in prompts[0]
    form = {"k": "pilot-123", "speaker": "asha", "prompt_id": "H01", "condition": "quiet"}
    files = {"audio": ("c.wav", _wav(), "audio/wav")}
    assert (await client.post("/api/pilot/recordings", data=form, files=files)).status_code == 400  # no consent
    ok = await client.post("/api/pilot/recordings", data={**form, "consent": "true"},
                           files={"audio": ("c.wav", _wav(), "audio/wav")})
    assert ok.status_code == 200 and (tmp_path / "pilot" / "asha_H01_quiet.wav").exists()
    bad = await client.post("/api/pilot/recordings", data={**form, "consent": "true", "speaker": "../etc"},
                            files={"audio": ("c.wav", _wav(), "audio/wav")})
    assert bad.status_code == 400
