""""Ask Munshi": a second ADK agent that answers management questions ONLY through governed BigQuery data.

- Model: Gemini Flash (text), separate from the live voice path, so it never adds latency to a delivery entry.
- Access: queries run as a per-site, read-only service account (analyst-pnq / analyst-maa) obtained by impersonation.
  Row access policies in BigQuery make other sites' rows invisible to that account, even if the model writes a bad
  query. The raw dataset (transcripts) is not readable at all. There are no write tools.
- Guardrails in code: SELECT/WITH only, a single statement, only the curated dataset, LIMIT enforced, a
  maximum_bytes_billed cap per query, 20 s timeout.
- Measured per request: latency, tokens (from usage metadata), bytes billed, cost estimate (unverified price table).
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from functools import lru_cache
from typing import Any

from google.adk.agents import Agent
from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import FunctionTool
from google.genai import types

from app.config import get_settings
from app.services.analytics import CURATED, TABLES
from app.services.tracing import span

VIEWS_DOC = {
    "v_vendor_scorecard": "site_code, vendor, deliveries_30d, short_deliveries_30d, shortfall_qty_30d, value_received_inr_30d",
    "v_daily_summary": "site_code, day (DATE, IST), grns, pending_pm, exceptions_decided, value_inr",
    "v_stock_days_left": "site_code, item, uom, stock, avg_daily_use, days_left",
    "v_approval_history": "site_code, approval_id, grn_no, vendor, reasons, status, value_at_risk_inr, decided_by_token, note, requested_at, decided_at, hours_to_decide",
}

INSTRUCTION = """You are "Munshi Analyst", the office-side data analyst for a construction company's site operations.
You answer questions from project managers and accounts staff ONLY by querying BigQuery with run_sql.

DATA (project `{project}`, dataset `{dataset}`; always write fully qualified names like `{project}.{dataset}.grns`):
{schema}

RULES
- Always call run_sql to get facts; never invent numbers. If the data can't answer, say so.
- Write BigQuery Standard SQL: one SELECT (or WITH ... SELECT). Use CURRENT_DATE('Asia/Kolkata') for "today", and
  TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL n DAY) for "last n days". Prefer the v_ views for common questions.
- "This month" means since DATE_TRUNC(CURRENT_DATE('Asia/Kolkata'), MONTH).
- People are stored as tokens (MUNSHI_TOKEN(...)); never try to decode them. Refer to "a supervisor" or "the PM".
- You only see the sites you are allowed to see; don't mention access controls unless asked.
- Answer in the SAME language as the question (Hindi/Hinglish or English), in 1–3 short sentences of PLAIN TEXT
  (no markdown, no asterisks), with the key numbers and units (bags, kg, cft, ₹). Format rupees with commas.
- Only answer questions about this company's deliveries, vendors, stock, approvals, attendance and costs. For
  anything else reply: "I can only answer questions about site operations data."
"""

_FORBIDDEN = re.compile(r"\b(insert|update|delete|merge|drop|create|alter|truncate|grant|revoke|call|execute|"
                        r"export|load|declare|set)\b", re.I)


class SqlRejected(ValueError):
    pass


def validate_sql(sql: str, project: str) -> str:
    """Read-only, single statement, curated dataset only; adds a LIMIT if missing."""
    q = sql.strip().rstrip(";").strip()
    if ";" in q:
        raise SqlRejected("only one statement is allowed")
    if not re.match(r"^\s*(select|with)\b", q, re.I):
        raise SqlRejected("only SELECT queries are allowed")
    if _FORBIDDEN.search(re.sub(r"'[^']*'", "''", q)):
        raise SqlRejected("write/DDL keywords are not allowed")
    lowered = q.lower()
    for bad in ("munshi_raw", "munshi_bench", "information_schema", "region-"):
        if bad in lowered:
            raise SqlRejected(f"access to {bad} is not allowed")
    for ref in re.findall(r"`([^`]+)`", q):
        parts = ref.split(".")
        if len(parts) >= 2 and not (parts[-2] == CURATED and (len(parts) == 2 or parts[0] == project)):
            raise SqlRejected(f"only the {CURATED} dataset may be queried")
    if not re.search(r"\blimit\s+\d+\s*$", q, re.I):
        q = f"{q}\nLIMIT 200"
    return q


def schema_text() -> str:
    lines = []
    for name, spec in TABLES.items():
        if name == "eval_results":
            continue
        cols = ", ".join(f"{n} {t}" for n, t, _, _ in spec["fields"])
        lines.append(f"- {name}: {spec['desc']} Columns: {cols}")
    for v, cols in VIEWS_DOC.items():
        lines.append(f"- {v} (view): {cols}")
    return "\n".join(lines)


@lru_cache(maxsize=4)
def _bq_for(site_code: str) -> Any:
    """BigQuery client acting as the site's read-only analyst SA (row-level security applies)."""
    import google.auth
    from google.auth import impersonated_credentials
    from google.cloud import bigquery

    s = get_settings()
    sa = s.analyst_sa_chennai if site_code == "MAA-C" else s.analyst_sa_pune
    if not sa:
        sa = f"analyst-{'maa' if site_code == 'MAA-C' else 'pnq'}@{s.google_cloud_project}.iam.gserviceaccount.com"
    src, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds = impersonated_credentials.Credentials(source_credentials=src, target_principal=sa,
                                                 target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
                                                 lifetime=3600)
    return bigquery.Client(project=s.google_cloud_project, credentials=creds)


