"""Build the landing page images from the app screenshots in docs/screenshots/47..55.

Run from the repo root:  py -3.12 apps/landing/scripts/build_images.py
Writes WebP files to apps/landing/img/ (a full size and a half size for srcset).
"""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "docs" / "screenshots"
OUT = ROOT / "apps" / "landing" / "img"

# name: (source png, crop box or None)
SHOTS = {
    "risk-report": ("52/report-plant-desktop.png", (240, 0, 1440, 900)),
    "upload-result": ("51/upload-result-desktop.png", (260, 40, 1180, 690)),
    "migration-plan": ("49/04-migration-plan-desktop.png", (400, 590, 1040, 1250)),
    "review-queue": ("50/review-desktop.png", (60, 50, 1380, 890)),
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
        half.save(OUT / f"{name}-sm.webp", "WEBP", quality=82, method=6)
        print(name, img.size, half.size)


if __name__ == "__main__":
    main()
