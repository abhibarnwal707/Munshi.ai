"""Table-driven commit-guard cases: real-style confirmations and refusals in hi / hinglish / ta / tanglish / en.

Data: tests/data/confirmations.jsonl (kind = positive | negative | question | echo | not_echo | weak | injection).
"""

import json
from collections import Counter
from pathlib import Path

import pytest

from app.domain.rules import is_affirmative

CASES = [json.loads(x) for x in (Path(__file__).parent / "data" / "confirmations.jsonl").read_text().splitlines() if x]


def test_coverage() -> None:
    assert len(CASES) >= 150
    langs = Counter(c["lang"] for c in CASES)
    assert {"hi", "hinglish", "ta", "tanglish", "en"} <= set(langs)
    assert sum(c["expected"] for c in CASES) >= 60 and sum(not c["expected"] for c in CASES) >= 60


@pytest.mark.parametrize("case", CASES, ids=[f"{c['kind']}:{c['text']}" for c in CASES])
def test_confirmation(case: dict[str, object]) -> None:
    assert is_affirmative(str(case["text"]), echo_of=case.get("echo_of")) is case["expected"]  # type: ignore[arg-type]
