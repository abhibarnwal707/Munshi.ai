"""Fail CI when the docs drift from what the repo measures (NEXT_PHASE Phase 6).

Checks:
1. README's "Backend tests | **N passing**" equals the number pytest collects.
2. Every accuracy figure with a confidence interval in README ("91.7% [87.2, 94.7]") appears verbatim in
   docs/eval-report.md or docs/progress.md, which are generated from or logged against real eval runs.
3. Every eval run id mentioned in README (run-YYYYMMDD-HHMMSS-...) exists under eval/results/.
Run: cd backend && uv run python scripts/check_docs.py
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def collected() -> int:
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT / "backend",
                         capture_output=True, text=True).stdout
    m = re.search(r"(\d+) tests? collected", out)
    if not m:
        raise SystemExit("could not count tests:\n" + out[-500:])
    return int(m.group(1))


def main() -> int:
    readme = (ROOT / "README.md").read_text()
    evidence = (ROOT / "docs" / "eval-report.md").read_text() + (ROOT / "docs" / "progress.md").read_text()
    errors = []
    m = re.search(r"Backend tests \| \*\*(\d+) passing\*\*", readme)
    n = collected()
    if not m:
        errors.append("README has no 'Backend tests | **N passing**' row")
    elif int(m.group(1)) != n:
        errors.append(f"README says {m.group(1)} backend tests, pytest collects {n}")
    for fig in sorted(set(re.findall(r"\d+(?:\.\d+)?% \[\d+(?:\.\d+)?, \d+(?:\.\d+)?\]", readme))):
        if fig not in evidence:
            errors.append(f"README figure {fig!r} is not in docs/eval-report.md or docs/progress.md")
    for run in sorted(set(re.findall(r"run-\d{8}-\d{6}[\w-]*", readme))):
        if not (ROOT / "eval" / "results" / run).exists():
            errors.append(f"README cites {run}, which is not in eval/results/")
    for e in errors:
        print("DOCS MISMATCH:", e)
    print(f"checked: tests={n}, README figures with CI, run ids" if not errors else f"{len(errors)} mismatch(es)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
