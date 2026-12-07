"""Cheap local checks before upload, so obviously broken exports are not sent. Never decides anything else."""
from __future__ import annotations

from pathlib import Path

from defusedxml import ElementTree as SafeET  # untrusted XML: defusedxml only

XML_SUFFIXES = {".l5x", ".aml"}


def prevalidate(path: Path, max_bytes: int) -> str | None:
    """Return a reason string if the file must not be uploaded, else None."""
    size = path.stat().st_size
    if size == 0:
        return "empty file"
    if size > max_bytes:
        return f"file is {size} bytes, over max_file_mb limit ({max_bytes} bytes)"
    if path.suffix.lower() in XML_SUFFIXES:
        try:
            SafeET.parse(str(path))
        except Exception as e:  # ParseError or defusedxml forbidden construct
            return f"not well-formed XML: {type(e).__name__}"
    return None
