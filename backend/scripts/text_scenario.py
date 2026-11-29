"""Drive /ws/live with typed turns (improvement B): checks the agent's tool sequence without audio.

Usage: uv run python scripts/text_scenario.py [--url ws://localhost:8080/ws/live?site=PNQ-B] beat1|nahi|tamil|...
Each scenario is a list of user turns; we wait for turn_complete after each and print transcripts + tools.
Exit code 1 if a scenario's assertions fail.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Any

import websockets

SCENARIOS: dict[str, dict[str, Any]] = {
    "beat1": {"site": "PNQ-B", "turns": [
        "Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, 380 bag. Challan 4 4 7 1.",
        "ruko, challan 4 4 1 7 hai, 4 4 7 1 nahi.",
        "haan, karo.",
    ], "expect_tools": ["match_delivery", "commit_entry"], "expect_posted": True},
    "nahi": {"site": "PNQ-B", "turns": [
        "UltraTech se 250 bag PPC cement aaya, challan 6 6 2 0.",
        "nahi, galat hai, mat karo.",
    ], "expect_tools": ["match_delivery"], "expect_posted": False},
    "duplicate": {"site": "PNQ-B", "turns": [
        "UltraTech ka 200 bag PPC aaya, challan 6 6 0 1.",
    ], "expect_tools": ["match_delivery"], "expect_posted": False, "expect_action": "BLOCK"},
    "tamil": {"site": "MAA-C", "turns": [
        "Inniki 23 workers vandhaanga, 4 mason, Murugan leave.",
        "Seri, podu.",
    ], "expect_tools": ["mark_attendance", "commit_entry"], "expect_posted": True},
    "photo": {"site": "PNQ-B", "photo": "../eval/challans/challan_ambuja_4417_phone.jpg", "turns": [
        "Ambuja ka truck aaya, 380 bag cement, challan 4 4 1 7. Photo bhej di.",
        "haan, karo.",
    ], "expect_tools": ["read_challan", "match_delivery", "commit_entry"], "expect_posted": True},
    "overrate": {"site": "PNQ-B", "photo": "../eval/challans/challan_ultratech_6620_phone.jpg", "turns": [
        "UltraTech ka 250 bag PPC aaya, challan 6 6 2 0. Photo bhej di.",
        "haan, theek hai.",
    ], "expect_tools": ["read_challan", "match_delivery", "commit_entry"], "expect_posted": True,
        "expect_action": "POST_WITH_APPROVAL"},
    "summary": {"site": "PNQ-B", "turns": ["Aaj kya kya aaya?"], "expect_tools": ["today_summary"],
                "expect_posted": False},
}


async def run(url: str, name: str) -> bool:
    sc = SCENARIOS[name]
    tools: list[str] = []
    actions: list[str] = []
    posted = False
    async with websockets.connect(f"{url}?site={sc['site']}&greet=false", max_size=None) as ws:
        ready = json.loads(await ws.recv())
        print(f"== {name} session={ready.get('session_id')} model={ready.get('model')}")
        if sc.get("photo"):
            import urllib.request
            from pathlib import Path

            base = url.replace("ws://", "http://").replace("/ws/live", "")
            data = Path(sc["photo"]).read_bytes()
            boundary = "----munshi"
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"kind\"\r\n\r\nchallan\r\n"
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"c.jpg\"\r\n"
                    f"Content-Type: image/jpeg\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
            req = urllib.request.Request(f"{base}/api/photos", data=body,
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            pid = json.loads(urllib.request.urlopen(req).read())["photo_id"]
            await ws.send(json.dumps({"type": "photo", "photo_id": pid, "kind": "challan"}))
            print(f"  📷 uploaded {pid}")
        for turn in sc["turns"]:
            print(f"  USER: {turn}")
            t0 = time.perf_counter()
            await ws.send(json.dumps({"type": "text", "text": turn}))
            agent_text: list[str] = []
            first_audio = None
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=40)
                if isinstance(msg, bytes):
                    first_audio = first_audio or (time.perf_counter() - t0)
                    continue
                m = json.loads(msg)
                if m["type"] == "transcript" and m["role"] == "agent" and not m.get("partial"):
                    agent_text.append(m["text"])
                elif m["type"] == "tool":
                    r = m["result"]
                    tools.append(m["name"])
                    if r.get("next_action"):
                        actions.append(r["next_action"])
                    print(f"    🔧 {m['name']} {m['latency_ms']}ms -> ok={r.get('ok')} next={r.get('next_action')} "
                          f"code={r.get('code')} draft={r.get('draft_id')} grn={r.get('grn_no')} "
                          f"exc={[e['type'] for e in r.get('exceptions', [])]}")
                elif m["type"] == "posted":
                    posted = True
                elif m["type"] == "error":
                    print("    ERROR", m)
                elif m["type"] == "turn_complete":
                    break
            fa = f"{first_audio:.2f}s" if first_audio else "-"
            print(f"  MUNSHI ({fa}): {''.join(agent_text)}")
    ok = all(t in tools for t in sc["expect_tools"]) and posted == sc["expect_posted"]
    if "expect_action" in sc:
        ok = ok and sc["expect_action"] in actions
    print(f"  => {'PASS' if ok else 'FAIL'} tools={tools} actions={actions} posted={posted}\n")
    return ok


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://localhost:8080/ws/live")
    ap.add_argument("names", nargs="*", default=list(SCENARIOS))
    a = ap.parse_args()
    results = [await run(a.url, n) for n in a.names]
    print(f"{sum(results)}/{len(results)} scenarios passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
