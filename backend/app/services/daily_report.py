"""Daily bilingual site report (NEXT_PHASE 3.4; CLAUDE.md criterion 16).

Every number comes from SQL (`facts`). Gemini Flash only writes the prose, in English and the site's language.
Before a report is accepted, every number in the prose is parsed back out and checked against the SQL facts; if
anything doesn't match, the model gets one retry and then the deterministic template is used instead. A report
never contains a number the ledger didn't produce.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain import clock, ledger
from app.domain.models import GRN, Approval, Item, Site, Vendor

LANG_NAME = {"hi": "Hindi (Devanagari script)", "ta": "Tamil (Tamil script)", "en": "English"}


async def facts(db: AsyncSession, site: Site, day: date) -> dict[str, Any]:
    s = await ledger.today_summary(db, site.id, day)
    start, end = clock.day_bounds(day, site.timezone)
    vendors = {v.id: v.name for v in (await db.execute(select(Vendor))).scalars()}
    aps = list((await db.execute(select(Approval).where(Approval.site_id == site.id, Approval.requested_at >= start,
                                                        Approval.requested_at < end))).scalars())
    decided = [a for a in aps if a.status in ("approved", "rejected")]
    issues: dict[str, int] = {}
    for a in aps:
        g = await db.get(GRN, a.grn_id)
        if g is not None:
            issues[vendors[g.vendor_id]] = issues.get(vendors[g.vendor_id], 0) + 1
    low = []
    for it in (await db.execute(select(Item))).scalars():
        st = await ledger.stock_status(db, site.id, it.id)
        if st and st.get("low"):
            low.append({"item": it.name, "stock": st["stock"], "uom": it.uom, "days_left": st["days_left"]})
    posted = [d for d in s["deliveries"] if d["status"] == "posted"]
    return {
        "site": site.name, "day": day.isoformat(),
        "deliveries_posted": len(posted),
        "deliveries_reversed": sum(1 for d in s["deliveries"] if d["status"] == "reversed"),
        "value_received_inr": s["value_received_inr"],
        "deliveries": [{"grn_no": d["grn_no"], "vendor": d["vendor"], "challan_no": d["challan_no"],
                        "lines": d["lines"], "approval": d["approval_status"]} for d in posted],
        "exceptions_raised": len(aps),
        "exceptions_by_reason": _count(r for a in aps for r in a.reasons),
        "approvals_decided": [{"grn_id": a.grn_id, "decision": a.status, "by": a.decided_by} for a in decided],
        "approvals_pending": sum(1 for a in aps if a.status == "pending"),
        "attendance": s["attendance"],
        "petty_cash_spent_inr": s["petty_cash_spent"],
        "low_stock": low,
        "vendor_issues": issues,
    }


def _count(xs: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


# ---------------------------------------------------------------- number verification

_NUM = re.compile(r"(?<![\w.])[₹]?\d[\d,]*(?:\.\d+)?")


def _numbers_in(text: str) -> set[Decimal]:
    out = set()
    for m in _NUM.findall(text):
        try:
            out.add(Decimal(m.lstrip("₹").replace(",", "")))
        except Exception:  # noqa: S112
            continue
    return out


def allowed_numbers(f: dict[str, Any]) -> set[Decimal]:
    """Every number the facts contain (plus the date parts): the prose may use these and nothing else."""
    out: set[Decimal] = set()

    def walk(v: Any) -> None:
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, int | float | Decimal):
            out.add(Decimal(str(v)).normalize())
            out.add(Decimal(str(round(float(v)))).normalize())
        elif isinstance(v, str):
            for n in _numbers_in(v):
                out.add(n.normalize())
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
            for k in v:
                walk(k)
        elif isinstance(v, list):
            out.add(Decimal(len(v)))
            for x in v:
                walk(x)

    walk(f)
    d = date.fromisoformat(f["day"])
    out |= {Decimal(d.day), Decimal(d.month), Decimal(d.year)}
    return out


def unverified_numbers(text: str, f: dict[str, Any]) -> list[str]:
    ok = allowed_numbers(f)
    return sorted(str(n) for n in _numbers_in(text) if n.normalize() not in ok)


# ---------------------------------------------------------------- prose

class Prose(BaseModel):
    english: str
    local: str


PROMPT = (
    "Write today's site report for the project manager from these FACTS (JSON, from the ledger). Two versions: "
    "`english`, and `local` in {lang}. 5-8 short lines each: deliveries and value received, exceptions and PM "
    "decisions, pending approvals, attendance, petty cash, low stock, vendor issues. Rules: use ONLY numbers that "
    "appear in FACTS, written as digits exactly as given (no rounding, no totals you computed yourself, no number "
    "words). If a section has no data, say so in a few words. No greetings.\nFACTS:\n{facts}"
)


async def _prose(f: dict[str, Any], lang: str) -> Prose:
    from app.services.vision import _cfg, _client

    s = get_settings()
    resp = await _client().aio.models.generate_content(
        model=s.text_model, contents=[PROMPT.format(lang=LANG_NAME.get(lang, "Hindi"),
                                                    facts=json.dumps(f, ensure_ascii=False, default=str))],
        config=_cfg(Prose))
    return resp.parsed if isinstance(resp.parsed, Prose) else Prose.model_validate_json(resp.text or "{}")


def template(f: dict[str, Any]) -> str:
    """Deterministic fallback (English) built only from the facts."""
    lines = [f"{f['site']} · {f['day']}",
             f"Deliveries posted: {f['deliveries_posted']} (value ₹{f['value_received_inr']}); "
             f"reversed: {f['deliveries_reversed']}."]
    if f["exceptions_raised"]:
        lines.append(f"Exceptions raised: {f['exceptions_raised']} "
                     f"({', '.join(f'{k} {v}' for k, v in f['exceptions_by_reason'].items())}); "
                     f"pending with PM: {f['approvals_pending']}.")
    a = f["attendance"]
    lines.append(f"Attendance: {a['total']} present" + (f", absent: {', '.join(a['absent'])}" if a["absent"] else "")
                 if a else "Attendance: not recorded.")
    lines.append(f"Petty cash spent: ₹{f['petty_cash_spent_inr']}.")
    if f["low_stock"]:
        lines.append("Low stock: " + ", ".join(f"{x['item']} {x['stock']} {x['uom']}" for x in f["low_stock"]) + ".")
    return "\n".join(lines)


async def build(db: AsyncSession, site: Site, day: date | None = None) -> dict[str, Any]:
    day = day or clock.today_in(site.timezone)
    f = await facts(db, site, day)
    lang = site.language_pref
    result: dict[str, Any] = {"facts": f, "language": lang, "attempts": []}
    for _ in range(2):
        try:
            p = await _prose(f, lang)
        except Exception as e:  # model unavailable: the template still gives the PM the numbers
            result["attempts"].append({"error": f"{type(e).__name__}"})
            break
        bad = unverified_numbers(p.english + "\n" + p.local, f)
        result["attempts"].append({"unverified": bad})
        if not bad:
            result.update(english=p.english, local=p.local, verified=True, source="model")
            return result
    result.update(english=template(f), local=None, verified=True, source="template")
    return result
