"""Ground truth for the real-voice recording sheet (eval/record/PROMPTS.md) -> eval/testset/real_prompts.jsonl.
Only entry prompts (deliveries, attendance) are scored; control phrases (haan / nahi / undo) are used as follow-ups.
Run: python eval/real_prompts.py"""
import json
from pathlib import Path

D = lambda v, i, q, u, c: {"intent": "delivery", "truth": {"vendor": v, "item": i, "qty": q, "uom": u, "challan_no": c}}  # noqa: E731
A = lambda t, m, ab: {"intent": "attendance", "truth": {"total": t, "masons_or_mistri": m, "absent": ab}}  # noqa: E731
AMB, ULT, TATA, GAN, BAL, MUR = ("Ambuja Cement", "UltraTech Cement", "Tata Tiscon", "Shree Ganesh Sand Suppliers",
                                 "Balaji Bricks", "Murugan Aggregates")
OPC, PPC = "Cement OPC 53", "Cement PPC"
PROMPTS = {
    # id: (lang, site, spec, confirm, fix_qty, fix_challan)
    "H01": ("hinglish", "PNQ-B", D(AMB, OPC, 380, "bag", "4471")), "H02": ("hinglish", "PNQ-B", D(ULT, PPC, 250, "bag", "6620")),
    "H03": ("hinglish", "PNQ-B", D(TATA, "TMT 12 mm", 1500, "kg", "3017")), "H04": ("hinglish", "PNQ-B", D(GAN, "River sand", 200, "cft", "8805")),
    "H05": ("hinglish", "PNQ-B", D(BAL, "Red bricks", 4500, "nos", "1299")), "H06": ("hi", "PNQ-B", D(AMB, OPC, 380, "bag", "4471")),
    "H07": ("hinglish", "PNQ-B", D(TATA, "TMT 16 mm", 2000, "kg", "3024")), "H08": ("hinglish", "PNQ-B", D(AMB, OPC, 30, "bag", "4510")),
    "H09": ("hinglish", "PNQ-B", D(ULT, PPC, 13, "bag", "6639")), "H10": ("hinglish", "PNQ-B", D(AMB, OPC, 70, "bag", "4522")),
    "H11": ("hinglish", "PNQ-B", D(ULT, PPC, 17, "bag", "6644")), "H12": ("hinglish", "PNQ-B", A(42, 6, "Ramesh")),
    "H18": ("hinglish", "PNQ-B", D(AMB, OPC, 55, "bag", "4603")), "H19": ("hinglish", "PNQ-B", D(ULT, PPC, 25, "bag", "6708")),
    "T01": ("tanglish", "MAA-C", A(23, 4, "Murugan")), "T02": ("ta", "MAA-C", A(23, 4, "Murugan")),
    "T03": ("tanglish", "MAA-C", D(MUR, "20 mm aggregate", 300, "cft", "5523")), "T04": ("tanglish", "MAA-C", D(ULT, PPC, 240, "bag", "6620")),
    "T05": ("ta", "MAA-C", D(ULT, PPC, 240, "bag", "6620")), "T06": ("tanglish", "MAA-C", D(MUR, "M-sand", 200, "cft", "5601")),
    "T07": ("tanglish", "MAA-C", D(ULT, PPC, 30, "bag", "6712")), "T08": ("tanglish", "MAA-C", D(ULT, PPC, 13, "bag", "6719")),
    "T15": ("tanglish", "MAA-C", D(TATA, "TMT 12 mm", 1000, "kg", "3055")),
    "E01": ("en", "PNQ-B", D(AMB, OPC, 380, "bag", "4471")), "E02": ("en", "PNQ-B", D(TATA, "TMT 12 mm", 1500, "kg", "3017")),
    "E03": ("en", "PNQ-B", D(GAN, "River sand", 200, "cft", "8850")), "E04": ("en", "PNQ-B", D(ULT, PPC, 30, "bag", "6690")),
    "E05": ("en", "PNQ-B", D(AMB, OPC, 13, "bag", "4613")), "E06": ("en", "PNQ-B", A(40, 5, "Sunil")),
    "E10": ("en", "PNQ-B", D(AMB, OPC, 15, "bag", "4620")),
}
FOLLOW = {  # spoken by TTS (labelled synthetic) when the simulated supervisor confirms or corrects
    "hi": ("हाँ, कर दो।", "नहीं, मात्रा {q} है।", "नहीं, चालान {c} है।"),
    "hinglish": ("Haan, karo.", "Nahi, {q} hai.", "Nahi, challan {c} hai."),
    "ta": ("சரி, போடுங்க.", "இல்ல, {q}.", "இல்ல, சலான் {c}."),
    "tanglish": ("Seri, podunga.", "Illa, {q}.", "Illa, challan {c}."),
    "en": ("Yes, go ahead.", "No, it is {q}.", "No, the challan is {c}."),
}

out = []
for pid, (lang, site, spec) in PROMPTS.items():
    t = spec["truth"]
    q = t.get("qty", t.get("total"))
    c = " ".join(t.get("challan_no", "")) or "—"
    conf, fq, fc = FOLLOW[lang]
    out.append({"prompt_id": pid, "lang": lang, "site": site, "variant": "real", **spec,
                "followups": {"confirm": conf, "fix_qty": fq.format(q=q), "fix_challan": fc.format(c=c)}})
p = Path(__file__).parent / "testset" / "real_prompts.jsonl"
p.write_text("\n".join(json.dumps(o, ensure_ascii=False) for o in out) + "\n")
print(f"{len(out)} scorable prompts -> {p}")
