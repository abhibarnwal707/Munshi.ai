from decimal import Decimal

import pytest

from app.domain.numbers import (
    confusable_partners,
    digits_readback,
    digits_spaced,
    extract_numbers,
    final_digits,
    final_quantity,
)

# (transcript, expected final quantity, expected final digits)
CASES = [
    # Hinglish with mid-sentence correction (demo beat 1)
    ("Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, 380 bag. Challan 4471.", 380, "4471"),
    ("Ruko ruko, challan 4 4 1 7 hai, 4 4 7 1 nahi.", None, "4417"),
    ("16 mm sariya, 2 ton, Tata se, challan 3 0 4 2… sorry, 3 0 2 4.", 2, "3024"),
    ("Balaji Bricks se 5000 eent aayi hai… nahi, 4500. Challan 1 2 9 9.", 4500, "1299"),
    ("Tata ka sariya aaya hai, 12 mm, dedh ton. Challan 3 0 1 7.", Decimal("1.5"), "3017"),
    ("Shree Ganesh wale ne reti bheji, 2 brass. Challan 8 8 0 5.", 2, "8805"),
    # Hindi words / Devanagari
    ("teen sau assi bag", 380, None),
    ("do sau pachaas bag", 250, None),
    ("saade teen sau", 350, None),
    ("dedh hazaar kilo", 1500, None),
    ("chaar chaar saat ek", None, "4471"),
    ("अंबुजा का ट्रक आया है, तीन सौ अस्सी बैग सीमेंट, चालान चार चार सात एक।", 380, "4471"),
    ("Pachpan bag cement, 55, Ambuja, challan 4 6 0 3.", 55, "4603"),
    ("Sattar bag cement aaya, 70, Ambuja, challan 4 5 2 2.", 70, "4522"),
    ("380 bag bhej do", 380, None),
    ("challan no. 4471, 380 bag", 380, "4471"),
    # Tamil / Tanglish
    ("munnooru enbadhu", 380, None),
    ("UltraTech cement 250 bag… illa illa, 240 bag. Challan 6 6 2 0.", 240, "6620"),
    ("அல்ட்ராடெக் சிமெண்ட் இருநூற்று நாற்பது மூட்டை வந்திருக்கு, சலான் ஆறு ஆறு இரண்டு பூஜ்யம்.", 240, "6620"),
    ("Cement padhimoonu bag, 13, UltraTech, challan 6 7 1 9.", 13, "6719"),
    ("Konjam iru, challan 5 5 3 2, 5 5 2 3 illa.", None, "5532"),
    ("இன்னிக்கு இருபத்தி மூணு பேர் வந்தாங்க", 23, None),
    ("Tata kambi 12 mm, oru ton, challan 3 0 5 5.", 1, "3055"),
    # English
    ("Fifty bags… no, fifteen, one five, Ambuja, challan 4 6 2 0.", 15, "4620"),
    ("Thirty bags, three zero, UltraTech PPC, challan 6 6 9 0.", 30, "6690"),
    ("Two brass of river sand from Shree Ganesh, challan 8 8 0 5… wait, 8 8 5 0.", 2, "8850"),
    ("two thousand five hundred", 2500, "2500"),
    ("four oh seven one", None, "4071"),
]


@pytest.mark.parametrize(("text", "qty", "digits"), CASES)
def test_final_numbers(text: str, qty: int | Decimal | None, digits: str | None) -> None:
    got_q = final_quantity(text)
    if qty is None:
        pass  # quantity not asserted for challan-only utterances
    else:
        assert got_q == Decimal(qty), text
    if digits is not None:
        assert final_digits(text) == digits, text


def test_extract_kinds() -> None:
    ms = extract_numbers("380 bag, challan 4 4 7 1")
    assert [(m.kind, m.text) for m in ms] == [("quantity", "380"), ("digits", "4471")]


def test_leading_zero_code_is_digits() -> None:
    ms = extract_numbers("challan 0458")
    assert ms[0].kind == "digits" and ms[0].text == "0458"


def test_scales() -> None:
    assert final_quantity("ek lakh") == Decimal(100000)
    assert final_quantity("hazaar") == Decimal(1000)
    assert final_quantity("sau bag") == Decimal(100)
    assert final_quantity("das hazaar paanch sau") == Decimal(10500)


def test_no_numbers() -> None:
    assert final_quantity("haan theek hai") is None
    assert final_digits("haan theek hai") is None


@pytest.mark.parametrize(("digits", "lang", "out"), [
    ("4417", "hi", "chaar chaar ek saat"),
    ("4417", "ta", "naalu naalu onnu ezhu"),
    ("4417", "en", "four four one seven"),
    ("0458", "hi-IN", "shoonya chaar paanch aath"),
])
def test_readback(digits: str, lang: str, out: str) -> None:
    assert digits_readback(digits, lang) == out


def test_digits_spaced() -> None:
    assert digits_spaced("4417") == "4 4 1 7"


@pytest.mark.parametrize(("v", "partners"), [(13, {30}), (30, {13}), (70, {17}), (130, {300}), (300, {130}),
                                            (380, set()), (25, {55, 50})])
def test_confusable(v: int, partners: set[int]) -> None:
    assert confusable_partners(v) == partners


@pytest.mark.parametrize(("text", "qty", "confident", "digits"), [
    ("முருகன் லாரி வந்துருச்சு 400 சிஎஃப்டி ஜல்லி சலான் நம்பர் 9060", 400, True, "9060"),
    ("Ambuja Cement aaya hai 385 bags cement challan number 889.", 385, True, "889"),
    ("Nahi. Challan 889 paanch hai.", None, False, "8895"),
    ("का ट्रक आया है 390 बैग सीमेंट चालान नंबर 6234।", 390, True, "6234"),
    ("challan 4 4 7 1, 380", 380, False, "4471"),
    ("challan 4471 nahi, challan 4417", None, False, "4417"),
])
def test_challan_aware(text: str, qty: int | None, confident: bool, digits: str) -> None:
    from app.domain.numbers import quantity_with_confidence
    q, conf = quantity_with_confidence(text)
    assert (q == Decimal(qty) if qty is not None else q is None), (text, q)
    assert conf is confident, text
    assert final_digits(text) == digits, text


def test_thousand_separators() -> None:
    assert final_quantity("बालाजी का ट्रक आया है 7,500 ईंट, चालान नंबर 9045") == Decimal(7500)
    assert final_quantity("1,00,000 rupaye") == Decimal(100000)
    assert final_digits("बालाजी का ट्रक आया है 7,500 ईंट, चालान नंबर 9045") == "9045"


@pytest.mark.parametrize(("text", "multi"), [
    ("Ambuja ka 380 bag cement, challan 4 4 1 7, aur UltraTech ka 250 bag PPC, challan 6 6 2 0.", True),
    ("Ambuja 380 bag aur UltraTech 250 bag", True),
    ("Ambuja ka truck aaya, 400 bag… nahi nahi, 380 bag. Challan 4417", False),
    ("Tata 3 ton 12 mm", False),
])
def test_multiple_entries(text: str, multi: bool) -> None:
    from app.domain.numbers import mentions_multiple_entries
    assert mentions_multiple_entries(text) is multi
