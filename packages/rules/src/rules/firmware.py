"""Firmware revision parsing and comparison.

Revisions are compared as integer tuples, never as strings or floats:
"20.011" == "20.11" (major 20, minor 11) and both are newer than "20.2" (minor 2).
"""

from __future__ import annotations

import re
from functools import total_ordering
from parser import AppError

_PREFIX = re.compile(r"^(?:V|VER|VERSION|REV|FW)\.?\s*", re.IGNORECASE)
_NUMERIC = re.compile(r"^\d+(?:\.\d+)*$")


class FirmwareParseError(AppError, ValueError):
    """Raised when a firmware string is not a dotted numeric revision."""
    code = "RULES_FIRMWARE_INVALID"


@total_ordering
class Firmware:
    __slots__ = ("raw", "parts")

    def __init__(self, raw: str):
        if raw is None:
            raise FirmwareParseError("firmware is missing")
        text = _PREFIX.sub("", str(raw).strip())
        if not _NUMERIC.match(text):
            raise FirmwareParseError(f"not a numeric firmware revision: {raw!r}")
        parts = [int(p) for p in text.split(".")]
        while len(parts) > 1 and parts[-1] == 0:  # "21" == "21.0" == "21.000"
            parts.pop()
        self.raw = str(raw)
        self.parts = tuple(parts)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Firmware):
            return NotImplemented
        return self.parts == other.parts

    def __lt__(self, other: "Firmware") -> bool:
        return self.parts < other.parts

    def __hash__(self) -> int:
        return hash(self.parts)

    def __repr__(self) -> str:
        return f"Firmware({self.raw!r})"


def parse_firmware(raw: str) -> Firmware:
    return Firmware(raw)


def compare_firmware(a: str, b: str) -> int:
    """Return -1, 0 or 1 like a classic cmp. Raises FirmwareParseError on bad input."""
    fa, fb = Firmware(a), Firmware(b)
    return (fa > fb) - (fa < fb)


def firmware_at_least(actual: str, minimum: str) -> bool:
    return Firmware(actual) >= Firmware(minimum)
