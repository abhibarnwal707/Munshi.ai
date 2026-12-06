"""Why runs fail (NEXT_PHASE 2.3): classify every run whose committed values aren't correct.

Classes (first that applies):
  harness_error           the runner hit an exception
  false_commit            something wrong was posted (must stay 0)
  nothing_heard           no transcript and no tool call for the main utterance (VAD missed the whole entry)
  numbers_asr             wrong value in the read-back AND the user's transcript already has the wrong number
                          (speech recognition in noise)
  numbers_model           transcript has the right number but the tool call carried a wrong one (model argument)
  numbers_other           wrong value, transcript too unclear to tell
  confirm_not_heard       correct read-back, the "haan" clip produced no transcript (VAD/noise)
  confirm_misheard        the "haan" clip was transcribed as something that is not a yes ("Sir, do.", "Check do."):
                          the guard correctly refused it (noise/ASR, not over-strictness)
  confirm_refused         a real yes was transcribed and the guard still refused it (guard too strict)
  confirm_no_commit       "haan" was heard but the agent never called commit_entry
  clarify_loop            stuck asking questions until the round limit
Writes docs/failure-analysis.md.  Usage: python eval/failure_analysis.py <run dirs...>
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backend"))
from app.domain.numbers import final_digits, quantity_with_confidence  # noqa: E402
from app.domain.rules import is_affirmative  # noqa: E402

CLASS_TEXT = {
    "harness_error": "the runner hit an exception",
    "false_commit": "something wrong was posted",
    "nothing_heard": "the whole entry produced no transcript and no tool call",
    "numbers_asr": "speech recognition heard a different number than was said",
    "numbers_model": "the transcript was right but the tool call carried a wrong number",
    "numbers_other": "a wrong number where the transcript is too unclear to tell why",
    "confirm_not_heard": "the read-back was correct but the spoken yes produced no transcript",
    "confirm_misheard": "the yes was transcribed as something that is not a yes, so the guard correctly refused it",
    "confirm_refused": "a real yes was refused by the guard (guard too strict)",
    "confirm_no_commit": "the yes was heard but no commit was attempted",
    "clarify_loop": "stuck asking clarifying questions until the round limit",
}

CASES = {json.loads(x)["id"]: json.loads(x) for f in ("cases.jsonl", "barge.jsonl")
         for x in (ROOT / "testset" / f).read_text().splitlines() if x and (ROOT / "testset" / f).exists()}


def classify(r: dict) -> str | None:  # type: ignore[type-arg]
    if (r.get("committed") or {}).get("values_ok"):
        return None
    if r.get("error"):
        return "harness_error"
    if r.get("false_commit"):
        return "false_commit"
    rounds = r.get("rounds", [])
    if not any(x.get("heard") or x.get("tools") for x in rounds):
        return "nothing_heard"
    confirms = [x for x in rounds if x.get("sent") == "confirm"]
    if confirms:
        if not any(x.get("heard") for x in confirms):
            return "confirm_not_heard"
        commits = [t for x in confirms for t in x.get("tools", []) if t["name"] == "commit_entry"]
        if not commits:
            return "confirm_no_commit"
        heard_yes = any(is_affirmative(x.get("heard")) for x in confirms if x.get("heard"))
        return "confirm_refused" if heard_yes else "confirm_misheard"
    fp = (r.get("first_pass") or {}).get("fields") or {}
    if fp and not all(fp.values()):
        truth = CASES.get(r["id"], {}).get("truth", {})
        heard = " ".join(x.get("heard", "") for x in rounds[:1])
        tq, _ = quantity_with_confidence(heard) if heard else (None, False)
        td = final_digits(heard) if heard else None
        bad = [k for k, v in fp.items() if not v]
        heard_right = all(
            (k == "qty" and tq is not None and float(tq) == float(truth.get("qty", -1)))
            or (k == "challan_no" and td == truth.get("challan_no")) for k in bad)
        heard_wrong = any(
            (k == "qty" and tq is not None and float(tq) != float(truth.get("qty", -1)))
            or (k == "challan_no" and td is not None and td != truth.get("challan_no")) for k in bad)
        return "numbers_model" if heard_right else "numbers_asr" if heard_wrong else "numbers_other"
    return "clarify_loop"


def main() -> None:
    runs = [Path(a) for a in sys.argv[1:]]
    allrows = [dict(json.loads(x), _run=p.name) for p in runs for x in (p / "results.jsonl").read_text().splitlines() if x]
    # Same rule as `report.py --drop-errors`: runs that never reached the model are infrastructure errors, not
    # pipeline failures; they are excluded and counted.
    rows = [r for r in allrows if not r.get("error")]
    excluded = len(allrows) - len(rows)
    by: dict[str, Counter[str]] = defaultdict(Counter)
    tot = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        c = classify(r)
        if c is None:
            continue
        tot[c] += 1
        by[str(r["snr"])][c] += 1
        if len(examples[c]) < 3:
            heard = next((x.get("heard") for x in r.get("rounds", []) if x.get("heard")), "")
            examples[c].append(f"`{r['id']}` @ {r['snr']} dB ({r['_run']}): heard “{heard[:90]}”")
    failed = sum(tot.values())
    classes = [c for c, _ in tot.most_common()]
    out = ["# Failure analysis", "", "_Generated by `eval/failure_analysis.py` from "
           + ", ".join(f"`{p.name}`" for p in runs) + "._", "",
           f"{failed} of {len(rows)} runs did not commit the correct values"
           + (f" ({excluded} runs that never reached the model were excluded as infrastructure errors)." if excluded else "."), "",
           "| Class | Count | Share of failures |", "|---|---|---|"]
    out += [f"| {c} | {n} | {100 * n / failed:.0f}% |" for c, n in tot.most_common()]
    out += ["", "## By noise level", "", "| SNR | " + " | ".join(classes) + " |", "|---|" + "---|" * len(classes)]
    for snr, cnt in sorted(by.items()):
        out.append(f"| {snr} | " + " | ".join(str(cnt.get(c, 0)) for c in classes) + " |")
    out += ["", "## What each class means", ""]
    out += [f"- **{c}**: {CLASS_TEXT.get(c, '')}" for c in classes] + [""]
    (ROOT.parent / "docs" / "failure-analysis.md").write_text("\n".join(out))
    print("\n".join(out[:14 + len(tot)]))


if __name__ == "__main__":
    main()
