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
from app.auth import redeem_ticket
from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.domain.models import Site
from app.domain.relevance import is_on_topic
from app.domain.rules import neutralize_user_text
from app.live import resume
from app.services import quota
from app.services.events import bus

log = logging.getLogger("munshi.live")
HANDLERS: set[asyncio.Task[Any]] = set()  # live socket handlers, so shutdown can let them finish cleanly


async def drain(timeout: float = 10) -> None:
    """Graceful shutdown (Cloud Run SIGTERM, tests): wait for sessions to finish their cleanup DB writes before
    the engine is disposed underneath them."""
    from app.services import offline

    pending = {t for t in HANDLERS | offline.TASKS if not t.done()}
    if pending:
        await asyncio.wait(pending, timeout=timeout)


REASK = {"hi": "Haan ya nahi?", "ta": "Aamaa illaya?", "en": "Yes or no?"}
POSTABLE = ("PROCEED", "POST_WITH_APPROVAL")
# after the answer to a read-back is lost twice in noise, only a tap can confirm (real-voice pilot false commit)
TAP_ASK = {"hi": "Shor zyada hai. Screen par hara HAAN button dabaiye, ya NAHI.",
           "ta": "Sathham adhigam. Screen-la pachai AAMAA button-a amukkunga, illa NAHI.",
           "en": "It's too noisy. Please tap the green YES button on the screen, or NO."}
# spoken/shown when the model connection cannot be restored; never the raw exception text
MODEL_DOWN = {"hi": "Munshi abhi jawab nahi de pa raha. Mic dobara dabaiye, ya Type karke entry kijiye.",
              "ta": "Munshi ippo badhil solla mudiyala. Mic-a thirumba amukkunga, illa Type pannunga.",
              "en": "Munshi can't reach the voice model right now. Tap the mic to try again, or type the entry."}
APP_RESTARTS = 1  # ADK already reconnects transparently with the resumption handle; one extra app-level try


