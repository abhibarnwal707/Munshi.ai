"""Create the BigQuery analytics layer (idempotent).

  uv run python scripts/analytics_setup.py --owner you@example.com

- tables in munshi (curated, de-identified) and munshi_raw (events), partitioned by day, clustered by site/vendor,
  with business descriptions on every table and column (catalog)
- views: vendor scorecard, daily summary, stock days left, approval history, eval accuracy, latency, cost/transaction
- row-level security: analyst-pnq sees only PNQ-B, analyst-maa only MAA-C; the backend SA and the owner see all
- dataset access: analyst SAs read the curated dataset only; raw events are reachable only via authorized views
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.cloud import bigquery  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services.analytics import BENCH, CURATED, EVENTS, RAW, TABLES, schema  # noqa: E402

SITE_TABLES = ["grns", "grn_lines", "approvals", "inventory_moves", "attendance"]


def views(p: str) -> dict[str, str]:
    c, r = f"`{p}.{CURATED}`", f"`{p}.{RAW}`"
    return {
        "v_vendor_scorecard": f"""
SELECT site_code, vendor,
  COUNT(DISTINCT grn_id) AS deliveries_30d,
  COUNTIF(shortfall > 0) AS short_deliveries_30d,
  SUM(IFNULL(shortfall, 0)) AS shortfall_qty_30d,
  ROUND(SUM(value_inr), 0) AS value_received_inr_30d
FROM {c}.grn_lines
WHERE status = 'posted' AND posted_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
GROUP BY site_code, vendor""",
        "v_daily_summary": f"""
SELECT site_code, DATE(posted_at, 'Asia/Kolkata') AS day,
  COUNT(*) AS grns, COUNTIF(approval_status = 'pending') AS pending_pm,
  COUNTIF(approval_status IN ('approved','rejected')) AS exceptions_decided,
  ROUND(SUM(value_inr), 0) AS value_inr
FROM {c}.grns WHERE status = 'posted'
GROUP BY site_code, day""",
        "v_stock_days_left": f"""
WITH s AS (
  SELECT site_code, item, ANY_VALUE(uom) AS uom, SUM(delta) AS stock,
    -SUM(IF(ref_type = 'issue' AND moved_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 14 DAY), delta, 0)) / 14
      AS avg_daily_use
  FROM {c}.inventory_moves GROUP BY site_code, item)
SELECT site_code, item, uom, stock, ROUND(avg_daily_use, 1) AS avg_daily_use,
  ROUND(SAFE_DIVIDE(stock, avg_daily_use), 1) AS days_left
FROM s""",
        "v_approval_history": f"""
SELECT site_code, approval_id, grn_no, vendor, reasons, status, value_at_risk_inr, decided_by_token, note,
  requested_at, decided_at, hours_to_decide
FROM {c}.approvals""",
        "v_eval_accuracy": f"""
SELECT run_id, lang, snr, COUNT(*) AS runs,
  ROUND(SAFE_DIVIDE(SUM(first_pass_numbers_ok), SUM(numbers_total)), 4) AS first_pass_number_acc,
  ROUND(SAFE_DIVIDE(COUNTIF(committed_ok), COUNT(*)), 4) AS after_readback_acc,
  COUNTIF(false_commit) AS false_commits,
  APPROX_QUANTILES(latency_first_ms, 100)[OFFSET(50)] AS latency_p50_ms,
  APPROX_QUANTILES(latency_first_ms, 100)[OFFSET(95)] AS latency_p95_ms
FROM {c}.eval_results GROUP BY run_id, lang, snr""",
        "v_latency": f"""
SELECT site, DATE(publish_time, 'Asia/Kolkata') AS day, COUNT(*) AS turns,
  APPROX_QUANTILES(CAST(JSON_VALUE(payload, '$.latency_ms') AS INT64), 100)[OFFSET(50)] AS p50_ms,
  APPROX_QUANTILES(CAST(JSON_VALUE(payload, '$.latency_ms') AS INT64), 100)[OFFSET(95)] AS p95_ms
FROM {r}.events WHERE kind = 'latency'
GROUP BY site, day""",
        "v_cost_per_transaction": f"""
WITH sess AS (
  SELECT site, DATE(publish_time, 'Asia/Kolkata') AS day,
    SUM(CAST(JSON_VALUE(payload, '$.tokens') AS INT64)) AS tokens
  FROM {r}.events WHERE kind = 'session_end' GROUP BY site, day),
grn AS (
  SELECT site, DATE(publish_time, 'Asia/Kolkata') AS day, COUNTIF(JSON_VALUE(payload, '$.name') = 'create_grn') AS grns
  FROM {r}.events WHERE kind = 'substep' GROUP BY site, day),
