"""The README may only quote accuracy figures that docs/eval-report.md (generated from eval/results/) contains."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_figures_come_from_the_eval_report() -> None:
    readme = (ROOT / "README.md").read_text()
    evidence = (ROOT / "docs" / "eval-report.md").read_text()
    figures = set(re.findall(r"\d+(?:\.\d+)?% \[\d+(?:\.\d+)?, \d+(?:\.\d+)?\]", readme))
    assert figures, "README quotes no figures with a confidence interval"
    assert not [f for f in figures if f not in evidence]


def test_cited_runs_exist() -> None:
    readme = (ROOT / "README.md").read_text()
    assert all((ROOT / "eval" / "results" / r).exists() for r in set(re.findall(r"run-\d{8}-\d{6}[\w-]*", readme)))
