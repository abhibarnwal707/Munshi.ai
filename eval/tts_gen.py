"""Synthesize clean speech for every case utterance + follow-up with Google Cloud TTS (16 kHz LINEAR16).
Voices rotate per case (Chirp3-HD + WaveNet, male/female) and speaking rate jitters 0.92-1.15.
Output: eval/audio/clean/<id>__<part>.wav (gitignored). Cached: existing files are skipped.
Usage: uv run --project backend python eval/tts_gen.py [--limit N]
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import random
from pathlib import Path

from google.cloud import texttospeech as tts

ROOT = Path(__file__).parent
OUT = ROOT / "audio" / "clean"
VOICES = {
    "hi-IN": ["hi-IN-Chirp3-HD-Kore", "hi-IN-Chirp3-HD-Puck", "hi-IN-Chirp3-HD-Aoede", "hi-IN-Chirp3-HD-Charon",
              "hi-IN-Wavenet-A", "hi-IN-Wavenet-B"],
    "ta-IN": ["ta-IN-Chirp3-HD-Kore", "ta-IN-Chirp3-HD-Puck", "ta-IN-Chirp3-HD-Aoede", "ta-IN-Chirp3-HD-Charon",
              "ta-IN-Wavenet-A", "ta-IN-Wavenet-B"],
    "en-IN": ["en-IN-Chirp3-HD-Kore", "en-IN-Chirp3-HD-Puck", "en-IN-Chirp3-HD-Aoede", "en-IN-Chirp3-HD-Charon",
              "en-IN-Wavenet-A", "en-IN-Wavenet-B"],
}
LANG_CODE = {"hi": "hi-IN", "hinglish": "hi-IN", "ta": "ta-IN", "tanglish": "ta-IN", "en": "en-IN"}


def synth(client: tts.TextToSpeechClient, text: str, voice: str, rate: float, path: Path) -> str:
    stamp = path.with_suffix(".txt")
    if path.exists() and stamp.exists() and stamp.read_text() == text:
        return "cached"
    cfg = tts.AudioConfig(audio_encoding=tts.AudioEncoding.LINEAR16, sample_rate_hertz=16000)
    if "Chirp3" not in voice:
        cfg.speaking_rate = rate  # Chirp3-HD ignores/limits speaking_rate on some versions
    import time

    from google.api_core.exceptions import ResourceExhausted

    for attempt in range(8):  # TTS quota is per-minute: back off and retry on 429
        try:
            r = client.synthesize_speech(input=tts.SynthesisInput(text=text),
                                         voice=tts.VoiceSelectionParams(language_code=voice[:5], name=voice),
                                         audio_config=cfg)
            break
        except ResourceExhausted:
            time.sleep(2 ** min(attempt, 5))
    else:
        return "failed"
    path.write_bytes(r.audio_content)  # WAV with header
    stamp.write_text(text)  # cache key: regenerate when the case text changes
    return "ok"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cases", default=str(ROOT / "testset" / "cases.jsonl"))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [json.loads(line) for line in Path(a.cases).read_text().splitlines() if line]
    if a.limit:
        cases = cases[: a.limit]
    client = tts.TextToSpeechClient()
    rnd = random.Random(7)
    jobs = []
    meta = {}
    for c in cases:
        lc = LANG_CODE[c["lang"]]
        voice = rnd.choice(VOICES[lc])
        rate = round(rnd.uniform(0.92, 1.15), 2)
        meta[c["id"]] = {"voice": voice, "rate": rate}
        parts = {"main": c["text"], **c["followups"]}
        for part, text in parts.items():
            jobs.append((text, voice, rate, OUT / f"{c['id']}__{part}.wav"))
    with cf.ThreadPoolExecutor(3) as ex:
        res = list(ex.map(lambda j: synth(client, *j), jobs))
    vf = ROOT / "audio" / "voices.json"
    old = json.loads(vf.read_text()) if vf.exists() else {}
    vf.write_text(json.dumps({**old, **meta}, indent=1))  # keep voices of other case files
    print(f"{len(jobs)} clips: {res.count('ok')} synthesized, {res.count('cached')} cached, "
          f"{res.count('failed')} failed -> {OUT}")


if __name__ == "__main__":
    main()
