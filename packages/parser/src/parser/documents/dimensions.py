"""A machine's size and its service clearance, as its data sheet states them (brief 352).

Fixed rules on text lines, no model. A size is taken only when the line says which number is which (L x W x H, W x D x H,
or "footprint" for length by width) and gives a unit; a line about the crate, the product or the carton is not the
machine. Nothing is guessed: a sheet that does not say it this way gives nothing. ``width_mm`` runs along the line
(the sheet's length), ``depth_mm`` across it.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from parser.core.reading import decide_numbers
from parser.documents.pdf import PdfPage

MIN_MM, MAX_MM = 100, 100_000
MAX_CLEAR_MM = 10_000

_UNIT = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4, "inches": 25.4, "ft": 304.8, "feet": 304.8}
_U = r"(mm|cm|m|inches|inch|in|feet|ft)\b"
_N = r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
_X = r"\s*[x×X]\s*"
_SIZE = re.compile(rf"{_N}\s*(?:{_U})?{_X}{_N}\s*(?:{_U})?(?:{_X}{_N}\s*(?:{_U})?)?", re.IGNORECASE)
_ORDER = re.compile(rf"(?<![A-Za-z])([LWDH]){_X}([LWDH])(?:{_X}([LWDH]))?(?![A-Za-z])", re.IGNORECASE)
_ABOUT_SIZE = re.compile(r"\b(dimensions?|footprint|machine size|overall size)\b", re.IGNORECASE)
_NOT_THE_MACHINE = re.compile(r"\b(crate|shipping|packed|packing|package|carton|product|container|bottle|pallet size)\b",
                              re.IGNORECASE)
_CLEAR = re.compile(r"\b(?:service|servicing|maintenance)\b[^.]{0,30}?\b(?:clearance|space|clear)\b"
                    r"|\b(?:clearance|clear)\b[^.]{0,60}?\b(?:service|servicing|maintenance)\b", re.IGNORECASE)
_LENGTH = re.compile(rf"{_N}\s*{_U}", re.IGNORECASE)


@dataclass(frozen=True)
class SheetSize:
    width_mm: Optional[int]
    depth_mm: Optional[int]
    height_mm: Optional[int]
    clear_mm: Optional[int]
    page: int               # where the size (else the clearance) is stated
    quote: str


def _mm(number: str, unit: str, others: tuple[Optional[str], ...] = ()) -> int:
    """``others``: the line's other numbers, which say how this one is written."""
    reading = decide_numbers([number, *others])
    return round(float(reading.read(number)) * _UNIT[unit.lower()])


def _size(line: str) -> Optional[tuple[int, int, Optional[int]]]:
    if not _ABOUT_SIZE.search(line) or _NOT_THE_MACHINE.search(line):
        return None
    order = _ORDER.search(line)
    found = _SIZE.search(line, order.end() if order else 0)
    if found is None:
        return None
    n1, u1, n2, u2, n3, u3 = found.groups()
    numbers = [n for n in (n1, n2, n3) if n is not None]
    unit = u3 or u2 or u1
    if unit is None:
        return None
    if order:
        letters = [c.upper() for c in order.groups() if c]
    elif len(numbers) == 2 and re.search(r"\bfootprint\b", line, re.IGNORECASE):
        letters = ["L", "W"]
    else:
        return None
    if len(letters) != len(numbers) or len(set(letters)) != len(letters):
        return None
    units = [u or unit for u in (u1, u2, u3)]
    by = {letter: _mm(n, units[i], tuple(numbers)) for i, (letter, n) in enumerate(zip(letters, numbers))}
    # L runs along the line, W or D across it; with no L, W is along the line and D across.
    along, across = ("L", "W" if "W" in by else "D") if "L" in by else ("W", "D")
    width, depth, height = by.get(along), by.get(across), by.get("H")
    if width is None or depth is None or not all(MIN_MM <= v <= MAX_MM for v in by.values()):
        return None
    return width, depth, height


def _clearance(line: str) -> Optional[int]:
    if not _CLEAR.search(line):
        return None
    found = _LENGTH.search(line)
    if found is None:
        return None
    mm = _mm(*found.groups())
    return mm if 0 < mm <= MAX_CLEAR_MM else None


def read_size(pages: Iterable[PdfPage]) -> Optional[SheetSize]:
    """The first size the sheet states, and the first service clearance; None when it states neither."""
    size = clear = None
    for page in pages:
        for line in page.lines:
            line = line.strip()
            if size is None and (got := _size(line)) is not None:
                size = (got, page.number, line[:300])
            if clear is None and (mm := _clearance(line)) is not None:
                clear = (mm, page.number, line[:300])
        if size is not None and clear is not None:
            break
    if size is None and clear is None:
        return None
    (width, depth, height) = size[0] if size else (None, None, None)
    _, number, quote = size or clear
    return SheetSize(width, depth, height, clear[0] if clear else None, number, quote)


__all__ = ["MAX_CLEAR_MM", "SheetSize", "read_size"]
