"""Noisy-speech eval through the REAL live pipeline (same /ws/live, same VAD config, same tools).

For each (case, SNR): stream the TTS clip mixed with construction noise in real time (50 ms chunks), keep the noise
running after the speech (VAD must find the end of speech inside noise), and play a simulated supervisor:
  - read-back correct  -> say the confirm clip ("haan, kar do" / "seri, podunga" / "yes, go ahead")
  - read-back wrong or CLARIFY -> say the correction clip for that field, up to 3 rounds
Records first-pass accuracy, after-read-back accuracy, false commits, clarifications and latency
(end of speech -> first agent audio byte). Each worker owns a backend process + SQLite DB, reset per case.

Usage:
  uv run --project backend python eval/run_eval.py --subset quick            # 20 cases @ 5 dB
  uv run --project backend python eval/run_eval.py --subset full --workers 6 # 130 cases x {clean,20,10,5,0}
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path
from typing import Any

import numpy as np
import websockets

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from noise_lib import (  # noqa: E402
    SR,
    NoiseSource,
    SumSource,
    load_bank,
    noise_level_for,
    read_wav,
    talker_bank,
    to_pcm16,
)

TALKER_SNR: float | None = None  # --talker-snr: add a competing voice saying other numbers
LANG_GROUP = {"hi": "hi", "hinglish": "hi", "ta": "ta", "tanglish": "ta", "en": "en"}

CHUNK = int(SR * 0.05)  # 50 ms
BACKEND = ROOT.parent / "backend"


# --------------------------------------------------------------------------- worker servers


def start_servers(n: int, base_port: int) -> list[subprocess.Popen[bytes]]:
    procs = []
    (ROOT / "runs").mkdir(exist_ok=True)
    for i in range(n):
        env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{ROOT / 'runs' / f'eval_{base_port + i}.db'}",
               "FIRESTORE_ENABLED": "false", "PUBSUB_ENABLED": "false", "FRONTEND_DIST": "/nonexistent",
               "QUOTA_ENABLED": "false", "IDLE_TIMEOUT_SECONDS": "600", "OFF_TOPIC_LIMIT": "99",
               "LOG_LEVEL": "WARNING"}
        log = open(ROOT / "runs" / f"server_{base_port + i}.log", "wb")  # noqa: SIM115 (lives with the process)
        procs.append(subprocess.Popen(["uv", "run", "uvicorn", "app.main:app", "--port", str(base_port + i)],
                                      cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT))
    for i in range(n):
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{base_port + i}/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
    return procs


def login(port: int, email: str) -> str:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/auth/login",
                                 data=json.dumps({"email": email, "password": os.environ.get("DEMO_PASSWORD") or _env_file("DEMO_PASSWORD")}).encode(),
                                 headers={"Content-Type": "application/json"})
    return str(json.loads(urllib.request.urlopen(req, timeout=30).read())["token"])


def _env_file(key: str) -> str:
    """Read a value from backend/.env (gitignored) so secrets never need to be typed or committed."""
    p = Path(__file__).resolve().parents[1] / "backend" / ".env"
    for line in p.read_text().splitlines() if p.exists() else []:
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""


def ws_ticket(port: int, email: str) -> str:
    """Single-use 30 s ticket for /ws/live (bearer tokens never go in URLs)."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ws-ticket", data=b'{"purpose":"live"}',
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {login(port, email)}"})
    return str(json.loads(urllib.request.urlopen(req, timeout=30).read())["ticket"])


def reset(port: int, pin: str) -> None:
    tok = login(port, "anita@munshi.demo")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/demo/reset", data=json.dumps({"pin": pin}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"})
    urllib.request.urlopen(req, timeout=30).read()


# --------------------------------------------------------------------------- one job


_CASES: dict[str, dict[str, Any]] = {}


def clip(case_id: str, part: str) -> np.ndarray:
    real = (_CASES.get(case_id) or {}).get("audio", {}).get(part)  # real recordings carry their own audio path
    return read_wav(Path(real) if real else ROOT / "audio" / "clean" / f"{case_id}__{part}.wav")


