"""Synthetic nameplate images (Pillow) and scripted model replies for nameplate tests."""
from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image, ImageDraw

FIXTURES = Path(__file__).parent / "fixtures"


def make_png(lines: list[str], blur: bool = False, size=(320, 160)) -> bytes:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((10, 10 + 18 * i), line, fill="black")
    if blur:
        from PIL import ImageFilter
        img = img.filter(ImageFilter.GaussianBlur(6))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def reply(**fields) -> str:
    base = {
        "manufacturer": None, "catalog_number": None, "product_type": "other",
        "serial_number": None, "firmware": None, "voltage": None, "current": None,
        "frequency": None, "date_code": None, "field_confidence": {},
        "overall_confidence": 0.0, "unreadable_fields": [], "notes": None,
    }
    base.update(fields)
    return json.dumps(base)
