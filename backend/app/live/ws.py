"""/ws/live: browser <-> ADK run_live bridge.

Client -> server: binary frames = 16 kHz mono PCM16 LE; JSON text frames:
  {"type":"text","text":...}            typed input (debug / text-mode tests)
  {"type":"photo","photo_id":..,"kind":"challan"|"truck"}
  {"type":"confirm_tap","draft_id":..}   tap alternative to a spoken "haan"
  {"type":"activity_start"} / {"type":"activity_end"}   push-to-talk
  {"type":"geo","lat":..,"lng":..}       evidence (F1)
  {"type":"turn_metric","latency_ms":..} client-measured end-of-speech -> first audio
Server -> client: binary frames = 24 kHz PCM16 audio; JSON frames for transcripts, interrupted, turn_complete,
tool results, draft / posted / reversed / approval cards, status.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from google.adk.agents import LiveRequestQueue
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent.munshi import build_agent, run_config
from app.agent.prompts import session_start_event
from app.agent.state import SESSIONS, SessionState
from app.agent.tools import policy
from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.services.events import bus

log = logging.getLogger("munshi.live")
router = APIRouter()
_sessions = InMemorySessionService()


@router.websocket("/ws/live")
async def live(ws: WebSocket, site: str = "PNQ-B", lang: str | None = None, ptt: bool = False,
               greet: bool = True, user: str | None = None) -> None:
    await ws.accept()
    s = get_settings()
    async with session_factory()() as db:
        site_row = await ledger.get_site(db, site)
        ctx = await ledger.site_context(db, site_row.id)
        who = await ledger.get_or_create_user(db, user or "Supervisor", "supervisor", site_row.id,
                                              lang or site_row.language_pref)
        await db.commit()
    lang = lang or site_row.language_pref
    sid = "S-" + secrets.token_hex(4)
    st = SessionState(session_id=sid, site_id=site_row.id, site_code=site_row.code, site_name=site_row.name,
                      created_by=who.name, lang=lang)
    st.user_id = who.id
    agent = build_agent(st, ctx, lang)
    runner = Runner(app_name="munshi", agent=agent, session_service=_sessions)
    await _sessions.create_session(app_name="munshi", user_id=who.name, session_id=sid)
    q = LiveRequestQueue()
    st.queue = q
    SESSIONS[sid] = st
    send_lock = asyncio.Lock()

    async def send_json(obj: dict[str, Any]) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))

    async def send_bytes(b: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(b)

    bus.publish("session_start", session_id=sid, site=site_row.code, lang=lang, ptt=ptt, model=s.live_model,
                user=who.name)
    await send_json({"type": "status", "state": "ready", "session_id": sid, "site": ctx["site"], "user": who.name,
                     "expected_today": ctx["expected_today"], "model": s.live_model, "ptt": ptt})
    if greet:
        st.say_system(session_start_event(ctx, lang, who.name))

    vad = {"floor": 300.0, "frames": 0, "last_voice": 0.0, "spoke": False, "awaiting": False}

    def server_vad(chunk: bytes) -> None:
        import array
        import math

        a = array.array("h")
        a.frombytes(chunk[: len(chunk) // 2 * 2])
        if not a:
            return
        rms = math.sqrt(sum(x * x for x in a) / len(a))
        thr = max(450.0, vad["floor"] * 2.8)
        if rms > thr:
            vad["frames"] += 1
            vad["last_voice"] = time.perf_counter()
            if vad["frames"] >= 3 and not agent_state["speaking"]:
                vad["spoke"], vad["awaiting"] = True, True
        else:
            vad["frames"] = 0
            vad["floor"] = vad["floor"] * 0.98 + rms * 0.02

    agent_state = {"speaking": False}

    async def upstream() -> None:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()
            if msg.get("bytes") is not None:
                q.send_realtime(types.Blob(mime_type="audio/pcm;rate=16000", data=msg["bytes"]))
                server_vad(msg["bytes"])
                continue
            if not msg.get("text"):
                continue
            m = json.loads(msg["text"])
            kind = m.get("type")
            if kind == "text":
                st.on_user_text(m["text"])
                q.send_content(types.Content(role="user", parts=[types.Part(text=m["text"])]))
                bus.publish("user_turn", session_id=sid, site=st.site_code, text=m["text"], via="text")
            elif kind == "photo":
                st.photos.append(m["photo_id"])
                what = m.get("kind", "challan")
                from app.services import photos as photo_store
                from app.services import vision

                async def _prefetch(pid: str, kind: str) -> dict[str, Any]:
                    img, mime = await photo_store.load_photo(pid)
                    return await (vision.read_plate(img, mime) if kind == "truck" else vision.read_challan(img, mime))

                # start reading now: by the time the model calls read_challan the result is (nearly) ready
                st.vision_tasks[m["photo_id"]] = asyncio.create_task(_prefetch(m["photo_id"], what))
                bus.publish("photo", session_id=sid, site=st.site_code, photo_id=m["photo_id"], photo_kind=what)
                tool = "read_truck_plate" if what == "truck" else "read_challan"
                st.say_system(f"The supervisor uploaded a {what} photo (photo_id={m['photo_id']}). Call {tool} now, "
                              "then continue the entry.")
            elif kind == "confirm_tap":
                async with session_factory()() as db:
                    r = await ledger.commit_entry(db, draft_id=m.get("draft_id") or "all", session_id=sid,
                                                  confirmation_text=None, tapped=True, geo=st.geo,
                                                  created_by_id=st.user_id, policy=policy())
                bus.publish("commit", session_id=sid, site=st.site_code, draft_id=m.get("draft_id"), ok=r.get("ok"),
                            code=r.get("code"), via="tap")
                if r.get("ok"):
                    from app.agent.tools import after_commit

                    await after_commit(st, r)
                st.say_system(f"The supervisor tapped Confirm. commit result: {json.dumps(r, default=str)[:1500]}. "
                              "Tell them the outcome in one short sentence. Do not call commit_entry again.")
            elif kind == "activity_start":
                q.send_activity_start()
            elif kind == "activity_end":
                q.send_activity_end()
            elif kind == "geo":
                st.geo = {"lat": m.get("lat"), "lng": m.get("lng"), "acc": m.get("acc")}
            elif kind == "turn_metric":  # client-side measurement, kept for comparison
                bus.publish("latency_client", session_id=sid, site=st.site_code, turn_id=st.turn_id,
                            latency_ms=m.get("latency_ms"))

    async def downstream() -> None:
        agent_speaking = False
        async for ev in runner.run_live(user_id=who.name, session_id=sid, live_request_queue=q,
                                        run_config=run_config(ptt)):
            if ev.error_code:
                await send_json({"type": "error", "code": ev.error_code, "message": ev.error_message})
                bus.publish("error", session_id=sid, code=ev.error_code, message=ev.error_message)
            if ev.input_transcription and ev.input_transcription.text:
                t = ev.input_transcription.text
                final = not ev.partial
                if final:
                    st.on_user_text(t)
                    bus.publish("user_turn", session_id=sid, site=st.site_code, text=t, via="voice")
                await send_json({"type": "transcript", "role": "user", "text": t, "partial": not final})
            if ev.output_transcription and ev.output_transcription.text:
                if not agent_speaking:
                    st.on_agent_speaking()
                    agent_speaking = True
                final = not ev.partial
                if final:
                    st.last_agent_turn = ev.output_transcription.text
                    bus.publish("agent_turn", session_id=sid, site=st.site_code, text=ev.output_transcription.text)
                await send_json({"type": "transcript", "role": "agent", "text": ev.output_transcription.text,
                                 "partial": not final})
            if ev.content and ev.content.parts:
                for p in ev.content.parts:
                    if p.inline_data and p.inline_data.data and (p.inline_data.mime_type or "").startswith("audio"):
                        if vad["awaiting"] and vad["spoke"]:
                            ms = round((time.perf_counter() - vad["last_voice"]) * 1000)
                            vad["awaiting"] = vad["spoke"] = False
                            if 0 < ms < 15000:
                                bus.publish("latency", session_id=sid, site=st.site_code, turn_id=st.turn_id,
                                            latency_ms=ms, source="server")
                                await send_json({"type": "latency", "latency_ms": ms})
                        agent_state["speaking"] = True
                        if not agent_speaking:
                            st.on_agent_speaking()
                            agent_speaking = True
                        await send_bytes(p.inline_data.data)
            if ev.interrupted:
                agent_speaking = False
                agent_state["speaking"] = False
                await send_json({"type": "interrupted"})
                bus.publish("interrupted", session_id=sid, site=st.site_code, turn_id=st.turn_id)
            if ev.turn_complete:
                agent_speaking = False
                agent_state["speaking"] = False
                await send_json({"type": "turn_complete"})
            if ev.usage_metadata:
                um = ev.usage_metadata
                await send_json({"type": "usage", "prompt_tokens": um.prompt_token_count,
                                 "response_tokens": um.candidates_token_count, "total_tokens": um.total_token_count})
                st.usage["input_tokens"] = max(st.usage["input_tokens"], um.prompt_token_count or 0)
                st.usage["output_tokens"] += 0  # cumulative values arrive in prompt/total counts
                bus.publish("usage", session_id=sid, site=st.site_code,
                            prompt_tokens=um.prompt_token_count, response_tokens=um.candidates_token_count,
                            total_tokens=um.total_token_count,
                            details=[(d.modality.name if d.modality else "?", d.token_count)
                                     for d in (um.prompt_tokens_details or [])] +
                                    [("OUT_" + (d.modality.name if d.modality else "?"), d.token_count)
                                     for d in (um.candidates_tokens_details or [])])

    async def pump() -> None:
        while True:
            await send_json(await st.outbox.get())

    t0 = time.time()
    tasks = [asyncio.create_task(c) for c in (upstream(), downstream(), pump())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                log.error("live task failed: %r", t.exception())
                with contextlib.suppress(Exception):
                    await send_json({"type": "error", "code": "live_failed", "message": str(t.exception())})
    finally:
        for t in tasks:
            t.cancel()
        q.close()
        SESSIONS.pop(sid, None)
        bus.publish("session_end", session_id=sid, site=st.site_code, seconds=round(time.time() - t0, 1))
        with contextlib.suppress(Exception):
            await ws.close()
