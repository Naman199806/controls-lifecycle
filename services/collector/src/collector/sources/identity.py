"""What a source says about itself (brief 377), as short plain text. Whatever it sends stays text: bytes are decoded,
control characters removed and long answers cut. Never logged: a serial number is plant data."""
from __future__ import annotations

import unicodedata
from typing import Any

MAX_TEXT = 120
MAX_LIST = 20


def text(value: Any) -> str:
    """One line of plain text, "" for anything that is not a single value."""
    if value is None or isinstance(value, (dict, list, tuple, bool)):
        return ""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value[:4 * MAX_TEXT]).split(b"\0", 1)[0].decode("utf-8", "replace")
    kept = "".join(c for c in str(value)[:4 * MAX_TEXT] if c.isspace() or unicodedata.category(c)[0] != "C")
    return " ".join(kept.split())[:MAX_TEXT]


def offered(**facts: Any) -> dict[str, Any]:
    """Only what was really offered. Lists keep their order, without repeats."""
    out: dict[str, Any] = {}
    for name, value in facts.items():
        if isinstance(value, (list, tuple)):
            items = list(dict.fromkeys(t for t in (text(v) for v in value[:5 * MAX_LIST]) if t))[:MAX_LIST]
            if items:
                out[name] = items
        elif text(value):
            out[name] = text(value)
    return out


__all__ = ["MAX_LIST", "MAX_TEXT", "offered", "text"]
