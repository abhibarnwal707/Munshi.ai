"""Build eval/testset/cases.jsonl: spoken delivery / attendance utterances with ground truth.

Languages: hi (Devanagari), hinglish (Latin/mixed), ta (Tamil script), tanglish (Latin/mixed), en.
Variants: plain, mid-sentence correction ("400 ... nahi nahi, 380"), confusable numbers (13/30, 17/70 ...).
Each case also carries the follow-up utterances the simulated supervisor may need: confirm ("haan, karo"),
qty correction, challan correction. Deterministic (seeded). Usage: python eval/build_testset.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path

OUT = Path(__file__).parent / "testset" / "cases.jsonl"
R = random.Random(2026)

DIGITS = {
    "hi": ["शून्य", "एक", "दो", "तीन", "चार", "पांच", "छह", "सात", "आठ", "नौ"],
    "ta": ["பூஜ்யம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"],
}

# vendor key -> site, display names per script, item, base uom, (spoken unit options), qty sampler
PUNE = {
    "ambuja": dict(vendor="Ambuja Cement", item="Cement OPC 53", uom="bag", hi="अंबुजा", lat="Ambuja", item_hi="सीमेंट",
                   item_lat="cement", unit_hi="बैग", unit_lat="bag", qty=lambda: R.choice([380, 390, 400, 350, 360, 395, 370, 385])),
    "ultratech": dict(vendor="UltraTech Cement", item="Cement PPC", uom="bag", hi="अल्ट्राटेक", lat="UltraTech",
                      item_hi="पीपीसी सीमेंट", item_lat="PPC cement", unit_hi="बैग", unit_lat="bag",
                      qty=lambda: R.choice([250, 240, 200, 230, 245, 225, 180])),
    "tata": dict(vendor="Tata Tiscon", item="TMT 12 mm", uom="kg", hi="टाटा", lat="Tata", item_hi="बारह एमएम सरिया",
                 item_lat="12 mm sariya", unit_hi="टन", unit_lat="ton", conv=1000,
                 qty=lambda: R.choice([1, 2, 3, 1.5, 2.5, 4])),
    "ganesh": dict(vendor="Shree Ganesh Sand Suppliers", item="River sand", uom="cft", hi="श्री गणेश", lat="Shree Ganesh",
                   item_hi="रेती", item_lat="reti", unit_hi="ब्रास", unit_lat="brass", conv=100,
                   qty=lambda: R.choice([2, 3, 5, 4, 6])),
    "balaji": dict(vendor="Balaji Bricks", item="Red bricks", uom="nos", hi="बालाजी", lat="Balaji", item_hi="ईंट",
                   item_lat="eent", unit_hi="", unit_lat="", qty=lambda: R.choice([4000, 4500, 5000, 6000, 7500, 3000])),
}
CHENNAI = {
    "murugan": dict(vendor="Murugan Aggregates", item="20 mm aggregate", uom="cft", ta="முருகன்", lat="Murugan",
                    item_ta="ஜல்லி", item_lat="20 mm jalli", unit_ta="CFT", unit_lat="cft",
                    qty=lambda: R.choice([300, 250, 280, 320, 200, 400])),
    "ultratech": dict(vendor="UltraTech Cement", item="Cement PPC", uom="bag", ta="அல்ட்ராடெக்", lat="UltraTech",
                      item_ta="சிமெண்ட்", item_lat="cement", unit_ta="மூட்டை", unit_lat="bag",
                      qty=lambda: R.choice([240, 230, 220, 250, 200])),
}
CONFUSABLE = [13, 30, 14, 40, 15, 50, 16, 60, 17, 70, 18, 80, 19, 90]
TAMIL_ROSTER = ["Murugan", "Kannan", "Selvi", "Lakshmi", "Ravi", "Anbu", "Muthu", "Velu", "Ponni", "Arjun", "Karthik"]
TAMIL_ROSTER_TA = {"Murugan": "முருகன்", "Kannan": "கண்ணன்", "Selvi": "செல்வி", "Lakshmi": "லட்சுமி", "Ravi": "ரவி",
                   "Anbu": "அன்பு", "Muthu": "முத்து", "Velu": "வேலு", "Ponni": "பொன்னி", "Arjun": "அர்ஜுன்",
                   "Karthik": "கார்த்திக்"}
HINDI_ROSTER = ["Ramesh", "Sunil", "Suresh", "Mahesh", "Raju", "Vijay", "Prakash", "Sunita", "Ganesh", "Pooja"]
used_challans: set[str] = {"6601", "4302", "4355", "4410", "2988", "8790", "5490", "1250", "6580", "3001"}


def challan() -> str:
    while True:
        c = str(R.randint(1000, 9899))
        if c not in used_challans and len(set(c)) > 1:
            used_challans.add(c)
            return c


def spaced(c: str, lang: str = "") -> str:
    if lang in DIGITS:
        return " ".join(DIGITS[lang][int(d)] for d in c)
    return " ".join(c)


def fmt(q: float) -> str:
    return f"{q:g}"


def wrong_of(q: float) -> float:
    if isinstance(q, float) and not q.is_integer():
        return q + 1
    if q >= 1000:
        return q + 500
    if q >= 100:
        return q + R.choice([10, 20, 50])
    return q + R.choice([1, 2])


def delivery(lang: str, v: dict, variant: str, site: str) -> dict:
    q = v["qty"]() if variant != "confusable" else R.choice(CONFUSABLE)
    if variant == "confusable" and v["uom"] != "bag":  # sound-alike counts only make sense for bags
        v = PUNE["ambuja"]
    conv = v.get("conv", 1)
    c = challan()
    w = wrong_of(q)
    if lang == "hi":
        unit = v["unit_hi"]
        qty_s = f"{fmt(q)} {unit}".strip()
        body = (f"{v['hi']} से {fmt(w)} {unit}... नहीं नहीं, {qty_s} {v['item_hi']} आया है" if variant == "correction"
                else f"{v['hi']} का ट्रक आया है, {qty_s} {v['item_hi']}")
        text = f"{body}, चालान नंबर {spaced(c, 'hi')}।"
        confirm, fix_qty, fix_ch = "हाँ, कर दो।", f"नहीं, {qty_s} है।", f"नहीं, चालान {spaced(c, 'hi')} है।"
    elif lang == "hinglish":
        unit = v["unit_lat"]
        qty_s = f"{fmt(q)} {unit}".strip()
        body = (f"{v['lat']} se {fmt(w)} {unit}... nahi nahi, {qty_s} {v['item_lat']} aaya hai" if variant == "correction"
                else f"{v['lat']} ka truck aaya hai, {qty_s} {v['item_lat']}")
        text = f"{body}, challan number {spaced(c)}."
        confirm, fix_qty, fix_ch = "Haan, karo.", f"Nahi, {qty_s} hai.", f"Nahi, challan {spaced(c)} hai."
    elif lang == "ta":
        unit = v["unit_ta"]
        qty_s = f"{fmt(q)} {unit}".strip()
        body = (f"{v['ta']} கிட்ட இருந்து {fmt(w)} {unit}... இல்ல இல்ல, {qty_s} {v['item_ta']} வந்திருக்கு" if variant == "correction"
                else f"{v['ta']} லாரி வந்திருக்கு, {qty_s} {v['item_ta']}")
        text = f"{body}, சலான் நம்பர் {spaced(c, 'ta')}."
        confirm, fix_qty, fix_ch = "சரி, போடுங்க.", f"இல்ல, {qty_s}.", f"இல்ல, சலான் {spaced(c, 'ta')}."
    elif lang == "tanglish":
        unit = v["unit_lat"]
        qty_s = f"{fmt(q)} {unit}".strip()
        body = (f"{v['lat']}-la irundhu {fmt(w)} {unit}... illa illa, {qty_s} {v['item_lat']} vandhirukku" if variant == "correction"
                else f"{v['lat']} lorry vandhirukku, {qty_s} {v['item_lat']}")
        text = f"{body}, challan number {spaced(c)}."
        confirm, fix_qty, fix_ch = "Seri, podunga.", f"Illa, {qty_s}.", f"Illa, challan {spaced(c)}."
    else:  # en
        unit = {"bag": "bags", "ton": "tonnes", "brass": "brass", "cft": "cft", "": ""}.get(v["unit_lat"], v["unit_lat"])
        qty_s = f"{fmt(q)} {unit}".strip()
        name = v["lat"]
        item = {"cement": "cement", "PPC cement": "PPC cement", "12 mm sariya": "12 mm TMT bars", "reti": "river sand",
                "eent": "bricks", "20 mm jalli": "20 mm aggregate"}.get(v["item_lat"], v["item_lat"])
        body = (f"Received from {name}, {fmt(w)} {unit}... no, sorry, {qty_s} of {item}" if variant == "correction"
                else f"{name} truck is here with {qty_s} of {item}")
        text = f"{body}, challan number {spaced(c)}."
        confirm, fix_qty, fix_ch = "Yes, go ahead.", f"No, it is {qty_s}.", f"No, the challan is {spaced(c)}."
    return {"intent": "delivery", "lang": lang, "site": site, "variant": variant, "text": text,
            "truth": {"vendor": v["vendor"], "item": v["item"], "qty": q * conv, "uom": v["uom"], "challan_no": c},
            "followups": {"confirm": confirm, "fix_qty": fix_qty, "fix_challan": fix_ch}}


def attendance(lang: str) -> dict:
    total = R.randint(15, 45)
    masons = R.randint(2, 8)
    tamil = lang in ("ta", "tanglish")
    absent = R.choice(TAMIL_ROSTER if tamil else HINDI_ROSTER)
    if lang == "ta":
        text = f"இன்னிக்கு {total} பேர் வந்தாங்க, {masons} மேஸ்திரி, {TAMIL_ROSTER_TA[absent]} லீவு."
        confirm, fix = "சரி, போடுங்க.", f"இல்ல, மொத்தம் {total} பேர்."
    elif lang == "tanglish":
        text = f"Inniki {total} workers vandhaanga, {masons} mason, {absent} leave."
        confirm, fix = "Seri, podunga.", f"Illa, total {total} per."
    elif lang == "hi":
        text = f"आज {total} मजदूर आए, {masons} मिस्त्री, {absent} छुट्टी पर है।"
        confirm, fix = "हाँ, कर दो।", f"नहीं, कुल {total} लोग।"
    elif lang == "hinglish":
        text = f"Aaj {total} log aaye hain, {masons} mistri, {absent} chhutti pe hai."
        confirm, fix = "Haan, karo.", f"Nahi, total {total} log."
    else:
        text = f"Today {total} workers came, {masons} masons, {absent} is on leave."
        confirm, fix = "Yes, go ahead.", f"No, total {total} workers."
    return {"intent": "attendance", "lang": lang, "site": "MAA-C" if tamil else "PNQ-B", "variant": "plain", "text": text,
            "truth": {"total": total, "masons_or_mistri": masons, "absent": absent},
            "followups": {"confirm": confirm, "fix_qty": fix, "fix_challan": fix}}


def main() -> None:
    plan = {"hi": 28, "hinglish": 28, "ta": 24, "tanglish": 24, "en": 26}
    cases = []
    for lang, n in plan.items():
        tamil = lang in ("ta", "tanglish")
        vendors = CHENNAI if tamil else PUNE
        n_att = 4
        for i in range(n - n_att):
            variant = "correction" if i % 4 == 1 else "confusable" if i % 5 == 3 else "plain"
            vkey = list(vendors)[i % len(vendors)]
            if lang in ("ta", "tanglish") and variant == "confusable":
                vkey = "ultratech"
            cases.append(delivery(lang, dict(vendors[vkey]), variant, "MAA-C" if tamil else "PNQ-B"))
        cases += [attendance(lang) for _ in range(n_att)]
    for i, c in enumerate(cases):
        c["id"] = f"{c['lang'][:3]}-{i:03d}"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n")
    by = {}
    for c in cases:
        by[(c["lang"], c["variant"])] = by.get((c["lang"], c["variant"]), 0) + 1
    print(f"{len(cases)} cases -> {OUT}")
    for k, v in sorted(by.items()):
        print(" ", k, v)


if __name__ == "__main__":
    main()
