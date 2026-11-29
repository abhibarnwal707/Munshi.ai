"""Generate mock delivery challans (clean + phone-like variants) for the demo and the vision eval.

All documents are fictional samples: made-up addresses and GSTINs, no logos, and a SAMPLE watermark, so they
can't be mistaken for a real supplier's document. Ground truth goes to eval/challans/truth.json.
Usage: uv run --project backend python eval/challans/make_challans.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

OUT = Path(__file__).parent
FONT_DIR = Path("/System/Library/Fonts/Supplemental")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in (["Arial Bold.ttf"] if bold else []) + ["Arial.ttf", "Arial Unicode.ttf"]:
        p = FONT_DIR / name
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


CHALLANS = [
    {"file": "challan_ambuja_4417", "vendor": "Ambuja Cement (Sample Dealer)", "addr": "Plot 12, Demo Industrial Area, Pune 411019",
     "gstin": "27AAACA1111A1Z1", "challan_no": "4417", "date": "29-11-2026", "truck_no": "MH12AB4321",
     "lines": [{"item": "OPC 53 Grade Cement", "qty": 400, "uom": "Bags", "rate": 385}], "po": "PO-PNQ-0412"},
    {"file": "challan_ultratech_6620", "vendor": "UltraTech Cement (Sample Dealer)", "addr": "Gat No. 7, Sample Road, Chakan 410501",
     "gstin": "27AAACU2222B1Z2", "challan_no": "6620", "date": "29-11-2026", "truck_no": "MH14QW7788",
     "lines": [{"item": "PPC Cement", "qty": 250, "uom": "Bags", "rate": 395}], "po": "PO-PNQ-0418"},
    {"file": "challan_murugan_5523", "vendor": "Murugan Aggregates (Sample)", "addr": "No. 4, Demo Quarry Road, Chennai 600096",
     "gstin": "33AAFCM6666F1Z6", "challan_no": "5523", "date": "29-11-2026", "truck_no": "TN09BX1001",
     "lines": [{"item": "20 mm Jalli (Blue Metal)", "qty": 300, "uom": "CFT", "rate": 48}], "po": "PO-MAA-0107"},
    {"file": "challan_tata_3017", "vendor": "Tata Tiscon (Sample Distributor)", "addr": "Shed 3, Example Steel Market, Pune 411026",
     "gstin": "27AAACT3333C1Z3", "challan_no": "3017", "date": "29-11-2026", "truck_no": "MH12KT5502",
     "lines": [{"item": "TMT Bar 12 mm Fe550D", "qty": 1.5, "uom": "MT", "rate": 62000}], "po": "PO-PNQ-0421"},
]


def plate(text: str) -> str:
    return f"{text[:2]} {text[2:4]} {text[4:-4]} {text[-4:]}"


def render(c: dict) -> Image.Image:
    W, H = 1240, 1650
    im = Image.new("RGB", (W, H), "#fbfaf4")
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, W - 40, H - 40], outline="#222", width=3)
    d.text((70, 70), c["vendor"], font=font(46, True), fill="#111")
    d.text((70, 130), c["addr"], font=font(26), fill="#333")
    d.text((70, 168), f"GSTIN: {c['gstin']}", font=font(26), fill="#333")
    d.rectangle([40, 220, W - 40, 290], fill="#1f2937")
    d.text((W // 2, 255), "DELIVERY CHALLAN", font=font(40, True), fill="white", anchor="mm")
    y = 330
    for k, v in [("Challan No.", c["challan_no"]), ("Date", c["date"]), ("Vehicle No.", plate(c["truck_no"])),
                 ("Ship to", "Sunrise Residency – Site Store"), ("Your P.O. Ref", c["po"])]:
        d.text((70, y), f"{k}:", font=font(30, True), fill="#111")
        d.text((380, y), v, font=font(34 if k == "Challan No." else 30, k == "Challan No."), fill="#111")
        y += 56
    y += 20
    cols = [70, 140, 640, 820, 960, 1110]
    d.rectangle([60, y, W - 60, y + 56], fill="#e5e7eb", outline="#222", width=2)
    for x, h in zip(cols, ["S.No", "Description", "Qty", "Unit", "Rate (Rs)", ""], strict=False):
        d.text((x, y + 14), h, font=font(26, True), fill="#111")
    y += 56
    for i, ln in enumerate(c["lines"], 1):
        d.rectangle([60, y, W - 60, y + 70], outline="#222", width=1)
        qty = f"{ln['qty']:g}"
        for x, v in zip(cols, [str(i), ln["item"], qty, ln["uom"], f"{ln['rate']:,}"], strict=False):
            d.text((x, y + 20), v, font=font(30), fill="#111")
        y += 70
    for _ in range(3):
        d.rectangle([60, y, W - 60, y + 70], outline="#222", width=1)
        y += 70
    d.text((70, H - 220), "Received the above goods in good condition.", font=font(26), fill="#333")
    d.text((70, H - 140), "Receiver's signature", font=font(26), fill="#333")
    d.text((W - 380, H - 140), "For the supplier", font=font(26), fill="#333")
    # watermark: never mistakable for a real document
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(wm).text((W // 2, H // 2), "SAMPLE – NOT A REAL DOCUMENT", font=font(64, True),
                            fill=(200, 30, 30, 60), anchor="mm")
    return Image.alpha_composite(im.convert("RGBA"), wm.rotate(30, center=(W // 2, H // 2))).convert("RGB")


def phone_like(im: Image.Image, seed: int, hard: bool = False) -> Image.Image:
    """Perspective-ish rotation, uneven light, blur and JPEG-like softness: a hand-held photo on site."""
    rnd = random.Random(seed)
    bg = Image.new("RGB", (im.width + 300, im.height + 300), (90 + rnd.randint(0, 40), 80, 70))
    bg.paste(im, (150 + rnd.randint(-40, 40), 150 + rnd.randint(-40, 40)))
    out = bg.rotate(rnd.uniform(-7, 7) if not hard else rnd.uniform(-14, 14), expand=False, fillcolor=(80, 72, 64))
    shade = Image.linear_gradient("L").resize(out.size).rotate(rnd.uniform(0, 360))
    out = Image.composite(out, ImageEnhance.Brightness(out).enhance(0.55 if hard else 0.75), shade)
    out = out.filter(ImageFilter.GaussianBlur(2.2 if hard else 0.9))
    return out.resize((out.width * 2 // 3, out.height * 2 // 3))


def main() -> None:
    truth = {}
    for i, c in enumerate(CHALLANS):
        clean = render(c)
        clean.save(OUT / f"{c['file']}.png")
        phone_like(clean, i).save(OUT / f"{c['file']}_phone.jpg", quality=82)
        phone_like(clean, i + 100, hard=True).save(OUT / f"{c['file']}_hard.jpg", quality=70)
        truth[c["file"]] = {k: c[k] for k in ("challan_no", "truck_no", "lines")}
    # truck plate photo for the TRUCK_MISMATCH demo (plate differs by one digit from the Ambuja challan)
    p = Image.new("RGB", (900, 260), "#f5f5f0")
    d = ImageDraw.Draw(p)
    d.rounded_rectangle([20, 20, 880, 240], 20, outline="#111", width=8, fill="#fdfdf5")
    d.text((450, 130), "MH 12 AB 4327", font=font(120, True), fill="#111", anchor="mm")
    p.save(OUT / "truck_MH12AB4327.png")
    truth["truck_MH12AB4327"] = {"truck_no": "MH12AB4327"}
    (OUT / "truth.json").write_text(json.dumps(truth, indent=2))
    print(f"wrote {len(CHALLANS) * 3 + 1} images to {OUT}")


if __name__ == "__main__":
    main()