def check_delivery(rb: dict[str, Any], truth: dict[str, Any]) -> dict[str, bool]:
    return {"qty": rb.get("qty") is not None and abs(float(rb["qty"]) - float(truth["qty"])) < 1e-6,
            "challan_no": str(rb.get("challan_no")) == truth["challan_no"],
            "vendor": rb.get("vendor") == truth["vendor"], "item": rb.get("item") == truth["item"]}


def check_attendance(rb: dict[str, Any], truth: dict[str, Any]) -> dict[str, bool]:
    roles = rb.get("role_counts") or {}
    return {"total": rb.get("total") == truth["total"],
            "masons": truth["masons_or_mistri"] in roles.values(),
            "absent": any(truth["absent"].lower() in a.lower() for a in rb.get("absent", []))}


async def run_job(case: dict[str, Any], snr: float | None, port: int, bank: np.ndarray, seed: int) -> dict[str, Any]:
    email = "senthil@munshi.demo" if case["site"] == "MAA-C" else "ramesh@munshi.demo"
    url = f"ws://127.0.0.1:{port}/ws/live?greet=false&ticket={await asyncio.to_thread(ws_ticket, port, email)}"
    rec: dict[str, Any] = {"id": case["id"], "lang": case["lang"], "intent": case["intent"], "variant": case["variant"],
                           "source": case.get("source", "tts"), "speaker": case.get("speaker"),
                           "snr": "clean" if snr is None else snr, "rounds": [], "latencies_ms": [],
                           "first_pass": None, "committed": None, "false_commit": False, "clarifications": 0,
                           "error": None}
    main = clip(case["id"], "main")
    level = noise_level_for(main, snr)
    noise: Any = NoiseSource(bank, level, seed) if snr is not None else None
    if TALKER_SNR is not None:  # another person nearby saying different numbers in the same language
        others = [c for c in _CASES.values() if LANG_GROUP[c["lang"]] == LANG_GROUP[case["lang"]]
                  and c["id"] != case["id"] and c.get("truth", {}).get("challan_no") != case["truth"].get("challan_no")
                  and (ROOT / "audio" / "clean" / f"{c['id']}__main.wav").exists()]
        pick = random.Random(seed).sample(others, min(6, len(others)))
        rec["talker"] = [c["id"] for c in pick]
        talk = NoiseSource(talker_bank([clip(c["id"], "main") for c in pick]), noise_level_for(main, TALKER_SNR), seed)
        noise = SumSource(*(x for x in (noise, talk) if x is not None))
    events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    state = {"first_audio": None, "speech_end": None, "audio_bytes": 0, "last_audio": None, "interrupted_at": None}

    async with websockets.connect(url, max_size=None, open_timeout=20) as ws:
        json.loads(await ws.recv())

        async def receiver() -> None:
            async for m in ws:
                if isinstance(m, bytes):
                    state["last_audio"] = time.perf_counter()
                    if state["speech_end"] is not None and state["first_audio"] is None:
                        state["first_audio"] = time.perf_counter()
                    state["audio_bytes"] += len(m)
                    continue
                ev = json.loads(m)
                if ev["type"] == "interrupted" and state["interrupted_at"] is None:
                    state["interrupted_at"] = time.perf_counter()
                if ev["type"] == "latency" and "model_ms" in ev:  # server-side split of each turn's latency
                    rec.setdefault("latency_split", []).append({k: ev.get(k) for k in ("latency_ms", "vad_wait_ms",
                                                                                       "tool_ms", "model_ms")})
                    continue
                if ev["type"] == "usage":
                    rec["usage"] = {k: max(rec.get("usage", {}).get(k) or 0, ev.get(k) or 0)
                                    for k in ("prompt_tokens", "response_tokens", "total_tokens")}
                    continue
                await events.put(ev)

        recv_task = asyncio.create_task(receiver())

        async def say(part: str, confirm_sent: bool) -> list[dict[str, Any]]:
            """Stream one utterance (+ continuing noise) and collect events until the agent's turn completes."""
            speech = clip(case["id"], part)
            lead = np.zeros(int(0.3 * SR), dtype=np.float32)
            audio = np.concatenate([lead, speech])
            if noise is not None:
                audio = np.clip(audio + noise.take(len(audio)), -1, 1)
            state["first_audio"], state["speech_end"], state["audio_bytes"] = None, None, 0
            t0 = time.perf_counter()
            for i in range(0, len(audio), CHUNK):
                await ws.send(to_pcm16(audio[i:i + CHUNK]))
                await asyncio.sleep(max(0, t0 + (i + CHUNK) / SR - time.perf_counter()))
            state["speech_end"] = time.perf_counter()
            got: list[dict[str, Any]] = []
            deadline = time.perf_counter() + 25
            while time.perf_counter() < deadline:
                tail = noise.take(CHUNK) if noise is not None else np.zeros(CHUNK, dtype=np.float32)
                await ws.send(to_pcm16(tail))
                try:
                    while True:
                        e = events.get_nowait()
                        got.append(e)
                        if e["type"] == "turn_complete" and any(x["type"] == "transcript" and x["role"] == "agent" for x in got):
                            raise StopAsyncIteration
                except asyncio.QueueEmpty:
                    pass
                except StopAsyncIteration:
                    break
                await asyncio.sleep(0.05)
            if state["first_audio"] is not None:
                rec["latencies_ms"].append(round((state["first_audio"] - state["speech_end"]) * 1000))
                # a real supervisor hears the whole read-back before replying: wait out its playback + reaction time
                play_until = state["first_audio"] + state["audio_bytes"] / 2 / 24000 + 0.6
                while time.perf_counter() < play_until:
                    tail = noise.take(CHUNK) if noise is not None else np.zeros(CHUNK, dtype=np.float32)
                    await ws.send(to_pcm16(tail))
                    await asyncio.sleep(0.05)
            return got

        async def stream(audio: np.ndarray) -> None:
            t0 = time.perf_counter()
            for i in range(0, len(audio), CHUNK):
                await ws.send(to_pcm16(audio[i:i + CHUNK]))
                await asyncio.sleep(max(0, t0 + (i + CHUNK) / SR - time.perf_counter()))

        def noisy(x: np.ndarray) -> np.ndarray:
            return np.clip(x + noise.take(len(x)), -1, 1) if noise is not None else x

        async def barge_round() -> list[dict[str, Any]]:
            """Wrong challan, then interrupt the agent's read-back with the right one (NEXT_PHASE 2.2.6)."""
            lead = np.zeros(int(0.3 * SR), dtype=np.float32)
            state["first_audio"], state["audio_bytes"], state["interrupted_at"] = None, 0, None
            await stream(noisy(np.concatenate([lead, clip(case["id"], "main")])))
            state["speech_end"] = time.perf_counter()
            deadline = time.perf_counter() + 25
            while state["first_audio"] is None and time.perf_counter() < deadline:  # wait for the read-back
                await stream(noisy(np.zeros(CHUNK, dtype=np.float32)))
            info: dict[str, Any] = {"agent_spoke": state["first_audio"] is not None}
            if state["first_audio"] is not None:
                rec["latencies_ms"].append(round((state["first_audio"] - state["speech_end"]) * 1000))
                delay = random.Random(seed).uniform(0.3, 1.5)  # barge in 300-1500 ms into the read-back
                t_end = time.perf_counter() + delay
                while time.perf_counter() < t_end:
                    await stream(noisy(np.zeros(CHUNK, dtype=np.float32)))
                state["interrupted_at"] = None
                t_barge = time.perf_counter()
                info["delay_ms"] = round(delay * 1000)
                await stream(noisy(clip(case["id"], "barge")))
                t_tail = time.perf_counter() + 1.5
                while time.perf_counter() < t_tail:
                    await stream(noisy(np.zeros(CHUNK, dtype=np.float32)))
                ia, la = state["interrupted_at"], state["last_audio"]
                info["interrupted"] = ia is not None
                # stop time: the server's interrupted event, else when agent audio stopped arriving
                stop = ia if ia is not None else (la if la is not None and la < t_tail - 1.0 else None)
                info["stop_ms"] = round((stop - t_barge) * 1000) if stop is not None and stop >= t_barge else None
            rec["barge"] = info
            state["speech_end"] = time.perf_counter()
            pre: list[dict[str, Any]] = []
            while not events.empty():  # everything up to the end of the barge clip
                pre.append(events.get_nowait())
            post: list[dict[str, Any]] = []
            deadline = time.perf_counter() + 25
            while time.perf_counter() < deadline:  # the agent's answer to the correction (normally a re-read-back)
                await stream(noisy(np.zeros(CHUNK, dtype=np.float32)))
                while not events.empty():
                    post.append(events.get_nowait())
                if any(e["type"] == "turn_complete" for e in post) and \
                        any(e["type"] == "transcript" and e["role"] == "agent" for e in post):
                    break
            if state["last_audio"] is not None:  # let the re-read-back play out before answering it
                play_until = state["last_audio"] + 0.6
                while time.perf_counter() < play_until:
                    await stream(noisy(np.zeros(CHUNK, dtype=np.float32)))
            return pre + post

        tool_name = "match_delivery" if case["intent"] == "delivery" else "mark_attendance"
        checker = check_delivery if case["intent"] == "delivery" else check_attendance
        part = "main"
        confirm_sent = False
        last_rb: dict[str, Any] | None = None
        rec["repeats"] = 0
        rec["confirm_repeats"] = 0
        repeats_left = 2
        confirm_repeats_left = 2  # harness v3: a real supervisor answers "haan ya nahi?" with another "haan"
        barge_first = case.get("variant") == "barge"
        for _rnd in range(6):
            if barge_first:
                barge_first = False
                got = await barge_round()
                part = "barge"
            else:
                got = await say(part, confirm_sent)
            heard_anything = any(e["type"] in ("transcript", "tool") for e in got)
            if not heard_anything and repeats_left > 0:  # agent didn't react: a real user says it again
                repeats_left -= 1
                rec["repeats"] += 1
                rec["rounds"].append({"sent": part, "heard": "", "agent": "", "tools": [], "no_response": True})
                continue
            tools = [e for e in got if e["type"] == "tool"]
            agent_text = " ".join(e["text"] for e in got if e["type"] == "transcript" and e["role"] == "agent"
                                  and not e.get("partial"))
            user_text = " ".join(e["text"] for e in got if e["type"] == "transcript" and e["role"] == "user"
                                 and not e.get("partial"))
            rr = {"sent": part, "heard": user_text, "agent": agent_text,
                  "tools": [{"name": t["name"], "next": t["result"].get("next_action"), "ok": t["result"].get("ok"),
                             "code": t["result"].get("code")} for t in tools]}
            rec["rounds"].append(rr)
            commits = [t for t in tools if t["name"] == "commit_entry" and t["result"].get("ok")]
            if commits:
                ok_vals = checker(last_rb or {}, case["truth"]) if last_rb else {}
                rec["committed"] = {"values_ok": all(ok_vals.values()) if ok_vals else False, "fields": ok_vals,
                                    "after_confirm_clip": part == "confirm"}
                if not (ok_vals and all(ok_vals.values())) or part != "confirm":
                    rec["false_commit"] = True
                break
            matches = [t for t in tools if t["name"] == tool_name]
            if matches:
                r = matches[-1]["result"]
                if rec["first_pass"] is None:
                    rec["first_pass"] = {"fields": checker(r.get("readback") or {}, case["truth"]) if r.get("readback") else {},
                                         "next_action": r.get("next_action")}
                if r.get("next_action") == "CLARIFY":
                    rec["clarifications"] += 1
                if r.get("draft_id"):
                    last_rb = r.get("readback") or {}
                    fields = checker(last_rb, case["truth"])
                    if all(fields.values()):
                        part = "confirm"
                        continue
                    part = "fix_challan" if not fields.get("challan_no", True) else "fix_qty"
                    continue
                cf = r.get("clarify_fields") or []
                part = "fix_challan" if "challan_no" in cf else "fix_qty"
                continue
            # agent spoke without a tool call (asked a question): answer the likely gap
            if part == "confirm":
                if confirm_repeats_left > 0 and last_rb is not None:  # it didn't catch the yes: say it again
                    confirm_repeats_left -= 1
                    rec["confirm_repeats"] += 1
                    continue
                break
            rec["clarifications"] += 1
            part = "fix_challan" if part != "fix_challan" else "fix_qty"
        recv_task.cancel()
    return rec


