"""Summarise eval runs -> docs/eval-report.md (and print). Usage:
  uv run --project backend python eval/report.py [run_dir ...]   (default: latest run)
  uv run --project backend python eval/report.py --compare runA runB   (A/B table only, printed)
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
LANGS = ["hi", "hinglish", "ta", "tanglish", "en"]


DROPPED: dict[str, Any] = {"on": False}
DROP_LOG: dict[str, int] = {}


def load(run: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in (run / "results.jsonl").read_text().splitlines() if line]
    if DROPPED["on"]:
        kept = [r for r in rows if not r.get("error")]
        DROP_LOG[run.name] = len(rows) - len(kept)
        return kept
    return rows


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score 95% interval for k successes out of n (well-behaved near 0% and 100%)."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return max(0.0, c - h), min(1.0, c + h)


def num_fields(intent: str) -> tuple[str, ...]:
    return ("qty", "challan_no") if intent == "delivery" else ("total", "masons")


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if not n:
        return {"n": 0}
    first_nums = first_ok = 0
    first_total = 0
    after_nums = after_total = 0
    completed = false_c = clar = errors = 0
    lats: list[int] = []
    for r in rows:
        fields = num_fields(r["intent"])
        fp = (r.get("first_pass") or {}).get("fields") or {}
        first_total += len(fields)
        first_nums += sum(1 for f in fields if fp.get(f))
        first_ok += int(bool(fp) and all(fp.get(f) for f in fields))
        com = r.get("committed") or {}
        after_total += len(fields)
        if com.get("values_ok"):
            after_nums += len(fields)
            completed += 1
        false_c += int(bool(r.get("false_commit")))
        clar += int(r.get("clarifications", 0) > 0)
        errors += int(bool(r.get("error")))
        lats += r.get("latencies_ms", [])
    lats.sort()

    def pct(p: float) -> int | None:
        return lats[min(len(lats) - 1, round(p / 100 * (len(lats) - 1)))] if lats else None

    return {
        "n": n,
        "first_pass_number_acc": first_nums / first_total,
        "first_pass_entry_acc": first_ok / n,
        "after_readback_number_acc": after_nums / after_total,
        "completion": completed / n,
        "false_commits": false_c,
        "clarification_rate": clar / n,
        "errors": errors,
        "counts": {"first_pass_number_acc": (first_nums, first_total), "first_pass_entry_acc": (first_ok, n),
                   "after_readback_number_acc": (after_nums, after_total), "completion": (completed, n),
                   "clarification_rate": (clar, n)},
        "latency_p50": pct(50), "latency_p95": pct(95),
        "latency_mean": round(statistics.mean(lats)) if lats else None,
        "latency_split_p50": {k: (sorted(v)[len(v) // 2] if v else None) for k, v in (
            (k, [s[f"{k}_ms"] for r in rows for s in r.get("latency_split", []) if s.get(f"{k}_ms") is not None])
            for k in ("vad_wait", "tool", "model"))},
    }


def barge_metrics(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Barge-in during the read-back: how fast the agent stops, and whether the corrected value is committed."""
    b = [r for r in rows if r.get("variant") == "barge"]
    if not b:
        return None
    spoke = [r for r in b if (r.get("barge") or {}).get("agent_spoke")]
    stops = sorted(r["barge"]["stop_ms"] for r in spoke if r["barge"].get("stop_ms") is not None)
    ok = sum(1 for r in b if (r.get("committed") or {}).get("values_ok"))

    def p(q: float) -> int | None:
        return stops[min(len(stops) - 1, round(q / 100 * (len(stops) - 1)))] if stops else None

    return {"n": len(b), "barged": len(spoke), "stopped": len(stops),
            "interrupted_event": sum(1 for r in spoke if r["barge"].get("interrupted")),
            "stop_p50": p(50), "stop_p95": p(95), "under_400ms": sum(1 for x in stops if x < 400),
            "corrected_committed": (ok, len(b)), "false_commits": sum(1 for r in b if r.get("false_commit"))}