price AS (SELECT * FROM {c}.pricing LIMIT 1)
SELECT sess.site, sess.day, sess.tokens, IFNULL(grn.grns, 0) AS grns,
  ROUND(SAFE_DIVIDE(sess.tokens * price.blended_per_1m_usd / 1e6, NULLIF(grn.grns, 0)), 4) AS usd_per_grn,
  price.verified AS price_verified
FROM sess LEFT JOIN grn USING (site, day) CROSS JOIN price""",
    }


AUTHORIZED = ["v_latency", "v_cost_per_transaction"]  # views allowed to read the raw dataset


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True, help="your Google account email (full access in row policies)")
    a = ap.parse_args()
    s = get_settings()
    p = s.google_cloud_project
    bq = bigquery.Client(project=p)
    backend_sa = f"munshi-api@{p}.iam.gserviceaccount.com"
    analysts = {"PNQ-B": f"analyst-pnq@{p}.iam.gserviceaccount.com", "MAA-C": f"analyst-maa@{p}.iam.gserviceaccount.com"}

    for ds, desc in ((CURATED, "AI Munshi curated, de-identified ledger + views (analyst-readable, row-level secured)"),
                     (RAW, "AI Munshi raw action-log events from Pub/Sub (contains transcripts; no analyst access)"),
                     (BENCH, "Synthetic benchmark data (labelled synthetic) for partitioning/clustering tests")):
        d = bigquery.Dataset(f"{p}.{ds}")
        d.location, d.description = "US", desc
        bq.create_dataset(d, exists_ok=True)

    t = bigquery.Table(f"{p}.{RAW}.events", schema=schema(EVENTS))
    t.description = "Action-log events streamed by the Pub/Sub -> BigQuery subscription (munshi-events-bq)."
    t.time_partitioning = bigquery.TimePartitioning(field="publish_time")
    t.clustering_fields = ["site", "kind"]
    bq.create_table(t, exists_ok=True)
    for name, spec in TABLES.items():
        t = bigquery.Table(f"{p}.{CURATED}.{name}", schema=schema(spec["fields"]))
        t.description = spec["desc"]
        if spec.get("partition"):
            t.time_partitioning = bigquery.TimePartitioning(field=spec["partition"])
        if spec.get("cluster"):
            t.clustering_fields = spec["cluster"]
        bq.create_table(t, exists_ok=True)

    # pricing parameters (from config/pricing.yaml; marked unverified until checked on the official page)
    txt = (Path(__file__).resolve().parents[2] / "config" / "pricing.yaml").read_text()
    num = lambda k: float(re.search(rf"{k}:\s*([0-9.]+)", txt).group(1))  # noqa: E731
    blended = (num("input_per_1m_usd") * 0.9 + num("output_per_1m_usd") * 0.1)
    verified = bool(re.search(r"(?m)^verified:\s*true", txt))
    bq.query(f"""CREATE OR REPLACE TABLE `{p}.{CURATED}.pricing`
      OPTIONS(description='Price table for cost-per-transaction (from config/pricing.yaml)') AS
      SELECT {blended} AS blended_per_1m_usd, {str(verified).upper()} AS verified,
             '{num("input_per_1m_usd")}/{num("output_per_1m_usd")} USD per 1M in/out tokens' AS source""").result()

    for name, sql in views(p).items():
        v = bigquery.Table(f"{p}.{CURATED}.{name}")
        v.view_query = sql
        bq.delete_table(v, not_found_ok=True)
        bq.create_table(v)

    # authorized views: they may read munshi_raw even though readers of munshi cannot
    raw = bq.get_dataset(f"{p}.{RAW}")
    entries = [e for e in raw.access_entries if e.entity_type != "view"]
    for name in AUTHORIZED:
        entries.append(bigquery.AccessEntry(None, "view", {"projectId": p, "datasetId": CURATED, "tableId": name}))
    raw.access_entries = entries
    bq.update_dataset(raw, ["access_entries"])

    # analyst SAs: READ the curated dataset only; backend SA owns curated (it re-applies row policies after loads)
    cur = bq.get_dataset(f"{p}.{CURATED}")
    entries = [e for e in cur.access_entries if e.entity_id not in (*analysts.values(), backend_sa)]
    entries += [bigquery.AccessEntry("READER", "userByEmail", sa) for sa in analysts.values()]
    entries.append(bigquery.AccessEntry("OWNER", "userByEmail", backend_sa))
    cur.access_entries = entries
    bq.update_dataset(cur, ["access_entries"])

    import os

    os.environ["ANALYTICS_ADMINS"] = f"user:{a.owner}"
    get_settings.cache_clear()
    from app.services.analytics import apply_row_policies

    apply_row_policies()
    print("analytics layer ready:", CURATED, RAW, BENCH)


if __name__ == "__main__":
    main()
