"""Freeze a dev / test split of eval/testset/cases.jsonl (NEXT_PHASE working rule 3).

dev  = iterate on prompts, VAD and the guard;  test = reported numbers only, never tuned on.
Stratified by (lang, intent, variant) with a fixed seed, so every language and variant is in both halves.
Re-running prints the same split; it refuses to overwrite an existing split unless --force.
    uv run --project backend python eval/make_split.py
"""

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 20261206
DEV_FRACTION = 0.4


def make(cases: list[dict]) -> dict[str, list[str]]:  # type: ignore[type-arg]
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for c in cases:
        groups[(c["lang"], c["intent"], c["variant"])].append(c["id"])
    rng = random.Random(SEED)
    dev, test = [], []
    for key in sorted(groups):
        ids = sorted(groups[key])
        rng.shuffle(ids)
        k = round(len(ids) * DEV_FRACTION) if len(ids) > 1 else 0  # singletons go to test
        dev += ids[:k]
        test += ids[k:]
    return {"seed": SEED, "dev_fraction": DEV_FRACTION, "dev": sorted(dev), "test": sorted(test)}  # type: ignore[dict-item]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    out = ROOT / "testset" / "split.json"
    cases = [json.loads(x) for x in (ROOT / "testset" / "cases.jsonl").read_text().splitlines() if x]
    split = make(cases)
    if out.exists() and not a.force:
        old = json.loads(out.read_text())
        assert old["dev"] == split["dev"] and old["test"] == split["test"], "split changed: use --force deliberately"
        print("split unchanged")
    else:
        out.write_text(json.dumps(split, indent=1) + "\n")
    print(f"dev {len(split['dev'])} / test {len(split['test'])} (seed {SEED})")
