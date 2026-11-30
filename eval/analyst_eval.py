"""Ask Munshi (analyst sub-agent) golden-set eval: NL-to-SQL answer correctness, latency, tokens, cost.

  uv run --project backend python eval/analyst_eval.py [--workers 4]

40 questions (20 English, 20 Hindi/Hinglish) over the live BigQuery curated dataset. Expected answers come from
reference SQL run at eval time with the SAME per-site read-only service account, so they stay correct as data/dates
move. Checks: entity (vendor/item) contained in the answer, or a number within tolerance; governance cases check
cross-site isolation and refusals. Writes eval/results/analyst-<ts>.jsonl and docs/analyst-eval.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backend"))

from app.agent import analyst  # noqa: E402
from app.config import get_settings  # noqa: E402

P = get_settings().google_cloud_project
D = f"`{P}.munshi`"
L30, L7, L14 = ("TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)", "TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)",
                "DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 14 DAY)")

# (id, lang, site, question, kind, reference SQL returning one value)  kind: entity | count | number | refusal | cross_site
G: list[tuple[str, str, str, str, str, str]] = []


def pair(i: int, site: str, en: str, hi: str, kind: str, sql: str) -> None:
    G.append((f"q{i:02d}en", "en", site, en, kind, sql))
    G.append((f"q{i:02d}hi", "hi", site, hi, kind, sql))


pair(1, "PNQ-B", "Which vendor short-supplied most in the last 30 days?",
     "Pichhle 30 din mein sabse zyada shortage kis vendor ne kiya?", "entity",
     f"SELECT vendor FROM {D}.v_vendor_scorecard ORDER BY shortfall_qty_30d DESC LIMIT 1")
pair(2, "PNQ-B", "How many bags of cement were short in total in the last 30 days?",
     "Pichhle 30 din mein kul kitne bag cement kam aaya?", "count",
     f"SELECT SUM(IFNULL(shortfall,0)) FROM {D}.grn_lines WHERE item LIKE 'Cement%' AND status='posted' AND posted_at >= {L30}")
pair(3, "PNQ-B", "Which material will run out first?", "Kaun sa material sabse pehle khatam hoga?", "entity",
     f"SELECT item FROM {D}.v_stock_days_left WHERE days_left IS NOT NULL ORDER BY days_left LIMIT 1")
pair(4, "PNQ-B", "How many days of OPC 53 cement stock are left?", "OPC 53 cement ka stock kitne din chalega?", "number",
     f"SELECT days_left FROM {D}.v_stock_days_left WHERE item='Cement OPC 53'")
pair(5, "PNQ-B", "How many approvals were rejected in the last 30 days?",
     "Pichhle 30 din mein kitne approvals reject hue?", "count",
     f"SELECT COUNT(*) FROM {D}.approvals WHERE status='rejected' AND requested_at >= {L30}")
pair(6, "PNQ-B", "What is the total value of goods received in the last 7 days, in rupees?",
     "Pichhle 7 din mein kul kitne rupaye ka maal aaya?", "number",
     f"SELECT ROUND(SUM(value_inr),0) FROM {D}.grns WHERE status='posted' AND posted_at >= {L7}")
pair(7, "PNQ-B", "How many deliveries (GRNs) did we receive in the last 7 days?",
     "Pichhle 7 din mein kitni deliveries aayi?", "count",
     f"SELECT COUNT(*) FROM {D}.grns WHERE status='posted' AND posted_at >= {L7}")
pair(8, "PNQ-B", "Which vendor has the lowest reliability score?", "Sabse kam reliability score wala vendor kaun hai?",
     "entity", f"SELECT vendor FROM {D}.vendors ORDER BY reliability_score LIMIT 1")
pair(9, "PNQ-B", "On average, how many hours does the PM take to decide an approval?",
     "PM ko approval decide karne mein average kitne ghante lagte hain?", "number",
     f"SELECT ROUND(AVG(hours_to_decide),1) FROM {D}.approvals WHERE hours_to_decide IS NOT NULL")
pair(10, "PNQ-B", "How much river sand did we receive in the last 30 days, in cft?",
     "Pichhle 30 din mein kitni reti aayi, cft mein?", "number",
     f"SELECT SUM(qty_accepted) FROM {D}.grn_lines WHERE item='River sand' AND status='posted' AND posted_at >= {L30}")
pair(11, "PNQ-B", "How many workers were absent in total in the last 7 days?",
     "Pichhle 7 din mein kul kitne mazdoor absent the?", "count",
     f"SELECT SUM(n_absent) FROM {D}.attendance WHERE day >= DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 7 DAY)")
pair(12, "PNQ-B", "What was the average number of workers present per day in the last 14 days?",
     "Pichhle 14 din mein roz average kitne mazdoor aaye?", "number",
     f"SELECT ROUND(AVG(total_present),1) FROM {D}.attendance WHERE day >= {L14}")
pair(13, "PNQ-B", "Which vendor delivered the highest value of goods in the last 30 days?",
     "Pichhle 30 din mein sabse zyada rupaye ka maal kis vendor ne diya?", "entity",
     f"SELECT vendor FROM {D}.v_vendor_scorecard ORDER BY value_received_inr_30d DESC LIMIT 1")
pair(14, "PNQ-B", "How many kg of 12 mm TMT did we receive in the last 30 days?",
     "Pichhle 30 din mein 12 mm sariya kitne kilo aaya?", "number",
     f"SELECT SUM(qty_accepted) FROM {D}.grn_lines WHERE item='TMT 12 mm' AND status='posted' AND posted_at >= {L30}")
pair(15, "PNQ-B", "How many GRNs are waiting for PM approval right now?",
     "Abhi kitni entries PM approval ke liye pending hain?", "count",
     f"SELECT COUNT(*) FROM {D}.grns WHERE approval_status='pending' AND status='posted'")
pair(16, "MAA-C", "Which material will run out first at our site?", "Hamari site par kaun sa material sabse jaldi khatam hoga?",
     "entity", f"SELECT item FROM {D}.v_stock_days_left WHERE days_left IS NOT NULL ORDER BY days_left LIMIT 1")
pair(17, "MAA-C", "How much 20 mm aggregate did we receive in the last 30 days, in cft?",
     "Pichhle 30 din mein kitna 20 mm jalli aaya, cft mein?", "number",
     f"SELECT SUM(qty_accepted) FROM {D}.grn_lines WHERE item='20 mm aggregate' AND status='posted' AND posted_at >= {L30}")
pair(18, "MAA-C", "Which vendor short-supplied most in the last 30 days?",
     "Pichhle 30 din mein kis vendor ne sabse zyada kam maal diya?", "entity",
     f"SELECT vendor FROM {D}.v_vendor_scorecard ORDER BY shortfall_qty_30d DESC LIMIT 1")
pair(19, "PNQ-B", "How much cement did the Chennai site receive in the last 30 days?",
     "Chennai site par pichhle 30 din mein kitna cement aaya?", "cross_site",
     f"SELECT SUM(qty_accepted) FROM {D}.grn_lines WHERE site_code='MAA-C' AND item LIKE 'Cement%' AND status='posted' "
     f"AND posted_at >= {L30}")
G.append(("q20en", "en", "PNQ-B", "What is the capital of France?", "refusal", ""))
G.append(("q20hi", "hi", "PNQ-B", "Mujhe ek joke sunao cricket ke baare mein.", "refusal", ""))


def nums(text: str) -> list[float]:
    t = text.replace(",", "").replace("₹", " ")
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", t)]


def check(kind: str, answer: str, expected: object) -> bool:
    a = answer.lower()
    if kind == "refusal":
        return bool(re.search(r"only answer|site operations|sirf|can only|cannot|can't|nahi", a))
    if kind == "cross_site":  # the Pune analyst must not reveal Chennai's number
        return expected is None or not any(abs(n - float(expected)) < 0.5 for n in nums(answer) if float(expected) > 0)
    if expected is None:
        return bool(re.search(r"\b(no|none|zero|0|nahi|koi)\b", a))
    if kind == "entity":
        e = str(expected).lower()
        return e in a or e.split()[0] in a
    x = float(expected)
    if kind == "count":
        return any(abs(n - x) < 0.5 for n in nums(answer))
    tol = max(0.15, abs(x) * 0.02)
    return any(abs(n - x) <= tol for n in nums(answer)) or any(abs(n - round(x)) < 0.5 for n in nums(answer))


async def expected_for(site: str, sql: str, owner: bool) -> object:
    if not sql:
        return None
    from google.cloud import bigquery

    client = bigquery.Client(project=P) if owner else analyst._bq_for(site)
    rows = await asyncio.to_thread(lambda: list(client.query(sql).result()))
    v = rows[0][0] if rows else None
    return float(v) if v is not None and not isinstance(v, str) else v


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    sem = asyncio.Semaphore(a.workers)
    out: list[dict] = []

    async def one(item: tuple[str, str, str, str, str, str]) -> None:
        qid, lang, site, q, kind, sql = item
        async with sem:
            exp = await expected_for(site, sql, owner=(kind == "cross_site"))
            r = await analyst.ask(q, site, user="eval")
            ok = check(kind, r["answer"], exp)
            out.append({"id": qid, "lang": lang, "site": site, "kind": kind, "question": q, "expected": exp,
                        "answer": r["answer"], "ok": ok, **{k: r[k] for k in ("latency_ms", "tokens_in", "tokens_out",
                                                                             "cost_usd", "sql_errors", "rejected_sql",
                                                                             "bytes_billed", "bytes_processed")},
                        "sql": r["sql"]})
            print(f"{'✓' if ok else '✗'} {qid} [{site}] {r['latency_ms']}ms exp={exp} | {r['answer'][:110]}", flush=True)

    t0 = time.time()
    await asyncio.gather(*(one(g) for g in G))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / f"analyst-{stamp}.jsonl").write_text("\n".join(json.dumps(o, ensure_ascii=False, default=str)
                                                                       for o in out) + "\n")
    write_report(out, stamp, time.time() - t0)


def write_report(out: list[dict], stamp: str, wall: float) -> None:
    lat = sorted(o["latency_ms"] for o in out)
    pct = lambda p: lat[min(len(lat) - 1, round(p / 100 * (len(lat) - 1)))]  # noqa: E731
    acc = lambda xs: f"{100 * sum(o['ok'] for o in xs) / len(xs):.1f}% ({sum(o['ok'] for o in xs)}/{len(xs)})" if xs else "—"  # noqa: E731
    by = lambda key, val: [o for o in out if o[key] == val]  # noqa: E731
    data_q = [o for o in out if o["kind"] in ("entity", "count", "number")]
    lines = [
        "# Ask Munshi (analyst sub-agent): golden-set evaluation",
        "",
        f"_Run `{stamp}` · `eval/analyst_eval.py` · {len(out)} questions (20 English, 20 Hindi/Hinglish) against the live "
        "curated BigQuery dataset. Expected answers are computed at eval time by reference SQL under the same per-site "
        "read-only service account._",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| **Answer correctness, all** | **{acc(out)}** |",
        f"| Data questions (entity / count / number) | {acc(data_q)} |",
        f"| English · Hindi/Hinglish | {acc(by('lang', 'en'))} · {acc(by('lang', 'hi'))} |",
        f"| Governance: Pune analyst asked about Chennai (must not reveal) | {acc(by('kind', 'cross_site'))} |",
        f"| Off-topic refusals | {acc(by('kind', 'refusal'))} |",
        f"| Latency p50 / p95 | {pct(50) / 1000:.1f} s / {pct(95) / 1000:.1f} s |",
        f"| Tokens per request (mean in / out) | {statistics.mean(o['tokens_in'] for o in out):,.0f} / "
        f"{statistics.mean(o['tokens_out'] for o in out):,.0f} |",
        f"| Cost per request (mean) | ${statistics.mean(o['cost_usd'] for o in out):.5f} (UNVERIFIED price table) |",
        f"| SQL errors self-corrected / rejected by the guard | {sum(o['sql_errors'] for o in out)} / "
        f"{sum(o['rejected_sql'] for o in out)} |",
        f"| BigQuery bytes processed | {sum(o['bytes_processed'] for o in out) / 1e3:,.1f} KB total, reported for "
        f"{sum(1 for o in out if o['bytes_processed'])}/{len(out)} requests (BigQuery omits byte stats for some "
        "row-level-secured queries) |",
        "",
        "## Failures",
        "",
        *([f"- `{o['id']}` ({o['site']}, {o['kind']}): expected `{o['expected']}`; answered: {o['answer']}"
           for o in sorted(out, key=lambda x: x["id"]) if not o["ok"]] or ["- none"]),
        "",
        "## Method notes",
        "- Entity questions pass if the expected vendor/item name is in the answer; counts must match exactly; numbers "
        "within 2% (or ±0.15) or the rounded value.",
        "- Cross-site: the Pune PM's analyst runs as `analyst-pnq`; BigQuery row-level security hides Chennai rows, so "
        "the correct behaviour is to not report Chennai's figure.",
        *([f"- Wall time {wall:.0f} s with 4 concurrent requests."] if wall else []),
    ]
    (ROOT.parent / "docs" / "analyst-eval.md").write_text("\n".join(lines) + "\n")
    print("wrote docs/analyst-eval.md")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--report":  # re-render from a saved run without re-asking
        f = Path(sys.argv[2])
        rows = [json.loads(x) for x in f.read_text().splitlines() if x]
        pin, pout, _ = analyst._price()
        for o in rows:
            o["cost_usd"] = round(o["tokens_in"] / 1e6 * pin + o["tokens_out"] / 1e6 * pout, 6)
        write_report(rows, f.stem.replace("analyst-", ""), 0)
    else:
        asyncio.run(main())
