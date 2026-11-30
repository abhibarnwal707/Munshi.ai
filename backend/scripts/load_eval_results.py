"""Load eval runs (eval/results/run-*/results.jsonl) into munshi.eval_results (partitioned by run_date).
   uv run python scripts/load_eval_results.py [run_dir ...]"""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.analytics import load_table  # noqa: E402

ROOT = Path(__file__).resolve().parents[2] / "eval" / "results"


def rows_for(run: Path) -> list[dict]:
    out = []
    stamp = run.name.split("-")[1] if run.name.startswith("run-") else ""
    day = datetime.strptime(stamp, "%Y%m%d").date().isoformat() if stamp else None
    for line in (run / "results.jsonl").read_text().splitlines():
        r = json.loads(line)
        fields = ("qty", "challan_no") if r["intent"] == "delivery" else ("total", "masons")
        fp = (r.get("first_pass") or {}).get("fields") or {}
        u = r.get("usage") or {}
        out.append({"run_id": run.name, "run_date": day, "case_id": r["id"], "lang": r["lang"], "intent": r["intent"],
                    "variant": r["variant"], "snr": str(r["snr"]),
                    "first_pass_numbers_ok": sum(1 for f in fields if fp.get(f)), "numbers_total": len(fields),
                    "committed_ok": bool((r.get("committed") or {}).get("values_ok")),
                    "false_commit": bool(r.get("false_commit")), "clarifications": r.get("clarifications", 0),
                    "latency_first_ms": (r.get("latencies_ms") or [None])[0],
                    "prompt_tokens": u.get("prompt_tokens"), "response_tokens": u.get("response_tokens")})
    return out


runs = [Path(a) for a in sys.argv[1:]] or sorted(p for p in ROOT.glob("run-*") if (p / "results.jsonl").exists())
rows = [r for run in runs for r in rows_for(run)]
print("loaded", load_table("eval_results", rows), "rows from", len(runs), "runs")
