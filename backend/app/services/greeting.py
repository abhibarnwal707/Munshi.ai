"""Instant greeting (NEXT_PHASE 4.2): a short Cloud TTS clip built from the same facts the model would use (name,
today's expected trucks), cached per text. The phone plays it the moment the mic is tapped while the Live session
warms up (4-5 s on a cold start), and the model is told not to greet again."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

from app.config import get_settings

VOICE = {"hi": ("hi-IN", "hi-IN-Chirp3-HD-Kore"), "ta": ("ta-IN", "ta-IN-Chirp3-HD-Kore"),
         "en": ("en-IN", "en-IN-Chirp3-HD-Kore")}


def greeting_text(ctx: dict[str, Any], lang: str, user: str) -> str:
    first = user.split()[0]
    exp = ctx.get("expected_today") or []
    if lang == "ta":
        trucks = f" Inniki {len(exp)} truck varum." if exp else ""
        return f"Vanakkam {first}.{trucks} Sollunga."
    if lang == "en":
        trucks = f" {len(exp)} deliveries are expected today." if exp else ""
        return f"Hello {first}.{trucks} Go ahead."
    trucks = f" Aaj {len(exp)} truck aane hain." if exp else ""
    return f"Namaste {first} ji.{trucks} Boliye."


def _synth(text: str, lang: str) -> bytes:
    from google.cloud import texttospeech as tts

    code, voice = VOICE.get(lang, VOICE["hi"])
    r = tts.TextToSpeechClient().synthesize_speech(
        input=tts.SynthesisInput(text=text), voice=tts.VoiceSelectionParams(language_code=code, name=voice),
        audio_config=tts.AudioConfig(audio_encoding=tts.AudioEncoding.MP3))
    return bytes(r.audio_content)


async def clip(text: str, lang: str) -> bytes:
    """MP3 for this exact text, synthesized once and cached (local media dir or GCS)."""
    s = get_settings()
    key = f"greetings/{hashlib.sha256(f'{lang}|{text}'.encode()).hexdigest()[:24]}.mp3"
    if s.photo_store == "gcs":
        from google.cloud import storage

        blob = storage.Client(project=s.google_cloud_project).bucket(s.gcs_bucket).blob(key)
        if await asyncio.to_thread(blob.exists):
            return await asyncio.to_thread(blob.download_as_bytes)
        data = await asyncio.to_thread(_synth, text, lang)
        await asyncio.to_thread(blob.upload_from_string, data, content_type="audio/mpeg")
        return data
    p = Path(s.local_media_dir) / key
    if p.exists():
        return p.read_bytes()
    data = await asyncio.to_thread(_synth, text, lang)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return data
