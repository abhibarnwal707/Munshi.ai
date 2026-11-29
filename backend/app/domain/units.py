"""Indian site units and conversion to an item's base unit of measure (plan F2).

Supervisors say "2 brass reti", "dedh ton sariya", "1 unit M-sand"; POs are kept in cft / kg / bag / nos.
"""

from __future__ import annotations

from decimal import Decimal

CANONICAL_UOMS = ("bag", "kg", "ton", "quintal", "cft", "brass", "unit", "nos")

_ALIASES: dict[str, str] = {}
for canon, words in {
    "bag": ["bag", "bags", "bori", "boriyan", "bora", "katta", "kattay", "mootai", "moottai", "moota", "बैग", "बोरी",
            "மூட்டை", "sack", "sacks"],
    "kg": ["kg", "kgs", "kilo", "kilos", "kilogram", "kilograms", "किलो", "கிலோ"],
    "ton": ["ton", "tons", "tonne", "tonnes", "tan", "t", "mt", "टन", "டன்"],
    "quintal": ["quintal", "quintals", "kwintal", "क्विंटल"],
    "cft": ["cft", "cu ft", "cubic feet", "cubic foot", "ft3", "ghan feet"],
    "brass": ["brass", "bras", "ब्रास"],
    "unit": ["unit", "units", "யூனிட்"],
    "nos": ["nos", "no", "number", "numbers", "pcs", "pieces", "piece", "eent", "eenten", "ईंट", "ईंटें", "kal", "கல்"],
}.items():
    for w in words:
        _ALIASES[w] = canon

# factor to convert 1 <from> into <to>
_FACTORS: dict[tuple[str, str], Decimal] = {
    ("ton", "kg"): Decimal(1000),
    ("quintal", "kg"): Decimal(100),
    ("brass", "cft"): Decimal(100),  # 1 brass = 100 cft (Maharashtra/North usage)
    ("unit", "cft"): Decimal(100),  # 1 unit = 100 cft (Tamil Nadu usage for sand/aggregate)
}

CEMENT_BAG_KG = Decimal(50)


class UnitError(ValueError):
    pass


def canonical_uom(word: str | None) -> str | None:
    if not word:
        return None
    w = word.strip().lower().rstrip(".")
    return _ALIASES.get(w, w if w in CANONICAL_UOMS else None)


def to_base(qty: Decimal, uom: str | None, base_uom: str, *, category: str = "") -> Decimal:
    """Convert `qty uom` into the item's `base_uom`. `uom=None` means already in base units."""
    src = canonical_uom(uom) if uom else base_uom
    if src is None:
        raise UnitError(f"unknown unit '{uom}'")
    if src == base_uom:
        return qty
    if (src, base_uom) in _FACTORS:
        return qty * _FACTORS[(src, base_uom)]
    if (base_uom, src) in _FACTORS:
        return qty / _FACTORS[(base_uom, src)]
    if category == "cement":
        if src == "kg" and base_uom == "bag":
            return qty / CEMENT_BAG_KG
        if src == "ton" and base_uom == "bag":
            return qty * 1000 / CEMENT_BAG_KG
    raise UnitError(f"cannot convert {src} to {base_uom}")


def describe(qty: Decimal, uom: str) -> str:
    q = qty.normalize()
    q_str = f"{q:f}"
    return f"{q_str} {uom}"
