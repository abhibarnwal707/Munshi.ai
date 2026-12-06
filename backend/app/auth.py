"""Account auth: email + password (scrypt), signed bearer tokens (HMAC-SHA256), FastAPI dependencies.

- Passwords: hashlib.scrypt with a per-user random salt; constant-time compare.
- Tokens: base64url(payload).base64url(hmac) with user id, role and expiry. Secret from AUTH_SECRET (Cloud Run env).
- WebSocket and SSE can't send headers from the browser. They take a short-lived, single-use ?ticket= from
  POST /api/ws-ticket instead, so long-lived bearer tokens never appear in URLs or request logs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from app.config import get_settings
from app.db.base import session_factory
from app.domain.models import User

ROLES = ("supervisor", "pm")  # self-signup roles; "admin" only via scripts/create_admin.py


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt_b64, dk_b64 = stored.split("$")
    dk = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk, base64.b64decode(dk_b64))


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user_id: int, role: str, ttl_hours: int | None = None) -> str:
    s = get_settings()
    payload = {"uid": user_id, "role": role, "exp": int(time.time()) + 3600 * (ttl_hours or s.auth_token_ttl_hours)}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(s.auth_secret.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def parse_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    good = _b64(hmac.new(get_settings().auth_secret.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return None
    try:
        payload: dict[str, Any] = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def token_from_request(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return None


# ---- single-use tickets for WebSocket / SSE (one Cloud Run instance, so in-memory is enough)
TICKET_TTL_S = 30
_tickets: dict[str, tuple[int, str, float, dict[str, Any]]] = {}


def issue_ticket(user_id: int, purpose: str, **extra: Any) -> str:
    now = time.time()
    for k in [k for k, v in _tickets.items() if v[2] < now]:
        _tickets.pop(k, None)
    t = secrets.token_urlsafe(24)
    _tickets[t] = (user_id, purpose, now + TICKET_TTL_S, extra)
    return t


async def redeem_ticket(ticket: str | None, purpose: str) -> tuple[User, dict[str, Any]] | None:
    """Valid once, for TICKET_TTL_S seconds, for one purpose (live | events)."""
    item = _tickets.pop(ticket or "", None)
    if item is None:
        return None
    uid, p, exp, extra = item
    if p != purpose or exp < time.time():
        return None
    async with session_factory()() as db:
        u = (await db.execute(select(User).where(User.id == uid, User.active.is_(True)))).scalar_one_or_none()
    return (u, extra) if u else None


# ---- login throttling: failed attempts per IP and per email, with exponential back-off
LOGIN_WINDOW_S = 15 * 60
LOGIN_MAX_FAILS = 10
_fails: dict[str, list[float]] = {}


def login_wait_seconds(ip: str, email: str) -> int:
    """0 if a login attempt may proceed, else seconds to wait."""
    now = time.time()
    wait = 0
    for key in (f"ip:{ip}", f"em:{email}"):
        hist = [t for t in _fails.get(key, []) if now - t < LOGIN_WINDOW_S]
        _fails[key] = hist
        over = len(hist) - LOGIN_MAX_FAILS + 1
        if over > 0:
            backoff = min(LOGIN_WINDOW_S, 30 * 2 ** (over - 1))
            wait = max(wait, int(hist[-1] + backoff - now))
    return max(0, wait)


def record_login_failure(ip: str, email: str) -> None:
    now = time.time()
    for key in (f"ip:{ip}", f"em:{email}"):
        _fails.setdefault(key, []).append(now)


def clear_login_failures(email: str) -> None:
    _fails.pop(f"em:{email}", None)


async def user_from_token(token: str | None) -> User | None:
    p = parse_token(token)
    if not p:
        return None
    async with session_factory()() as db:
        u = (await db.execute(select(User).where(User.id == p["uid"], User.active.is_(True)))).scalar_one_or_none()
    return u


async def current_user(request: Request) -> User:
    u = await user_from_token(token_from_request(request))
    if u is None:
        raise HTTPException(401, "login required")
    return u


def require_role(*roles: str) -> Any:
    async def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"only {' / '.join(roles)} can do this")
        return user
    return dep


# simple in-memory rate limit for signups (per client IP): makes quota-dodging with many accounts slow
_signups: dict[str, list[float]] = {}


def allow_signup(ip: str) -> bool:
    limit = get_settings().signups_per_ip_per_hour
    now = time.time()
    hist = [t for t in _signups.get(ip, []) if now - t < 3600]
    if len(hist) >= limit:
        _signups[ip] = hist
        return False
    hist.append(now)
    _signups[ip] = hist
    return True
