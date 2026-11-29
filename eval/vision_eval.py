"""Vision eval: run Gemini Flash challan/plate reading over the generated images and score against truth.json.
Usage: uv run --project backend python eval/vision_eval.py   (needs ADC). Writes eval/results/vision.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backend"))

from app.domain.matching import normalise_plate  # noqa: E402
from app.services import vision  # noqa: E402


async def main() -> None:
    truth = json.loads((ROOT / "challans" / "truth.json").read_text())
    rows = []
    for key, t in truth.items():
        variants = [ROOT / "challans" / f"{key}.png"] if key.startswith("truck") else \
            [ROOT / "challans" / f"{key}{s}" for s in (".png", "_phone.jpg", "_hard.jpg")]
        for p in variants:
            mime = "image/png" if p.suffix == ".png" else "image/jpeg"
            t0 = time.perf_counter()
            if key.startswith("truck"):
                r = await vision.read_plate(p.read_bytes(), mime)
                ok = normalise_plate(r.get("truck_no")) == t["truck_no"]
                row = {"image": p.name, "ok_plate": ok, "read": r}
            else:
                r = await vision.read_challan(p.read_bytes(), mime)
                ln = (r.get("lines") or [{}])[0]
                row = {"image": p.name, "legible": r.get("legible"),
                       "ok_challan_no": r.get("challan_no") == t["challan_no"],
                       "ok_qty": ln.get("qty") is not None and abs(float(ln["qty"]) - t["lines"][0]["qty"]) < 1e-6,
                       "ok_rate": ln.get("rate") is not None and abs(float(ln["rate"]) - t["lines"][0]["rate"]) < 1e-6,
                       "ok_truck": normalise_plate(r.get("truck_no")) == t["truck_no"], "read": r}
            row["latency_ms"] = round((time.perf_counter() - t0) * 1000)
            rows.append(row)
            flags = {k: v for k, v in row.items() if k.startswith("ok_") or k == "legible"}
            print(f"{p.name:38s} {row['latency_ms']:5d} ms  {flags}")
    ch = [r for r in rows if "ok_challan_no" in r]
    summ = {f: f"{sum(r[f] for r in ch)}/{len(ch)}" for f in ("ok_challan_no", "ok_qty", "ok_rate", "ok_truck")}
    lat = sorted(r["latency_ms"] for r in rows)
    summ["latency_p50_ms"] = lat[len(lat) // 2]
    print("SUMMARY", summ)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "vision.json").write_text(json.dumps({"summary": summ, "rows": rows}, indent=1, default=str))


asyncio.run(main())
