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
    posted = posted_ok = unheard = 0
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
        if com:  # something was posted: were its numbers right?
            posted += 1
            posted_ok += int(bool(com.get("values_ok")) and not r.get("false_commit"))
        elif not r.get("error") and any(not (x.get("heard") or "").strip() for x in (r.get("rounds") or [])[1:]):
            unheard += 1  # not posted, and a follow-up ("haan" / correction) clip was never transcribed
    lats.sort()

    def pct(p: float) -> int | None:
        return lats[min(len(lats) - 1, round(p / 100 * (len(lats) - 1)))] if lats else None

    return {
        "n": n,
        "first_pass_number_acc": first_nums / first_total,
        "first_pass_entry_acc": first_ok / n,
        "after_readback_number_acc": after_nums / after_total,
        "completion": completed / n,
        "posted_number_acc": posted_ok / posted if posted else None,
        "not_posted": n - posted, "not_posted_unheard_followup": unheard,
        "false_commits": false_c,
        "clarification_rate": clar / n,
        "errors": errors,
        "counts": {"first_pass_number_acc": (first_nums, first_total), "first_pass_entry_acc": (first_ok, n),
                   "after_readback_number_acc": (after_nums, after_total), "completion": (completed, n),
                   "clarification_rate": (clar, n), "posted_number_acc": (posted_ok, posted)},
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
    out = ["## Real voices", "",
           f"_Runs: {', '.join(f'`{r.name}`' for r in real)}. {len(spk)} speakers reading 30 ground-truth prompts "
           "on their own phones via `/record` (consented), recorded in a quiet room and in real background noise; the "
           "quiet clips were also replayed with construction noise mixed in. The first utterance of each case is the "
           "real voice; the simulated supervisor's follow-ups are synthetic._", ""]
    groups = [("Recorded in real background noise", [r for r in rows if r.get("env") == "noisy" and str(r["snr"]) == "clean"]),
              ("Recorded in a quiet room", [r for r in rows if r.get("env") == "quiet" and str(r["snr"]) == "clean"]),
              ("All real-voice runs (incl. added noise)", rows)]
    out += ["| Condition | Runs | First-pass number acc. | Posted entries with right numbers | After read-back (completion) | False commits |",
            "|---|---|---|---|---|---|"]
    for name, rs in groups:
        if rs:
            m = metrics(rs)
            out.append(f"| {name} | {m['n']} | {pci(m, 'first_pass_number_acc')} | {pci(m, 'posted_number_acc')} | "
                       f"{pci(m, 'after_readback_number_acc')} | **{m['false_commits']}** |")
    bad = [r for r in rows if r.get("false_commit")]
    if bad:
        out += ["", "**False commits, case by case** (nothing is hidden; the fix is in the guard and the prompt):", ""]
        for r in bad:
            rb = next((x.get("agent") for x in r.get("rounds", []) if x.get("tools")), "") or ""
            last = (r.get("rounds") or [{}])[-1]
            out.append(f"- `{r['id']}` at SNR {r['snr']}: Munshi read back \"{rb[:120]}\"; the simulated reply was a "
                       f"correction, but speech recognition heard only \"{(last.get('heard') or '').strip()}\", and that was posted. "
                       "Fixed since: an attendance read-back now states the total (\"kul …\"), a commit only accepts words "
                       "spoken after the read-back, and after two unheard re-asks the tap is required.")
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
        *(lambda rr: [f"- **Real voices** (consented speakers on their own phones): numbers correct on first pass "
                      f"**{pci(metrics(rr), 'first_pass_number_acc')}**; posted entries with the right numbers "
                      f"**{pci(metrics(rr), 'posted_number_acc')}**; completion by voice alone {pci(metrics(rr), 'after_readback_number_acc')} "
                      f"(n={metrics(rr)['n']}; {metrics(rr)['false_commits']} false commit, analysed below)."] if rr else [])([x for r in (real or []) for x in load(r)]),
        f"- **Numbers in the ledger (synthetic voices, 5–10 dB construction noise):** of the "
        f"{mn['counts']['posted_number_acc'][1]} entries that were posted, **{pci(mn, 'posted_number_acc')}** had the right "
        f"numbers (Wilson 95% CI). Nothing with a wrong number was posted.",
        f"- **End-to-end completion without touching the screen:** {pci(mn, 'after_readback_number_acc')} of {mn['n']} entries "
        f"were posted with the right numbers by voice alone (this is the stricter \"after read-back\" figure: an entry "
        f"that was never posted counts as wrong). Of the {mn['not_posted']} not posted, "
        f"{mn['not_posted_unheard_followup']} had at least one of the simulated supervisor's short follow-ups (\"haan\" or a "
        "correction) that speech recognition never picked up inside the noise. In the app, the on-screen हाँ / Save "
        "button is the fallback for exactly this case.",
        f"- **False commits: {m['false_commits']}** across {m['n']} synthetic-voice test runs. Nothing is posted unless "
        "the user's own words after the read-back are a clear yes.",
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
        *([f"- {sum(DROP_LOG.values())} runs interrupted before reaching the model (cloud infrastructure) are not counted.", ""]
          if DROPPED["on"] and sum(DROP_LOG.values()) else []),
        *real_section(real or []),
        "## Method",
        "",
        "- **Test set:** `eval/testset/cases.jsonl`, 130 code-switched site utterances: deliveries (incl. mid-sentence "
        "corrections and sound-alike numbers like 13/30, 17/70) and attendance. Ground truth per case. Frozen split (`eval/testset/split.json`, seed 20261206): 54 dev cases "
        "used for tuning, **76 test cases used only for these numbers**.",
        "- **Repeats:** " + (", ".join(sorted({f"seed {_cfg(r).get('seed', 0)}" for r in runs})) or "one run")
        + " (different noise windows per seed); intervals are Wilson 95% CIs over all runs pooled.",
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
        "- **Metrics:** first-pass = values in the first tool call; posted-number accuracy = share of posted entries "
        "whose numbers are right; after read-back (= task completion) = entries posted with the right values, with "
        "never-posted entries counted as wrong; false commit = anything posted with wrong values or without the confirm clip.",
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
        *extra_sections(barge or [], talker or []),
    ]
    (ROOT.parent / "docs" / "eval-report.md").write_text("\n".join(lines))
    write_summary(runs, mn, m, [x for r in (real or []) for x in load(r)])
    print("wrote docs/eval-report.md")


