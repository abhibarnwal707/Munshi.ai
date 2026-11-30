# Ask Munshi (analyst sub-agent): golden-set evaluation

_Run `20261130-115117` · `eval/analyst_eval.py` · 40 questions (20 English, 20 Hindi/Hinglish) against the live curated BigQuery dataset. Expected answers are computed at eval time by reference SQL under the same per-site read-only service account._

| Metric | Result |
|---|---|
| **Answer correctness, all** | **100.0% (40/40)** |
| Data questions (entity / count / number) | 100.0% (36/36) |
| English · Hindi/Hinglish | 100.0% (20/20) · 100.0% (20/20) |
| Governance: Pune analyst asked about Chennai (must not reveal) | 100.0% (2/2) |
| Off-topic refusals | 100.0% (2/2) |
| Latency p50 / p95 | 6.9 s / 19.2 s |
| Tokens per request (mean in / out) | 3,209 / 203 |
| Cost per request (mean) | $0.00147 (UNVERIFIED price table) |
| SQL errors self-corrected / rejected by the guard | 0 / 0 |
| BigQuery bytes processed | 0.3 KB total, reported for 1/40 requests (BigQuery omits byte stats for some row-level-secured queries) |

## Failures

- none

## Method notes
- Entity questions pass if the expected vendor/item name is in the answer; counts must match exactly; numbers within 2% (or ±0.15) or the rounded value.
- Cross-site: the Pune PM's analyst runs as `analyst-pnq`; BigQuery row-level security hides Chennai rows, so the correct behaviour is to not report Chennai's figure.
