"""Token accounting, numpy VAD RMS, DUPLICATE_PHOTO, and tap-confirm needs explicit draft ids."""

import io
import json
import math
import struct
from types import SimpleNamespace

import httpx
from PIL import Image

from app.db import base
from app.domain import ledger
from app.live.ws import pcm_rms, track_usage
from app.services import photos


def test_pcm_rms_matches_python() -> None:
    samples = [int(8000 * math.sin(i / 7)) for i in range(800)]
    chunk = struct.pack(f"<{len(samples)}h", *samples)
    expect = math.sqrt(sum(x * x for x in samples) / len(samples))
    assert abs((pcm_rms(chunk) or 0) - expect) < 1e-6
    assert pcm_rms(b"") is None and pcm_rms(b"\x01") is None


def _um(prompt: int, out: int, a_in: int, a_out: int) -> SimpleNamespace:
    m = lambda name: SimpleNamespace(name=name)  # noqa: E731
    return SimpleNamespace(prompt_token_count=prompt, candidates_token_count=out, total_token_count=prompt + out,
                           prompt_tokens_details=[SimpleNamespace(modality=m("AUDIO"), token_count=a_in),
                                                  SimpleNamespace(modality=m("TEXT"), token_count=prompt - a_in)],
                           candidates_tokens_details=[SimpleNamespace(modality=m("AUDIO"), token_count=a_out)])


def test_usage_is_cumulative_max_not_sum() -> None:
    u = {"input_tokens": 0, "output_tokens": 0, "audio_in_tokens": 0, "audio_out_tokens": 0}
    for um in (_um(1000, 50, 400, 45), _um(1800, 130, 900, 120), _um(1700, 120, 850, 110)):
        track_usage(u, um)
    assert u == {"input_tokens": 1800, "output_tokens": 130, "audio_in_tokens": 900, "audio_out_tokens": 120}


def _jpeg(color: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(out, "JPEG")
    return out.getvalue()


async def test_reused_challan_photo_is_flagged(client: httpx.AsyncClient) -> None:
    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
    img = _jpeg("white")
    p1 = await photos.save_photo(img, site_id=site.id, uploaded_by_id=1)
    async with base.session_factory()() as db:
        d = await ledger.match_delivery(db, site_id=site.id, session_id="s1", created_by="R", vendor="Ultratech",
                                        challan_no="9301", item="cement ppc", qty=200, uom="bag", photo_id=p1)
        assert "DUPLICATE_PHOTO" not in json.dumps(d)
        first = await ledger.commit_entry(db, draft_id=d["draft_id"], session_id="s1", confirmation_text="haan",
                                          user_transcript="haan karo")
    p2 = await photos.save_photo(img, site_id=site.id, uploaded_by_id=1)  # same bytes, new challan number
    p3 = await photos.save_photo(_jpeg("gray"), site_id=site.id, uploaded_by_id=1)
    async with base.session_factory()() as db:
        again = await ledger.match_delivery(db, site_id=site.id, session_id="s2", created_by="R", vendor="Ultratech",
                                            challan_no="9302", item="cement ppc", qty=200, uom="bag", photo_id=p2)
        fresh = await ledger.match_delivery(db, site_id=site.id, session_id="s3", created_by="R", vendor="Ultratech",
                                            challan_no="9303", item="cement ppc", qty=200, uom="bag", photo_id=p3)
    types = [e["type"] for e in again["exceptions"]]
    assert "DUPLICATE_PHOTO" in types and again["next_action"] == "POST_WITH_APPROVAL"
    assert str(first["grn_no"]) in json.dumps(again)
    assert "DUPLICATE_PHOTO" not in [e["type"] for e in fresh["exceptions"]]


def test_latency_split() -> None:
    from app.live.ws import latency_split

    assert latency_split(2100, 10.0, 11.0, 300) == {"vad_wait_ms": 1000, "tool_ms": 300, "model_ms": 800}
    assert latency_split(900, 10.0, 0.0, 0) == {"vad_wait_ms": None, "tool_ms": 0, "model_ms": 900}
    assert latency_split(1000, 10.0, 12.0, 0)["vad_wait_ms"] is None  # transcript after audio: no fake split


async def test_greeting_clip_cached(client, monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from urllib.parse import unquote

    from app.config import get_settings
    from app.services import greeting

    monkeypatch.setattr(get_settings(), "local_media_dir", str(tmp_path))  # never touch the real clip cache

    calls: list[str] = []
    monkeypatch.setattr(greeting, "_synth", lambda text, lang: calls.append(text) or b"\xff\xf3fake-mp3")
    tok = (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"})
           ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    r1 = await client.get("/api/greeting", headers=h)
    r2 = await client.get("/api/greeting", headers=h)
    assert r1.status_code == 200 and r1.headers["content-type"] == "audio/mpeg" and r2.content == r1.content
    assert unquote(r1.headers["x-greeting-text"]).startswith("Namaste Ramesh ji") and len(calls) == 1  # cached
    pm = (await client.post("/api/auth/login", json={"email": "anita@munshi.demo", "password": "test-demo-pw"})
          ).json()["token"]
    assert (await client.get("/api/greeting", headers={"Authorization": f"Bearer {pm}"})).status_code == 403


async def test_health_deep(client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from app.db import migrate
    from app.services import vision

    async def at_head(_e):  # type: ignore[no-untyped-def]
        return True

    class Models:
        async def count_tokens(self, **_):  # type: ignore[no-untyped-def]
            return SimpleNamespace(total_tokens=1)

    monkeypatch.setattr(migrate, "is_at_head", at_head)  # test DBs use create_all, not migrations
    monkeypatch.setattr(vision, "_client", lambda: SimpleNamespace(aio=SimpleNamespace(models=Models())))
    pm = (await client.post("/api/auth/login", json={"email": "anita@munshi.demo", "password": "test-demo-pw"})
          ).json()["token"]
    r = (await client.get("/api/health/deep", headers={"Authorization": f"Bearer {pm}"})).json()
    assert r["ok"] and r["db"]["ok"] and r["vertex"]["ok"] and "push" in r["config"]
    sup = (await client.post("/api/auth/login", json={"email": "ramesh@munshi.demo", "password": "test-demo-pw"})
           ).json()["token"]
    assert (await client.get("/api/health/deep", headers={"Authorization": f"Bearer {sup}"})).status_code == 403


async def test_eval_summary_needs_login_and_matches_report(client) -> None:  # type: ignore[no-untyped-def]
    """The console's accuracy panel shows exactly what eval/report.py wrote (no numbers typed into the UI)."""
    from pathlib import Path

    assert (await client.get("/api/eval/summary")).status_code == 401
    r = await client.post("/api/auth/login", json={"email": "anita@munshi.demo", "password": "test-demo-pw"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    s = (await client.get("/api/eval/summary", headers=h)).json()
    report = (Path(__file__).resolve().parents[2] / "docs" / "eval-report.md").read_text()
    pa = s["posted_number_acc"]
    assert f"{100 * pa['value']:.1f}% [{100 * pa['ci'][0]:.1f}, {100 * pa['ci'][1]:.1f}]" in report
    assert s["false_commits"] == 0 and s["runs_n"] > 0
