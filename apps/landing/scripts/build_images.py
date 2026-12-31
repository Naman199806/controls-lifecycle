"""Build the landing page images from the app screenshots in docs/screenshots (taken by capture.mjs).

Run from the repo root:  py -3.12 apps/landing/scripts/build_images.py [name ...]
(names limit the run to those images, e.g. tour-live tour-losses).
Writes WebP files to apps/landing/img/ (a full size and a half size for srcset).
All screenshots are demo data from the app in mock mode.
"""

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "docs" / "screenshots"
OUT = ROOT / "apps" / "landing" / "img"

# name: (source png, crop box or None)
SHOTS = {
    # The statement's wide picture
    "line-3d": ("site/line-3d.png", (20, 330, 1980, 970)),
    # Product tour, all 16:10 so switching tabs never shifts the layout; the steps reuse three of them
    "tour-live": ("site/live.png", (372, 335, 1900, 1290)),
    "tour-losses": ("site/losses.png", (372, 340, 1900, 1295)),
    "tour-handover": ("site/handover.png", (372, 400, 1900, 1355)),
    "tour-ideas": ("site/ideas.png", (372, 1010, 1900, 1965)),
    "tour-spares": ("site/spares.png", (372, 500, 1900, 1455)),
    "stop-phone": ("site/stop-phone.png", None),
    "stop-phone-es": ("site/stop-phone-es.png", None),
    # How it works, first step
    "connect": ("371/connect-en-1440.png", (495, 190, 1375, 740)),
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[1:])
    for name, (src, box) in SHOTS.items():
        if only and name not in only:
            continue
        img = Image.open(SRC / src).convert("RGB")
        if box:
            img = img.crop(box)
        img.save(OUT / f"{name}.webp", "WEBP", quality=82, method=6)
        half = img.resize((img.width // 2, img.height // 2), Image.LANCZOS)
        half.save(OUT / f"{name}-sm.webp", "WEBP", quality=80, method=6)
        print(name, img.size, half.size)


if __name__ == "__main__":
    main()
