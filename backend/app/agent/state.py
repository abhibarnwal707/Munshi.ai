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
        if len(self.entry_transcript) > 60:
            self.entry_transcript = self.entry_transcript[-60:]
        self.user_heard.set()

    def on_agent_speaking(self) -> None:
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

    def say_system(self, text: str) -> None:
        """Inject a server event into the live conversation (e.g. a PM decision) so Munshi speaks it."""
        if self.queue is not None and not self.queue.closed:
            self.queue.send_content(types.Content(role="user", parts=[types.Part(text=f"{self.marker} {text}")]))


# Active sessions, for routing PM decisions back to the right supervisor.
SESSIONS: dict[str, SessionState] = {}
