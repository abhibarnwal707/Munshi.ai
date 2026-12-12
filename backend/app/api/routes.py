"""REST + SSE endpoints for the three views (/site, /pm, /console)."""

from __future__ import annotations

import asyncio
import json
import statistics
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from app.access import escalated_to, event_visible, resolve_site, scope_for
from app.auth import (
    ROLES,
    allow_signup,
    clear_login_failures,
    current_user,
    hash_password,
    issue_ticket,
    login_wait_seconds,
    make_token,
    record_login_failure,
    redeem_ticket,
    require_role,
    token_from_request,
    user_from_token,
    verify_password,
)
from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.domain.models import (
    GRN,
    Approval,
    AuditEvent,
    GRNLine,
    Item,
    POLine,
    POSchedule,
    PurchaseOrder,
    Site,
    SiteInvite,
    User,
    Vendor,
)
from app.services import approvals, photos, quota
from app.services.events import bus

router = APIRouter(prefix="/api")


def _n(v: Any) -> Any:
    if v is None:
        return None
    d = Decimal(str(v))
    return int(d) if d == d.to_integral_value() else float(d)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


@router.get("/health")
async def health() -> dict[str, Any]:
    s = get_settings()
    async with session_factory()() as db:
        n = (await db.execute(select(func.count(Site.id)))).scalar_one()
    return {"ok": True, "sites": n, "live_model": s.live_model, "vision_model": s.vision_model,
            "vad_silence_ms": s.vad_silence_duration_ms, "vad_end_sensitivity": s.vad_end_sensitivity}


