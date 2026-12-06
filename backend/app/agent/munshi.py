"""ADK root agent "Munshi" + the Live RunConfig (VAD, transcription, resumption, compression)."""

from __future__ import annotations

from typing import Any

from google.adk.agents import Agent
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from app.agent.prompts import build_instruction
from app.agent.state import SessionState
from app.agent.tools import build_tools
from app.config import get_settings


def build_agent(st: SessionState, ctx: dict[str, Any], lang: str, model: str | None = None) -> Agent:
    text = build_instruction(ctx, lang, st.created_by, st.marker)

    def instruction(_: ReadonlyContext) -> str:  # callable => ADK does not template {braces} in the JSON context
        return text

    return Agent(name="munshi", model=model or get_settings().live_model, instruction=instruction,
                 tools=build_tools(st))  # type: ignore[arg-type]


def run_config(ptt: bool = False, resume_handle: str | None = None) -> RunConfig:
    s = get_settings()
    vad = types.AutomaticActivityDetection(
        disabled=ptt,
        start_of_speech_sensitivity=types.StartSensitivity(s.vad_start_sensitivity),
        end_of_speech_sensitivity=types.EndSensitivity(s.vad_end_sensitivity),
        prefix_padding_ms=s.vad_prefix_padding_ms,
        silence_duration_ms=s.vad_silence_duration_ms,
    )
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=s.live_voice_name))),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=vad,
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS),
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            trigger_tokens=100_000, sliding_window=types.SlidingWindow(target_tokens=80_000)),
    )
