"""Barge-in cases (NEXT_PHASE 2.2.6): the supervisor states a WRONG challan, then interrupts Munshi's read-back with
the right one ("ruko, challan 4417 hai"). Measures how fast the agent stops talking and whether the CORRECTED
value is the one committed. Vendors / items / quantities come from real delivery cases (valid open POs).
Output: eval/testset/barge.jsonl (ids bi-*). Audio: `python eval/tts_gen.py --cases eval/testset/barge.jsonl`.
"""

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 4417
STYLES = {
    "hinglish": ("{v} ka truck aaya hai, {q} {u} {i}, challan {wrong}.", "Ruko ruko, challan {right} hai.",
                 "Haan, theek hai.", "{q} {u} hai."),
    "tanglish": ("{v} truck vandhuchu, {q} {u} {i}, challan {wrong}.", "Illa illa, challan {right}.",
                 "Aamaa, podunga.", "{q} {u}."),
    "en": ("{v} truck has come, {q} {u} of {i}, challan {wrong}.", "Wait, the challan is {right}.",
           "Yes, that's right.", "It is {q} {u}."),
}


def wrong_of(right: str, rng: random.Random) -> str:
    d = list(right)
    pairs = [(i, i + 1) for i in range(len(d) - 1) if d[i] != d[i + 1]]
    if pairs:
        i, j = pairs[-1]  # swap the last differing pair: 4417 -> 4471
        d[i], d[j] = d[j], d[i]
    else:
        d[-1] = str((int(d[-1]) + 1) % 10)
    return "".join(d)


def main() -> None:
    rng = random.Random(SEED)
    base = [json.loads(x) for x in (ROOT / "testset" / "cases.jsonl").read_text().splitlines() if x]
    deliveries = [c for c in base if c["intent"] == "delivery" and len(c["truth"]["challan_no"]) >= 3]
    out = []
    for lang, (main, barge, confirm, fixq) in STYLES.items():
        pool = [c for c in deliveries if (c["site"] == "MAA-C") == (lang == "tanglish")] or deliveries
        for c in rng.sample(pool, 8):
            t = c["truth"]
            right = t["challan_no"]
            wrong = wrong_of(right, rng)
            q = int(t["qty"]) if float(t["qty"]).is_integer() else t["qty"]
            kw = {"v": t["vendor"].split()[0], "q": q, "u": t["uom"] + ("s" if lang == "en" else ""),
                  "i": t["item"], "wrong": wrong, "right": right}
            # the style is part of the id: two styles may draw the same base case
            out.append({"id": f"bi-{lang}-{c['id']}", "intent": "delivery", "lang": lang, "site": c["site"],
                        "variant": "barge", "text": main.format(**kw), "truth": t, "wrong_challan": wrong,
                        "followups": {"barge": barge.format(**kw), "confirm": confirm,
                                      "fix_challan": barge.format(**kw), "fix_qty": fixq.format(**kw)}})
    (ROOT / "testset" / "barge.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out))
    print(f"{len(out)} barge-in cases")


if __name__ == "__main__":
    main()