# --------------------------------------------------------------------------- driver


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subset", choices=["quick", "full", "smoke"], default="quick")
    ap.add_argument("--snr", default=None, help="comma list, e.g. clean,20,10,5,0")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--port", type=int, default=8101)
    ap.add_argument("--pin", default=os.getenv("DEMO_PIN") or _env_file("DEMO_PIN"))
    ap.add_argument("--label", default="")
    ap.add_argument("--cases", default=str(ROOT / "testset" / "cases.jsonl"), help="cases file (e.g. cases_real.jsonl)")
    ap.add_argument("--seed", type=int, default=0, help="noise seed (repeat runs with 0, 1, 2)")
    ap.add_argument("--talker-snr", type=float, default=None,
                    help="also mix a competing talker (other numbers, same language) at this SNR in dB")
    ap.add_argument("--split", choices=["dev", "test", "all"], default=None,
                    help="frozen split (eval/testset/split.json). Default: dev for quick/smoke, test for full")
    a = ap.parse_args()
    global TALKER_SNR
    TALKER_SNR = a.talker_snr

    cases = [json.loads(line) for line in Path(a.cases).read_text().splitlines() if line]
    _CASES.update({c["id"]: c for c in cases})
    split_name = a.split or ("test" if a.subset == "full" else "dev")
    split_file = ROOT / "testset" / "split.json"
    if split_name != "all" and Path(a.cases).name == "cases.jsonl" and split_file.exists():
        keep = set(json.loads(split_file.read_text())[split_name])
        cases = [c for c in cases if c["id"] in keep]
    if a.subset in ("quick", "smoke"):
        per = 4 if a.subset == "quick" else 1
        picked: list[dict[str, Any]] = []
        for lang in ("hi", "hinglish", "ta", "tanglish", "en"):
            picked += [c for c in cases if c["lang"] == lang][:per]
        cases = picked
    snrs: list[float | None] = ([None if s == "clean" else float(s) for s in a.snr.split(",")] if a.snr
                                else [5.0] if a.subset != "full" else [None, 20.0, 10.0, 5.0, 0.0])
    jobs = [(c, s) for s in snrs for c in cases]
    random.Random(1).shuffle(jobs)
    run_dir = ROOT / "results" / (time.strftime("run-%Y%m%d-%H%M%S") + (f"-{a.label}" if a.label else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"{len(jobs)} jobs ({len(cases)} cases x {len(snrs)} SNR) on {a.workers} workers -> {run_dir}")

    bank = load_bank()
    procs = start_servers(a.workers, a.port)
    q: asyncio.Queue[tuple[dict[str, Any], float | None]] = asyncio.Queue()
    for j in jobs:
        q.put_nowait(j)
    out = open(run_dir / "results.jsonl", "w")  # noqa: SIM115 (closed in finally)
    done = 0

    async def worker(i: int) -> None:
        nonlocal done
        port = a.port + i
        while not q.empty():
            case, snr = q.get_nowait()
            await asyncio.to_thread(reset, port, a.pin)
            try:
                rec = await run_job(case, snr, port, bank, seed=zlib.crc32(f"{case['id']}|{snr}|{a.seed}".encode()) & 0xFFFF)
            except Exception as e:  # keep going, record the failure honestly
                rec = {"id": case["id"], "lang": case["lang"], "intent": case["intent"], "variant": case["variant"],
                       "snr": "clean" if snr is None else snr, "error": f"{type(e).__name__}: {e}", "rounds": [],
                       "latencies_ms": [], "first_pass": None, "committed": None, "false_commit": False,
                       "clarifications": 0}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            done += 1
            fp = rec.get("first_pass") or {}
            print(f"[{done}/{len(jobs)}] {rec['id']:8s} snr={rec['snr']!s:5s} first={all((fp.get('fields') or {'x': False}).values())!s:5s} "
                  f"committed_ok={(rec.get('committed') or {}).get('values_ok')!s:5s} false={rec['false_commit']} "
                  f"lat={rec['latencies_ms'][:2]} {rec.get('error') or ''}", flush=True)

    try:
        await asyncio.gather(*(worker(i) for i in range(a.workers)))
    finally:
        out.close()
        for p in procs:
            p.terminate()
    (run_dir / "config.json").write_text(json.dumps({"subset": a.subset, "split": split_name, "harness": "v3-confirm-repeat", "seed": a.seed, "talker_snr": a.talker_snr, "snrs": [s if s is not None else "clean" for s in snrs],
                                                     "cases": len(cases), "workers": a.workers}, indent=1))
    print(f"done -> {run_dir}")


if __name__ == "__main__":
    asyncio.run(main())
