"""BigQuery price-performance benchmark: naive (unpartitioned) vs partitioned + clustered, on SYNTHETIC data.

  uv run python scripts/bq_benchmark.py [--regen]

The real seed (88 GRNs) is far below BigQuery's 10 MB per-query billing minimum, so we generate a labelled synthetic
ledger: 200 sites x 3 years, receipts (GRN lines) + daily site issues, ~2.6M rows. The five hot queries are the ones
Munshi runs: days of stock left, vendor shortage history, duplicate challan check, PM approval history, daily summary.
Cache is disabled; each query runs on both tables; we record bytes processed/billed, elapsed and slot time.
Writes docs/bigquery-benchmark.md. Dollar figures are NOT computed: the on-demand price has not been verified on the
official pricing page (see config/pricing.yaml).
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.cloud import bigquery  # noqa: E402

from app.config import get_settings  # noqa: E402

P = get_settings().google_cloud_project
B = f"`{P}.munshi_bench`"
OUT = Path(__file__).resolve().parents[2] / "docs" / "bigquery-benchmark.md"

GEN = f"""
CREATE OR REPLACE TABLE {B}.ledger_part
PARTITION BY DATE(moved_at) CLUSTER BY site_code, vendor
OPTIONS(description='SYNTHETIC ledger for benchmarking (not real data)') AS
WITH days AS (SELECT x AS day FROM UNNEST(GENERATE_DATE_ARRAY(DATE_SUB(CURRENT_DATE(), INTERVAL 1094 DAY), CURRENT_DATE())) x),
sites AS (SELECT FORMAT('S-%03d', s) AS site_code, s FROM UNNEST(GENERATE_ARRAY(1, 200)) s),
vend AS (SELECT FORMAT('Vendor %02d', v) AS vendor, v, ['Cement OPC 53','Cement PPC','TMT 12 mm','TMT 16 mm',
          'River sand','M-sand','Red bricks','20 mm aggregate'][OFFSET(MOD(v, 8))] AS item FROM UNNEST(GENERATE_ARRAY(1, 24)) v),
receipts AS (
  SELECT s.site_code, v.vendor, v.item, TIMESTAMP_ADD(TIMESTAMP(dd.day), INTERVAL CAST(8 + RAND() * 9 AS INT64) HOUR) AS moved_at,
    'grn' AS ref_type, CAST(100 + FLOOR(RAND() * 400) AS NUMERIC) AS expected,
    FORMAT('%d', CAST(1000 + FLOOR(RAND() * 8999) AS INT64)) AS challan_no, RAND() AS r
  FROM days dd CROSS JOIN sites s CROSS JOIN vend v
  WHERE RAND() < 0.10),
lines AS (
  SELECT *, IF(r < 0.08, expected - CAST(FLOOR(RAND() * 40) AS NUMERIC), expected) AS delta,
    IF(r < 0.08, IF(RAND() < 0.8, 'approved', 'rejected'), 'none') AS approval_status FROM receipts),
issues AS (
  SELECT s.site_code, CAST(NULL AS STRING) AS vendor, it AS item, TIMESTAMP_ADD(TIMESTAMP(dd.day), INTERVAL 18 HOUR) AS moved_at,
    'issue' AS ref_type, CAST(NULL AS NUMERIC) AS expected, CAST(NULL AS STRING) AS challan_no, 1.0 AS r,
    -CAST(20 + FLOOR(RAND() * 150) AS NUMERIC) AS delta, 'none' AS approval_status
  FROM days dd CROSS JOIN sites s CROSS JOIN UNNEST(['Cement OPC 53','Cement PPC','TMT 12 mm','TMT 16 mm',
          'River sand','M-sand','Red bricks','20 mm aggregate']) it)
SELECT GENERATE_UUID() AS row_id, site_code, vendor, item, moved_at, ref_type, expected, challan_no, delta,
  approval_status, IF(approval_status = 'none', NULL, FORMAT('MUNSHI_TOKEN(40):%s', GENERATE_UUID())) AS decided_by_token,
  IF(approval_status = 'none', NULL, 'Debit note raised; vendor informed') AS note
FROM (SELECT site_code, vendor, item, moved_at, ref_type, expected, challan_no, delta, approval_status FROM lines
      UNION ALL SELECT site_code, vendor, item, moved_at, ref_type, expected, challan_no, delta, approval_status FROM issues)
"""

FLAT = f"""CREATE OR REPLACE TABLE {B}.ledger_flat
OPTIONS(description='SYNTHETIC ledger, same rows, no partitioning/clustering (naive baseline)') AS
SELECT * FROM {B}.ledger_part"""

CLUST = f"""CREATE OR REPLACE TABLE {B}.ledger_cluster CLUSTER BY site_code, item
OPTIONS(description='SYNTHETIC ledger, clustered by site/item, no partitions (for all-history aggregates)') AS
SELECT * FROM {B}.ledger_part"""

QUERIES = {
    "1. Days of stock left (one site)": """
SELECT item, SUM(delta) AS stock,
  -SUM(IF(ref_type='issue' AND moved_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 14 DAY), delta, 0))/14 AS daily_use
FROM {t} WHERE site_code = 'S-107' GROUP BY item""",
    "2. Vendor shortage history (site, vendor, 90 days)": """
SELECT DATE(moved_at) AS day, SUM(expected - delta) AS shortfall
FROM {t} WHERE site_code = 'S-107' AND vendor = 'Vendor 05' AND ref_type = 'grn' AND delta < expected
  AND moved_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 90 DAY)
GROUP BY day ORDER BY day""",
    "3. Duplicate challan check (vendor + challan, recent)": """
