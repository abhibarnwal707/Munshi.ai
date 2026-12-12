"""Parser gaps found in the final-round review: each used to produce a confident WRONG number (a false re-ask)."""

from decimal import Decimal

import pytest

from app.domain.numbers import final_digits, quantity_with_confidence

CHALLAN = [
    # self-correction of the challan number itself (demo beat 1)
    ("challan 4471 nahi nahi 4417", "4417"),
    ("challan 4471, sorry 4417", "4417"),
    ("challan 4471 illa 4417", "4417"),
    ("challan 4471 no wait 4417", "4417"),
    ("चालान 4471 नहीं 4417", "4417"),
    ("சலான் 4471 இல்ல 4417", "4417"),
    ("challan number 4417 nahi 4471", "4471"),
    ("challan 4471, sorry, challan number 4417", "4417"),
    ("challan chaar chaar saat ek nahi nahi chaar chaar ek saat", "4417"),
    ("Ambuja ka truck, 400 bag nahi nahi 380 bag, challan 4417", "4417"),
    # repeated digits
    ("challan double four one seven", "4417"),
    ("challan number triple seven two", "7772"),
    ("challan 4417", "4417"),
    # a correction of the QUANTITY after the challan must not become the challan
    ("challan 4471 nahi, 380 bag hai", "4471"),
]


@pytest.mark.parametrize(("text", "digits"), CHALLAN)
def test_challan_corrections(text: str, digits: str) -> None:
    assert final_digits(text) == digits


QTY = [
    ("saade 3 ton", "3.5", True), ("sava 2 ton", "2.25", True), ("paune 4 ton", "3.75", True),
    ("saadhe teen sau bag", "350", True), ("sadhe teen sau bag", "350", True),
    ("3 sau 80 bag", "380", True), ("5 hazaar eent", "5000", True), ("2 hazaar 500 eent", "2500", True),
    ("one twenty bag", "120", True), ("two fifty bags", "250", True),
    ("aayirathu irunooru kg", "1200", True), ("rendaayiram kg", "2000", True),
    ("rendaayirathu anjooru kg", "2500", True),
    ("teen sau assi bag", "380", True), ("380 bag challan 4417", "380", True),
]


@pytest.mark.parametrize(("text", "value", "confident"), QTY)
def test_quantity_gaps(text: str, value: str, confident: bool) -> None:
    assert quantity_with_confidence(text) == (Decimal(value), confident)


@pytest.mark.parametrize("text", ["2 ton 500 kg sariya", "do ton paanch sau kilo"])
def test_mixed_units_never_confident(text: str) -> None:
    q, confident = quantity_with_confidence(text)
    assert q == Decimal(2500) and not confident


@pytest.mark.parametrize("text,digits,qty,confident", [
    ("UltraTech lorry vandhuchu, challan 6620. 205 bag… illa illa, 250 bag.", "6620", 250, True),
    ("அல்ட்ராடெக் லாரி வந்துச்சு, செல்லன் 6620. 205 பேக்... இல்ல இல்ல, 250 பேக்.", "6620", 250, True),
    ("Ruko. 10 bag phate hue hain, 370 hi lenge.", None, 370, False),
    ("Ambuja ka truck aaya hai, challan 4417. 400 bag… nahi nahi, 380 bag utre.", "4417", 380, True),
])
def test_demo_script_lines(text: str, digits: str | None, qty: int, confident: bool) -> None:
    from decimal import Decimal

    from app.domain.numbers import final_digits, quantity_with_confidence
    if digits:
        assert final_digits(text) == digits
    q, c = quantity_with_confidence(text)
    if confident:
        assert (q, c) == (Decimal(qty), True)
    else:
        assert c is False  # unsure: never a re-ask
