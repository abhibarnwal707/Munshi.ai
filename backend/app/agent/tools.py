"""ADK function tools: thin wrappers over the domain layer. Every call is timed and published to the action log.

All verify/write tools are declared BLOCKING so the model cannot speak "ho gaya" before the result arrives.
Tools are closures over the connection's SessionState (session id, site, transcripts, last photo).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from google.adk.tools import FunctionTool
from google.genai import types
from pydantic import BaseModel, Field

from app.agent.state import SessionState
from app.config import get_settings
from app.db.base import session_factory
from app.domain import ledger
from app.domain.ledger import Policy
from app.services import approvals, photos, vision
from app.services.events import bus

log = logging.getLogger("munshi.tools")

ToolFn = Callable[..., Awaitable[dict[str, Any]]]

# The photo could not be read (vision timeout / API error). The entry can still go ahead by voice.
PHOTO_FAILED: dict[str, Any] = {
    "ok": False, "code": "photo_read_failed",
    "message_hi": "Photo abhi padh nahi paya. Ek aur photo bhejiye, ya bina photo ke boliye.",
    "message_ta": "Photo ippo padikka mudiyala. Innoru photo anuppunga, illa photo illama sollunga.",
    "message_en": "I couldn't read the photo just now. Send another photo, or tell me the entry without it."}


class Line(BaseModel):
    """One item on the challan / in the delivery."""
    item: str = Field("", description="Item as spoken, e.g. 'cement', 'OPC 53', '12 mm sariya', 'reti'. Empty if not said.")
    qty: float = Field(description="Quantity as spoken (the LAST value after any self-correction)")
    uom: str = Field(description="Unit as spoken: bag, kg, ton, cft, brass, unit, nos")


def policy() -> Policy:
    s = get_settings()
    return Policy(undo_window_seconds=s.undo_window_seconds, draft_stale_seconds=s.draft_stale_seconds,
                  shortage_auto_accept_inr=s.shortage_auto_accept_inr,
                  require_voice_transcript=s.require_voice_transcript)


def _short(v: Any, n: int = 400) -> Any:
    txt = json.dumps(v, ensure_ascii=False, default=str)
    return v if len(txt) <= n else txt[:n] + "…"


def _summary(res: dict[str, Any]) -> dict[str, Any]:
    """Compact, always-structured view of a tool result for the action log (never a truncated string)."""
    rb = res.get("readback") or {}
    out: dict[str, Any] = {k: res.get(k) for k in ("ok", "code", "next_action", "draft_id", "grn_no", "grn_nos",
                                                    "approval_status", "pending_exceptions", "original_grn")
                           if res.get(k) not in (None, [], "")}
    if rb:
        out["readback"] = {k: rb.get(k) for k in ("vendor", "item", "qty", "uom", "challan_no", "po_no",
                                                  "po_expected_today") if rb.get(k) is not None}
        if rb.get("lines"):
            out["readback"]["lines"] = [{k: ln.get(k) for k in ("item", "qty", "uom")} for ln in rb["lines"]]
    if res.get("exceptions"):
        out["exceptions"] = [{"type": e["type"], "message_en": e.get("message_en")} for e in res["exceptions"]]
    return out


def logged(st: SessionState, blocking: bool = True) -> Callable[[ToolFn], FunctionTool]:
    def deco(fn: ToolFn) -> FunctionTool:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
            t0 = time.perf_counter()
            call = bus.publish("tool_call", session_id=st.session_id, site=st.site_code, turn_id=st.turn_id,
                               name=fn.__name__, args=kwargs)
            st.outbox.put_nowait({"type": "tool_start", "name": fn.__name__})  # client may play a "working" tick
            try:
                from app.services.tracing import span

                with span(f"tool.{fn.__name__}", {"session_id": st.session_id, "site": st.site_code}):
                    res = await fn(*args, **kwargs)
            except Exception as e:  # tool errors become spoken, recoverable errors
                log.exception("tool %s failed", fn.__name__)
                res = {"ok": False, "code": "tool_error", "error": f"{type(e).__name__}: {e}",
                       "message_hi": "Thodi dikkat aayi, ek baar phir boliye.",
                       "message_ta": "Konjam problem, thirumba sollunga.", "message_en": "Something went wrong, please repeat."}
            ms = round((time.perf_counter() - t0) * 1000)
            bus.publish("tool_result", session_id=st.session_id, site=st.site_code, turn_id=st.turn_id,
                        name=fn.__name__, call_id=call["id"], latency_ms=ms, ok=res.get("ok", True),
                        next_action=res.get("next_action"), result=_summary(res))
            st.turn_tool_ms += ms
            if isinstance(res, dict) and res.get("draft_id") and fn.__name__ != "commit_entry":
                st.on_new_draft()  # any "haan" said before this draft's read-back no longer counts
            if isinstance(res, dict) and res.get("draft_id") and res.get("next_action") in ("PROCEED",
                                                                                         "POST_WITH_APPROVAL"):
                st.fresh_readback = True
            st.outbox.put_nowait({"type": "tool", "name": fn.__name__, "latency_ms": ms, "result": res})
            return res

        t = FunctionTool(wrapper)
        t.behavior = types.Behavior.BLOCKING if blocking else types.Behavior.NON_BLOCKING
        return t

    return deco


def _substeps(st: SessionState, r: dict[str, Any]) -> None:
    """Show the workflow step names in the action log."""
    exc = {e["type"]: e for e in r.get("exceptions", [])}
    rb = r.get("readback", {})
    steps = [
        ("lookup_vendor", not ({"UNKNOWN_VENDOR", "UNKNOWN_ITEM"} & exc.keys()),
         f'{rb.get("vendor") or "?"} · {rb.get("item") or "?"}'),
        ("match_po", "NO_OPEN_PO" not in exc and "EXCESS" not in exc,
         f'{rb.get("po_no") or "no open PO"} · open {rb.get("po_open_qty")} {rb.get("uom")}'),
        ("check_duplicate", "DUPLICATE_CHALLAN" not in exc, f'challan {rb.get("challan_no")}'),
        ("check_rate_policy", "OVER_RATE" not in exc, exc.get("OVER_RATE", {}).get("message_en", "within contract")),
    ]
    for name, ok, detail in steps:
        bus.publish("substep", session_id=st.session_id, site=st.site_code, name=name, ok=ok, detail=detail)
    for t in ("SHORTAGE", "LOW_CONFIDENCE_FIELD", "TRUCK_MISMATCH", "ITEM_MISMATCH"):
        if t in exc:
            bus.publish("rule", session_id=st.session_id, site=st.site_code, type=t, ok=False,
                        severity=exc[t]["severity"], detail=exc[t]["message_en"])


async def _wait_for_user_words(st: SessionState, timeout: float = 1.5) -> str:
    """The user's words said AFTER the newest draft was read back (see SessionState.confirmation_words). Input
    transcription can lag the tool call; wait up to `timeout` for them. Never falls back to an older turn."""
    words = st.confirmation_words()
    if words:
        return words
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not words and loop.time() < end:
        st.user_heard.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(st.user_heard.wait(), max(0.0, end - loop.time()))
        words = st.confirmation_words()
    return words


BACKGROUND: set[asyncio.Task[None]] = set()  # alert sends in flight (tests await them via drain_background)


async def drain_background(timeout: float = 5) -> None:
    if BACKGROUND:
        await asyncio.wait(set(BACKGROUND), timeout=timeout)


async def _send_alerts(st: SessionState, grn_id: int) -> None:
    """PM alert (Pub/Sub publish + Web Push): slow network calls that must not keep the supervisor waiting in
    silence after "haan". The approval row itself is already committed in the DB."""
    try:
        await approvals.request(grn_id, st.site_code, st.session_id)
    except Exception:
        log.exception("approval alert for GRN id %s failed", grn_id)


async def after_commit(st: SessionState, r: dict[str, Any]) -> None:
    """Shared by voice commits and tap-to-confirm: action-log sub-steps, approvals, UI cards."""
    results = r.get("results") or [r]
    for x in results:
        if not x.get("grn_no"):
            continue
        st.last_delivery_id = x["grn_id"]
        bus.publish("substep", session_id=st.session_id, site=st.site_code, name="create_grn", ok=True,
                    detail=f'GRN {x["grn_no"]}')
        bus.publish("substep", session_id=st.session_id, site=st.site_code, name="update_inventory", ok=True,
                    detail="inventory + ledger + PO schedule updated")
        if x.get("pending_exceptions"):
            st.pending_approvals.add(x["grn_id"])
            bus.publish("substep", session_id=st.session_id, site=st.site_code, name="request_approval", ok=True,
                        detail=", ".join(x["pending_exceptions"]))
            t = asyncio.get_running_loop().create_task(_send_alerts(st, x["grn_id"]))
            BACKGROUND.add(t)
            t.add_done_callback(BACKGROUND.discard)
            x["whatsapp_url"] = await approvals.whatsapp_link(x["grn_id"], st.base_url)  # one DB read: fast
    bus.publish("ledger_changed", site=st.site_code)
    st.reset_entry()
    st.outbox.put_nowait({"type": "posted", **r})


def build_tools(st: SessionState) -> list[FunctionTool]:
    sf = session_factory()

    @logged(st)
    async def read_challan(photo_id: str = "") -> dict[str, Any]:
        """Read the delivery challan photo the supervisor just sent (vendor, challan number, truck number, items,
        quantities, rates). Call this right after a photo is uploaded, before match_delivery. Leave photo_id empty to
        use the latest photo."""
        pid = photo_id if photo_id in st.photos else (st.photos[-1] if st.photos else "")
        if not pid:
            return {"ok": False, "code": "no_photo", "message_hi": "Pehle challan ki photo bhejiye.",
                    "message_ta": "Challan photo anuppunga.", "message_en": "Please send the challan photo first."}
        try:
            task = st.vision_tasks.pop(pid, None)
            if task is not None:
                r = await task
            else:
                img, mime = await photos.load_photo(pid)
                r = await vision.read_challan(img, mime)
        except Exception as e:  # timeout / API error: ask for another photo, never "please repeat"
            log.warning("challan read failed for %s: %r", pid, e)
            return PHOTO_FAILED
        if not r.get("legible", True):  # F6
            return {"ok": False, "code": "photo_unclear", "problem": r.get("problem"),
                    "message_hi": "Photo saaf nahi hai, challan ki dobara photo lijiye.",
                    "message_ta": "Photo theliva illa, thirumba edunga.", "message_en": "Photo unclear, please retake."}
        st.last_challan, st.last_challan_photo = r, pid
        return {"ok": True, "photo_id": pid, **r}

    @logged(st)
    async def read_truck_plate(photo_id: str = "") -> dict[str, Any]:
        """Read the truck's number plate from a photo of the truck, to cross-check with the challan."""
        pid = photo_id if photo_id in st.photos else (st.photos[-1] if st.photos else "")
        if not pid:
            return {"ok": False, "code": "no_photo"}
        try:
            task = st.vision_tasks.pop(pid, None)
            if task is not None:
                r = await task
            else:
                img, mime = await photos.load_photo(pid)
                r = await vision.read_plate(img, mime)
        except Exception as e:
            log.warning("plate read failed for %s: %r", pid, e)
            return PHOTO_FAILED
        if r.get("legible") and r.get("truck_no"):
            st.last_truck = r["truck_no"]
        return {"ok": True, **r}

    @logged(st)
    async def match_delivery(vendor: str, challan_no: str, lines: list[Line], confidence: float = 1.0,
                             qty_confirmed: bool = False, challan_confirmed: bool = False) -> dict[str, Any]:
        """Verify ONE delivery = one vendor + one challan number, with one or more item lines (a truck can carry
        several items on one challan). If the user reports several deliveries (different vendors or challans), call
        this once PER delivery; each becomes a draft in the basket. Use the LAST value stated after any correction.
        A correction of an earlier delivery (same vendor) replaces its draft automatically.
        challan_no digits only. confidence: your 0..1 confidence you heard the numbers right. Set qty_confirmed /
        challan_confirmed true only after the user repeated that value digit by digit.
        Returns next_action (PROCEED | POST_WITH_APPROVAL | CLARIFY | ESCALATE | BLOCK), readback, draft_id, basket."""
        async with sf() as db:
            r = await ledger.match_delivery(
                db, site_id=st.site_id, session_id=st.session_id, created_by=st.created_by, vendor=vendor,
                challan_no=challan_no, lines=[ln.model_dump() if isinstance(ln, BaseModel) else dict(ln) for ln in lines],
                transcript=" ".join(st.since_match) or None, model_confidence=confidence,
                challan=st.last_challan, truck_no_photo=st.last_truck, photo_id=st.last_challan_photo,
                qty_confirmed=qty_confirmed, challan_confirmed=challan_confirmed, created_by_id=st.user_id,
                policy=policy(), newest_was_read_back=st.readback_at > st.draft_at)
        st.since_match.clear()  # cross-check each utterance against the args it produced, not the whole entry
        _substeps(st, r)
        st.outbox.put_nowait({"type": "basket", "basket": r.get("basket", []), "last": {
            "draft_id": r.get("draft_id"), "readback": r["readback"], "next_action": r["next_action"],
            "exceptions": r.get("exceptions", []), "replaced": r.get("replaced_draft")}})
        if r.get("draft_id"):
            st.outbox.put_nowait({"type": "draft", "draft_id": r["draft_id"], "readback": r["readback"],
                                  "next_action": r["next_action"], "exceptions": r.get("exceptions", [])})
        return r

    @logged(st)
    async def commit_entry(draft_ids: str, confirmation_text: str) -> dict[str, Any]:
        """Post drafts AFTER you read them back and the user said yes. draft_ids: one id ("D-12"), several
        ("D-12,D-13") or "all" for everything in the basket (deliveries D-, attendance A-, petty cash E-).
        confirmation_text = the user's exact words of confirmation."""
        if st.tap_required:
            return {"ok": False, "code": "tap_required",
                    "message_en": "It is too noisy to hear your answer. Please tap the green HAAN button on the screen.",
                    "message_hi": "Shor mein aapka jawab sunai nahi diya. Screen par hara HAAN button dabaiye.",
                    "message_ta": "Sathathula ungal badhil kekkala. Screen-la pachai AAMAA button-a amukkunga."}
        user_words = await _wait_for_user_words(st)
        async with sf() as db:
            r = await ledger.commit_entry(db, draft_id=draft_ids, session_id=st.session_id,
                                          confirmation_text=confirmation_text, user_transcript=user_words or None,
                                          geo=st.geo, created_by_id=st.user_id, policy=policy(),
                                          agent_last=st.last_agent_turn)
        bus.publish("commit", session_id=st.session_id, site=st.site_code, draft_id=draft_ids, ok=r.get("ok"),
                    code=r.get("code"), user_words=user_words, model_words=confirmation_text)
        if r.get("ok"):
            await after_commit(st, r)
        return r

    @logged(st)
    async def cancel_entry() -> dict[str, Any]:
        """Discard the current unposted draft when the user says cancel / chhodo / venaam."""
        async with sf() as db:
            n = await ledger.discard_draft(db, session_id=st.session_id)
        st.reset_entry()
        st.outbox.put_nowait({"type": "cleared"})
        return {"ok": True, "discarded": n}

    @logged(st)
    async def undo_last() -> dict[str, Any]:
        """Reverse the supervisor's last posted entry (delivery, attendance or petty cash) if it is less than 2 minutes
        old (compensating entries)."""
        async with sf() as db:
            r = await ledger.undo_last(db, site_id=st.site_id, created_by=st.created_by, created_by_id=st.user_id,
                                       policy=policy())
        if r.get("ok"):
            bus.publish("ledger_changed", site=st.site_code)
            st.outbox.put_nowait({"type": "reversed", **r})
        return r

    @logged(st)
    async def check_approval(grn_no: int = 0) -> dict[str, Any]:
        """Check the PM's decision on the last entry that needed approval (or a given GRN number)."""
        async with sf() as db:
            did = st.last_delivery_id
            if grn_no:
                from sqlalchemy import select

                from app.domain.models import GRN

                d = (await db.execute(select(GRN).where(GRN.grn_no == grn_no, GRN.site_id == st.site_id))
                     ).scalar_one_or_none()  # only this site's GRNs
                did = d.id if d else None
            if not did:
                return {"ok": False, "code": "nothing_pending"}
            return await ledger.check_approval(db, grn_id=did, site_id=st.site_id)

    @logged(st)
    async def mark_attendance(total: int, masons: int = 0, mistri: int = 0, helpers: int = 0,
                              absent_names: list[str] | None = None) -> dict[str, Any]:
        """Record today's labour attendance: total workers present, counts by role, and names of absent workers
        (e.g. 'Murugan leave'). Then read back and get a yes before commit_entry."""
        roles = {k: v for k, v in (("mason", masons), ("mistri", mistri), ("helper", helpers)) if v}
        async with sf() as db:
            r = await ledger.prepare_attendance(db, site_id=st.site_id, session_id=st.session_id,
                                                created_by=st.created_by, total=total, role_counts=roles,
                                                absent_names=absent_names or [])
        if r.get("draft_id"):
            st.outbox.put_nowait({"type": "draft", "draft_id": r["draft_id"], "readback": r["readback"],
                                  "next_action": r["next_action"], "kind": "attendance"})
        return r

    @logged(st)
    async def log_expense(amount: float, category: str, note: str = "") -> dict[str, Any]:
        """Record petty cash spent (amount in rupees; category like food, tea, transport, tools, repairs).
        Then read back and get a yes before commit_entry."""
        async with sf() as db:
            r = await ledger.prepare_expense(db, site_id=st.site_id, session_id=st.session_id,
                                             created_by=st.created_by, amount=amount, category=category, note=note,
                                             photo_id=st.photos[-1] if st.photos else None)
        if r.get("draft_id"):
            st.outbox.put_nowait({"type": "draft", "draft_id": r["draft_id"], "readback": r["readback"],
                                  "next_action": r["next_action"], "kind": "expense"})
        return r

    @logged(st)
    async def issue_material(item: str, qty: float, to: str, uom: str = "", note: str = "") -> dict[str, Any]:
        """Material handed out from the site store to a contractor, mistri or gang ("Ramesh mistri ko 30 bag cement
        diya", "Murugan gang-ku 2 ton kambi kuduthom"). Creates a draft that lowers stock; read it back and get a
        yes before commit_entry. Not for deliveries coming IN (use match_delivery)."""
        async with sf() as db:
            r = await ledger.prepare_issue(db, site_id=st.site_id, session_id=st.session_id, created_by=st.created_by,
                                           item=item, qty=qty, uom=uom or None, to=to, note=note)
        if r.get("draft_id"):
            st.outbox.put_nowait({"type": "draft", "draft_id": r["draft_id"], "readback": r["readback"],
                                  "next_action": r["next_action"], "kind": "issue"})
        return r

    @logged(st)
    async def explain_policy(grn_no: int = 0) -> dict[str, Any]:
        """Explain WHY an entry needs PM approval, was blocked or is being re-asked ("kyon approval chahiye?",
        "rate kyun zyada hai?"), from the rate contract, PO line, delivery schedule and site limits that decided it.
        grn_no=0 means the entry being discussed now. Say the reason in one or two sentences and name its source;
        if a reason has contract_clause, quote that clause briefly with its document id (e.g. RC-AMBUJA-2026)."""
        from sqlalchemy import select

        from app.domain import policy as pol
        from app.domain.models import GRN

        async with sf() as db:
            gid = None
            if grn_no:
                g = (await db.execute(select(GRN).where(GRN.grn_no == grn_no, GRN.site_id == st.site_id))
                     ).scalar_one_or_none()
                gid = g.id if g else None
            else:
                drafts = await ledger.basket(db, st.session_id)
                gid = int(drafts[-1]["draft_id"].split("-")[1]) if drafts else st.last_delivery_id
            if gid is None:
                return {"ok": False, "code": "nothing_to_explain"}
            out = await pol.explain_grn(db, gid, policy().shortage_auto_accept_inr)
        from app.services import contract_search

        found = await contract_search.clauses_for(out.get("vendor"), [r["type"] for r in out.get("reasons", [])])
        for r in out.get("reasons", []):
            if r["type"] in found:  # the contract clause that says the same thing (Vertex AI Search)
                r["contract_clause"] = found[r["type"]]
        return out

    @logged(st)
    async def today_summary() -> dict[str, Any]:
        """Today's deliveries, pending PM approvals, attendance and petty cash for this site ('aaj kya kya aaya?')."""
        async with sf() as db:
            return {"ok": True, **(await ledger.today_summary(db, st.site_id))}

    @logged(st)
    async def ask_analyst(question: str) -> dict[str, Any]:
        """Hand a management / history question (e.g. "which vendor short-supplied most this month?",
        "kaunsa material jaldi khatam hoga?") to the office analyst. It answers in a few seconds from governed
        data; you get the answer as a [SYSTEM EVENT] and should then tell the user. Do NOT use for entries."""
        from app.agent import analyst

        async def _work() -> None:
            try:
                r = await analyst.ask(question, st.site_code, user=st.created_by)
                if st.user_id:
                    from app.services import quota

                    await quota.record(st.user_id, analyst=1, tokens=r["tokens_in"] + r["tokens_out"])
                bus.publish("analyst", site=st.site_code, session_id=st.session_id, question=question,
                            latency_ms=r["latency_ms"], tokens=r["tokens_in"] + r["tokens_out"], via="voice")
                st.say_system(f"The analyst answered the user's question '{question}': {r['answer']} "
                              "Tell the user this in ONE or TWO short sentences in their language.", urgent=False)
            except Exception as e:  # pragma: no cover
                log.warning("analyst failed: %s", e)
                st.say_system("The analyst could not answer right now. Tell the user briefly to try later.")

        asyncio.get_running_loop().create_task(_work())
        return {"ok": True, "status": "checking",
                "say": "Tell the user in one short sentence that you are checking and will answer in a moment."}

    return [read_challan, read_truck_plate, match_delivery, issue_material, explain_policy, commit_entry, cancel_entry, undo_last, check_approval,
            mark_attendance, log_expense, today_summary, ask_analyst]
