"""Colloquial Hindi quantities (NEXT_PHASE 2.3) and approximate quantities that must be re-asked, never posted."""

from decimal import Decimal

import pytest

from app.domain.numbers import is_approximate, quantity_with_confidence

CASES = [
    ("dhai sau bag", 250), ("ढाई सौ बोरी", 250), ("dedh sau", 150), ("डेढ़ सौ", 150), ("sava sau", 125),
    ("सवा सौ", 125), ("paune sau", 75), ("paune do sau", 175), ("पौने दो सौ", 175), ("saade teen sau", 350),
    ("साढ़े तीन सौ", 350), ("sava hazaar", 1250), ("dhai hazaar", 2500), ("do hazaar", 2000),
    ("do sau assi bag", 280), ("दो सौ अस्सी", 280), ("teen sau assi", 380), ("saade chaar sau", 450),
]


@pytest.mark.parametrize(("text", "value"), CASES)
def test_colloquial(text: str, value: int) -> None:
    assert quantity_with_confidence(text)[0] == Decimal(value)


@pytest.mark.parametrize("text", ["chaar sau ke aas paas", "lagbhag 380 bag", "करीब 400 बोरी", "लगभग चार सौ",
                                  "sumaar 250 bag", "about 300 bags", "around 120 bags", "takreeban do sau"])
def test_approximate(text: str) -> None:
    assert is_approximate(text)


@pytest.mark.parametrize("text", ["380 bag", "kuch nahi, 380 bag", "paas mein rakh do 200 bag", "teen sau assi"])
def test_not_approximate(text: str) -> None:
    assert not is_approximate(text)


async def test_approximate_quantity_clarifies(client) -> None:  # type: ignore[no-untyped-def]
    from app.db import base
    from app.domain import ledger

    async with base.session_factory()() as db:
        site = await ledger.get_site(db, "PNQ-B")
        r = await ledger.match_delivery(db, site_id=site.id, session_id="s", created_by="R", vendor="Ultratech",
                                        challan_no="9501", item="cement ppc", qty=400, uom="bag",
                                        transcript="Ultratech ka truck, chaar sau bag ke aas paas, challan 9501")
    assert r["next_action"] == "CLARIFY"
    assert any(e.get("data", {}).get("reason") == "approximate" for e in r["exceptions"])


@pytest.mark.parametrize(("text", "values"), [("टू मिस्त्री", [2]), ("आज 19 लोग, टू मिस्त्री", [19, 2]),
                                              ("फाइव हंड्रेड बैग", [500]), ("सेवन मेसन", [7])])
def test_english_numbers_in_devanagari(text: str, values: list[int]) -> None:
    from app.domain.numbers import extract_numbers

    assert [int(m.value) for m in extract_numbers(text)] == values