def build_analyst(site_code: str, trace: dict[str, Any]) -> Agent:
    s = get_settings()
    p = s.google_cloud_project

    async def run_sql(sql: str) -> dict[str, Any]:
        """Run ONE read-only BigQuery SELECT against the curated munshi dataset and return up to 50 rows."""
        from google.cloud import bigquery

        try:
            q = validate_sql(sql, p)
        except SqlRejected as e:
            trace["rejected"] += 1
            return {"ok": False, "error": f"rejected: {e}"}
        cfg = bigquery.QueryJobConfig(maximum_bytes_billed=s.analyst_max_bytes_billed, use_query_cache=True)
        t0 = time.perf_counter()
        with span("analyst.run_sql", {"sql": q[:500], "site": site_code}):
            try:
                job = await asyncio.to_thread(lambda: _bq_for(site_code).query(q, job_config=cfg))
                rows = await asyncio.to_thread(lambda: [dict(r) for r in job.result(timeout=20)])
            except Exception as e:  # SQL errors go back to the model so it can fix the query
                trace["sql_errors"] += 1
                return {"ok": False, "error": str(e)[:400]}
        trace["sql"].append(q)
        trace["bytes_billed"] += job.total_bytes_billed or 0
        trace["bytes_processed"] += job.total_bytes_processed or 0
        trace["cache_hits"] += int(bool(job.cache_hit))
        trace["sql_ms"] += round((time.perf_counter() - t0) * 1000)
        return {"ok": True, "row_count": len(rows), "rows": json.loads(json.dumps(rows[:50], default=str))}

    tool = FunctionTool(run_sql)
    return Agent(
        name="munshi_analyst",
        model=Gemini(model=s.analyst_model, client_kwargs={"vertexai": s.google_genai_use_vertexai,
                                                            "project": p, "location": s.analyst_location}),
        instruction=lambda _ctx: INSTRUCTION.format(project=p, dataset=CURATED, schema=schema_text()),
        tools=[tool],
        generate_content_config=types.GenerateContentConfig(
            temperature=0, thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)),
    )


def _price() -> tuple[float, float, bool]:
    from pathlib import Path

    txt = (Path(__file__).resolve().parents[3] / "config" / "pricing.yaml").read_text()
    m = re.search(r"analyst:[^\n]*\n\s*input_per_1m_usd:\s*([0-9.]+)[^\n]*\n\s*output_per_1m_usd:\s*([0-9.]+)", txt)
    return (float(m.group(1)), float(m.group(2)), bool(re.search(r"(?m)^verified:\s*true", txt))) if m else (0.0, 0.0, False)


async def ask(question: str, site_code: str, user: str = "pm") -> dict[str, Any]:
    """Run one question through the analyst agent; returns answer + SQL + measured latency/tokens/cost."""
    trace: dict[str, Any] = {"sql": [], "bytes_billed": 0, "bytes_processed": 0, "cache_hits": 0, "sql_ms": 0,
                             "sql_errors": 0, "rejected": 0}
    agent = build_analyst(site_code, trace)
    sessions = InMemorySessionService()
    runner = Runner(app_name="munshi_analyst", agent=agent, session_service=sessions)
    sid = "A-" + secrets.token_hex(4)
    await sessions.create_session(app_name="munshi_analyst", user_id=user, session_id=sid)
    t0 = time.perf_counter()
    answer, tin, tout = "", 0, 0
    with span("analyst.ask", {"site": site_code, "question": question[:200]}):
        async for ev in runner.run_async(user_id=user, session_id=sid,
                                         new_message=types.Content(role="user", parts=[types.Part(text=question)])):
            if ev.usage_metadata:
                tin += ev.usage_metadata.prompt_token_count or 0
                tout += (ev.usage_metadata.candidates_token_count or 0) + (ev.usage_metadata.thoughts_token_count or 0)
            if ev.is_final_response() and ev.content and ev.content.parts:
                answer = "".join(p.text or "" for p in ev.content.parts).strip()
    ms = round((time.perf_counter() - t0) * 1000)
    pin, pout, verified = _price()
    return {"answer": answer or "Sorry, I could not answer that.", "sql": trace["sql"], "latency_ms": ms,
            "sql_ms": trace["sql_ms"], "tokens_in": tin, "tokens_out": tout, "bytes_billed": trace["bytes_billed"],
            "bytes_processed": trace["bytes_processed"], "cache_hits": trace["cache_hits"],
            "sql_errors": trace["sql_errors"], "rejected_sql": trace["rejected"],
            "cost_usd": round(tin / 1e6 * pin + tout / 1e6 * pout, 6), "price_verified": verified, "site": site_code}
