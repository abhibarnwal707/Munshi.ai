"""P0 smoke test: text in -> native audio out from the Live model. Saves a WAV and prints the transcript.

Usage:  uv run python scripts/smoke_live.py [--model gemini-3.8-live] [--prompt "..."] [--tool]
Auth:   Application Default Credentials; falls back to `gcloud auth print-access-token` if ADC is missing.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

from google import genai
from google.genai import types


def _client(project: str, location: str) -> genai.Client:
    try:
        import google.auth

        google.auth.default()
        return genai.Client(vertexai=True, project=project, location=location)
    except Exception:
        from google.oauth2.credentials import Credentials

        token = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
        print("[smoke] ADC missing -> using gcloud user access token")
        return genai.Client(vertexai=True, project=project, location=location, credentials=Credentials(token))


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.getenv("LIVE_MODEL", "gemini-3.8-live"))
    ap.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", "munshi-ai-516211"))
    ap.add_argument("--location", default=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"))
    ap.add_argument("--prompt", default="Namaste! Ek line mein Hinglish mein batao: 380 bag cement, challan chaar chaar ek saat. Confirm karoon?")
    ap.add_argument("--tool", action="store_true", help="also verify a BLOCKING function call round-trip")
    ap.add_argument("--out", default="smoke_reply.wav")
    a = ap.parse_args()

    client = _client(a.project, a.location)
    tools = None
    if a.tool:
        tools = [types.Tool(function_declarations=[types.FunctionDeclaration(
            name="match_delivery", description="Verify a delivery against the PO. Always call before answering.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={
                "vendor": types.Schema(type=types.Type.STRING), "qty": types.Schema(type=types.Type.NUMBER),
                "challan_no": types.Schema(type=types.Type.STRING)}, required=["vendor", "qty", "challan_no"]),
            behavior=types.Behavior.BLOCKING)])]
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        output_audio_transcription=types.AudioTranscriptionConfig(),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction="You are Munshi, a construction-site voice clerk. Reply briefly in the user's language.",
        tools=tools,
    )
    print(f"[smoke] connecting model={a.model} project={a.project} location={a.location}")
    t0 = time.perf_counter()
    audio = bytearray()
    transcript: list[str] = []
    first_audio = None
    tool_calls = 0
    try:
        async with client.aio.live.connect(model=a.model, config=config) as session:
            print(f"[smoke] session open in {time.perf_counter() - t0:.2f}s")
            t_send = time.perf_counter()
            prompt = a.prompt if not a.tool else "Ambuja ka 380 bag cement aaya, challan 4417. Verify karo."
            await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
                                              turn_complete=True)
            async for msg in session.receive():
                if msg.tool_call:
                    for fc in msg.tool_call.function_calls or []:
                        tool_calls += 1
                        print(f"[smoke] tool_call {fc.name}({fc.args})")
                        await session.send_tool_response(function_responses=[types.FunctionResponse(
                            id=fc.id, name=fc.name,
                            response={"next_action": "POST_WITH_APPROVAL", "readback": "380 bag, PO 400, 20 short"})])
                sc = msg.server_content
                if not sc:
                    continue
                if sc.model_turn:
                    for p in sc.model_turn.parts or []:
                        if p.inline_data and p.inline_data.data:
                            if first_audio is None:
                                first_audio = time.perf_counter() - t_send
                            audio.extend(p.inline_data.data)
                if sc.output_transcription and sc.output_transcription.text:
                    transcript.append(sc.output_transcription.text)
                if sc.turn_complete:
                    break
    except Exception as e:  # report the exact error to the user (CLAUDE.md 4.1)
        print(f"[smoke] FAILED: {type(e).__name__}: {e}")
        return 1

    out = Path(a.out)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(audio))
    secs = len(audio) / 2 / 24000
    print(f"[smoke] first audio byte after {first_audio:.2f}s" if first_audio else "[smoke] no audio")
    print(f"[smoke] tool calls: {tool_calls}")
    print(f"[smoke] transcript: {''.join(transcript)!r}")
    print(f"[smoke] saved {out} ({secs:.1f}s of 24 kHz audio)")
    return 0 if audio else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
