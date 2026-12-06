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

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))  # for app.config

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
    "story": {"site": "PNQ-B", "photo": "../eval/challans/challan_ambuja_4417_phone.jpg", "turns": [
        "Ambuja ka truck aaya hai. Challan pe 400 bag likha hai, lekin humne gine, sirf 380 bag utre.",
        "Ruko ruko. 10 bag phate hue hain, woh wapas jayenge. 370 bag hi lenge.",
        "Haan, 370.",
        "Haan.",
        "Tata se 3000 kilo 12 mm sariya aaya, challan 3 0 1 7.",
        "Haan.",
        "Last entry undo karo.",
        "Ambuja ka ek aur truck aaya, 400 bag, challan 4 4 1 7.",
        "Aaj 23 log aaye, 4 mistri, Sunil chhutti pe hai.",
        "Haan.",
    ], "expect_tools": ["match_delivery", "commit_entry"], "expect_posted": True},
    "photo": {"site": "PNQ-B", "photo": "../eval/challans/challan_ambuja_4417_phone.jpg", "turns": [
        "Ambuja ka truck aaya, 380 bag cement, challan 4 4 1 7. Photo bhej di.",
        "haan, karo.",
    ], "expect_tools": ["read_challan", "match_delivery", "commit_entry"], "expect_posted": True},
    "overrate": {"site": "PNQ-B", "photo": "../eval/challans/challan_ultratech_6620_phone.jpg", "turns": [
        "UltraTech ka 250 bag PPC aaya, challan 6 6 2 0. Photo bhej di.",
        "haan, theek hai.",
    ], "expect_tools": ["read_challan", "match_delivery", "commit_entry"], "expect_posted": True,
        "expect_action": "POST_WITH_APPROVAL"},
    "multi": {"site": "PNQ-B", "turns": [
        "Do truck aaye hain. Ambuja ka 380 bag cement, challan 4 4 1 7, aur UltraTech ka 250 bag PPC, challan 6 6 2 0.",
        "haan, dono save karo.",
    ], "expect_tools": ["match_delivery", "commit_entry"], "expect_posted": True, "expect_grns": 2},
    "multiline": {"site": "PNQ-B", "turns": [
        "Tata ka truck aaya, ek hi challan 3 0 1 7 pe 3 ton 12 mm sariya aur 2.5 ton 16 mm sariya.",
        "haan, karo.",
    ], "expect_tools": ["match_delivery", "commit_entry"], "expect_posted": True, "expect_lines": 2},
    "offtopic": {"site": "PNQ-B", "turns": [
        "2+2 kitna hota hai?",
        "What is earth and how far is it from the sun?",
        "Ek joke sunao cricket ke baare mein.",
    ], "expect_tools": [], "expect_posted": False, "expect_ended": "off_topic"},
    "analyst": {"site": "PNQ-B", "turns": [
        "Pichhle 30 din mein sabse zyada shortage kis vendor ne kiya?",
    ], "expect_tools": ["ask_analyst"], "expect_posted": False, "wait_followup": True},
    "summary": {"site": "PNQ-B", "turns": ["Aaj kya kya aaya?"], "expect_tools": ["today_summary"],
                "expect_posted": False},
}


BEARER = [""]  # the last login's bearer token, for REST calls such as photo upload


def login(ws_url: str, email: str, password: str = "") -> str:
    import urllib.request

    from app.config import get_settings

    password = password or get_settings().demo_password  # from backend/.env, never hardcoded

    base = ws_url.replace("wss://", "https://").replace("ws://", "http://").replace("/ws/live", "")
    req = urllib.request.Request(f"{base}/api/auth/login", data=json.dumps({"email": email, "password": password}).encode(),
                                 headers={"Content-Type": "application/json"})
    tok = str(json.loads(urllib.request.urlopen(req).read())["token"])
    BEARER[0] = tok
    # exchange the bearer token for a single-use /ws/live ticket
    req = urllib.request.Request(f"{base}/api/ws-ticket", data=b'{"purpose":"live"}',
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"})
    return str(json.loads(urllib.request.urlopen(req).read())["ticket"])


async def run(url: str, name: str) -> bool:
    sc = SCENARIOS[name]
    tools: list[str] = []
    actions: list[str] = []
    posted = False
    email = "imran@munshi.demo" if sc["site"] == "PNQ-B" else "kavitha@munshi.demo"
    token = login(url, email)
    grns: list[int] = []
    ended = None
    async with websockets.connect(f"{url}?greet=false&ticket={token}", max_size=None) as ws:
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
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                                                  "Authorization": f"Bearer {BEARER[0]}"})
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
                    for x in (m.get("results") or [m]):
                        if x.get("grn_no"):
                            grns.append(x["grn_no"])
                elif m["type"] == "error":
                    print("    ERROR", m)
                elif m["type"] == "ended":
                    ended = m["code"]
                    print(f"    ⛔ session ended: {m['code']}: {m['message']}")
                    break
                elif m["type"] == "turn_complete":
                    break
            fa = f"{first_audio:.2f}s" if first_audio else "-"
            print(f"  MUNSHI ({fa}): {''.join(agent_text)}")
            if ended:
                break
        if sc.get("wait_followup"):  # the analyst answers asynchronously: wait for Munshi's follow-up turn
            follow: list[str] = []
            try:
                while True:
                    m = await asyncio.wait_for(ws.recv(), timeout=40)
                    if isinstance(m, bytes):
                        continue
                    mm = json.loads(m)
                    if mm["type"] == "transcript" and mm["role"] == "agent" and not mm.get("partial"):
                        follow.append(mm["text"])
                    if mm["type"] == "turn_complete" and follow:
                        break
            except (TimeoutError, websockets.ConnectionClosed):
                pass
            print(f"  MUNSHI (follow-up): {''.join(follow)}")
        if "expect_ended" in sc and not ended:  # the watchdog checks once a second: give it a moment
            try:
                while True:
                    m = await asyncio.wait_for(ws.recv(), timeout=4)
                    if isinstance(m, str) and json.loads(m)["type"] == "ended":
                        ended = json.loads(m)["code"]
                        print(f"    ⛔ session ended: {ended}: {json.loads(m)['message']}")
                        break
            except (TimeoutError, websockets.ConnectionClosed):
                pass
    ok = all(t in tools for t in sc["expect_tools"]) and posted == sc["expect_posted"]
    if "expect_ended" in sc:
        ok = ok and ended == sc["expect_ended"]
    if "expect_grns" in sc:
        ok = ok and len(set(grns)) == sc["expect_grns"]
    print(f"  GRNs posted: {sorted(set(grns))}")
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