def pcm_rms(chunk: bytes) -> float | None:
    """RMS of 16-bit PCM in C (numpy), so ~800 samples per 50 ms frame don't run as Python multiplications on the
    event loop for every live session."""
    try:
        import numpy as np
    except ImportError:  # never let a missing wheel break the voice loop
        import array
        import math
        import sys

        b = array.array("h", chunk[: len(chunk) // 2 * 2])
        if sys.byteorder == "big":
            b.byteswap()
        return math.sqrt(sum(x * x for x in b) / len(b)) if len(b) else None

    a = np.frombuffer(chunk[: len(chunk) // 2 * 2], dtype="<i2")
    if a.size == 0:
        return None
    return float(np.sqrt(np.mean(a.astype(np.float64) ** 2)))


def _transient(e: BaseException) -> bool:
    """Network-level drops of the Live connection that a resume with the handle can recover from."""
    name = type(e).__name__
    return name.startswith("ConnectionClosed") or isinstance(e, ConnectionError | TimeoutError) or \
        "no close frame" in str(e)


def latency_split(total_ms: int, speech_end: float, heard_at: float, tool_ms: float) -> dict[str, int | None]:
    """End of speech -> first agent audio, split into the parts we can act on:
    vad_wait (end of speech -> model's final transcript of the turn, a proxy for its end-of-turn decision),
    tool (blocking tools in this turn), model (the rest: thinking + first audio)."""
    vad_wait = round((heard_at - speech_end) * 1000) if heard_at and heard_at > speech_end else None
    tool = round(tool_ms)
    model = total_ms - tool - (vad_wait or 0)
    if vad_wait is not None and model < 0:  # transcript arrived late (after audio started): no clean split
        vad_wait, model = None, total_ms - tool
    return {"vad_wait_ms": vad_wait, "tool_ms": tool, "model_ms": max(0, model)}


def track_usage(usage: dict[str, int], um: Any) -> None:
    """Live usage_metadata is cumulative for the session: keep the max of each counter (never add), and split
    input/output tokens by modality from *_tokens_details."""

    def by_modality(details: Any, kind: str) -> int:
        return sum(int(d.token_count or 0) for d in (details or [])
                   if d.modality is not None and d.modality.name == kind)

    out = um.candidates_token_count or getattr(um, "response_token_count", None) or 0
    usage["input_tokens"] = max(usage["input_tokens"], int(um.prompt_token_count or 0))
    usage["output_tokens"] = max(usage["output_tokens"], int(out))
    usage["audio_in_tokens"] = max(usage["audio_in_tokens"], by_modality(um.prompt_tokens_details, "AUDIO"))
    usage["audio_out_tokens"] = max(usage["audio_out_tokens"],
                                    by_modality(getattr(um, "candidates_tokens_details", None)
                                                or getattr(um, "response_tokens_details", None), "AUDIO"))
router = APIRouter()
_sessions = InMemorySessionService()


@router.websocket("/ws/live")
async def live(ws: WebSocket, site: str | None = None, lang: str | None = None, ptt: bool = False,
               greet: bool = True, ticket: str | None = None) -> None:
    await ws.accept()
    me = asyncio.current_task()
    if me is not None:
        HANDLERS.add(me)
        me.add_done_callback(HANDLERS.discard)
    s = get_settings()
    redeemed = await redeem_ticket(ticket, "live")
    who, ticket_extra = redeemed if redeemed else (None, {})
    if who is None:
        await ws.send_text(json.dumps({"type": "error", "code": "auth_required", "message": "Please log in again."}))
        await ws.close(code=4401)
        return
    resume_sid = str(ticket_extra.get("resume") or "")
    old = SESSIONS.get(resume_sid)
    if old is not None and old.user_id == who.id:  # the old socket is half-open: take over from it
        old.kick.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(old.closed.wait(), timeout=4)
    allowance = await quota.can_start_session(who)
    if not allowance.ok:
        await ws.send_text(json.dumps({"type": "ended", "code": allowance.reason, "message": allowance.message}))
        await ws.close(code=4429)
        return
    async with session_factory()() as db:
        user_site = await db.get(Site, who.site_id) if who.site_id else None
        site_row = user_site or await ledger.get_site(db, site or "PNQ-B")  # a supervisor works at their own site
        ctx = await ledger.site_context(db, site_row.id)
    parked = resume.claim(resume_sid, who.id, site_row.id)
    lang = (parked.lang if parked else None) or lang or site_row.language_pref
    sid = parked.sid if parked else "S-" + secrets.token_hex(4)  # same ledger session => drafts survive
    st = SessionState(session_id=sid, site_id=site_row.id, site_code=site_row.code, site_name=site_row.name,
                      created_by=who.name, lang=lang)
    st.user_id = who.id
    st.base_url = f"{'https' if ws.url.scheme == 'wss' else 'http'}://{ws.headers.get('host', '')}"
    if parked:
        resume.restore(st, parked)
    agent = build_agent(st, ctx, lang)
    runner = Runner(app_name="munshi", agent=agent, session_service=_sessions)
    if await _sessions.get_session(app_name="munshi", user_id=who.name, session_id=sid) is None:
        await _sessions.create_session(app_name="munshi", user_id=who.name, session_id=sid)
    q = LiveRequestQueue()
    st.queue = q
    SESSIONS[sid] = st
    quota.ACTIVE[who.id] = sid
    await quota.record(who.id, sessions=1)
    names = {w["name"].split()[0].lower() for w in ctx["workers"]} | \
            {v["name"].split()[0].lower() for v in ctx["vendors"]}
    guard: dict[str, Any] = {"last_activity": time.time(), "tokens": 0, "off_topic": 0, "ended": None}
    send_lock = asyncio.Lock()

    async def send_json(obj: dict[str, Any]) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))

    async def send_bytes(b: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(b)

    bus.publish("session_start", session_id=sid, site=site_row.code, lang=lang, ptt=ptt, model=s.live_model,
                user=who.name, resumed=bool(parked), resumed_model=bool(parked and parked.handle))
    await send_json({"type": "status", "state": "ready", "session_id": sid, "resumed": bool(parked),
                     "site": ctx["site"], "user": who.name,
                     "limits": {"session_seconds": allowance.seconds_left, "idle_seconds": s.idle_timeout_seconds},
                     "expected_today": ctx["expected_today"], "model": s.live_model, "ptt": ptt})
    from app.services import offline

    async with session_factory()() as db:
        adopted = await offline.adopt_into_session(db, who.id, sid)  # entries recorded with no network
        if parked:
            await ledger.refresh_drafts(db, sid)  # they are read back again now: restart the staleness clock
        drafts = await ledger.basket(db, sid) if (parked or adopted) else []
        simple = await ledger.open_simple_drafts(db, sid) if adopted else []
    if adopted:
        bus.publish("offline_adopted", session_id=sid, site=st.site_code, count=adopted)
        await send_json({"type": "basket", "basket": drafts, "offline": adopted})
        parts = [f"{d['draft_id']}: {d['vendor']} " + ", ".join(f"{ln['item']} {ln['qty']} {ln['uom']}"
                                                                for ln in d["lines"]) + f" challan {d['challan_no']}"
                 for d in drafts] + simple
        st.say_system(f"{adopted} entr{'ies were' if adopted > 1 else 'y was'} recorded OFFLINE and are now drafts "
                      f"waiting for confirmation: {'; '.join(parts)}. Greet in one short sentence, say you have the "
                      "offline entries, then read them back one by one exactly as you would a new entry (digit by "
                      "digit for challan numbers) and wait for a clear yes before commit_entry. Never post without it.")
    elif parked:
        st.say_system(resume.basket_event(drafts))  # type: ignore[arg-type]
        if drafts:
            await send_json({"type": "basket", "basket": drafts, "resumed": True})
    elif greet:
        st.say_system(session_start_event(ctx, lang, who.name))
    st.flush_system()  # PM decisions that arrived while the phone was disconnected (resume.restore)

    # heard: the model transcribed user speech in this turn. Only then is a latency sample real: an RMS spike
    # from a jackhammer, or a turn the server started (PM decision, re-ask), must never produce a latency number.
    vad = {"floor": 300.0, "frames": 0, "last_voice": 0.0, "spoke": False, "awaiting": False, "heard_at": 0.0,
           "heard": False}

    def server_vad(chunk: bytes) -> None:
        rms = pcm_rms(chunk)
        if rms is None:
            return
        thr = max(450.0, vad["floor"] * 2.8)
        if rms > thr:
            vad["frames"] += 1
            vad["last_voice"] = time.perf_counter()
            guard["last_activity"] = time.time()
            if vad["frames"] >= 3 and not agent_state["speaking"]:
                if not vad["awaiting"]:
                    st.turn_tool_ms = 0.0  # a new user turn starts the tool-time count
                    vad["heard"] = False
                vad["spoke"], vad["awaiting"], vad["heard_at"] = True, True, 0.0
        else:
            vad["frames"] = 0
            vad["floor"] = vad["floor"] * 0.98 + rms * 0.02

    agent_state = {"speaking": False}
    # confirmation mode: after a read-back, wait for haan/nahi; re-ask in one word if the answer is lost in noise
    confirm: dict[str, Any] = {"ids": [], "since": None, "reasked": 0, "reask_turn": False, "tap_asked": False}
    # the phone keeps playing for seconds after the model's turn_complete: track when playback really ends
    playback = {"until": 0.0}
    side_tasks: set[asyncio.Task[None]] = set()

    async def after_agent_turn() -> None:
        async with session_factory()() as db:
            ids = [d["draft_id"] for d in await ledger.basket(db, sid) if d.get("next_action") in POSTABLE]
            ids += await ledger.open_simple_drafts(db, sid)
        if not ids:
            if confirm["ids"]:
                confirm.update(ids=[], since=None, reasked=0)
                await send_json({"type": "await_confirm", "draft_ids": []})
            return
        # only a turn that READ BACK a draft (or asked our one-word re-ask) waits for haan/nahi; after a
        # clarifying question the user is answering that, not confirming
        armed = st.fresh_readback or confirm["reask_turn"]
        st.fresh_readback, confirm["reask_turn"] = False, False
        if not armed:
            confirm["since"] = None
            return
        if ids != confirm["ids"]:
            confirm["reasked"], confirm["tap_asked"] = 0, False
        # start the silence timer when the read-back has finished PLAYING, not when the model finished sending it
        confirm.update(ids=ids, since=max(time.time(), playback["until"]))
        await send_json({"type": "await_confirm", "draft_ids": ids})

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
                guard["last_activity"] = time.time()
                m["text"] = neutralize_user_text(str(m.get("text", ""))[:2000])  # defuse fake server markers
                confirm["since"] = None
                if not is_on_topic(m["text"], names):
                    guard["off_topic"] += 1
                    await quota.record(who.id, off_topic=1)
                else:
                    guard["off_topic"] = 0
                st.on_user_text(m["text"])
                q.send_content(types.Content(role="user", parts=[types.Part(text=m["text"])]))
                bus.publish("user_turn", session_id=sid, site=st.site_code, text=m["text"], via="text")
            elif kind == "photo":
                guard["last_activity"] = time.time()
                from app.services import photos as photo_store
                from app.services import vision

                meta = await photo_store.photo_meta(str(m.get("photo_id", "")))
                if meta is None or meta.site_id != st.site_id or meta.uploaded_by_id != who.id:
                    await send_json({"type": "error", "code": "photo_denied", "message": "Photo not found."})
                    continue  # only photos this user uploaded for this site
                await quota.record(who.id, photos=1)
                st.photos.append(m["photo_id"])
                what = m.get("kind", "challan")

                async def _prefetch(pid: str, kind: str) -> dict[str, Any]:
                    img, mime = await photo_store.load_photo(pid)
                    return await (vision.read_plate(img, mime) if kind == "truck" else vision.read_challan(img, mime))

                # start reading now: by the time the model calls read_challan the result is (nearly) ready
                vt = asyncio.create_task(_prefetch(m["photo_id"], what))
                vt.add_done_callback(lambda t: t.cancelled() or t.exception())  # mark the error as retrieved
                st.vision_tasks[m["photo_id"]] = vt
                bus.publish("photo", session_id=sid, site=st.site_code, photo_id=m["photo_id"], photo_kind=what)
                tool = "read_truck_plate" if what == "truck" else "read_challan"
                st.say_system(f"The supervisor uploaded a {what} photo (photo_id={m['photo_id']}). Call {tool} now, "
                              "then continue the entry.")
            elif kind == "confirm_tap":
                ids = m.get("draft_ids") or ([m["draft_id"]] if m.get("draft_id") else [])
                ids = [str(i) for i in ids if str(i) != "all"]
                if not ids:  # a tap confirms only the drafts the card showed, never "everything in the basket"
                    await send_json({"type": "error", "code": "confirm_needs_ids",
                                     "message": "Tap Confirm on the entry card."})
                    continue
                async with session_factory()() as db:
                    r = await ledger.commit_entry(db, draft_id=",".join(ids), session_id=sid,
                                                  confirmation_text=None, tapped=True, geo=st.geo,
                                                  created_by_id=st.user_id, policy=policy())
                bus.publish("commit", session_id=sid, site=st.site_code, draft_id=m.get("draft_id"), ok=r.get("ok"),
                            code=r.get("code"), via="tap")
                if r.get("ok"):
                    from app.agent.tools import after_commit

                    st.tap_required = False
                    confirm.update(ids=[], since=None, reasked=0, tap_asked=False)
                    await after_commit(st, r)
                st.say_system(f"The supervisor tapped Confirm. commit result: {json.dumps(r, default=str)[:1500]}. "
                              "Tell them the outcome in one short sentence. Do not call commit_entry again.")
            elif kind == "reject_tap":  # the big NAHI button: discard what was read back and ask what is wrong
                only = [str(i) for i in (m.get("draft_ids") or ([m["draft_id"]] if m.get("draft_id") else []))
                        if str(i) != "all"]
                async with session_factory()() as db:  # only the card's drafts; other basket entries survive
                    n = await ledger.discard_draft(db, session_id=sid, draft_ids=only or None)
                st.reset_entry()
                st.tap_required = False
                confirm.update(ids=[], since=None, reasked=0, tap_asked=False)
                await send_json({"type": "cleared"})
                bus.publish("reject_tap", session_id=sid, site=st.site_code, discarded=n)
                st.say_system("The supervisor tapped NAHI (no) on the read-back; the draft was discarded. Ask in one "
                              "short sentence what was wrong.")
            elif kind == "activity_start":
                q.send_activity_start()
            elif kind == "activity_end":
                q.send_activity_end()
            elif kind == "geo":
                st.geo = {"lat": m.get("lat"), "lng": m.get("lng"), "acc": m.get("acc")}
            elif kind == "turn_metric":  # client-side measurement, kept for comparison
                bus.publish("latency_client", session_id=sid, site=st.site_code, turn_id=st.turn_id,
                            latency_ms=m.get("latency_ms"), first_audio_ms=m.get("first_audio_ms"),
                            source=str(m.get("source") or "client")[:32])

    async def downstream() -> None:
        """If the model stream ends while the phone is still connected (the Live connection closed without an
        error), resume the model session with the saved handle instead of hanging up on the supervisor."""
        nonlocal q
        restarts = 0
        while True:
            try:
                await model_stream()
            except Exception as e:  # a dropped Live connection ("no close frame") is transient: resume it
                if not _transient(e) or restarts >= APP_RESTARTS:
                    raise
                log.warning("model connection dropped in session %s: %r", sid, e)
            if guard["ended"]:
                return
            if restarts >= APP_RESTARTS:  # never just hang up in silence: say why and how to continue
                guard["ended"] = "model_unavailable"
                bus.publish("model_unavailable", session_id=sid, site=st.site_code)
                await send_json({"type": "ended", "code": "model_unavailable",
                                 "message": MODEL_DOWN.get(st.lang, MODEL_DOWN["hi"]), "lang": st.lang})
                return
            restarts += 1
            log.warning("model stream ended in session %s; resuming (%d/%d, handle=%s)", sid, restarts,
                        APP_RESTARTS, bool(st.resume_handle))
            bus.publish("model_reconnect", session_id=sid, site=st.site_code, n=restarts,
                        with_handle=bool(st.resume_handle))
            if q.closed:
                q = LiveRequestQueue()
                st.queue = q
            await asyncio.sleep(0.3)

    async def model_stream() -> None:
        agent_speaking = False
        async for ev in runner.run_live(user_id=who.name, session_id=sid, live_request_queue=q,
                                        run_config=run_config(ptt, st.resume_handle)):
            upd = getattr(ev, "live_session_resumption_update", None)
            if upd is not None and getattr(upd, "new_handle", None):
                st.resume_handle = upd.new_handle  # kept for the next reconnect
            if ev.error_code:  # details go to the log and the console; the supervisor gets a short line
                log.warning("model error in session %s: %s %s", sid, ev.error_code, ev.error_message)
                await send_json({"type": "error", "code": "model_error",
                                 "message": MODEL_DOWN.get(st.lang, MODEL_DOWN["hi"]), "lang": st.lang})
                bus.publish("error", session_id=sid, site=st.site_code, code=ev.error_code, message=ev.error_message)
            if ev.input_transcription and ev.input_transcription.text:
                t = ev.input_transcription.text
                final = not ev.partial
                confirm["since"] = None  # the model heard the user (RMS alone can't tell speech from a jackhammer)
                vad["heard"] = True
                if final and vad["awaiting"] and not vad["heard_at"]:
                    vad["heard_at"] = time.perf_counter()  # proxy for "the model decided the user's turn ended"
                if final:
                    st.on_user_text(t)
                    bus.publish("user_turn", session_id=sid, site=st.site_code, text=t, via="voice")
                    if not is_on_topic(t, names):  # server-side relevance guard (independent of the model)
                        guard["off_topic"] += 1
                        await quota.record(who.id, off_topic=1)
                        bus.publish("off_topic", session_id=sid, site=st.site_code, text=t, count=guard["off_topic"])
                    else:
                        guard["off_topic"] = 0
                await send_json({"type": "transcript", "role": "user", "text": t, "partial": not final})
            if ev.output_transcription and ev.output_transcription.text:
                st.on_agent_output()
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
                            now_pc = time.perf_counter()
                            ms = round((now_pc - vad["last_voice"]) * 1000)
                            vad["awaiting"] = vad["spoke"] = False
                            if 0 < ms < 15000 and vad["heard"]:
                                split = latency_split(ms, vad["last_voice"], vad["heard_at"], st.turn_tool_ms)
                                bus.publish("latency", session_id=sid, site=st.site_code, turn_id=st.turn_id,
                                            latency_ms=ms, source="server", **split)
                                await send_json({"type": "latency", "latency_ms": ms, **split})
                        agent_state["speaking"] = True
                        st.agent_busy = True
                        st.on_agent_output()
                        if not agent_speaking:
                            st.on_agent_speaking()
                            agent_speaking = True
                        now_t = time.time()  # 24 kHz 16-bit mono = 48,000 bytes per second of speech
                        playback["until"] = max(playback["until"], now_t) + len(p.inline_data.data) / 48000
                        await send_bytes(p.inline_data.data)
            if ev.interrupted:
                playback["until"] = time.time()  # the client flushed its buffer
                agent_speaking = False
                agent_state["speaking"] = False
                st.agent_busy = False
                await send_json({"type": "interrupted"})
                bus.publish("interrupted", session_id=sid, site=st.site_code, turn_id=st.turn_id)
            if ev.turn_complete:
                agent_speaking = False
                agent_state["speaking"] = False
                st.agent_busy = False
                await send_json({"type": "turn_complete"})
                st.flush_system()  # server events held back so they didn't cut this turn short
                # own task: a socket close cancels downstream, and must not cut a DB query in half (leaked connection)
                at = asyncio.create_task(after_agent_turn())
                side_tasks.add(at)
                at.add_done_callback(side_tasks.discard)
            if ev.usage_metadata:
                um = ev.usage_metadata
                guard["tokens"] = max(guard["tokens"], um.total_token_count or 0)
                await send_json({"type": "usage", "prompt_tokens": um.prompt_token_count,
                                 "response_tokens": um.candidates_token_count, "total_tokens": um.total_token_count})
                track_usage(st.usage, um)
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

    async def watchdog() -> None:
        """Per-user AI limits: session length / daily minutes, idle mic, token budget, off-topic abuse."""
        t_start, warned = time.time(), False
        limit_s = allowance.seconds_left
        while True:
            await asyncio.sleep(1.0)
            if st.kick.is_set():
                guard["ended"] = "superseded"
                return  # a reconnect from the same user took over
            if (confirm["ids"] and confirm["since"] is not None and s.confirm_reask_seconds > 0
                    and not agent_state["speaking"] and confirm["reasked"] < s.confirm_reask_max
                    and time.time() - confirm["since"] >= s.confirm_reask_seconds):
                confirm["reasked"] += 1
                confirm["since"] = None  # restarts after the agent's next turn
                confirm["reask_turn"] = True
                bus.publish("confirm_reask", session_id=sid, site=st.site_code, n=confirm["reasked"])
                q_text = REASK.get(st.lang, REASK["hi"])
                st.say_system(f"No answer was heard to your read-back (noise). Ask ONLY this, nothing else: "
                              f"\"{q_text}\". Do not repeat the read-back.")
            elif (confirm["ids"] and confirm["since"] is not None and s.confirm_reask_seconds > 0
                    and not agent_state["speaking"] and confirm["reasked"] >= s.confirm_reask_max
                    and not confirm["tap_asked"] and time.time() - confirm["since"] >= s.confirm_reask_seconds):
                # answers were lost in noise twice: a mis-heard "haan" is now likelier than a real one. Voice can no
                # longer confirm these drafts; the supervisor taps (commit_entry returns code tap_required).
                confirm["tap_asked"], confirm["since"] = True, None
                st.tap_required = True
                bus.publish("confirm_tap_required", session_id=sid, site=st.site_code, draft_ids=confirm["ids"])
                await send_json({"type": "confirm_tap_required", "draft_ids": confirm["ids"],
                                 "message": TAP_ASK.get(st.lang, TAP_ASK["hi"])})
                st.say_system(f"Still no answer heard (too noisy). Say ONLY this: \"{TAP_ASK.get(st.lang, TAP_ASK['hi'])}\" "
                              "Voice confirmation is now off for this entry: do not call commit_entry until a new read-back.")
            elapsed = time.time() - t_start
            reason = None
            if not warned and limit_s - elapsed <= 20 and limit_s > 40:
                warned = True
                await send_json({"type": "notice", "code": "time_warning", "seconds_left": 20,
                                 "message": "Session ends in 20 seconds (AI time limit)."})
                st.say_system("In ONE short sentence tell the user this session will close in 20 seconds because of "
                              "the AI time limit, and to finish the current entry.")
            if elapsed >= limit_s:
                reason = ("time_limit", "Session closed: AI time limit reached. Tap the mic to start a new one "
                                        "if you still have minutes today.")
            elif time.time() - guard["last_activity"] > s.idle_timeout_seconds:
                reason = ("idle", "Closed because nobody spoke for a while (saves AI credits). Tap the mic to continue.")
            elif s.quota_enabled and guard["tokens"] >= allowance.tokens_left:
                reason = ("token_limit", "Your daily AI limit is used up. It resets at midnight.")
            elif guard["off_topic"] >= s.off_topic_limit:
                reason = ("off_topic", "Munshi only helps with site work: deliveries, attendance, petty cash, stock "
                                       "and approvals. Session closed after repeated off-topic questions.")
            if reason:
                guard["ended"] = reason[0]
                bus.publish("session_limited", session_id=sid, site=st.site_code, user=who.name, reason=reason[0])
                await send_json({"type": "ended", "code": reason[0], "message": reason[1]})
                return

    t0 = time.time()
    tasks = [asyncio.create_task(c) for c in (upstream(), downstream(), pump(), watchdog())]
    model_failed = False
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                model_failed = True
                log.error("live task failed: %r", t.exception())
                with contextlib.suppress(Exception):  # never send the raw exception text to the phone
                    await send_json({"type": "ended", "code": "model_unavailable",
                                     "message": MODEL_DOWN.get(st.lang, MODEL_DOWN["hi"]), "lang": st.lang})
    finally:
        for t in tasks:
            t.cancel()
        q.close()
        if SESSIONS.get(sid) is st:
            SESSIONS.pop(sid, None)
        if model_failed and time.time() - t0 < 10:
            st.resume_handle = None  # a handle that fails right away is stale: next time start the model fresh
        async def cleanup() -> None:
            if side_tasks:  # let in-flight DB checks finish (they are short) instead of cancelling them mid-query
                await asyncio.wait(side_tasks, timeout=5)
            if quota.ACTIVE.get(who.id) == sid:
                quota.ACTIVE.pop(who.id, None)
            await quota.record(who.id, live_seconds=time.time() - t0, tokens=guard["tokens"])
            bus.publish("session_end", session_id=sid, site=st.site_code, seconds=round(time.time() - t0, 1),
                        tokens=guard["tokens"], reason=guard["ended"], usage=dict(st.usage))
            if guard["ended"] not in ("off_topic",):
                resume.park(st)  # a reconnect within the window picks up drafts + conversation
            st.closed.set()  # last: a reconnect waiting to take over may proceed now

        # its own shielded task: if this handler is cancelled (shutdown, test client), the usage write and the
        # park still finish instead of stopping half-way through a DB call
        ct = asyncio.create_task(cleanup())
        HANDLERS.add(ct)
        ct.add_done_callback(HANDLERS.discard)
        await asyncio.shield(ct)
        with contextlib.suppress(Exception):
            await ws.close()