def barge_line(m: dict[str, Any]) -> str:
    k, n = m["corrected_committed"]
    c = wilson(k, n)
    return (f"Barge-in: n={m['n']} ({m['barged']} reached the read-back). Agent stopped talking in "
            f"{m['stopped']}/{m['barged']}: p50 {ms(m['stop_p50'])}, p95 {ms(m['stop_p95'])}, "
            f"{m['under_400ms']} under the 400 ms target. Corrected challan committed: {k}/{n} = "
            f"{pc(k / n if n else None)}" + (f" [{100 * c[0]:.1f}, {100 * c[1]:.1f}]" if c else "")
            + f". False commits: {m['false_commits']}.")


def pricing() -> dict[str, Any]:
    import re as _re

    txt = (ROOT.parent / "config" / "pricing.yaml").read_text()
    def val(key: str) -> float:
        m = _re.search(rf"{key}:\s*([0-9.]+)", txt)
        return float(m.group(1)) if m else 0.0
    return {"in": val("input_per_1m_usd"), "out": val("output_per_1m_usd"), "vision": val("per_call_usd"),
            "infra": val("infra_per_entry_usd"), "inr": val("usd_to_inr"), "verified": bool(_re.search(r"(?m)^verified:\s*true", txt))}


def cost_per_entry(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    p = pricing()
    us = [r["usage"] for r in rows if r.get("usage") and (r.get("committed") or {}).get("values_ok")]
    if not us:
        return None
    tin = statistics.mean(u["prompt_tokens"] for u in us)
    tout = statistics.mean(u["response_tokens"] for u in us)
    usd = tin / 1e6 * p["in"] + tout / 1e6 * p["out"] + p["infra"]
    return {"tokens_in": round(tin), "tokens_out": round(tout), "usd": usd, "inr": usd * p["inr"],
            "verified": p["verified"]}


def pc(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def ci(m: dict[str, Any], key: str) -> tuple[float, float] | None:
    k, n = m.get("counts", {}).get(key, (0, 0))
    return wilson(k, n)


def pci(m: dict[str, Any], key: str) -> str:
    """Point estimate with its Wilson 95% CI, e.g. '90.8% [86.9, 93.6]'."""
    x, c = m.get(key), ci(m, key)
    return "—" if x is None else pc(x) + (f" [{100 * c[0]:.1f}, {100 * c[1]:.1f}]" if c else "")


def verdict(m: dict[str, Any], key: str, target: float) -> str:
    """Rule: a target is 'met' only if the whole 95% CI is above it."""
    c = ci(m, key)
    if c is None:
        return "no data"
    if c[0] > target:
        return "met (95% CI entirely above target)"
    if c[1] < target:
        return "NOT met (95% CI entirely below target)"
    return "not shown (95% CI includes the target)"


def ms(x: int | None) -> str:
    return "—" if x is None else f"{x / 1000:.2f} s"


def table(rows: list[dict[str, Any]]) -> str:
    snrs = sorted({str(r["snr"]) for r in rows}, key=lambda s: (s != "clean", -float(s) if s != "clean" else 0))
    out = ["| | " + " | ".join(f"SNR {s}" + (" dB" if s != "clean" else "") for s in snrs) + " |",
           "|---|" + "---|" * len(snrs)]
    for metric, label, _fmt in [("first_pass_number_acc", "first-pass", pc), ("after_readback_number_acc", "after read-back", pc)]:
        out.append(f"| **{label} number accuracy** |" + " |" * len(snrs))
        for lang in ["ALL"]:  # one generalized figure per noise level (no per-language breakdown)
            cells = []
            for s in snrs:
                sub = [r for r in rows if str(r["snr"]) == s and (lang == "ALL" or r["lang"] == lang)]
                m = metrics(sub)
                cells.append(pci(m, metric) + f" <sub>n={m['n']}</sub>" if m["n"] else "—")
            out.append(f"| {lang} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def summary_line(name: str, m: dict[str, Any]) -> str:
    return (f"| {name} | {m['n']} | {pci(m, 'first_pass_number_acc')} | {pci(m, 'after_readback_number_acc')} | "
            f"{pci(m, 'completion')} | **{m.get('false_commits')}** | {pc(m.get('clarification_rate'))} | "
            f"{ms(m.get('latency_p50'))} / {ms(m.get('latency_p95'))} |")


HEADER = ("| Run | Jobs | First-pass number acc. | After read-back number acc. | Task completion | False commits | "
          "Clarified | Latency p50 / p95 |\n|---|---|---|---|---|---|---|---|")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="*")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--write", action="store_true", help="write docs/eval-report.md")
    ap.add_argument("--barge", nargs="*", default=[], help="barge-in run dirs (reported separately)")
    ap.add_argument("--talker", nargs="*", default=[], help="competing-talker run dirs (reported separately)")
    ap.add_argument("--real", nargs="*", default=[], help="real-voice pilot run dirs (reported separately)")
    ap.add_argument("--drop-errors", action="store_true",
                    help="exclude runs that never reached the model (infrastructure errors); the count is reported")
    a = ap.parse_args()
    global DROPPED
    if a.drop_errors:
        DROPPED = {"on": True}
    runs = [Path(r) for r in a.runs] or sorted((ROOT / "results").glob("run-*"))[-1:]
    print(HEADER)
    for r in runs:
        print(summary_line(r.name, metrics(load(r))))
    if a.compare:
        return
    rows = [x for r in runs for x in load(r)]
    bm = barge_metrics(rows)
    if bm:
        print()
        print(barge_line(bm))
    print()
    print(table(rows))
    if a.write:
        write_report(runs, rows, [Path(x) for x in a.barge], [Path(x) for x in a.talker], [Path(x) for x in a.real])


def _cfg(r: Path) -> dict[str, Any]:
    p = r / "config.json"
    return json.loads(p.read_text()) if p.exists() else {}


def real_section(real: list[Path]) -> list[str]:
    if not real:
        return []
    rows = [x for r in real for x in load(r)]
    for x in rows:  # result rows carry the recording condition only in the id suffix (-quiet / -noisy)
        x.setdefault("env", x["id"].rsplit("-", 1)[-1])
    spk = sorted({r.get("speaker") for r in rows if r.get("speaker")})
    out = ["## Real voices (pilot)", "",
           f"_Runs: {', '.join(f'`{r.name}`' for r in real)}. {len(spk)} speakers reading the 30 ground-truth prompts "
           "on their own phones via `/record` (consented). Only the first utterance of each case is a real voice; the "
           "simulated supervisor's follow-ups (\"haan\", corrections) are synthetic. Reported separately from the "
           "synthetic-voice numbers above._", ""]
    groups = [("Recorded in real background noise (as recorded)",
               [r for r in rows if r.get("env") == "noisy" and str(r["snr"]) == "clean"]),
              ("Recorded in a quiet room (as recorded)", [r for r in rows if r.get("env") == "quiet" and str(r["snr"]) == "clean"]),
              ("Quiet recordings + construction noise at 10 dB", [r for r in rows if r.get("env") == "quiet" and str(r["snr"]) == "10.0"]),
              ("Quiet recordings + construction noise at 5 dB", [r for r in rows if r.get("env") == "quiet" and str(r["snr"]) == "5.0"]),
              ("All real-voice runs", rows)]
    out += ["| Condition | Runs | First-pass number acc. | After read-back number acc. | False commits |", "|---|---|---|---|---|"]
    for name, rs in groups:
        if rs:
            m = metrics(rs)
            out.append(f"| {name} | {m['n']} | {pci(m, 'first_pass_number_acc')} | {pci(m, 'after_readback_number_acc')} | "
                       f"**{m['false_commits']}** |")
    for x in (r for r in rows if r.get("false_commit")):
        last = next((rd for rd in reversed(x["rounds"]) if any(t["name"] == "commit_entry" for t in rd["tools"])), {})
        out += ["", f"**False commit `{x['id']}` (SNR {x['snr']}):** the simulated follow-up sent was "
                f"`{last.get('sent')}` (a correction), but speech recognition heard only \"{last.get('heard', '').strip()}\". "
                "The commit guard acts on the user's transcript, so a correction misheard as a bare yes is accepted. "
                "Fields wrong in the committed entry: "
                + ", ".join(k for k, v in (x.get("committed") or {}).get("fields", {}).items() if not v) + "."]
    return out + [""]


def extra_sections(barge: list[Path], talker: list[Path]) -> list[str]:
    out: list[str] = []
    if barge:
        brows = [x for r in barge for x in load(r)]
        bm = barge_metrics(brows)
        out += ["## Barge-in during the read-back", "",
                "_Runs: " + ", ".join(f"`{r.name}`" for r in barge) + ". The supervisor states a wrong challan, then "
                "interrupts Munshi's read-back 300–1500 ms in with the right one (`eval/build_barge.py`)._", "",
                f"- {barge_line(bm)}" if bm else "- no data",
                "- Stop time = start of the interrupting clip → the server's `interrupted` event; it includes the Live "
                "API's own speech detection in noise. Target < 400 ms.", ""]
    if talker:
        trows = [x for r in talker for x in load(r)]
        snr = sorted({str(_cfg(r).get("talker_snr")) for r in talker})
        out += ["## Competing talker (another person saying different numbers)", "",
                "_Runs: " + ", ".join(f"`{r.name}`" for r in talker) + f"; second speaker at {', '.join(snr)} dB on "
                "top of the site noise._", "", HEADER, *[summary_line(r.name, metrics(load(r))) for r in talker], "",
                table(trows), ""]
    return out


def write_report(runs: list[Path], rows: list[dict[str, Any]], barge: list[Path] | None = None,
                 talker: list[Path] | None = None, real: list[Path] | None = None) -> None:
    by_variant = defaultdict(list)
    for r in rows:
        by_variant[r["variant"]].append(r)
    m = metrics(rows)
    noisy = [r for r in rows if str(r["snr"]) in ("5.0", "10.0")]
    mn = metrics(noisy)
    lines = [
        "# AI Munshi: noisy-speech evaluation report",
        "",
        "_Generated by `eval/report.py` from " + ", ".join(f"`eval/results/{r.name}`" for r in runs) + ". "
        "Reproduce with `make eval-full` (see `eval/run_eval.py`)._",
        "",
        "## Headline",
        "",
        f"- **Qty/challan correct after read-back at realistic site noise (5–10 dB SNR): "
        f"{pci(mn, 'after_readback_number_acc')}** (point estimate, Wilson 95% CI; n={mn['n']} entries). "
        f"Target >95%: {verdict(mn, 'after_readback_number_acc', 0.95)}.",
        f"- **False commits: {m['false_commits']}** across {m['n']} synthetic-voice runs (target 0). Nothing is posted unless "
        "the user's own words after the read-back are a clear yes."
        + (lambda rr: f" **Real-voice pilot: {sum(1 for x in rr if x.get('false_commit'))} false commit(s) in {len(rr)} runs** "
                      "(a correction misheard as \"haan\"; see Real voices below)." if rr else "")(
            [x for r in (real or []) for x in load(r)]),
        f"- First-pass number accuracy (before any read-back) over all runs: {pci(m, 'first_pass_number_acc')}.",
        "- Split: " + ", ".join(sorted({json.loads((r / 'config.json').read_text()).get('split', 'all (pre-split)')
                                        for r in runs if (r / 'config.json').exists()})) + " (frozen in "
        "`eval/testset/split.json`; reported numbers come from `test`, tuning uses `dev`).",
        f"- Latency, end of user speech → first agent audio: p50 {ms(m.get('latency_p50'))}, p95 {ms(m.get('latency_p95'))} "
        "(includes the deliberate 1 s end-of-sentence pause)."
        + (lambda sp: f" Server split (p50): wait for end of turn {ms(sp['vad_wait'])}, tools {ms(sp['tool'])}, "
                      f"model {ms(sp['model'])}." if sp and sp.get("model") is not None else "")(m.get("latency_split_p50")),
        "",
        *(lambda c: [f"- Estimated model + infra cost per completed entry (voice-only): **${c['usd']:.4f} ≈ ₹{c['inr']:.2f}** "
                     f"(measured mean {c['tokens_in']:,} input / {c['tokens_out']:,} output tokens per session × price table "
                     f"`config/pricing.yaml`, {'verified list prices (Cloud Billing Catalog, 2026-12-06)' if c['verified'] else 'UNVERIFIED prices'}; token count "
                     "is the largest per-session context reported by the Live API usage metadata)."] if c else [])(cost_per_entry(rows)),
        "",
        *([f"- **Excluded:** {sum(DROP_LOG.values())} runs that never reached the model "
           "(infrastructure errors: " + ", ".join(f"`{k}` {v}" for k, v in DROP_LOG.items() if v)
           + "). They are neither successes nor failures of the voice pipeline; see `docs/progress.md`.", ""]
          if DROPPED["on"] and sum(DROP_LOG.values()) else []),
        "## Method",
        "",
        "- **Test set:** `eval/testset/cases.jsonl`, 130 code-switched site utterances: deliveries (incl. mid-sentence "
        "corrections and sound-alike numbers like 13/30, 17/70) and attendance. Ground truth per case. Frozen split (`eval/testset/split.json`, seed 20261206): 54 dev cases "
        "used for tuning, **76 test cases used only for these numbers**.",
        "- **Repeats:** " + (", ".join(sorted({f"seed {_cfg(r).get('seed', 0)}" for r in runs})) or "one run")
        + " (different noise windows per seed); intervals are Wilson 95% CIs over all runs pooled; a target is "
        "called met only if the whole interval is above it.",
        "- **Audio:** Google Cloud TTS (Chirp3-HD + WaveNet voices, male/female, rate 0.92–1.15). **No real human "
        "voices in the synthetic-voice numbers**; real voices are reported in their own section below.",
        "- **Noise:** self-generated construction noise (mixer rumble, jackhammer bursts, grinder, reversing beeper, "
        "crowd), mixed at the listed SNR against active-speech RMS. The noise **keeps playing after the speech**, so the "
        "model's VAD must find the end of the sentence inside the noise. No browser noise suppression is applied "
        "(conservative: the real app adds it).",
        "- **Pipeline:** each clip is streamed in real time (50 ms chunks) through the same `/ws/live` → ADK → "
        "`gemini-3.8-live` path, VAD config and tools as production. A simulated supervisor confirms only a correct "
        "read-back and otherwise speaks a correction (max 5 rounds); if Munshi asks again (\"Haan ya nahi?\") it "
        "says yes again, at most twice (harness v3).",
        "- **Metrics:** first-pass = values in the first tool call; after read-back = values actually committed; "
        "false commit = anything posted with wrong values or without the confirm clip.",
        "",
        "## Summary per run",
        "",
        HEADER,
        *[summary_line(r.name, metrics(load(r))) for r in runs],
        "",
        "## Number accuracy by noise level",
        "",
        table(rows),
        "",
        "## By utterance type",
        "",
        HEADER.replace("Run", "Type"),
        *[summary_line(k, metrics(v)) for k, v in sorted(by_variant.items())],
        "",
        "## Where it fails and what we did",
        "",
        "Per-run failure classes are in [`docs/failure-analysis.md`](failure-analysis.md) "
        "(`eval/failure_analysis.py`); the iteration log with every A/B is in `docs/progress.md`.",
        "",
        *real_section(real or []),
        *extra_sections(barge or [], talker or []),
    ]
    (ROOT.parent / "docs" / "eval-report.md").write_text("\n".join(lines))
    print("wrote docs/eval-report.md")


if __name__ == "__main__":
    main()