@router.get("/health/deep")
async def health_deep(_: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    """DB at the migration head, Vertex reachable (token count, no generation cost), scheduler/push configured."""
    import time as _t

    from app.db import base as _b
    from app.db import migrate

    s = get_settings()
    out: dict[str, Any] = {}
    t0 = _t.perf_counter()
    try:
        out["db"] = {"ok": await migrate.is_at_head(_b.engine()), "head": migrate.head()}
    except Exception as e:
        out["db"] = {"ok": False, "error": type(e).__name__}
    out["db"]["ms"] = round((_t.perf_counter() - t0) * 1000)
    t0 = _t.perf_counter()
    try:
        from app.services.vision import _client

        n = (await _client().aio.models.count_tokens(model=s.text_model, contents="ping")).total_tokens
        out["vertex"] = {"ok": bool(n), "model": s.text_model}
    except Exception as e:
        out["vertex"] = {"ok": False, "error": type(e).__name__}
    out["vertex"]["ms"] = round((_t.perf_counter() - t0) * 1000)
    from app.services import push

    out["config"] = {"demo_mode": s.demo_mode, "push": push.enabled(), "cron": bool(s.cron_secret),
                     "pubsub": s.pubsub_enabled, "bigquery": s.bigquery_enabled, "live_model": s.live_model}
    out["ok"] = out["db"]["ok"] and out["vertex"]["ok"]
    return out


@router.get("/sites")
async def sites() -> list[dict[str, Any]]:
    async with session_factory()() as db:
        out = []
        for r in (await db.execute(select(Site))).scalars():
            sups = [u.name for u in (await db.execute(select(User).where(User.site_id == r.id,
                                                                          User.role == "supervisor"))).scalars()]
            out.append({"code": r.code, "name": r.name, "city": r.city, "language": r.language_pref,
                        "pm": await ledger.site_pm(db, r.id), "supervisors": sups})
        return out


# ------------------------------------------------------------------ accounts


class Signup(BaseModel):
    name: str
    email: str
    password: str
    role: str = "supervisor"
    site: str = "PNQ-B"
    pm_code: str | None = None
    invite_code: str | None = None


class Login(BaseModel):
    email: str
    password: str


def _session(u: User, site_code: str | None) -> dict[str, Any]:
    return {"token": make_token(u.id, u.role),
            "user": {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "site": site_code}}


@router.post("/auth/signup")
async def signup(body: Signup, request: Request) -> dict[str, Any]:
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 128:
        raise HTTPException(400, "Enter a valid email")
    if len(body.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    if not body.name.strip():
        raise HTTPException(400, "Enter your name")
    if body.role not in ROLES:
        raise HTTPException(400, "Role must be supervisor or pm")
    code = get_settings().pm_signup_code
    if body.role == "pm" and (not code or (body.pm_code or "") != code):
        raise HTTPException(403, "Wrong project manager code")
    if not allow_signup(request.client.host if request.client else "?"):
        raise HTTPException(429, "Too many accounts created from this network. Try again later.")
    async with session_factory()() as db:
        if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none():
            raise HTTPException(409, "An account with this email already exists. Log in instead.")
        invite = None
        if body.role == "supervisor" and body.invite_code:
            invite = await db.get(SiteInvite, body.invite_code.strip().upper())
            exp = invite.expires_at if invite else None
            if exp is not None and exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if invite is None or invite.uses_left < 1 or (exp is not None and exp < datetime.now(UTC)):
                raise HTTPException(403, "This invite code is not valid. Ask your project manager for a new one.")
            invite.uses_left -= 1
            site = await db.get(Site, invite.site_id)
            assert site is not None
        elif body.role == "supervisor" and not get_settings().demo_mode:
            raise HTTPException(403, "Supervisors join with an invite code from their project manager.")
        else:
            site = await ledger.get_site(db, body.site)
        u = User(name=" ".join(body.name.split())[:64], email=email, password_hash=hash_password(body.password),
                 role=body.role, site_id=site.id, language=site.language_pref)
        db.add(u)
        await db.flush()
        await ledger.audit(db, site.id, u.name, "user_created", "user", u.id, f"New {u.role} account {email}")
        await db.commit()
        return _session(u, site.code)


@router.post("/auth/login")
async def login(body: Login, request: Request) -> dict[str, Any]:
    ip = request.client.host if request.client else "?"
    email = body.email.strip().lower()
    wait = login_wait_seconds(ip, email)
    if wait:
        raise HTTPException(429, f"Too many wrong attempts. Try again in {max(1, round(wait / 60))} min.",
                            headers={"Retry-After": str(wait)})
    async with session_factory()() as db:
        u = (await db.execute(select(User).where(User.email == email, User.active.is_(True)))).scalar_one_or_none()
        if u is None or not verify_password(body.password, u.password_hash):
            record_login_failure(ip, email)
            raise HTTPException(401, "Wrong email or password")
        clear_login_failures(email)
        site = await db.get(Site, u.site_id) if u.site_id else None
        return _session(u, site.code if site else None)


class TicketReq(BaseModel):
    purpose: str = "live"
    resume: str | None = None


@router.post("/ws-ticket")
async def ws_ticket(body: TicketReq, user: User = Depends(current_user)) -> dict[str, Any]:
    """Short-lived (30 s), single-use ticket for /ws/live or /api/events, so bearer tokens stay out of URLs."""
    if body.purpose not in ("live", "events"):
        raise HTTPException(400, "purpose must be live or events")
    extra = {"resume": body.resume} if body.resume else {}
    return {"ticket": issue_ticket(user.id, body.purpose, **extra), "expires_in": 30}


class InviteReq(BaseModel):
    uses: int = 1
    days: int = 7


@router.post("/invites")
async def create_invite(body: InviteReq, pm: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    """A PM invites supervisors to their own site."""
    import secrets as _s

    if pm.site_id is None:
        raise HTTPException(400, "no site")
    uses, days = max(1, min(body.uses, 20)), max(1, min(body.days, 30))
    code = "".join(_s.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    async with session_factory()() as db:
        db.add(SiteInvite(code=code, site_id=pm.site_id, created_by_id=pm.id, uses_left=uses,
                          expires_at=datetime.now(UTC) + timedelta(days=days)))
        await ledger.audit(db, pm.site_id, pm.name, "invite_created", "site", pm.site_id,
                           f"{pm.name} created a supervisor invite ({uses} use(s), {days} days)")
        await db.commit()
    return {"code": code, "uses": uses, "days": days}


@router.get("/auth/me")
async def me(user: User = Depends(current_user)) -> dict[str, Any]:
    async with session_factory()() as db:
        site = await db.get(Site, user.site_id) if user.site_id else None
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role,
            "site": site.code if site else None, "usage": await quota.usage_today(user)}


@router.get("/me/usage")
async def my_usage(user: User = Depends(current_user)) -> dict[str, Any]:
    return await quota.usage_today(user)


class Ask(BaseModel):
    question: str


@router.post("/ask")
async def ask_munshi(body: Ask, user: User = Depends(require_role("pm"))) -> dict[str, Any]:
    """Ask Munshi (analyst sub-agent): read-only, governed BigQuery answers for the PM's own site."""
    if not get_settings().analyst_enabled:
        raise HTTPException(503, "Analyst is disabled")
    q = body.question.strip()
    if not q or len(q) > 400:
        raise HTTPException(400, "Ask a question (max 400 characters)")
    allowed = await quota.can_ask_analyst(user)
    if not allowed.ok:
        raise HTTPException(429, allowed.message)
    from app.agent import analyst

    async with session_factory()() as db:
        site = await db.get(Site, user.site_id) if user.site_id else None
    r = await analyst.ask(q, site.code if site else "PNQ-B", user=f"u{user.id}")
    await quota.record(user.id, analyst=1, tokens=r["tokens_in"] + r["tokens_out"])
    bus.publish("analyst", site=site.code if site else None, question=q, latency_ms=r["latency_ms"],
                tokens=r["tokens_in"] + r["tokens_out"], sql_count=len(r["sql"]))
    return r


@router.get("/users")
async def users(role: str | None = None, site: str | None = None,
                me: User = Depends(current_user)) -> list[dict[str, Any]]:
    st = await resolve_site(me, site)  # own site only (403 for others)
    async with session_factory()() as db:
        q = select(User, Site).join(Site, User.site_id == Site.id, isouter=True).where(User.active.is_(True),
                                                                                      Site.id == st.id)
        if role:
            q = q.where(User.role == role)
        return [{"id": u.id, "name": u.name, "role": u.role, "site": s.code if s else None}
                for u, s in (await db.execute(q.order_by(User.name))).all()]


@router.post("/photos")
async def upload_photo(file: UploadFile = File(...), kind: str = Form("challan"),
                       user: User = Depends(current_user)) -> dict[str, Any]:
    allowed = await quota.can_read_photo(user)
    if not allowed.ok:
        raise HTTPException(429, allowed.message)
    data = await file.read()
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(413, "photo too large")
    try:
        pid = await photos.save_photo(data, file.content_type or "", site_id=user.site_id, uploaded_by_id=user.id,
                                      kind="truck" if kind == "truck" else "challan")
    except photos.BadImage as e:
        raise HTTPException(415, str(e)) from e
    return {"photo_id": pid, "kind": kind}


@router.post("/offline/entries")
async def offline_entry(client_id: str = Form(...), audio: UploadFile = File(...), photo: UploadFile | None = File(None),
                        recorded_at: int | None = Form(None), lat: float | None = Form(None),
                        lng: float | None = Form(None), user: User = Depends(require_role("supervisor"))
                        ) -> dict[str, Any]:
    """Upload one entry recorded offline. Idempotent on (user, client_id). It becomes DRAFTS, never a posting:
    the supervisor confirms it in the next live session."""
    from app.domain.models import OfflineEntry
    from app.services import offline

    cid = client_id.strip()[:64]
    if not cid:
        raise HTTPException(400, "client_id required")
    async with session_factory()() as db:
        prev = (await db.execute(select(OfflineEntry).where(OfflineEntry.user_id == user.id,
                                                            OfflineEntry.client_id == cid))).scalar_one_or_none()
        if prev is not None:  # a retry after a dropped response: same answer, no second extraction
            return {"id": prev.id, "client_id": cid, "status": prev.status, "draft_ids": prev.draft_ids, "dup": True}
    allowed = await quota.can_read_photo(user)  # each offline entry is one paid extraction: same daily cap
    if not allowed.ok:
        raise HTTPException(429, allowed.message)
    data = await audio.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "recording too long (max ~4 minutes)")
    try:
        offline.sniff_audio(data)
    except ValueError as e:
        raise HTTPException(415, str(e)) from e
    pid = None
    if photo is not None:
        pdata = await photo.read()
        if pdata:
            try:
                pid = await photos.save_photo(pdata, site_id=user.site_id, uploaded_by_id=user.id)
            except photos.BadImage as e:
                raise HTTPException(415, str(e)) from e
    key = await offline.save_audio(f"u{user.id}-{cid}", data)
    from app.domain.models import OfflineEntry as OE

    async with session_factory()() as db:
        e = OE(client_id=cid, user_id=user.id, site_id=user.site_id, audio_key=key, photo_id=pid,
               gps={"lat": lat, "lng": lng} if lat is not None and lng is not None else None,
               recorded_at=datetime.fromtimestamp(recorded_at, UTC) if recorded_at else None)
        db.add(e)
        await db.commit()
        eid = e.id
    await quota.record(user.id, photos=1)
    offline.schedule(eid)
    return {"id": eid, "client_id": cid, "status": "received", "draft_ids": []}


@router.get("/offline/entries")
async def my_offline_entries(user: User = Depends(current_user)) -> list[dict[str, Any]]:
    from app.domain.models import OfflineEntry

    async with session_factory()() as db:
        rows = (await db.execute(select(OfflineEntry).where(OfflineEntry.user_id == user.id)
                                 .order_by(desc(OfflineEntry.id)).limit(50))).scalars()
        return [{"id": r.id, "client_id": r.client_id, "status": r.status, "draft_ids": r.draft_ids,
                 "result": r.result, "created_at": _iso(r.created_at)} for r in rows]


async def _store_report(site: Site, r: dict[str, Any], actor: str) -> None:
    async with session_factory()() as db:
        await ledger.audit(db, site.id, actor, "daily_report", "site", site.id,
                           f"Daily report {r['facts']['day']} ({r['source']})", report=r)
        await db.commit()
    bus.publish("daily_report", site=site.code, day=r["facts"]["day"], source=r["source"])


@router.post("/reports/daily")
async def daily_report(site: str | None = None, day: str | None = None,
                       me: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    """Build today's (or `day`'s) site report: numbers from SQL, prose from Flash, every number re-verified."""
    from datetime import date as _date

    from app.services import daily_report as dr

    st = await resolve_site(me, site)
    try:
        d = _date.fromisoformat(day) if day else None
    except ValueError as e:
        raise HTTPException(400, "day must be YYYY-MM-DD") from e
    allowed = await quota.can_ask_analyst(me)  # a report is one paid model call: same daily cap as Ask Munshi
    if not allowed.ok:
        raise HTTPException(429, allowed.message)
    async with session_factory()() as db:
        r = await dr.build(db, st, d)
    await quota.record(me.id, analyst=1)
    await _store_report(st, r, me.name)
    return r


@router.get("/reports/daily/latest")
async def latest_report(site: str | None = None, me: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    st = await resolve_site(me, site)
    async with session_factory()() as db:
        a = (await db.execute(select(AuditEvent).where(AuditEvent.site_id == st.id, AuditEvent.action == "daily_report")
                              .order_by(desc(AuditEvent.id)).limit(1))).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, "no report yet")
    return {**a.details.get("report", {}), "created_at": _iso(a.created_at), "by": a.actor}


@router.post("/reports/daily/run")
async def daily_report_cron(request: Request) -> dict[str, Any]:
    """Cloud Scheduler (19:00 IST) builds every site's report. Authenticated by the X-Cron-Secret header."""
    import hmac

    from app.services import daily_report as dr

    secret = get_settings().cron_secret
    given = request.headers.get("x-cron-secret", "")
    if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(403)
    out = []
    async with session_factory()() as db:
        sites_ = list((await db.execute(select(Site))).scalars())
    for st in sites_:
        async with session_factory()() as db:
            r = await dr.build(db, st)
        await _store_report(st, r, "scheduler")
        out.append({"site": st.code, "source": r["source"]})
    return {"ok": True, "reports": out}


@router.get("/push/vapid-key")
async def vapid_key(_: User = Depends(current_user)) -> dict[str, Any]:
    from app.services import push

    return {"enabled": push.enabled(), "key": get_settings().vapid_public_key or None}


class PushSub(BaseModel):
    endpoint: str
    keys: dict[str, str]


@router.post("/push/subscribe")
async def push_subscribe(body: PushSub, me: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    from app.domain.models import PushSubscription

    if not body.endpoint.startswith("https://") or len(body.endpoint) > 512:
        raise HTTPException(400, "bad endpoint")
    async with session_factory()() as db:
        old = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
               ).scalar_one_or_none()
        if old is None:
            db.add(PushSubscription(user_id=me.id, endpoint=body.endpoint, p256dh=body.keys.get("p256dh", "")[:128],
                                    auth=body.keys.get("auth", "")[:64]))
        else:
            old.user_id = me.id
        await db.commit()
    return {"ok": True}


@router.post("/approvals/escalation-sweep")
async def escalation_sweep(request: Request) -> dict[str, Any]:
    """Cloud Scheduler every 5 min: remind, then escalate undecided approvals. X-Cron-Secret header."""
    import hmac

    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(request.headers.get("x-cron-secret", "").encode(), secret.encode()):
        raise HTTPException(403)
    return {"ok": True, "actions": await approvals.escalation_sweep()}


async def _photo_of_escalated(me: User, pid: str) -> bool:
    ids = await escalated_to(me)
    if not ids:
        return False
    async with session_factory()() as db:
        n = (await db.execute(select(func.count(Approval.id)).join(GRN, Approval.grn_id == GRN.id)
                              .where(Approval.id.in_(ids), GRN.photo_id == pid))).scalar_one()
    return bool(n)


@router.get("/greeting")
async def greeting(me: User = Depends(require_role("supervisor"))) -> Response:
    """Instant greeting clip (MP3) played while the live session warms up; text in the X-Greeting-Text header."""
    from urllib.parse import quote

    from app.services import greeting as gr

    st = await resolve_site(me, None)
    async with session_factory()() as db:
        ctx = await ledger.site_context(db, st.id)
    text = gr.greeting_text(ctx, st.language_pref, me.name)
    try:
        data = await gr.clip(text, st.language_pref)
    except Exception as e:  # TTS unavailable: the model greets as before
        raise HTTPException(503, "greeting unavailable") from e
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=600",
                                                            "X-Greeting-Text": quote(text)})


@router.post("/maintenance/retention")
async def retention_job(request: Request) -> dict[str, Any]:
    """Cloud Scheduler, daily: remove old voice transcripts and offline recordings. X-Cron-Secret header."""
    import hmac

    from app.services import retention

    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(request.headers.get("x-cron-secret", "").encode(), secret.encode()):
        raise HTTPException(403)
    return {"ok": True, **(await retention.run())}


@router.post("/me/consent")
async def consent(me: User = Depends(current_user)) -> dict[str, Any]:
    """The user accepted the data notice (what is recorded, why, for how long). Recorded in the audit trail."""
    async with session_factory()() as db:
        await ledger.audit(db, me.site_id, me.name, "consent_given", "user", me.id,
                           f"{me.name} accepted the data notice (v1)", notice="v1")
        await db.commit()
    return {"ok": True, "notice": "v1"}


@router.get("/export/grns")
async def export_grns(fmt: str = "tally", start: str | None = None, end: str | None = None,
                      site: str | None = None, me: User = Depends(require_role("pm", "admin"))) -> Response:
    """Posted GRNs for accounts: Tally Prime XML (Receipt Note vouchers) or SAP goods-receipt CSV (mvt 101)."""
    from datetime import date as _date

    from app.domain import clock as _clock
    from app.services import erp_export

    st = await resolve_site(me, site)
    try:
        d1 = _date.fromisoformat(end) if end else _clock.today_in(st.timezone)
        d0 = _date.fromisoformat(start) if start else d1 - timedelta(days=30)
    except ValueError as e:
        raise HTTPException(400, "dates must be YYYY-MM-DD") from e
    async with session_factory()() as db:
        grns = await erp_export.posted_grns(db, st, d0, d1)
        await ledger.audit(db, st.id, me.name, "erp_export", "site", st.id,
                           f"{me.name} exported {len(grns)} GRNs ({fmt}, {d0} to {d1})")
        await db.commit()
    name = f"munshi-{st.code}-grns-{d0}-{d1}"
    if fmt == "sap":
        return Response(erp_export.sap_csv(st, grns), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}-sap.csv"'})
    if fmt != "tally":
        raise HTTPException(400, "fmt must be tally or sap")
    return Response(erp_export.tally_xml(st, grns), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}-tally.xml"'})


# ---------------------------------------------------------------- real-voice pilot (/record)

_PILOT_RE = __import__("re").compile(r"^[a-z][a-z0-9]{1,23}$")


def _pilot_ok(code: str) -> None:
    import hmac

    want = get_settings().pilot_code
    if not want or not hmac.compare_digest(code.encode(), want.encode()):
        raise HTTPException(403, "pilot link not valid")


@router.get("/pilot/prompts")
async def pilot_prompts(k: str) -> list[dict[str, Any]]:
    """Prompts to read aloud (ground truth stays server-side, in eval/testset/real_prompts.jsonl)."""
    from pathlib import Path as _P

    _pilot_ok(k)
    return json.loads((_P(__file__).resolve().parents[1] / "data" / "pilot_prompts.json").read_text())


@router.post("/pilot/recordings")
async def pilot_upload(k: str = Form(...), speaker: str = Form(...), prompt_id: str = Form(...),
                       condition: str = Form("quiet"), consent: bool = Form(False),
                       audio: UploadFile = File(...)) -> dict[str, Any]:
    """One consented clip from a pilot speaker, stored as <speaker>_<prompt>_<quiet|noisy>.wav for
    eval/import_real.py. Never used for anything but the evaluation."""
    from app.services import offline

    _pilot_ok(k)
    if not consent:
        raise HTTPException(400, "consent is required")
    spk = speaker.strip().lower()
    if not _PILOT_RE.match(spk) or condition not in ("quiet", "noisy") or not __import__("re").match(
            r"^H\d{2}$", prompt_id):
        raise HTTPException(400, "bad speaker / prompt / condition")
    data = await audio.read()
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(413, "clip too long")
    try:
        offline.sniff_audio(data)
    except ValueError as e:
        raise HTTPException(415, str(e)) from e
    key = await offline.save_audio(f"{spk}_{prompt_id}_{condition}", data, prefix="pilot")
    bus.publish("pilot_clip", speaker=spk, prompt_id=prompt_id, condition=condition)
    return {"ok": True, "key": key}


@router.get("/analytics/looker-link")
async def looker_link(_: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    """One-click Looker Studio dashboard over the curated, de-identified BigQuery views (Linking API)."""
    from app.services import looker

    s = get_settings()
    return {"url": looker.link(s.google_cloud_project, s.bq_dataset), "views": [v for v, _ in looker.VIEWS]}


@router.get("/photos/{pid}")
async def get_photo(pid: str, me: User = Depends(current_user)) -> Response:
    meta = await photos.photo_meta(pid)
    if meta is None:
        raise HTTPException(404)
    if not (await scope_for(me)).has_site_id(meta.site_id) and not await _photo_of_escalated(me, pid):
        raise HTTPException(403, "you don't have access to this photo")
    try:
        data, mime = await photos.load_photo(pid)
    except FileNotFoundError as e:
        raise HTTPException(404) from e
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


async def _grn_card(db: Any, g: GRN, vendors: dict[int, Vendor]) -> dict[str, Any]:
    v = vendors[g.vendor_id]
    since = datetime.now(UTC) - timedelta(days=30)
    past_issues = (await db.execute(select(func.count(Approval.id)).join(GRN, Approval.grn_id == GRN.id).where(
        GRN.vendor_id == g.vendor_id, GRN.id != g.id, Approval.requested_at >= since))).scalar_one()
    return {
        "grn_id": g.id, "delivery_id": g.id, "grn_no": g.grn_no, "status": g.status,
        "approval_status": g.approval_status, "payment_hold": g.payment_hold, "vendor": v.name,
        "vendor_reliability": v.reliability_score, "vendor_issues_30d": past_issues,
        "challan_no": g.challan_no, "truck_no": g.truck_no, "photo_id": g.photo_id, "created_by": g.created_by,
        "posted_at": _iso(g.posted_at), "value_inr": _n(g.value_inr), "evidence": g.evidence,
        "lines": g.readback.get("lines", []),
        "item": (g.readback.get("lines") or [{}])[0].get("item"),
        "qty": (g.readback.get("lines") or [{}])[0].get("qty"),
        "uom": (g.readback.get("lines") or [{}])[0].get("uom"),
    }


@router.get("/approvals")
async def list_approvals(site: str | None = None, status: str = "all", limit: int = 40,
                         me: User = Depends(current_user)) -> list[dict[str, Any]]:
    st = await resolve_site(me, site)
    async with session_factory()() as db:
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        sites_ = {s.id: s for s in (await db.execute(select(Site))).scalars()}
        q = select(Approval)
        if status == "pending":
            q = q.where(Approval.status == "pending")
        elif status == "decided":
            q = q.where(Approval.status.in_(["approved", "rejected"]))
        else:
            q = q.where(Approval.status != "void")
        extra = await escalated_to(me) if site is None else set()  # escalated to me as backup approver
        q = q.where((Approval.site_id == st.id) | (Approval.id.in_(extra))) if extra else \
            q.where(Approval.site_id == st.id)
        out = []
        for ap in (await db.execute(q.order_by(desc(Approval.requested_at)).limit(limit))).scalars():
            g = await db.get(GRN, ap.grn_id)
            card = await _grn_card(db, g, vendors)
            out.append({**card, "approval_id": ap.id, "approval": {
                "status": ap.status, "reasons": ap.reasons, "summary": ap.summary,
                "value_at_risk_inr": _n(ap.value_at_risk_inr), "requested_by": ap.requested_by,
                "assigned_to": ap.assigned_to, "decided_by": ap.decided_by, "note": ap.note,
                "requested_at": _iso(ap.requested_at), "decided_at": _iso(ap.decided_at)},
                "site": sites_[ap.site_id].name, "site_code": sites_[ap.site_id].code})
        return out


class Decision(BaseModel):
    decision: str
    by: str = "PM"
    note: str | None = None


@router.post("/approvals/{approval_id}")
async def decide(approval_id: int, body: Decision, pm: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    if body.decision not in ("approved", "rejected"):
        raise HTTPException(400, "decision must be approved|rejected")
    async with session_factory()() as db:
        ap = await db.get(Approval, approval_id)
    if ap is None:
        raise HTTPException(404, "unknown approval")
    if not (await scope_for(pm)).has_site_id(ap.site_id) and approval_id not in await escalated_to(pm):
        raise HTTPException(403, "this approval belongs to another site")
    # the decider is the logged-in PM, never a name sent by the client
    r = await approvals.decide(approval_id, body.decision, pm.name, body.note, by_id=pm.id)
    if not r.get("ok"):
        raise HTTPException(409, r.get("code", "not_pending"))
    return r


@router.get("/audit")
async def audit_feed(site: str | None = None, limit: int = 50, me: User = Depends(current_user)) -> list[dict[str, Any]]:
    st = await resolve_site(me, site)
    async with session_factory()() as db:
        q = select(AuditEvent).where(AuditEvent.site_id == st.id)
        rows = (await db.execute(q.order_by(desc(AuditEvent.created_at), desc(AuditEvent.id)).limit(limit))).scalars()
        return [{"id": a.id, "at": _iso(a.created_at), "actor": a.actor, "action": a.action, "summary": a.summary}
                for a in rows]


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return vals[max(0, min(len(vals) - 1, round(p / 100 * (len(vals) - 1))))]


@router.get("/eval/summary")
async def eval_summary(me: User = Depends(current_user)) -> dict[str, Any]:
    """Headline of the noisy-speech evaluation, written by eval/report.py from the saved runs (display only)."""
    from pathlib import Path as _P

    f = _P(__file__).resolve().parents[1] / "data" / "eval_summary.json"
    if not f.exists():
        raise HTTPException(404, "no evaluation summary")
    return dict(json.loads(f.read_text()))


@router.get("/console/state")
async def console_state(site: str | None = None, me: User = Depends(current_user)) -> dict[str, Any]:
    st = await resolve_site(me, site)
    async with session_factory()() as db:
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        grns = list((await db.execute(select(GRN).where(GRN.site_id == st.id, GRN.status.in_(["posted", "reversed"]))
                                      .order_by(desc(GRN.grn_no)).limit(12))).scalars())
        cards = [await _grn_card(db, g, vendors) for g in grns]
        stock = []
        for it in items.values():
            s = await ledger.stock_status(db, st.id, it.id)
            if s:
                stock.append({"item": it.name, "uom": it.uom, **s})
        summary = await ledger.today_summary(db, st.id)
        # today's delivery plan: instalments due today vs received
        plan = []
        rows = (await db.execute(select(POSchedule, POLine, PurchaseOrder).join(POLine, POSchedule.po_line_id == POLine.id)
                                 .join(PurchaseOrder, POLine.po_id == PurchaseOrder.id)
                                 .where(PurchaseOrder.site_id == st.id, POSchedule.due_date == await ledger.site_today(db, st.id)))).all()
        for sc, pl, po in rows:
            plan.append({"vendor": vendors[po.vendor_id].name, "item": items[pl.item_id].name, "uom": items[pl.item_id].uom,
                         "due": _n(sc.qty), "received": _n(sc.qty_received), "status": sc.status, "po_no": po.po_no})
        pending = (await db.execute(select(func.count(Approval.id)).where(Approval.site_id == st.id,
                                                                          Approval.status == "pending"))).scalar_one()
        month_ago = datetime.now(UTC) - timedelta(days=30)
        caught = list((await db.execute(select(Approval).where(Approval.site_id == st.id,
                                                              Approval.requested_at >= month_ago))).scalars())
        saved = sum((Decimal(a.value_at_risk_inr) for a in caught if a.status in ("approved", "rejected")), Decimal(0))
        lines_today = (await db.execute(select(func.count(GRNLine.id)).join(GRN).where(
            GRN.site_id == st.id, GRN.session_id != "seed", GRN.status == "posted"))).scalar_one()
    lat = [e["latency_ms"] for e in bus.history if e["kind"] == "latency" and e.get("latency_ms")
           and e.get("site") == st.code]
    commits = [e for e in bus.history if e["kind"] == "commit" and e.get("site") == st.code]
    lat_ev = [e for e in bus.history if e["kind"] == "latency" and e.get("site") == st.code]

    def parts(key: str) -> dict[str, Any]:
        v = [e[key] for e in lat_ev if e.get(key) is not None]
        return {"n": len(v), "p50": _pct(v, 50), "p95": _pct(v, 95)}

    split = {k: parts(f"{k}_ms") for k in ("vad_wait", "tool", "model")}
    return {
        "site": {"code": st.code, "name": st.name, "city": st.city},
        "grns": cards, "deliveries": cards, "stock": stock, "today": summary, "plan": plan,
        "kpis": {
            "entries_today": len([d for d in summary["deliveries"] if d["status"] == "posted"]),
            "value_today_inr": summary["value_received_inr"],
            "pending_approvals": pending,
            "exceptions_30d": len(caught), "value_flagged_30d_inr": _n(saved),
            "voice_lines_posted": lines_today,
            "commit_attempts": len(commits), "commits_refused": sum(1 for c in commits if not c.get("ok")),
            "latency_n": len(lat), "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
            "latency_mean_ms": round(statistics.mean(lat)) if lat else None,
            "latencies": lat[-40:],
            "latency_split": split,
        },
    }


@router.get("/events")
async def events(request: Request, replay: int = 200, ticket: str | None = None) -> StreamingResponse:
    redeemed = await redeem_ticket(ticket, "events") if ticket else None
    me = redeemed[0] if redeemed else await user_from_token(token_from_request(request))
    if me is None:
        raise HTTPException(401, "login required")
    sc = await scope_for(me)
    q = bus.subscribe()

    async def gen() -> AsyncIterator[str]:
        try:
            for e in [x for x in list(bus.history) if event_visible(x, sc)][-replay:]:
                yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    e = await asyncio.wait_for(q.get(), timeout=15)
                    if event_visible(e, sc):  # only this caller's site(s)
                        yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ResetBody(BaseModel):
    pin: str


@router.post("/demo/reset")
async def demo_reset(body: ResetBody, user: User = Depends(require_role("pm", "admin"))) -> dict[str, Any]:
    """Drop and reseed the demo database. Only in DEMO_MODE, only PMs/admins, only with the secret DEMO_PIN."""
    import hmac

    from app.config import INSECURE_PINS

    s = get_settings()
    if not s.demo_mode:
        raise HTTPException(404)
    if s.demo_pin in INSECURE_PINS or not hmac.compare_digest(body.pin.encode(), s.demo_pin.encode()):
        raise HTTPException(403, "bad pin")
    from app.db import base, migrate
    from app.db.seed import seed
    from app.domain.models import SCHEMA_VERSION, AppMeta

    await base.drop_all()
    await migrate.upgrade(base.engine())
    async with session_factory()() as db:
        await seed(db)
        db.add(AppMeta(key="schema_version", value=SCHEMA_VERSION))
        await db.commit()
    bus.history.clear()
    bus.publish("demo_reset")
    return {"ok": True}
