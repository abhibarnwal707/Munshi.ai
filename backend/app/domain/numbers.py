"""Hindi / Tamil / English number-word parser.

Used as an independent cross-check on the Live model's tool arguments: the model
returns digits, we re-derive numbers from the raw input transcript, and any
disagreement becomes a LOW_CONFIDENCE_FIELD (see rules.py).

Handles:
- Romanised Hindi (Hinglish), Devanagari, romanised Tamil (Tanglish), Tamil script, English.
- Compound numbers ("teen sau assi" -> 380, "munnooru enbadhu" -> 380, "irubathi moonu" -> 23).
- Fractions used on site ("dedh" 1.5, "dhai" 2.5, "saade teen" 3.5, "sava do" 2.25).
- Digit-by-digit sequences for challan numbers ("chaar chaar saat ek" -> "4471", "4 4 7 1").
- Self-corrections: the LAST stated value after a correction marker wins ("400 ... nahi nahi, 380").
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

# --------------------------------------------------------------------------- tables

# Hindi 1..99, romanised. Variants separated by "/".
_HI_ROMAN_1_99 = [
    "ek/ik", "do/doh", "teen/tin", "chaar/char", "paanch/panch", "chhah/chhe/che/chah/chheh", "saat/sat",
    "aath/ath", "nau", "das/dus", "gyarah/gyara/gyaarah", "barah/bara/baarah", "terah/tera",
    "chaudah/chauda/choudah", "pandrah/pandra/pundrah", "solah/sola", "satrah/satra/sattrah",
    "atharah/athara/attharah", "unnis/unees/unnees", "bees/bis", "ikkis/ikkees", "baais/bais/baees",
    "teis/teyis/teish", "chaubis/chaubees/chobis", "pachchis/pachees/pachis/pacchis", "chhabbis/chabbis",
    "sattais/sattaees/sattayis", "atthais/athais/atthaees", "untees/untis", "tees/tis",
    "iktees/iktis", "battees/battis", "taintees/tentis/taintis", "chautees/chontis/chautis",
    "paintees/paintis/pentis", "chhattees/chhattis/chattis", "saintees/saintis/sentis",
    "adtees/artis/adtis/artees", "untaalis/untalis", "chaalis/chalis", "iktaalis/iktalis",
    "bayaalis/byalis/bayalis", "taintaalis/tentalis", "chavaalis/chawalis/chauvalis",
    "paintaalis/pentalis", "chhiyaalis/chhiyalis", "saintaalis/sentalis", "adtaalis/artalis",
    "unchaas/unchas", "pachaas/pachas", "ikyaavan/ikyavan", "baavan/bavan", "tirpan/tirepan",
    "chauvan/chauwan/chouvan", "pachpan", "chhappan/chappan", "sattaavan/sattavan",
    "atthaavan/athavan", "unsath/unsaath", "saath60/saath/sath", "iksath", "baasath/basath",
    "tirsath/tresath", "chausath/chausath", "painsath/pensath", "chhiyaasath/chhiyasath",
    "sadsath/sarsath", "adsath/arsath", "unhattar", "sattar/sattur", "ikhattar", "bahattar",
    "tihattar", "chauhattar", "pachhattar/pachattar", "chhihattar", "satattar/sathattar",
    "athattar", "unaasi/unasi", "assi/asi", "ikyaasi/ikyasi", "bayaasi/bayasi", "tiraasi/tirasi",
    "chauraasi/chaurasi", "pachaasi/pachasi", "chhiyaasi/chhiyasi", "sattaasi/sattasi",
    "athaasi/athasi", "navaasi/navasi", "nabbe/nabbey", "ikyaanve/ikyanve", "baanve/banve",
    "tiraanve/tiranve", "chauraanve/chauranve", "pachaanve/pachanve", "chhiyaanve/chhiyanve",
    "sattaanve/sattanve", "atthaanve/athanve", "ninyaanve/ninyanve",
]

_HI_DEVA_1_99 = ["एक", "दो", "तीन", "चार", "पांच", "छह", "सात", "आठ", "नौ", "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस", "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस", "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस", "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास", "पचास", "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ", "साठ", "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर", "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उन्यासी", "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अट्ठासी", "नवासी", "नब्बे", "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे"]

_EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60,
            "seventy": 70, "eighty": 80, "ninety": 90}

# Tamil (romanised + script). Composite tens use the "-thi/-ththu" combining form, which we
# map to the same value and let the additive combiner join them ("irubathi" + "moonu" = 23).
_TA_WORDS: dict[str, int] = {}


def _ta(value: int, *forms: str) -> None:
    for f in forms:
        _TA_WORDS[f] = value


_ta(0, "poojyam", "pujyam", "சைபர்", "பூஜ்யம்", "பூஜ்ஜியம்")
_ta(1, "onnu", "ondru", "onru", "oru", "ஒன்று", "ஒண்ணு", "ஒன்னு", "ஒரு")
_ta(2, "rendu", "irandu", "randu", "இரண்டு", "ரெண்டு")
_ta(3, "moonu", "munu", "moondru", "moonru", "மூன்று", "மூணு")
_ta(4, "naalu", "nalu", "naangu", "nangu", "நான்கு", "நாலு")
_ta(5, "anju", "ainthu", "aindhu", "ஐந்து", "அஞ்சு")
_ta(6, "aaru", "aru", "ஆறு")
_ta(7, "ezhu", "elu", "yezhu", "ஏழு")
_ta(8, "ettu", "yettu", "எட்டு")
_ta(9, "onbadhu", "onbathu", "ombadhu", "ஒன்பது")
_ta(10, "pathu", "padhu", "paththu", "பத்து")
_ta(11, "padhinonnu", "pathinonnu", "padhinondru", "பதினொன்று", "பதினொண்ணு")
_ta(12, "panirendu", "pannirandu", "panniranndu", "பன்னிரண்டு", "பன்னெண்டு")
_ta(13, "padhimoonu", "pathimoonu", "padhimoondru", "pathimunu", "பதிமூன்று", "பதிமூணு")
_ta(14, "padhinaalu", "pathinaalu", "padhinaangu", "பதினான்கு", "பதினாலு")
_ta(15, "padhinanju", "pathinanju", "padhinainthu", "பதினைந்து", "பதினஞ்சு")
_ta(16, "padhinaaru", "pathinaaru", "பதினாறு")
_ta(17, "padhinezhu", "pathinezhu", "பதினேழு")
_ta(18, "padhinettu", "pathinettu", "பதினெட்டு")
_ta(19, "pathonbadhu", "patthonbadhu", "paththonbadhu", "பத்தொன்பது")
_ta(20, "irubadhu", "irubathu", "irupathu", "irubathi", "irupathi", "இருபது", "இருபத்தி", "இருபத்து")
_ta(30, "muppadhu", "muppathu", "muppathi", "முப்பது", "முப்பத்தி", "முப்பத்து")
_ta(40, "naarpadhu", "narpathu", "naarpathu", "naarpathi", "நாற்பது", "நாற்பத்தி", "நாற்பத்து")
_ta(50, "aimbadhu", "aimbathu", "aimbathi", "ஐம்பது", "ஐம்பத்தி", "ஐம்பத்து")
_ta(60, "arubadhu", "arubathu", "arubathi", "அறுபது", "அறுபத்தி", "அறுபத்து")
_ta(70, "ezhubadhu", "ezhubathu", "ezhubathi", "எழுபது", "எழுபத்தி", "எழுபத்து")
_ta(80, "enbadhu", "enbathu", "enbathi", "எண்பது", "எண்பத்தி", "எண்பத்து")
_ta(90, "thonnooru", "thonnuru", "thonnootri", "தொண்ணூறு", "தொண்ணூற்று")
_ta(100, "nooru", "nuru", "nootri", "நூறு", "நூற்று")
_ta(200, "irunooru", "irunuru", "irunootri", "irunootru", "இருநூறு", "இருநூற்று")
_ta(300, "munnooru", "munnuru", "munnootri", "munnootru", "முந்நூறு", "முன்னூறு", "முந்நூற்று", "முன்னூற்று")
_ta(400, "naanooru", "nanuru", "naanootri", "naanootru", "நானூறு", "நானூற்று")
_ta(500, "anjooru", "anjnooru", "ainooru", "ainnuru", "ainootri", "ainootru", "ஐந்நூறு", "ஐநூறு", "ஐந்நூற்று", "ஐநூற்று")
_ta(600, "arunooru", "arunuru", "arunootri", "அறுநூறு", "அறுநூற்று")
_ta(700, "ezhunooru", "ezhunuru", "ezhunootri", "எழுநூறு", "எழுநூற்று")
_ta(800, "ennooru", "ennuru", "ennootri", "எண்ணூறு", "எண்ணூற்று")
_ta(900, "thollaayiram", "tholayiram", "தொள்ளாயிரம்")
# Compound thousands are single words in Tamil ("rendaayiram" = 2000); "-thu/-ttu" forms combine ("...aayirathu anjooru").
for _v, _forms in {2000: ("rendaayiram", "irandaayiram", "rendaayirathu", "ரெண்டாயிரம்", "இரண்டாயிரம்", "ரெண்டாயிரத்து", "இரண்டாயிரத்து"),
                   3000: ("moovaayiram", "moovaayirathu", "மூவாயிரம்", "மூவாயிரத்து"),
                   4000: ("naalaayiram", "naalaayirathu", "நாலாயிரம்", "நான்காயிரம்", "நாலாயிரத்து"),
                   5000: ("anjaayiram", "ainthaayiram", "anjaayirathu", "ஐந்தாயிரம்", "அஞ்சாயிரம்", "ஐந்தாயிரத்து"),
                   6000: ("aaraayiram", "ஆறாயிரம்"), 7000: ("ezhaayiram", "ஏழாயிரம்"), 8000: ("ettaayiram", "எட்டாயிரம்"),
                   10000: ("pathaayiram", "பத்தாயிரம்")}.items():
    _ta(_v, *_forms)

# Scale words.
_HUNDRED = {"sau", "hundred", "hundreds", "सौ", "हंड्रेड"}
_THOUSAND = {"hazaar", "hazar", "hajar", "thousand", "थाउज़ेंड", "थाउजेंड", "हज़ार", "हजार", "aayiram", "ayiram", "ஆயிரம்",
             "aayirathu", "ayirathu", "aayiraththu", "ஆயிரத்து"}
_LAKH = {"lakh", "lac", "लाख", "latcham", "லட்சம்"}

# Fraction prefixes / words.
_FRACTION_WORDS = {"dedh": Decimal("1.5"), "derh": Decimal("1.5"), "डेढ़": Decimal("1.5"), "डेढ": Decimal("1.5"),
                   "dhai": Decimal("2.5"), "dhaai": Decimal("2.5"), "adhai": Decimal("2.5"), "ढाई": Decimal("2.5"),
                   "half": Decimal("0.5"), "aadha": Decimal("0.5"), "adha": Decimal("0.5"), "आधा": Decimal("0.5"),
                   "arai": Decimal("0.5"), "அரை": Decimal("0.5")}
_FRACTION_PREFIX = {"saade": Decimal("0.5"), "sade": Decimal("0.5"), "saadhe": Decimal("0.5"), "sadhe": Decimal("0.5"),
                    "saadey": Decimal("0.5"), "sadey": Decimal("0.5"), "saadhey": Decimal("0.5"), "साढ़े": Decimal("0.5"), "साढे": Decimal("0.5"),
                    "sava": Decimal("0.25"), "sawa": Decimal("0.25"), "savaa": Decimal("0.25"), "सवा": Decimal("0.25"),
                    "paune": Decimal("-0.25"), "pone": Decimal("-0.25"), "पौने": Decimal("-0.25")}

# "challan double four one seven" -> 4417
_REPEAT = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3, "டபுள்": 2, "ட்ரிபிள்": 3}

# Correction / retraction markers (single tokens, compared lower-cased). A number followed by one of these
# (skipping only unit words and punctuation) is treated as retracted: "400 bag... nahi nahi, 380".
CORRECTION_TOKENS = {
    "nahi", "nahin", "nai", "galat", "sorry", "no", "wait", "actually", "ruko", "matlab", "mean",
    "illa", "illai", "ille", "thappu", "iru", "not",
    "नहीं", "नही", "गलत", "रुको", "मतलब", "இல்ல", "இல்லை", "தப்பு",
}

# Unit / count words: a quantity followed by one of these is "unit-tagged" and preferred as THE quantity.
UNIT_TOKENS = {
    "bag", "bags", "bori", "boriyan", "bora", "katta", "kattay", "mootai", "moottai", "moota", "बैग", "बोरी", "மூட்டை",
    "ton", "tons", "tonne", "tonnes", "tan", "टन", "டன்", "quintal", "kg", "kgs", "kilo", "kilos", "किलो", "கிலோ",
    "cft", "brass", "unit", "units", "trip", "nos", "no", "pieces", "piece", "pcs", "eent", "eenten", "ईंट", "ईंटें",
    "workers", "worker", "mazdoor", "majdoor", "log", "aadmi", "mistri", "mason", "masons", "helper", "helpers",
    "per", "peru", "pers", "பேர்", "मजदूर", "लोग", "rupaye", "rupees", "rupee", "rs", "रुपये", "ரூபாய்",
    "feet", "ft", "litre", "litres", "सीएफटी", "ब्रास", "सीमेंट",
    "சிஎஃப்டி", "சிஎப்டி", "சி.எஃப்.டி", "சென்டி", "யூனிட்", "மூட்டைகள்", "bags.", "cft.", "brass.",
}

_TON = {"ton", "tons", "tonne", "tonnes", "tan", "टन", "டன்"}
_KG = {"kg", "kgs", "kilo", "kilos", "किलो", "கிலோ"}

# Words that introduce a challan / document number: numbers after them are codes, not quantities.
CHALLAN_KEYS = {"challan", "chalan", "chalaan", "chaalan", "challen", "invoice", "bill", "dc", "चालान", "चलान",
                "சலான்", "சல்லு", "சலான", "சல்லான்", "சலன்", "செல்லன்", "செல்லான்", "செலான்", "செல்லன", "சேலான்",
                "chellan", "chelan", "challanu", "chalanu"}
_NUMBER_WORDS = {"number", "no", "num", "nambar", "numbar", "नंबर", "नम्बर", "நம்பர்", "எண்", "is", "hai", "है"}

def _norm_roman(word: str) -> str:
    """Collapse common romanisation variance: aa->a, ee->i, oo->u, doubled consonants, trailing h."""
    w = word.lower()
    w = w.replace("aa", "a").replace("ee", "i").replace("oo", "u")
    w = re.sub(r"(.)\1+", r"\1", w)
    w = w.replace("w", "v").replace("z", "j")
    if len(w) > 3 and w.endswith("h") and not w.endswith("th") and not w.endswith("dh"):
        w = w[:-1]
    return w


def _norm_deva(word: str) -> str:
    w = unicodedata.normalize("NFC", word)
    w = w.replace("़", "")  # nukta
    w = w.replace("ँ", "ं")  # chandrabindu -> anusvara
    return w


def _build_table() -> dict[str, int]:
    table: dict[str, int] = {}

    def add(key: str, value: int) -> None:
        existing = table.get(key)
        if existing is not None and existing != value:
            # Ambiguous after normalisation: keep the first (more common) mapping, never silently overwrite.
            return
        table[key] = value

    for i, forms in enumerate(_HI_ROMAN_1_99, start=1):
        for f in forms.split("/"):
            f = re.sub(r"\d+$", "", f)  # strip disambiguation suffixes used in the source list
            if f:
                add(_norm_roman(f), i)
    for i, w in enumerate(_HI_DEVA_1_99, start=1):
        add(_norm_deva(w), i)
    for i, w in enumerate(_EN_UNITS):
        add(_norm_roman(w), i)
    for w in ("oh", "shunya", "shoonya", "sunya"):
        add(_norm_roman(w), 0)
    add("शून्य", 0)
    for w, v in _EN_TENS.items():
        add(_norm_roman(w), v)
    for w, v in _TA_WORDS.items():
        add(_norm_deva(w) if not w.isascii() else _norm_roman(w), v)
    # English number words as Hindi ASR writes them ("टू मिस्त्री" = two masons; eval failure hin-055).
    # "वन" (one) is left out on purpose: it also means "forest".
    for w, v in {"टू": 2, "थ्री": 3, "फोर": 4, "फ़ोर": 4, "फाइव": 5, "फ़ाइव": 5, "सिक्स": 6, "सेवन": 7, "एट": 8,
                 "नाइन": 9, "टेन": 10, "ट्वेंटी": 20, "थर्टी": 30, "फोर्टी": 40, "फिफ्टी": 50}.items():
        add(_norm_deva(w), v)
    return table


_TABLE = _build_table()
_HUNDRED_N = {_norm_roman(w) if w.isascii() else _norm_deva(w) for w in _HUNDRED}
_THOUSAND_N = {_norm_roman(w) if w.isascii() else _norm_deva(w) for w in _THOUSAND}
_LAKH_N = {_norm_roman(w) if w.isascii() else _norm_deva(w) for w in _LAKH}
_FRAC_N = {(_norm_roman(k) if k.isascii() else _norm_deva(k)): v for k, v in _FRACTION_WORDS.items()}
_EN_TENS_N = {_norm_roman(w) for w in _EN_TENS}
_EN_UNITS_N = {_norm_roman(w) for w in _EN_UNITS[1:10]}
_FRAC_PREFIX_N = {(_norm_roman(k) if k.isascii() else _norm_deva(k)): v for k, v in _FRACTION_PREFIX.items()}

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+(?:[ऀ-ॿ஀-௿]*)|[,.\-]", re.UNICODE)


# --------------------------------------------------------------------------- data types

Kind = Literal["quantity", "digits"]


@dataclass(frozen=True)
class NumberMention:
    value: Decimal
    kind: Kind
    text: str  # digits for kind=="digits" (keeps leading zeros), else str(value)
    start: int  # token index in the transcript, for ordering
    end: int  # token index just after the mention

    @property
    def as_int(self) -> int | None:
        return int(self.value) if self.value == self.value.to_integral_value() else None


# --------------------------------------------------------------------------- tokenizer


def _tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).replace("\u0964", ".").replace("\u0965", ".")
    # thousand separators: "7,500" -> "7500", Indian grouping "1,00,000" -> "100000"
    text = re.sub(r"(?<!\d)(\d{1,3})((?:,\d{2})*,\d{3})(?!\d)", lambda m: m.group(1) + m.group(2).replace(",", ""), text)
    # split "380bag" -> "380 bag", keep Indic combining marks attached
    return [t for t in _TOKEN_RE.findall(text)]


def _lookup(token: str) -> tuple[str, Decimal | None]:
    """Classify a token: ("num", v) | ("hundred"|"thousand"|"lakh", None) | ("frac", v) | ("fprefix", v) | ("", None)."""
    if re.fullmatch(r"\d+(?:\.\d+)?", token):
        return "arabic", Decimal(token)
    key = _norm_roman(token) if token.isascii() else _norm_deva(token)
    if key in _HUNDRED_N:
        return "hundred", None
    if key in _THOUSAND_N:
        return "thousand", None
    if key in _LAKH_N:
        return "lakh", None
    if key in _FRAC_PREFIX_N:
        return "fprefix", _FRAC_PREFIX_N[key]
    if key in _FRAC_N:
        return "frac", _FRAC_N[key]
    if key in _TABLE:
        return "num", Decimal(_TABLE[key])
    return "", None


def _place(n: Decimal) -> int:
    """Smallest power of ten that divides n (n>0, integral), e.g. 300->100, 20->10, 380->10, 4->1."""
    if n <= 0 or n != n.to_integral_value():
        return 1
    v, p = int(n), 1
    while v % 10 == 0:
        v //= 10
        p *= 10
    return p


# --------------------------------------------------------------------------- parser


def extract_numbers(text: str) -> list[NumberMention]:
    """Return every number mentioned in the transcript, in order.

    Consecutive single digits (spoken or written) become one ``digits`` mention
    ("chaar chaar saat ek" / "4 4 7 1" -> "4471"). Everything else becomes a ``quantity``.
    """
    toks = _tokens(text)
    out: list[NumberMention] = []
    i = 0
    n = len(toks)
    while i < n:
        kind, val = _lookup(toks[i])
        if not kind:
            i += 1
            continue

        # ---- digit-by-digit sequence: >=2 consecutive single-digit tokens with no scale word after
        if kind in ("num", "arabic") and val is not None and 0 <= val <= 9 and len(toks[i]) <= 12:
            j, digits = i, []
            while j < n:
                k2, v2 = _lookup(toks[j])
                if k2 in ("num", "arabic") and v2 is not None and 0 <= v2 <= 9 and v2 == v2.to_integral_value() \
                        and not (k2 == "arabic" and len(toks[j]) > 1):
                    digits.append(str(int(v2)))
                    j += 1
                elif toks[j].lower() in ("-",) and digits:
                    j += 1
                else:
                    break
            nxt = _lookup(toks[j])[0] if j < n else ""
            if len(digits) >= 2 and nxt not in ("hundred", "thousand", "lakh"):
                out.append(NumberMention(Decimal("".join(digits)), "digits", "".join(digits), i, j))
                i = j
                continue

        # ---- Arabic numerals: "380", "4471", "1.5" ("3 sau 80" / "2 hazaar 500" go through the word branch below)
        nxt_kind = _lookup(toks[i + 1])[0] if i + 1 < n else ""
        if kind == "arabic" and val is not None and not (
                nxt_kind in ("hundred", "thousand", "lakh") and val == val.to_integral_value() and val < 1000):
            j = i + 1
            total = val
            k2 = _lookup(toks[j])[0] if j < n else ""
            if k2 == "hundred":
                total, j = total * 100, j + 1
            elif k2 == "thousand":
                total, j = total * 1000, j + 1
            elif k2 == "lakh":
                total, j = total * 100000, j + 1
            token = toks[i]
            is_code = len(token) >= 3 and token.isdigit() and token.startswith("0")
            out.append(NumberMention(total, "digits" if is_code else "quantity", token if is_code else str(total), i, j))
            i = j
            continue

        # ---- word numbers with scales / fractions / additive composition
        start = i
        total = Decimal(0)
        current = Decimal(0)
        frac_bonus = Decimal(0)
        consumed = False
        while i < n:
            k, v = _lookup(toks[i])
            if k == "fprefix" and v is not None and not consumed:
                frac_bonus = v
                i += 1
                continue
            if k == "frac" and v is not None and current == 0 and total == 0:
                current = v
                consumed = True
                i += 1
                # "dedh sau" -> 150, "dedh hazaar" -> 1500
                continue
            if k == "arabic" and v is not None and (v != v.to_integral_value() or len(toks[i]) > 4):
                break  # "4471" after a number word is a separate mention, not an addend
            if k in ("num", "arabic") and v is not None:
                # English colloquial hundreds: "one twenty" = 120, "two fifty" = 250
                if (k == "num" and toks[i].isascii() and 1 <= current <= 9 and total == 0 and consumed
                        and _norm_roman(toks[i]) in _EN_TENS_N and toks[i - 1].isascii()
                        and _norm_roman(toks[i - 1]) in _EN_UNITS_N):
                    current = current * 100 + v
                    i += 1
                    continue
                if current == 0 or (current == current.to_integral_value() and v < _place(current)
                                    and _place(current) >= 10):
                    current += v
                    consumed = True
                    i += 1
                    continue
                break
            if k == "hundred" and consumed:
                current = (current + frac_bonus) * 100
                frac_bonus = Decimal(0)
                i += 1
                continue
            if k == "hundred" and not consumed:  # "sau" alone = 100; "sava sau" = 125, "paune sau" = 75
                current, frac_bonus, consumed = (Decimal(1) + frac_bonus) * 100, Decimal(0), True
                i += 1
                continue
            if k == "thousand":
                total += ((current + frac_bonus) if consumed else Decimal(1) + frac_bonus) * 1000
                current, frac_bonus, consumed = Decimal(0), Decimal(0), True
                i += 1
                continue
            if k == "lakh":
                total += ((current + frac_bonus) if consumed else Decimal(1) + frac_bonus) * 100000
                current, frac_bonus, consumed = Decimal(0), Decimal(0), True
                i += 1
                continue
            break
        if consumed:
            value = total + current + frac_bonus
            value = value.normalize() if value != value.to_integral_value() else value.quantize(Decimal(1))
            out.append(NumberMention(value, "quantity", str(value), start, i))
        elif i == start:
            i += 1
    return out


_PUNCT = {",", ".", "-"}


def _is_marker(toks: list[str], j: int) -> bool:
    t = toks[j].lower()
    if t not in CORRECTION_TOKENS:
        return False
    # "challan no. 4471" / "no 4471": "no" used as "number", not as negation
    return not (t == "no" and j + 1 < len(toks) and (toks[j + 1] == "." or _lookup(toks[j + 1])[0]))


def _retracted(toks: list[str], end: int) -> bool:
    """Is the number ending at token `end` immediately retracted ("400 bag ... nahi")?"""
    j = end
    while j < len(toks) and (toks[j] in _PUNCT or toks[j].lower() in UNIT_TOKENS) and toks[j].lower() != "no":
        j += 1
    return j < len(toks) and _is_marker(toks, j)


def _unit_tagged(toks: list[str], end: int) -> bool:
    return end < len(toks) and toks[end].lower() in UNIT_TOKENS and toks[end].lower() != "no"


def _final(text: str, kind: Kind) -> list[NumberMention]:
    toks = _tokens(text)
    mentions = [m for m in extract_numbers(text) if m.kind == kind]
    kept = [m for m in mentions if not _retracted(toks, m.end)]
    return kept or mentions[-1:]


def _read_digits(toks: list[str], k: int) -> tuple[str, int]:
    """Read a spoken/written digit string starting at token k: arabic numbers of any length, digit words and
    "double/triple <digit>" are joined ("889 paanch" -> "8895", "double four one seven" -> "4417"). Returns (digits, end)."""
    digits = ""
    while k < len(toks):
        kind, val = _lookup(toks[k])
        rep = _REPEAT.get(toks[k].lower())
        if rep and k + 1 < len(toks):
            k2, v2 = _lookup(toks[k + 1])
            if (k2 == "arabic" and len(toks[k + 1]) == 1) or (k2 == "num" and v2 is not None and 0 <= v2 <= 9):
                digits += str(int(v2)) * rep  # type: ignore[arg-type]
                k += 2
                continue
            break
        if kind == "arabic" and toks[k].isdigit():
            digits += toks[k]
        elif kind == "num" and val is not None and 0 <= val <= 9:
            digits += str(int(val))
        elif toks[k] in ("-",) and digits:
            pass
        else:
            break
        k += 1
    return digits, k


def _challan_sequences(toks: list[str]) -> list[tuple[str, int, int]]:
    """Digit strings spoken after a challan keyword ("challan 889 paanch" -> "8895", "चालान चार चार सात एक" -> "4471").
    A sequence that is retracted ("challan 4471 nahi nahi 4417") is followed by its replacement, which is read as a
    challan number too even though no keyword precedes it. Returns (digits, start, end)."""
    out = []
    j = 0
    while j < len(toks):
        if toks[j].lower() in CHALLAN_KEYS:
            k = j + 1
            while k < len(toks) and (toks[k].lower() in _NUMBER_WORDS or toks[k] in _PUNCT):
                k += 1
            start = k
            digits, k = _read_digits(toks, k)
            if len(digits) >= 2:
                out.append((digits, start, k))
                # replacement after a correction marker: "4471 nahi nahi, 4417" / "4471 sorry, challan 4417"
                while _retracted(toks, k):
                    m = k
                    while m < len(toks) and (toks[m] in _PUNCT or _is_marker(toks, m) or toks[m].lower() in UNIT_TOKENS
                                             or toks[m].lower() in _NUMBER_WORDS or toks[m].lower() in CHALLAN_KEYS):
                        m += 1
                    rd, rk = _read_digits(toks, m)
                    if len(rd) < 3 or _unit_tagged(toks, rk):  # "4471 nahi, 380 bag" corrects a quantity
                        break
                    out.append((rd, m, rk))
                    k = rk
            j = k
        else:
            j += 1
    return out


_APPROX = re.compile(
    r"\b(aas\s*paas|aaspaas|lagbhag|lag\s*bhag|karib|kareeb|qareeb|takreeban|taqriban|andaazan|andazan|"
    r"around|approx\w*|about|roughly|nearly|sumaar|sumar|kitta\s*thatta|kittathatta|ish)\b"
    r"|आस\s*पास|लगभग|करीब|क़रीब|तकरीबन|अंदाज़न|सुमार்|சுமார்|கிட்டத்தட்ட", re.IGNORECASE)


def is_approximate(text: str | None) -> bool:
    """'chaar sau ke aas paas', 'lagbhag 400', 'sumaar 250': an estimate, never a number to post."""
    return bool(text and _APPROX.search(text))


def mentions_multiple_entries(text: str) -> bool:
    """Does one utterance report several deliveries ("Ambuja 380 bag challan 4417 aur UltraTech 250 bag challan 6620")?
    Then a per-call transcript cross-check is meaningless (it would compare one entry with the other's numbers)."""
    toks = _tokens(text)
    if len(_challan_sequences(toks)) > 1:
        return True
    if any(_is_marker(toks, j) for j in range(len(toks))):
        return False  # "400 bag... nahi, 380 bag" is one entry with a correction
    tagged = [m for m in extract_numbers(text) if m.kind == "quantity" and _unit_tagged(toks, m.end)]
    return len(tagged) > 1


def quantity_with_confidence(text: str) -> tuple[Decimal | None, bool]:
    """The quantity the speaker finally meant, plus whether the parse is CONFIDENT (unit-tagged or stated right after
    a correction). Numbers spoken after a challan keyword are never quantities."""
    toks = _tokens(text)
    spans = [(s0, e0) for _, s0, e0 in _challan_sequences(toks)]
    size_words = {"mm", "एमएम", "मिमी", "மிமீ", "மில்லிமீட்டர்", "millimeter", "inch", "inches"}
    mentions = [m for m in extract_numbers(text) if m.kind == "quantity"
                and not any(s0 <= m.start < e0 for s0, e0 in spans)
                and not (m.end < len(toks) and toks[m.end].lower() in size_words)]  # "12 mm" is a bar size
    if not mentions:
        return None, False
    markers = [j for j in range(len(toks)) if _is_marker(toks, j)]
    if markers:
        after = [m for m in mentions if m.start > markers[-1]]
        if after:  # "5000 eent aayi hai... nahi, 4500" -> the value after the last correction wins
            tagged_after = [m for m in after if _unit_tagged(toks, m.end)]
            pick = (tagged_after or after)[0]
            # "ruko, 10 bag phate hain, 370 hi lenge": two numbers after the marker and the pick isn't the last -> unsure
            return pick.value, len(after) == 1 or pick is after[-1]
    kept = [m for m in mentions if not _retracted(toks, m.end)] or mentions[-1:]
    tagged = [m for m in kept if _unit_tagged(toks, m.end)]
    # "2 ton 500 kg": one weight in two units. Return it in kg but NOT confident: the tool may pass 2.5 (ton) or
    # 2500 (kg), and an unsure parse must never trigger a re-ask.
    for a, b in zip(tagged, tagged[1:], strict=False):
        if toks[a.end].lower() in _TON and toks[b.end].lower() in _KG and b.start <= a.end + 2:
            return a.value * 1000 + b.value, False
    chosen = (tagged or kept)[-1]
    # "10 bag phate hue hain, 370 hi lenge": the unit-tagged number is not the last one said, so the parse is unsure
    # (the tool's value stands; an unsure parse never triggers a re-ask).
    return chosen.value, bool(tagged) and chosen is kept[-1]


def final_quantity(text: str) -> Decimal | None:
    """The quantity the speaker finally meant (see quantity_with_confidence)."""
    return quantity_with_confidence(text)[0]


def final_digits(text: str) -> str | None:
    """The digit sequence (challan number) the speaker finally meant."""
    toks = _tokens(text)
    seqs = _challan_sequences(toks)
    spans = [(s0, e0) for _, s0, e0 in seqs]
    loose = [(m.text, m.start, m.end) for m in extract_numbers(text) if m.kind == "digits"
             and not any(s0 <= m.start < e0 for s0, e0 in spans)]
    allseq = sorted(seqs + loose, key=lambda t: t[1])
    if allseq:
        kept = [sq for sq in allseq if not _retracted(toks, sq[2])] or allseq[-1:]
        return kept[-1][0]
    longq = [m for m in extract_numbers(text) if m.kind == "quantity" and m.as_int is not None and m.as_int >= 100
             and not _unit_tagged(toks, m.end) and not _retracted(toks, m.end)]
    return str(longq[-1].as_int) if longq else None


# --------------------------------------------------------------------------- read-back helpers

_DIGIT_WORDS = {
    "hi": ["shoonya", "ek", "do", "teen", "chaar", "paanch", "chhah", "saat", "aath", "nau"],
    "en": ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"],
    "ta": ["poojyam", "onnu", "rendu", "moonu", "naalu", "anju", "aaru", "ezhu", "ettu", "onbadhu"],
}


def digits_readback(digits: str, lang: str = "hi") -> str:
    """'4417' -> 'chaar chaar ek saat' (hi) / 'naalu naalu onnu ezhu' (ta) / 'four four one seven' (en)."""
    words = _DIGIT_WORDS.get(lang[:2], _DIGIT_WORDS["en"])
    return " ".join(words[int(d)] for d in digits if d.isdigit())


def digits_spaced(digits: str) -> str:
    return " ".join(d for d in digits if d.isdigit())


# Pairs that get confused in noise (teen/ty in English, tees/terah, sattar/satrah, Tamil muppadhu/padhimoonu ...).
CONFUSABLE_PAIRS: dict[int, set[int]] = {}
for a, b in [(13, 30), (14, 40), (15, 50), (16, 60), (17, 70), (18, 80), (19, 90), (25, 55), (25, 50), (35, 45)]:
    CONFUSABLE_PAIRS.setdefault(a, set()).add(b)
    CONFUSABLE_PAIRS.setdefault(b, set()).add(a)


def confusable_partners(value: Decimal | int) -> set[int]:
    """Values that sound like `value` in noise, including the same confusion in the hundreds (130 vs 300 is not one,
    but 13x vs 30x is: e.g. 130 <-> 300 no; we only consider value and value*10^k families)."""
    v = int(value)
    out: set[int] = set()
    scale = 1
    while v and v % 10 == 0 and v not in CONFUSABLE_PAIRS:
        v //= 10
        scale *= 10
    for p in CONFUSABLE_PAIRS.get(v, set()):
        out.add(p * scale)
    return out
