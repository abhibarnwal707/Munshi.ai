"""Analytics + governance layer: operational DB -> (de-identified) BigQuery.

Datasets
- `munshi_raw`  : raw action-log events, written by a Pub/Sub -> BigQuery subscription (no consumer code). Contains
                  transcripts, so NO analyst access. Only authorized views read from it.
- `munshi`      : curated, de-identified ledger snapshot + views. The analyst agent reads ONLY this dataset, through
                  per-site service accounts constrained by row-level access policies.
- `munshi_bench`: synthetic multi-year data for the partitioning/clustering benchmark (labelled synthetic).

De-identification (Sensitive Data Protection / Cloud DLP): people's names (supervisors, PMs, absent workers), truck
plates and phone numbers are replaced with deterministic tokens (CryptoDeterministicConfig) so the same person always
maps to the same token and joins/group-bys still work. GPS is coarsened to ~1 km in code. This is PII and
payment-data de-identification, not a PCI/PHI compliance claim.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db.base import session_factory
from app.domain.models import (
    GRN,
    Approval,
    Attendance,
    GRNLine,
    InventoryLedger,
    Item,
    POLine,
    PurchaseOrder,
    Site,
    UsageDaily,
    User,
    Vendor,
)

log = logging.getLogger("munshi.analytics")

RAW, CURATED, BENCH = "munshi_raw", "munshi", "munshi_bench"

# --------------------------------------------------------------------------- schemas
# (name, type, mode, description). Descriptions double as the business catalog entries.
F = tuple[str, str, str, str]

EVENTS: list[F] = [
    ("subscription_name", "STRING", "NULLABLE", "Pub/Sub subscription that wrote the row"),
    ("message_id", "STRING", "NULLABLE", "Pub/Sub message id"),
    ("publish_time", "TIMESTAMP", "NULLABLE", "When the event was published (partition column)"),
    ("attributes", "STRING", "NULLABLE", "Pub/Sub attributes (JSON)"),
    ("event_id", "INT64", "NULLABLE", "Monotonic id within one backend instance"),
    ("ts", "FLOAT64", "NULLABLE", "Event time, epoch seconds"),
    ("kind", "STRING", "NULLABLE", "Event kind: tool_result, commit, latency, human_decision, user_turn, ..."),
    ("site", "STRING", "NULLABLE", "Site code, e.g. PNQ-B"),
    ("session_id", "STRING", "NULLABLE", "Live voice session id"),
    ("payload", "STRING", "NULLABLE", "Event body as JSON (may contain transcripts: RAW dataset only)"),
]

TABLES: dict[str, dict[str, Any]] = {
    "grns": {"desc": "Goods receipts (one per truck/challan). Names and truck plates are tokenized.",
             "partition": "posted_at", "cluster": ["site_code", "vendor"], "fields": [
                 ("grn_id", "INT64", "REQUIRED", "Internal id"), ("grn_no", "INT64", "NULLABLE", "GRN number"),
                 ("site_code", "STRING", "REQUIRED", "Site code (row-level security key)"),
                 ("vendor", "STRING", "NULLABLE", "Supplier name (a business, not PII)"),
                 ("po_no", "STRING", "NULLABLE", "Purchase order number"),
                 ("challan_no", "STRING", "NULLABLE", "Supplier delivery challan number"),
                 ("truck_token", "STRING", "NULLABLE", "Truck plate, deterministically tokenized (PII)"),
                 ("status", "STRING", "NULLABLE", "posted | reversed"),
                 ("approval_status", "STRING", "NULLABLE", "none | pending | approved | rejected | auto_accepted | void"),
                 ("payment_hold", "BOOL", "NULLABLE", "Vendor payment on hold after a PM rejection"),
                 ("logged_by_token", "STRING", "NULLABLE", "Supervisor who logged it, tokenized (PII)"),
                 ("posted_at", "TIMESTAMP", "NULLABLE", "When the GRN was posted (partition column)"),
                 ("value_inr", "NUMERIC", "NULLABLE", "Value of goods received, INR"),
                 ("n_lines", "INT64", "NULLABLE", "Number of item lines on the challan")]},
    "grn_lines": {"desc": "Item lines of goods receipts, with spoken vs challan vs PO quantities.",
                  "partition": "posted_at", "cluster": ["site_code", "vendor"], "fields": [
                      ("grn_id", "INT64", "REQUIRED", "Parent GRN id"), ("grn_no", "INT64", "NULLABLE", "GRN number"),
                      ("site_code", "STRING", "REQUIRED", "Site code (row-level security key)"),
                      ("vendor", "STRING", "NULLABLE", "Supplier name"), ("item", "STRING", "NULLABLE", "Material"),
                      ("uom", "STRING", "NULLABLE", "Unit: bag | kg | cft | nos"),
                      ("qty_accepted", "NUMERIC", "NULLABLE", "Quantity received and accepted"),
                      ("qty_challan", "NUMERIC", "NULLABLE", "Quantity printed on the challan"),
                      ("qty_expected", "NUMERIC", "NULLABLE", "PO instalment quantity due"),
                      ("shortfall", "NUMERIC", "NULLABLE", "max(expected - accepted, 0)"),
                      ("rate", "NUMERIC", "NULLABLE", "Rate per unit, INR"),
                      ("value_inr", "NUMERIC", "NULLABLE", "qty_accepted x rate"),
                      ("status", "STRING", "NULLABLE", "posted | reversed"),
                      ("posted_at", "TIMESTAMP", "NULLABLE", "When posted (partition column)")]},
    "approvals": {"desc": "PM approval requests and decisions (who, when, why). People are tokenized.",
                  "partition": "requested_at", "cluster": ["site_code"], "fields": [
                      ("approval_id", "INT64", "REQUIRED", "Approval id"), ("grn_no", "INT64", "NULLABLE", "GRN number"),
                      ("site_code", "STRING", "REQUIRED", "Site code (row-level security key)"),
                      ("vendor", "STRING", "NULLABLE", "Supplier name"),
                      ("reasons", "STRING", "NULLABLE", "Comma list: SHORTAGE, OVER_RATE, TRUCK_MISMATCH, SUSPECTED_DUPLICATE"),
                      ("status", "STRING", "NULLABLE", "pending | approved | rejected | void"),
                      ("value_at_risk_inr", "NUMERIC", "NULLABLE", "Money at stake in the exception, INR"),
                      ("requested_by_token", "STRING", "NULLABLE", "Supervisor, tokenized (PII)"),
                      ("decided_by_token", "STRING", "NULLABLE", "PM who decided, tokenized (PII)"),
                      ("note", "STRING", "NULLABLE", "PM note"),
                      ("requested_at", "TIMESTAMP", "NULLABLE", "Requested (partition column)"),
                      ("decided_at", "TIMESTAMP", "NULLABLE", "Decided"),
                      ("hours_to_decide", "FLOAT64", "NULLABLE", "decided_at - requested_at in hours")]},
    # clustered, NOT day-partitioned: stock is an all-history sum (see docs/bigquery-benchmark.md, query 1)
    "inventory_moves": {"desc": "Append-only stock movements: opening, receipts (grn), issues, reversals.",
                        "cluster": ["site_code", "item"], "fields": [
                            ("site_code", "STRING", "REQUIRED", "Site code (row-level security key)"),
                            ("item", "STRING", "NULLABLE", "Material"), ("uom", "STRING", "NULLABLE", "Unit"),
                            ("delta", "NUMERIC", "NULLABLE", "Quantity in (+) or out (-)"),
                            ("ref_type", "STRING", "NULLABLE", "opening | grn | grn_reversal | issue"),
                            ("moved_at", "TIMESTAMP", "NULLABLE", "Movement time")]},
    "attendance": {"desc": "Daily labour attendance. Absent worker names are tokenized.",
                   "partition": "day", "cluster": ["site_code"], "fields": [
                       ("site_code", "STRING", "REQUIRED", "Site code (row-level security key)"),
                       ("day", "DATE", "NULLABLE", "Work day (partition column)"),
                       ("total_present", "INT64", "NULLABLE", "Workers present"),
                       ("role_counts", "STRING", "NULLABLE", "JSON counts by role"),
                       ("absent_tokens", "STRING", "NULLABLE", "Absent workers, tokenized (PII)"),
                       ("n_absent", "INT64", "NULLABLE", "Number of absent workers")]},
    "vendors": {"desc": "Suppliers with reliability score (lowered by shortages and rejections).", "fields": [
        ("vendor", "STRING", "REQUIRED", "Supplier name"), ("category", "STRING", "NULLABLE", "cement | steel | ..."),
        ("reliability_score", "FLOAT64", "NULLABLE", "0..1, 1 = no issues"),
        ("open_po_value_inr", "NUMERIC", "NULLABLE", "Value of still-open PO quantity, INR")]},
    "usage_daily": {"desc": "AI usage per account per day (quota accounting). Accounts tokenized.",
                    "partition": "day", "cluster": ["role"], "fields": [
                        ("user_token", "STRING", "NULLABLE", "Account, tokenized (PII)"),
                        ("role", "STRING", "NULLABLE", "supervisor | pm"), ("day", "DATE", "NULLABLE", "Day"),
                        ("live_seconds", "INT64", "NULLABLE", "Voice seconds used"),
                        ("tokens", "INT64", "NULLABLE", "Live API tokens used"),
                        ("sessions", "INT64", "NULLABLE", "Live sessions started"),
                        ("off_topic_turns", "INT64", "NULLABLE", "Off-topic turns caught by the guard"),
                        ("analyst_requests", "INT64", "NULLABLE", "Ask Munshi questions answered")]},
    "eval_results": {"desc": "Noisy-speech eval: one row per (case, SNR) streamed through the live pipeline.",
                     "partition": "run_date", "cluster": ["lang", "snr"], "fields": [
                         ("run_id", "STRING", "REQUIRED", "Eval run folder name"),
                         ("run_date", "DATE", "NULLABLE", "Run date (partition column)"),
                         ("case_id", "STRING", "NULLABLE", "Test case id"), ("lang", "STRING", "NULLABLE", "Language"),
                         ("intent", "STRING", "NULLABLE", "delivery | attendance"),
                         ("variant", "STRING", "NULLABLE", "plain | correction | confusable"),
                         ("snr", "STRING", "NULLABLE", "clean | 20.0 | 10.0 | 5.0 | 0.0 (dB)"),
                         ("first_pass_numbers_ok", "INT64", "NULLABLE", "Correct numbers in the first tool call"),
                         ("numbers_total", "INT64", "NULLABLE", "Numbers in the case (2)"),
                         ("committed_ok", "BOOL", "NULLABLE", "Committed with correct values"),
                         ("false_commit", "BOOL", "NULLABLE", "Committed with wrong values / without confirmation"),
                         ("clarifications", "INT64", "NULLABLE", "Clarification rounds"),
                         ("latency_first_ms", "INT64", "NULLABLE", "End of speech -> first agent audio, first turn"),
                         ("prompt_tokens", "INT64", "NULLABLE", "Live API prompt tokens (max per session)"),
                         ("response_tokens", "INT64", "NULLABLE", "Live API response tokens (max per session)")]},
}


def _bq() -> Any:
    from google.cloud import bigquery

    return bigquery.Client(project=get_settings().google_cloud_project)


def schema(fields: list[F]) -> list[Any]:
    from google.cloud import bigquery

    return [bigquery.SchemaField(n, t, mode=m, description=d) for n, t, m, d in fields]


# --------------------------------------------------------------------------- de-identification


class Deidentifier:
    """Deterministic tokenization with Sensitive Data Protection; falls back to a local HMAC when SDP is disabled
    (tests / offline). The fallback is labelled in the token prefix so the two are never confused."""

    def __init__(self) -> None:
        self.s = get_settings()
        self._cache: dict[str, str] = {}
        self._key: bytes | None = None

    def _key_bytes(self) -> bytes:
        if self._key is None:
            raw = self.s.dlp_token_key_b64
            if not raw and self.s.dlp_enabled:
                from google.cloud import secretmanager

                sm = secretmanager.SecretManagerServiceClient()
                name = f"projects/{self.s.google_cloud_project}/secrets/munshi-dlp-key/versions/latest"
                raw = sm.access_secret_version(name=name).payload.data.decode()
            self._key = base64.b64decode(raw) if raw else b"local-dev-tokenization-key-000000"
        return self._key

    def tokenize(self, values: list[str | None]) -> list[str | None]:
        todo = sorted({v for v in values if v and v not in self._cache})
        if todo:
            toks = self._sdp(todo) if self.s.dlp_enabled else self._local(todo)
            self._cache.update(zip(todo, toks, strict=True))
        return [self._cache.get(v) if v else None for v in values]

    def _local(self, vals: list[str]) -> list[str]:
        import hashlib
        import hmac

        return ["LTOK_" + hmac.new(self._key_bytes(), v.lower().encode(), hashlib.sha256).hexdigest()[:16] for v in vals]

    def _sdp(self, vals: list[str]) -> list[str]:
        from google.cloud import dlp_v2

        client = dlp_v2.DlpServiceClient()
        table = {"headers": [{"name": "v"}], "rows": [{"values": [{"string_value": v.lower()}]} for v in vals]}
        cfg = {"record_transformations": {"field_transformations": [{
            "fields": [{"name": "v"}],
            "primitive_transformation": {"crypto_deterministic_config": {
                "crypto_key": {"unwrapped": {"key": self._key_bytes()}},
                "surrogate_info_type": {"name": "MUNSHI_TOKEN"}}}}]}}
        out = []
        for i in range(0, len(vals), 500):
            chunk = {**table, "rows": table["rows"][i:i + 500]}
            resp = client.deidentify_content(request={
                "parent": f"projects/{self.s.google_cloud_project}/locations/global",
                "deidentify_config": cfg, "item": {"table": chunk}})
            out += [r.values[0].string_value for r in resp.item.table.rows]
        return out


def coarse_geo(geo: dict[str, Any] | None) -> str | None:
    if not geo or geo.get("lat") is None:
        return None
    return f"{round(float(geo['lat']), 2)},{round(float(geo['lng']), 2)}"  # ~1 km: site-level, not a person's spot


# --------------------------------------------------------------------------- event streaming (Pub/Sub -> BigQuery)

_pub: Any = None
_topic: str | None = None


def publish_event(evt: dict[str, Any]) -> None:
    """Fire-and-forget: the Pub/Sub client batches in background threads, so the voice path never waits."""
    global _pub, _topic
    s = get_settings()
    if not s.bigquery_enabled:
        return
    try:
        from google.cloud import pubsub_v1

        if _pub is None:
            _pub = pubsub_v1.PublisherClient(batch_settings=pubsub_v1.types.BatchSettings(max_latency=1.0))
            _topic = _pub.topic_path(s.google_cloud_project, s.events_topic)
        rest = {k: v for k, v in evt.items() if k not in ("id", "ts", "kind", "site", "session_id")}
        row = {"event_id": evt.get("id"), "ts": evt.get("ts"), "kind": evt.get("kind"), "site": evt.get("site"),
               "session_id": evt.get("session_id"), "payload": json.dumps(rest, ensure_ascii=False, default=str)}
        _pub.publish(_topic, json.dumps(row, default=str).encode())
    except Exception as e:  # pragma: no cover - never break the app for analytics
        log.debug("event publish failed: %s", e)


# --------------------------------------------------------------------------- ledger snapshot (load jobs, free)


def _ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def _num(v: Any) -> str | None:
    return None if v is None else str(Decimal(str(v)))


async def snapshot_rows() -> dict[str, list[dict[str, Any]]]:
    """Read the operational DB and build de-identified rows for every curated table."""
    deid = Deidentifier()
    async with session_factory()() as db:
        sites = {s.id: s.code for s in (await db.execute(select(Site))).scalars()}
        vendors = {v.id: v for v in (await db.execute(select(Vendor))).scalars()}
        items = {i.id: i for i in (await db.execute(select(Item))).scalars()}
        grns = list((await db.execute(select(GRN).where(GRN.status.in_(["posted", "reversed"])))).scalars())
        lines = list((await db.execute(select(GRNLine))).scalars())
        aps = list((await db.execute(select(Approval))).scalars())
        moves = list((await db.execute(select(InventoryLedger))).scalars())
        att = list((await db.execute(select(Attendance))).scalars())
        users = {u.id: u for u in (await db.execute(select(User))).scalars()}
        usage = list((await db.execute(select(UsageDaily))).scalars())
        open_val: dict[int, Decimal] = {}
        for pl, po in (await db.execute(select(POLine, PurchaseOrder).join(PurchaseOrder))).all():
            open_val[po.vendor_id] = open_val.get(po.vendor_id, Decimal(0)) + \
                max(Decimal(pl.qty_ordered) - Decimal(pl.qty_received), Decimal(0)) * Decimal(pl.rate)

    people = [g.created_by for g in grns] + [a.requested_by for a in aps] + [a.decided_by for a in aps] + \
        [n for a in att for n in (a.absent or [])] + [u.email or u.name for u in users.values()]
    deid.tokenize(people + [g.truck_no for g in grns])
    tok = lambda v: deid.tokenize([v])[0]  # noqa: E731 (cached)

    gmap = {g.id: g for g in grns}
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in TABLES if k != "eval_results"}
    nlines: dict[int, int] = {}
    for ln in lines:
        g = gmap.get(ln.grn_id)
        if g is None:
            continue
        nlines[g.id] = nlines.get(g.id, 0) + 1
        exp = (g.readback.get("lines") or [{}])[ln.line_no - 1].get("po_expected_today") if g.readback else None
        short = max(Decimal(str(exp)) - Decimal(ln.qty_accepted), Decimal(0)) if exp is not None else None
        out["grn_lines"].append({
            "grn_id": g.id, "grn_no": g.grn_no, "site_code": sites[g.site_id], "vendor": vendors[g.vendor_id].name,
            "item": items[ln.item_id].name, "uom": ln.uom, "qty_accepted": _num(ln.qty_accepted),
            "qty_challan": _num(ln.qty_challan), "qty_expected": _num(exp), "shortfall": _num(short),
            "rate": _num(ln.rate), "value_inr": _num(Decimal(ln.qty_accepted) * Decimal(ln.rate or 0)),
            "status": g.status, "posted_at": _ts(g.posted_at)})
    for g in grns:
        out["grns"].append({
            "grn_id": g.id, "grn_no": g.grn_no, "site_code": sites[g.site_id], "vendor": vendors[g.vendor_id].name,
            "po_no": (g.readback or {}).get("po_no"), "challan_no": g.challan_no, "truck_token": tok(g.truck_no),
            "status": g.status, "approval_status": g.approval_status, "payment_hold": g.payment_hold,
            "logged_by_token": tok(g.created_by), "posted_at": _ts(g.posted_at), "value_inr": _num(g.value_inr),
            "n_lines": nlines.get(g.id, 0)})
    for a in aps:
        g = await _grn_lookup(gmap, a.grn_id)
        hours = ((a.decided_at - a.requested_at).total_seconds() / 3600) if a.decided_at and a.requested_at else None
        out["approvals"].append({
            "approval_id": a.id, "grn_no": g.grn_no if g else None, "site_code": sites[a.site_id],
            "vendor": vendors[g.vendor_id].name if g else None, "reasons": ",".join(a.reasons or []),
            "status": a.status, "value_at_risk_inr": _num(a.value_at_risk_inr),
            "requested_by_token": tok(a.requested_by), "decided_by_token": tok(a.decided_by), "note": a.note,
            "requested_at": _ts(a.requested_at), "decided_at": _ts(a.decided_at),
            "hours_to_decide": round(hours, 2) if hours is not None else None})
    for m in moves:
        out["inventory_moves"].append({"site_code": sites[m.site_id], "item": items[m.item_id].name,
                                       "uom": items[m.item_id].uom, "delta": _num(m.delta), "ref_type": m.ref_type,
                                       "moved_at": _ts(m.created_at)})
    for a in att:
        absent = deid.tokenize(list(a.absent or []))
        out["attendance"].append({"site_code": sites[a.site_id], "day": a.day.isoformat(), "total_present": a.total,
                                  "role_counts": json.dumps(a.role_counts), "absent_tokens": ",".join(t for t in absent if t),
                                  "n_absent": len(a.absent or [])})
    for v in vendors.values():
        out["vendors"].append({"vendor": v.name, "category": v.category, "reliability_score": v.reliability_score,
                               "open_po_value_inr": _num(open_val.get(v.id, Decimal(0)).quantize(Decimal("0.01")))})
    for u in usage:
        usr = users.get(u.user_id)
        out["usage_daily"].append({"user_token": tok(usr.email or usr.name) if usr else None,
                                   "role": usr.role if usr else None, "day": u.day.isoformat(),
                                   "live_seconds": u.live_seconds, "tokens": u.tokens, "sessions": u.sessions,
                                   "off_topic_turns": u.off_topic_turns, "analyst_requests": u.analyst_requests})
    return out


async def _grn_lookup(gmap: dict[int, GRN], gid: int) -> GRN | None:
    return gmap.get(gid)


def load_table(name: str, rows: list[dict[str, Any]], dataset: str = CURATED) -> int:
    """WRITE_TRUNCATE load job (free) into a partitioned + clustered table."""
    from google.cloud import bigquery

    spec = TABLES[name]
    cfg = bigquery.LoadJobConfig(schema=schema(spec["fields"]), write_disposition="WRITE_TRUNCATE",
                                 source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON)
    if spec.get("partition"):
        cfg.time_partitioning = bigquery.TimePartitioning(field=spec["partition"])
    if spec.get("cluster"):
        cfg.clustering_fields = spec["cluster"]
    job = _bq().load_table_from_json(rows, f"{get_settings().google_cloud_project}.{dataset}.{name}", job_config=cfg)
    job.result(timeout=120)
    return len(rows)


SITE_TABLES = ["grns", "grn_lines", "approvals", "inventory_moves", "attendance"]


def apply_row_policies() -> None:
    """Row-level security: each analyst SA sees only its site. Re-applied after every WRITE_TRUNCATE load."""
    s = get_settings()
    p = s.google_cloud_project
    admins = ", ".join(f'"{x.strip()}"' for x in [f"serviceAccount:munshi-api@{p}.iam.gserviceaccount.com",
                                                   *s.analytics_admins.split(",")] if x.strip())
    sql = []
    for tbl in SITE_TABLES:
        full = f"`{p}.{CURATED}.{tbl}`"
        sql.append(f"""
