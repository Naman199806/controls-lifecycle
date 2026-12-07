"""Generate the synthetic nameplate golden set (images + nameplate_golden.jsonl).

All plates are drawn with Pillow from the text below: no photos, no customer data.
Six products x five variants = 30 rows. Re-run after editing PRODUCTS:

    python packages/ai/evals/make_nameplates.py

Variants:
  clean         black on white, upright
  rotated       same plate rotated 7 degrees (expand, white fill)
  low_contrast  grey text on light grey plate
  occluded      bottom line (voltage/frequency) covered by a dark bar -> expected null
  rotated_dim   rotated -4 degrees AND low contrast
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
GOLDEN = HERE / "nameplate_golden.jsonl"

# Each product: header lines, the last line is the "extra" field that gets occluded.
PRODUCTS = [
    {
        "key": "ab_1756_ib16",
        "lines": ["Allen-Bradley", "ControlLogix", "CAT 1756-IB16  SER A", "FW REV 3.001",
                  "S/N 4F2A9001", "INPUT 10-31.2V DC"],
        "expected": {"manufacturer": "Rockwell Automation", "catalog_number": "1756-IB16/A",
                     "product_type": "plc_module", "firmware": "3.001"},
        "extra": ("voltage", "10-31.2V DC"),
    },
    {
        "key": "siemens_s7_1511",
        "lines": ["SIEMENS", "SIMATIC S7-1500 CPU 1511-1 PN", "6ES7 511-1AK02-0AB0",
                  "FS: 03  FW: V2.9", "S/N S C-K3P71234", "24 V DC"],
        "expected": {"manufacturer": "Siemens", "catalog_number": "6ES7511-1AK02-0AB0",
                     "product_type": "plc_module", "firmware": "V2.9"},
        "extra": ("voltage", "24 V DC"),
    },
    {
        "key": "mitsubishi_fx3u",
        "lines": ["MITSUBISHI ELECTRIC", "MELSEC FX3U", "MODEL FX3U-32MR/ES",
                  "SERIAL 8Y0457", "DATE 2019-06", "100-240V AC 50/60Hz"],
        "expected": {"manufacturer": "Mitsubishi Electric", "catalog_number": "FX3U-32MR/ES",
                     "product_type": "plc_module", "date_code": "2019-06"},
        "extra": ("voltage", "100-240V AC"),
    },
    {
        "key": "ab_powerflex_753",
        "lines": ["Allen-Bradley", "PowerFlex 753 AC Drive", "CAT 20G1ANC022JN0NNNNN",
                  "FW 11.001", "S/N 22K0815X", "INPUT 380-480V AC 3PH"],
        "expected": {"manufacturer": "Rockwell Automation", "catalog_number": "20G1ANC022JN0NNNNN",
                     "product_type": "drive", "firmware": "11.001"},
        "extra": ("voltage", "380-480V AC"),
    },
    {
        "key": "mitsubishi_mr_j4",
        "lines": ["MITSUBISHI ELECTRIC", "AC SERVO", "MODEL MR-J4-70A",
                  "SERIAL D7A01234", "POWER 750W", "INPUT 3AC 200-240V 50/60Hz"],
        "expected": {"manufacturer": "Mitsubishi Electric", "catalog_number": "MR-J4-70A",
                     "product_type": "servo_controller"},
        "extra": ("voltage", "3AC 200-240V"),
    },
    {
        "key": "ultrasonic_ug2000",
        "lines": ["ULTRASONIC GENERATOR", "MODEL UG-2000", "OUTPUT 2000 W",
                  "S/N UG20-00417", "MFG 2021-11", "FREQ 20 kHz"],
        "expected": {"manufacturer": None, "catalog_number": "UG-2000",
                     "product_type": "ultrasonic_generator", "date_code": "2021-11"},
        "extra": ("frequency", "20 kHz"),
    },
]

VARIANTS = ["clean", "rotated", "low_contrast", "occluded", "rotated_dim"]


def _font(size: int = 18):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def render(lines: list[str], variant: str) -> Image.Image:
    dim = variant in ("low_contrast", "rotated_dim")
    bg, fg = ((205, 205, 205), (150, 150, 150)) if dim else ((255, 255, 255), (0, 0, 0))
    w, line_h = 460, 26
    img = Image.new("RGB", (w, 20 + line_h * len(lines)), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([2, 2, w - 3, img.height - 3], outline=fg, width=2)
    font = _font()
    for i, text in enumerate(lines):
        d.text((14, 10 + i * line_h), text, fill=fg, font=font)
    if variant == "occluded":
        y = 10 + (len(lines) - 1) * line_h - 2
        d.rectangle([8, y, w - 8, y + line_h], fill=(30, 30, 30))
    if variant == "rotated":
        img = img.rotate(7, expand=True, fillcolor=(255, 255, 255), resample=Image.BICUBIC)
    elif variant == "rotated_dim":
        img = img.rotate(-4, expand=True, fillcolor=bg, resample=Image.BICUBIC)
    return img


def rows() -> list[dict]:
    out = []
    for p in PRODUCTS:
        field, value = p["extra"]
        for v in VARIANTS:
            expected = dict(p["expected"])
            expected[field] = None if v == "occluded" else value
            out.append({"id": f"np-{p['key']}-{v}",
                        "input": {"image": f"images/{p['key']}_{v}.png", "variant": v},
                        "expected": expected})
    return out


def main() -> None:
    IMAGES.mkdir(exist_ok=True)
    for p in PRODUCTS:
        for v in VARIANTS:
            render(p["lines"], v).save(IMAGES / f"{p['key']}_{v}.png", optimize=True)
    with GOLDEN.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows():
            fh.write(json.dumps(r) + "\n")
    print(f"wrote {len(PRODUCTS) * len(VARIANTS)} images and {GOLDEN.name}")


if __name__ == "__main__":
    main()
