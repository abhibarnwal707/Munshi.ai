"""Per-connection state shared by the WebSocket bridge and the tools."""

from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents import LiveRequestQueue
from google.genai import types


@dataclass
class SessionState:
    session_id: str
    site_id: int
    site_code: str
    site_name: str
    created_by: str
    lang: str
    outbox: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)  # JSON events to this client
    queue: LiveRequestQueue | None = None
    # transcripts
    user_buffer: list[str] = field(default_factory=list)  # user speech since the agent last spoke
    last_user_turn: str = ""
    last_agent_turn: str = ""  # echo guard for the commit check
    entry_transcript: list[str] = field(default_factory=list)  # user speech since the last commit/cancel
    since_match: list[str] = field(default_factory=list)  # user speech since the last match_delivery call
    user_heard: asyncio.Event = field(default_factory=asyncio.Event)
    # stale-confirmation guard: (monotonic time, user-turn segment, text) per transcript; the newest draft's creation
    # time; the first agent output after it (= the read-back started). A "haan" only counts if said after that.
    user_log: list[tuple[float, int, str]] = field(default_factory=list)
    segment: int = 0  # increments every time the agent starts a turn
    draft_at: float = 0.0
    readback_at: float = -1.0
    tap_required: bool = False  # answers to the read-back were lost in noise twice: only a tap may confirm now
    pending_system: list[str] = field(default_factory=list)  # server events held while the agent is speaking
    agent_busy: bool = False
    # entry context
    photos: list[str] = field(default_factory=list)
    vision_tasks: dict[str, asyncio.Task[dict[str, Any]]] = field(default_factory=dict)  # prefetch on upload
    last_challan: dict[str, Any] | None = None
    last_challan_photo: str | None = None
    last_truck: str | None = None
    last_delivery_id: int | None = None  # last posted GRN id
    user_id: int | None = None
    pending_approvals: set[int] = field(default_factory=set)
    geo: dict[str, Any] | None = None
    turn_id: int = 0
    started_at: float = field(default_factory=time.time)
    nonce: str = field(default_factory=lambda: secrets.token_hex(4))  # marks genuine server events
    base_url: str = ""  # public origin of this deployment, for links sent outside the app (WhatsApp)
    fresh_readback: bool = False  # a draft was (re)made in this agent turn: its read-back is what the user answers
    turn_tool_ms: float = 0.0  # blocking tool time since the user last spoke (latency split)
    resume_handle: str | None = None  # latest Live API session-resumption handle
    kick: asyncio.Event = field(default_factory=asyncio.Event)  # a reconnect took over this session
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0,
                                                           "audio_in_tokens": 0, "audio_out_tokens": 0})

    def on_user_text(self, text: str) -> None:
        if not text:
            return
        self.user_buffer.append(text)
        self.entry_transcript.append(text)
        self.since_match.append(text)
        self.user_log.append((time.monotonic(), self.segment, text))
        if len(self.user_log) > 80:
            self.user_log = self.user_log[-80:]
        if len(self.entry_transcript) > 60:
            self.entry_transcript = self.entry_transcript[-60:]
        self.user_heard.set()

    def on_new_draft(self) -> None:
        """A draft was (re)made: confirmations said before its read-back no longer count."""
        self.draft_at = time.monotonic()
        self.tap_required = False

    def on_agent_output(self) -> None:
        if self.readback_at <= self.draft_at:
            self.readback_at = time.monotonic()  # the first words/audio after the newest draft: its read-back

    def confirmation_words(self) -> str:
        """The user's latest turn, but only words said after the newest draft's read-back started. Never an older
        turn: an earlier "haan" (to a clarifying question) must not confirm a draft that was never read back."""
        if self.readback_at <= self.draft_at:
            return ""
        fresh = [(seg, t) for ts, seg, t in self.user_log if ts >= self.readback_at]
        if not fresh:
            return ""
        last = fresh[-1][0]
        return " ".join(t for seg, t in fresh if seg == last).strip()

    def on_agent_speaking(self) -> None:
        self.segment += 1
        self.on_agent_output()
        if self.user_buffer:
            self.last_user_turn = " ".join(self.user_buffer).strip()
            self.user_buffer.clear()
            self.turn_id += 1

    def current_user_text(self) -> str:
        """What the user said in reply to the agent's last utterance (falls back to the previous turn)."""
        cur = " ".join(self.user_buffer).strip()
        return cur or self.last_user_turn

    def reset_entry(self) -> None:
        self.entry_transcript.clear()
        self.since_match.clear()
        self.last_challan = None
        self.last_challan_photo = None
        self.last_truck = None

    @property
    def marker(self) -> str:
        return f"[SYSTEM EVENT {self.nonce}]"

    def say_system(self, text: str, urgent: bool = True) -> None:
        """Inject a server event into the live conversation (e.g. a PM decision) so Munshi speaks it.
        urgent=False holds it while the agent is speaking (a PM decision must not cut the read-back in half);
        flush_system() sends it at the end of the agent's turn."""
        if not urgent and self.agent_busy:
            self.pending_system.append(text)
            return
        if self.queue is not None and not self.queue.closed:
            self.queue.send_content(types.Content(role="user", parts=[types.Part(text=f"{self.marker} {text}")]))

    def flush_system(self) -> None:
        held, self.pending_system = self.pending_system, []
        for text in held:
            self.say_system(text)


# Active sessions, for routing PM decisions back to the right supervisor.
SESSIONS: dict[str, SessionState] = {}