SELECT row_id, moved_at FROM {t}
WHERE vendor = 'Vendor 05' AND challan_no = '4417' AND site_code = 'S-107'
  AND moved_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 180 DAY)""",
    "4. PM approval history (site, 30 days)": """
SELECT vendor, approval_status, COUNT(*) AS n, SUM(expected - delta) AS shortfall
FROM {t} WHERE site_code = 'S-107' AND approval_status != 'none'
  AND moved_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
GROUP BY vendor, approval_status""",
    "5. Daily summary (site, today)": """
SELECT ref_type, COUNT(*) AS n, SUM(delta) AS qty FROM {t}
WHERE site_code = 'S-107' AND DATE(moved_at) = CURRENT_DATE() GROUP BY ref_type""",
}


def run(bq: bigquery.Client, sql: str, reps: int = 3) -> dict[str, float]:
    cfg = bigquery.QueryJobConfig(use_query_cache=False)
    proc = billed = 0
    elapsed, slots = [], []
    for _ in range(reps):
        t0 = time.perf_counter()
        job = bq.query(sql, job_config=cfg)
        job.result()
        elapsed.append((time.perf_counter() - t0) * 1000)
        slots.append(job.slot_millis or 0)
        proc, billed = job.total_bytes_processed or 0, job.total_bytes_billed or 0
    return {"processed": proc, "billed": billed, "elapsed_ms": statistics.median(elapsed),
            "slot_ms": statistics.median(slots)}


def mb(b: float) -> str:
    return f"{b / 1e6:,.1f} MB"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regen", action="store_true")
    a = ap.parse_args()
    bq = bigquery.Client(project=P)
    tables = {t.table_id for t in bq.list_tables(f"{P}.munshi_bench")}
    if a.regen or "ledger_part" not in tables:
        print("generating synthetic ledger…")
        bq.query(GEN).result()
        bq.query(FLAT).result()
    if a.regen or "ledger_cluster" not in tables:
        bq.query(CLUST).result()
    part = bq.get_table(f"{P}.munshi_bench.ledger_part")
    flat = bq.get_table(f"{P}.munshi_bench.ledger_flat")
    rows = []
    c1 = None
    for name, q in QUERIES.items():
        n = run(bq, q.format(t=f"{B}.ledger_flat"))
        o = run(bq, q.format(t=f"{B}.ledger_part"))
        if name.startswith("1."):
            c1 = run(bq, q.format(t=f"{B}.ledger_cluster"))
        red = 100 * (1 - o["billed"] / n["billed"]) if n["billed"] else 0
        rows.append((name, n, o, red))
        print(f"{name}: naive {mb(n['billed'])} -> optimized {mb(o['billed'])} ({red:.1f}% less), "
              f"{n['elapsed_ms']:.0f} -> {o['elapsed_ms']:.0f} ms")
    tot_n = sum(r[1]["billed"] for r in rows)
    tot_o = sum(r[2]["billed"] for r in rows)
    lines = [
        "# BigQuery benchmark: naive vs partitioned + clustered",
        "",
        f"_Generated by `backend/scripts/bq_benchmark.py` on {time.strftime('%Y-%m-%d %H:%M %Z')}. Query cache disabled; "
        "median of 3 runs for time. **Data is synthetic** (labelled in the table description): "
        f"{part.num_rows:,} rows ({mb(part.num_bytes)}) = 200 sites × 3 years of GRN receipts and daily site issues._",
        "",
        "Optimized table: `PARTITION BY DATE(moved_at) CLUSTER BY site_code, vendor` (the same layout as the real "
        "`munshi.grns` / `grn_lines` tables). Naive table: the same rows, no partitioning or clustering.",
        "",
        "| Query (Munshi's hot paths) | Naive: bytes billed | Optimized: bytes billed | Reduction | Naive time | Optimized time | Slot ms naive → opt |",
        "|---|---|---|---|---|---|---|",
        *[f"| {n} | {mb(a_['billed'])} | {mb(b_['billed'])} | **{r:.1f}%** | {a_['elapsed_ms']:.0f} ms | "
          f"{b_['elapsed_ms']:.0f} ms | {a_['slot_ms']:,.0f} → {b_['slot_ms']:,.0f} |" for n, a_, b_, r in rows],
        f"| **All five** | **{mb(tot_n)}** | **{mb(tot_o)}** | **{100 * (1 - tot_o / tot_n):.1f}%** | | | |",
        "",
        "**Fix for query 1 (all-history aggregate):** the same query on a table clustered by `site_code, item` with "
        "no day partitions:" + (f" **{mb(c1['billed'])} billed, {c1['elapsed_ms']:.0f} ms, {c1['slot_ms']:,.0f} slot-ms** "
        f"({100 * (1 - c1['billed'] / rows[0][1]['billed']):.1f}% fewer bytes than naive)." if c1 else ""),
        "So Munshi uses day partitions for time-bounded queries (shortages, approvals, daily summary, duplicate "
        "window) and a site/item-clustered layout for running stock totals.",
        "",
        "Notes",
        "- BigQuery bills a minimum of 10 MB per query, so the smallest optimized queries show 10.5 MB even when they "
        "read less.",
        "- Query 1 (stock) must sum ALL history for a site, so partitioning can't prune; the saving there comes only "
        "from clustering on `site_code`. This is reported as measured.",
        "- Elapsed time at this size is dominated by fixed job overhead (~0.5–1 s), so time differences are small; "
        "bytes billed is the cost driver under on-demand pricing.",
        "- Cost in USD: **not computed**. The on-demand price per TiB has not been verified on the official BigQuery "
        "pricing page; multiply bytes billed by the current list price to get dollars.",
        f"- Flat table size {mb(flat.num_bytes)}; partitioned table size {mb(part.num_bytes)}.",
    ]
    OUT.write_text("\n".join(lines) + "\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