CREATE OR REPLACE ROW ACCESS POLICY all_sites ON {full} GRANT TO ({admins}) FILTER USING (TRUE);
CREATE OR REPLACE ROW ACCESS POLICY pune_only ON {full}
  GRANT TO ("serviceAccount:analyst-pnq@{p}.iam.gserviceaccount.com") FILTER USING (site_code = 'PNQ-B');
CREATE OR REPLACE ROW ACCESS POLICY chennai_only ON {full}
  GRANT TO ("serviceAccount:analyst-maa@{p}.iam.gserviceaccount.com") FILTER USING (site_code = 'MAA-C');""")
    _bq().query("\n".join(sql)).result()


async def sync_ledger() -> dict[str, int]:
    """Snapshot the operational ledger into BigQuery (de-identified). Safe to call often; load jobs are free."""
    rows = await snapshot_rows()
    t0 = time.perf_counter()
    counts = {}
    for name, rs in rows.items():
        counts[name] = await asyncio.to_thread(load_table, name, rs)
    await asyncio.to_thread(apply_row_policies)
    log.info("bq sync %s in %.1fs", counts, time.perf_counter() - t0)
    return counts


_pending: asyncio.Task[Any] | None = None


def schedule_sync(delay: float = 20.0) -> None:
    """Debounced sync after ledger changes (many commits in a burst -> one load)."""
    global _pending
    if not get_settings().bigquery_enabled:
        return
    if _pending and not _pending.done():
        return

    async def _run() -> None:
        await asyncio.sleep(delay)
        try:
            await sync_ledger()
        except Exception as e:  # pragma: no cover
            log.warning("bq sync failed: %s", e)

    _pending = asyncio.get_running_loop().create_task(_run())
