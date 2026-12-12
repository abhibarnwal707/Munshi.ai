"""Reconnect support: what a dropped live session leaves behind so the next connection can pick it up.

The ledger session id (drafts / basket), the Live API resumption handle (conversation), the event marker nonce,
pending approvals and the last posted GRN (undo) survive a network blip, a Cloud Run timeout or a GoAway, for the
same user at the same site, within RESUME_WINDOW_S.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.agent.state import SessionState

RESUME_WINDOW_S = 15 * 60


@dataclass
class Parked:
    sid: str
    user_id: int
    site_id: int
    nonce: str
    handle: str | None
    lang: str
    pending_approvals: set[int] = field(default_factory=set)
    last_delivery_id: int | None = None
    photos: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)  # server events (PM decisions) that arrived while disconnected
    parked_at: float = field(default_factory=time.time)


RECENT: dict[str, Parked] = {}


def park(st: SessionState) -> None:
    if st.user_id is None:
        return
    RECENT[st.session_id] = Parked(sid=st.session_id, user_id=st.user_id, site_id=st.site_id, nonce=st.nonce,
                                   handle=st.resume_handle, lang=st.lang,
                                   pending_approvals=set(st.pending_approvals),
                                   last_delivery_id=st.last_delivery_id, photos=list(st.photos))


def claim(sid: str | None, user_id: int, site_id: int) -> Parked | None:
    """Take a parked session if it belongs to this user and site and is recent; else None (start fresh)."""
    now = time.time()
    for k in [k for k, p in RECENT.items() if now - p.parked_at > RESUME_WINDOW_S]:
        RECENT.pop(k, None)
    p = RECENT.get(sid or "")
    if p is None or p.user_id != user_id or p.site_id != site_id:
        return None
    return RECENT.pop(p.sid)


def restore(st: SessionState, p: Parked) -> None:
    st.nonce = p.nonce  # the resumed model session was told this marker in its system instruction
    st.resume_handle = p.handle
    st.pending_approvals |= p.pending_approvals
    st.last_delivery_id = p.last_delivery_id
    st.photos = list(p.photos)
    st.pending_system.extend(p.held)  # spoken right after the reconnect (ws flushes them)


def basket_event(drafts: list[dict[str, object]]) -> str:
    if not drafts:
        return ("The connection to the supervisor dropped and is now restored. Do not greet again. Continue where "
                "you left off; if unsure, ask in two words what they need.")
    parts = []
    for d in drafts:
        lines = ", ".join(f"{ln['item']} {ln['qty']} {ln['uom']}" for ln in d.get("lines", []))  # type: ignore[attr-defined]
        parts.append(f"{d['draft_id']}: {d['vendor']} {lines} challan {d['challan_no']}")
    return (f"The connection dropped and is restored. {len(drafts)} draft(s) are still waiting for confirmation: "
            + "; ".join(parts) + ". Do not greet again. In one short sentence remind the supervisor and ask "
            "haan ya nahi. Use these draft ids with commit_entry after a clear yes.")
