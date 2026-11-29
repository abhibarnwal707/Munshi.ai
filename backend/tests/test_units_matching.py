from decimal import Decimal

import pytest

from app.domain.matching import Entity, match, normalise_plate, same_item
from app.domain.units import UnitError, canonical_uom, describe, to_base


@pytest.mark.parametrize(("qty", "uom", "base", "cat", "out"), [
    ("1.5", "ton", "kg", "steel", "1500"),
    ("2", "brass", "cft", "sand", "200"),
    ("1", "unit", "cft", "aggregate", "100"),
    ("380", "bori", "bag", "cement", "380"),
    ("500", "kg", "bag", "cement", "10"),
    ("1", "ton", "bag", "cement", "20"),
    ("250", None, "cft", "sand", "250"),
    ("300", "cft", "brass", "sand", "3"),
    ("4500", "eent", "nos", "bricks", "4500"),
    ("2", "quintal", "kg", "steel", "200"),
])
def test_to_base(qty: str, uom: str | None, base: str, cat: str, out: str) -> None:
    assert to_base(Decimal(qty), uom, base, category=cat) == Decimal(out)


def test_unit_errors() -> None:
    with pytest.raises(UnitError):
        to_base(Decimal(1), "furlong", "kg")
    with pytest.raises(UnitError):
        to_base(Decimal(1), "kg", "cft")


def test_canonical_and_describe() -> None:
    assert canonical_uom("Bags.") == "bag"
    assert canonical_uom("मூட்டை") is None or canonical_uom("மூட்டை") == "bag"
    assert canonical_uom(None) is None
    assert describe(Decimal("1500.0"), "kg") == "1500 kg"


VENDORS = [
    Entity(1, "Ambuja Cement", ("Ambuja", "ambuja wala", "अंबुजा", "அம்புஜா")),
    Entity(2, "UltraTech Cement", ("UltraTech", "Ultra Tech", "अल्ट्राटेक", "அல்ட்ராடெக்")),
    Entity(3, "Tata Tiscon", ("Tata", "Tata steel", "टाटा", "டாடா")),
    Entity(4, "Shree Ganesh Sand Suppliers", ("Shree Ganesh", "Ganesh sand", "Ganesh wale")),
    Entity(5, "Balaji Bricks", ("Balaji", "बालाजी")),
    Entity(6, "Murugan Aggregates", ("Murugan", "முருகன்")),
]

ITEMS = [
    Entity(1, "Cement OPC 53", ("OPC 53", "OPC", "cement", "siment", "सीमेंट")),
    Entity(2, "Cement PPC", ("PPC", "PPC cement")),
    Entity(3, "TMT 12 mm", ("12 mm sariya", "12 mm", "12 mm TMT", "12 mm kambi")),
    Entity(4, "TMT 16 mm", ("16 mm sariya", "16 mm", "16 mm TMT")),
]


@pytest.mark.parametrize(("q", "expected_id"), [
    ("Ambuja", 1), ("ambuja ka", 1), ("Ambuja wala", 1), ("अंबुजा", 1), ("UltraTech", 2), ("ultra tech", 2),
    ("Tata se", 3), ("Shree Ganesh wale", 4), ("Balaji Bricks se", 5), ("Murugan Aggregates-la irundhu", 6),
    ("அம்புஜா", 1),
])
def test_vendor_match(q: str, expected_id: int) -> None:
    m = match(q, VENDORS)
    assert m.matched and m.best is not None and m.best.id == expected_id, m


def test_unknown_vendor() -> None:
    m = match("Sharma Traders", VENDORS)
    assert m.best is None and not m.matched and len(m.candidates) > 0


def test_empty_query() -> None:
    m = match("", VENDORS)
    assert m.best is None and m.candidates == ()


def test_ambiguous_item() -> None:
    m = match("cement", [Entity(1, "Cement OPC 53", ("cement",)), Entity(2, "Cement PPC", ("cement",))])
    assert m.ambiguous and not m.matched


def test_same_item() -> None:
    assert same_item("12 mm sariya", "TMT 12 mm", ITEMS) is True
    assert same_item("12 mm sariya", "16 mm TMT", ITEMS) is False
    assert same_item("xyz", "TMT 12 mm", ITEMS) is None


@pytest.mark.parametrize(("a", "b"), [("MH 12 AB 4321", "mh12-ab-4321"), ("TN 09 BX 1O0I", "TN09BX1001"),
                                      (None, "")])
def test_plates(a: str | None, b: str) -> None:
    assert normalise_plate(a) == normalise_plate(b)