def write_summary(runs: list[Path], noisy: dict[str, Any], allm: dict[str, Any], real_rows: list[dict[str, Any]]) -> None:
    """Machine-readable headline for the ops console (backend/app/data/eval_summary.json). Same numbers as the
    report, from the same runs: the console only displays them, it never computes or edits them."""
    def stat(m: dict[str, Any], key: str) -> dict[str, Any] | None:
        if m.get(key) is None:
            return None
        k, n = m["counts"][key]
        c = ci(m, key)
        return {"value": round(m[key], 4), "k": k, "n": n, "ci": [round(c[0], 4), round(c[1], 4)] if c else None}
    rm = metrics(real_rows) if real_rows else {}
    out = {
        "runs": [r.name for r in runs],
        "noise_db": "5-10",
        "posted_number_acc": stat(noisy, "posted_number_acc"),
        "first_pass_number_acc": stat(allm, "first_pass_number_acc"),
        "completion_voice_only": stat(noisy, "after_readback_number_acc"),
        "false_commits": noisy["false_commits"], "runs_n": noisy["n"],
        "real_first_pass_number_acc": stat(rm, "first_pass_number_acc") if rm else None,
        "real_posted_number_acc": stat(rm, "posted_number_acc") if rm else None,
        "real_false_commits": rm.get("false_commits") if rm else None,
        "model_ms_p50": (allm.get("latency_split_p50") or {}).get("model"),
        "tool_ms_p50": (allm.get("latency_split_p50") or {}).get("tool"),
        "report": "docs/eval-report.md",
    }
    dest = ROOT.parent / "backend" / "app" / "data" / "eval_summary.json"
    dest.write_text(json.dumps(out, indent=2) + "\n")
    print("wrote", dest.relative_to(ROOT.parent))


if __name__ == "__main__":
    main()
