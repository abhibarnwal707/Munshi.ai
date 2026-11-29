"""Is a user turn about site work? Server-side guard against using Munshi as a general chatbot (and burning credits).

The prompt makes Munshi refuse off-topic questions politely; this classifier counts them independently of the model,
so after OFF_TOPIC_LIMIT consecutive off-topic turns the session is ended. Deliberately lenient: anything that
mentions site vocabulary, a known vendor/item/worker, a number, or is a short reply (haan / nahi / ruko) is on-topic.
"""

from __future__ import annotations

import re

from app.domain.numbers import extract_numbers

_SITE_WORDS = {
    # deliveries / material
    "truck", "lorry", "gaadi", "challan", "chalan", "bill", "invoice", "po", "order", "delivery", "maal", "material",
    "bag", "bags", "bori", "katta", "ton", "kilo", "kg", "cft", "brass", "unit", "eent", "brick", "bricks", "cement",
    "siment", "opc", "ppc", "sariya", "steel", "tmt", "kambi", "reti", "sand", "manal", "msand", "jalli", "gitti",
    "aggregate", "short", "kam", "zyada", "rate", "vendor", "supplier", "grn", "entry", "photo", "aaya", "aayi",
    "aaye", "vandhuchu", "vandhirukku", "vandhaanga", "stock", "bacha", "inventory",
    # labour / cash
    "attendance", "hazri", "mazdoor", "mistri", "mason", "helper", "worker", "workers", "labour", "leave", "chhutti",
    "absent", "present", "per", "peru", "kharcha", "cash", "petty", "rupaye", "rupees", "chai", "saapadu", "expense",
    # control / workflow
    "haan", "han", "nahi", "nahin", "theek", "karo", "ruko", "undo", "cancel", "confirm", "save", "post", "approve",
    "approval", "pm", "manager", "seri", "podu", "illa", "venaam", "aamaa", "yes", "no", "ok", "okay", "wait",
    "summary", "thanks", "dhanyavaad", "nandri", "shukriya",
    # Devanagari / Tamil script
    "ट्रक", "चालान", "बैग", "सीमेंट", "सरिया", "रेत", "रेती", "ईंट", "मजदूर", "मिस्त्री", "हाँ", "हां", "नहीं", "ठीक",
    "करो", "रुको", "आया", "हाजिरी", "छुट्टी", "खर्चा", "स्टॉक", "लாரி", "லாரி", "சலான்", "மூட்டை", "சிமெண்ட்",
    "ஜல்லி", "மணல்", "பேர்", "லீவு", "சரி", "இல்ல", "வந்திருக்கு", "வந்தாங்க",
}
OFF_TOPIC_LIMIT = 3


def is_on_topic(text: str, names: set[str] | None = None) -> bool:
    t = text.lower()
    words = re.findall(r"[\wऀ-ॿ஀-௿]+", t)
    if len(words) <= 3:
        return True  # short replies: "haan", "ruko", "380", "seri podu"
    if any(w in _SITE_WORDS for w in words):
        return True
    if names and any(n in t for n in names):
        return True
    # numbers with units or challan-like digit runs are site talk; a bare arithmetic question is not
    nums = [m for m in extract_numbers(text) if m.kind == "digits" or re.search(r"\d", text)]
    return bool(nums and not re.search(r"\b(plus|minus|times|divided|multiply|guna|jod|\+|\*|/)\b|[+*/=]", t))
