"""Shared helpers: size limit, text decoding, typed error, I/O direction."""
from __future__ import annotations

from parser.core.errors import AppError

MAX_TEXT_BYTES = 5 * 1024 * 1024   # robot text exports are small; anything bigger is not one

_IN_KINDS = {"DI", "RI", "GI", "AI", "UI", "SI", "WI"}


class RobotParseError(AppError, ValueError):
    """Raised when a file is not a readable robot program, summary or alarm export."""
    code = "PARSER_ROBOT_INVALID"


def direction_of(kind: str) -> str:
    return "in" if kind.upper() in _IN_KINDS else "out"


def decode_text(data: bytes | str, what: str) -> str:
    """Decode an ASCII-ish export. Binary files (compiled .TP, zips) are refused."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > MAX_TEXT_BYTES:
        raise RobotParseError(f"{what} is larger than {MAX_TEXT_BYTES} bytes",
                              details={"limit": MAX_TEXT_BYTES})
    if not data.strip():
        raise RobotParseError(f"{what} is empty")
    if b"\x00" in data:
        raise RobotParseError(f"{what} is binary; export it as text (ASCII)")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 only fails on 5 undefined bytes
        raise RobotParseError(f"{what} is not readable text")
    controls = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t\f")
    if controls > max(4, len(text) // 100):
        raise RobotParseError(f"{what} is binary; export it as text (ASCII)")
    return text.replace("\r\n", "\n").replace("\r", "\n")
