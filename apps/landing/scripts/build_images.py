"""Build the landing page images from the app screenshots in docs/screenshots/47..55.

Run from the repo root:  py -3.12 apps/landing/scripts/build_images.py
Writes WebP files to apps/landing/img/ (a full size and a half size for srcset).
All screenshots are demo data from the app in mock mode.
"""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "docs" / "screenshots"
OUT = ROOT / "apps" / "landing" / "img"

# name: (source png, crop box or None)
SHOTS = {
    # How it works, one image per step
    "upload-result": ("51/upload-result-desktop.png", (260, 40, 1180, 690)),
    "top-risks": ("47/home-desktop.png", (272, 232, 1072, 668)),
    "migration-plan": ("49/04-migration-plan-desktop.png", (400, 590, 1040, 1250)),
    # Product tour, all 16:10 so switching tabs never shifts the layout
    "tour-dashboard": ("47/home-desktop.png", (256, 16, 1424, 746)),
    "tour-device": ("49/01-overview-desktop.png", (70, 52, 1370, 864)),
    "tour-review": ("50/review-desktop.png", (70, 56, 1370, 868)),
    "tour-report": ("52/report-plant-desktop.png", (256, 96, 1424, 826)),
    "walkdown-mobile": ("55/05-device-card-mobile.png", None),
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (src, box) in SHOTS.items():
        img = Image.open(SRC / src).convert("RGB")
        if box:
            img = img.crop(box)
        img.save(OUT / f"{name}.webp", "WEBP", quality=82, method=6)
        half = img.resize((img.width // 2, img.height // 2), Image.LANCZOS)
        half.save(OUT / f"{name}-sm.webp", "WEBP", quality=80, method=6)
        print(name, img.size, half.size)


if __name__ == "__main__":
    main()
