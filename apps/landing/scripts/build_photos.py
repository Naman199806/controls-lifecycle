"""Make the landing photos (brief 122) from the free-licence originals listed in img/CREDITS.md.

Download each original at the width given in CREDITS.md into one folder, then run:
    py -3.12 apps/landing/scripts/build_photos.py <folder>
It crops, blurs the small maker labels so no brand name is readable, and writes img/<name>.webp (1600 px wide)
and img/<name>-sm.webp (800 px wide). Needs Pillow.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageFilter

IMG = Path(__file__).resolve().parents[1] / "img"

# name: (source file, crop box or None, boxes to blur, webp quality)
PHOTOS = {
    # 2400x1600 original; a near-square crop for the hero's right half
    "photo-line-robots": ("src-hero.jpg", (520, 0, 2348, 1600), [], 62),
    # 1600x1067 original; two cabinet maker labels blurred
    "photo-line": ("src-line.jpg", None, [(150, 150, 215, 225), (405, 215, 460, 280)], 70),
    # 1600x2000 original; the breaker maker marks blurred
    "photo-cabinet": ("src-cabinet.jpg", (0, 200, 1600, 1800), [(1110, 190, 1190, 260), (1110, 330, 1190, 400)], 70),
    # 1600x1201 original; a bare board, no markings
    "photo-board": ("src-board.jpg", None, [], 70),
}


def build(src_dir: Path) -> None:
    for name, (src, crop, blurs, quality) in PHOTOS.items():
        im = Image.open(src_dir / src).convert("RGB")
        for box in blurs:
            im.paste(im.crop(box).filter(ImageFilter.GaussianBlur(6)), box)
        if crop:
            im = im.crop(crop)
        for suffix, width in (("", 1600), ("-sm", 800)):
            out = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS) if im.width != width else im
            path = IMG / f"{name}{suffix}.webp"
            out.save(path, "WEBP", quality=quality, method=6)
            print(f"{path.name}: {out.width}x{out.height}, {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
