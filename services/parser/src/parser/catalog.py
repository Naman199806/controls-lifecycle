"""Normalize vendor catalog numbers so the same part matches across sources."""

from __future__ import annotations

import re
from typing import Optional

# Rockwell writes the series after a slash: 1756-L61/B, 1756-EN2T/D
_SERIES = re.compile(r"^(?P<base>.+?)\s*/\s*(?P<series>[A-Z])$")
_SERIES_WORD = re.compile(r"^(?P<base>.+?)\s+SER(?:IES)?\.?\s*(?P<series>[A-Z])$")


def normalize_catalog_number(raw: str) -> tuple[str, Optional[str]]:
    """Return (base catalog number, series letter or None).

    Examples:
        "1756-L61/B"          -> ("1756-L61", "B")
        " 1756-en2t / d "     -> ("1756-EN2T", "D")
        "1756-IB16 Series A"  -> ("1756-IB16", "A")
        "FX3U-32MR/ES"        -> ("FX3U-32MR/ES", None)   # Mitsubishi suffix is not a series
    """
    text = " ".join(raw.strip().upper().split())
    for pattern in (_SERIES, _SERIES_WORD):
        match = pattern.match(text)
        if match:
            return match.group("base").replace(" ", ""), match.group("series")
    return text.replace(" ", ""), None
