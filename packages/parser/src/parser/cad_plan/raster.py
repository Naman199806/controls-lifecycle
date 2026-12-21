"""A PDF or image plan is a background only: its size is read, and two points of known distance give the scale."""
from __future__ import annotations

import io
import math
import struct
from typing import Any, Optional

from .errors import CadPlanError, CadPlanTooLarge
from .reader import MAX_BYTES

MIN_PICK = 10.0                 # pixels (or PDF points) between the two calibration picks
Calibration = tuple[tuple[float, float], tuple[float, float], float]   # p1, p2, real distance in mm


def calibrate(p1: tuple[float, float], p2: tuple[float, float], distance_mm: float) -> float:
    """Millimetres per pixel (or PDF point) from two picked points and the real distance between them."""
    gap = math.dist(p1, p2)
    if not (math.isfinite(gap) and gap >= MIN_PICK):
        raise CadPlanError("pick two calibration points further apart")
    if not 0 < distance_mm <= 1e7:
        raise CadPlanError("give the real distance between the two points in mm")
    return distance_mm / gap


def _jpeg_size(data: bytes) -> Optional[tuple[int, int]]:
    i = 2
    while i + 9 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def _size(data: bytes) -> tuple[str, float, float]:
    """Kind and size from the content itself, not the file name."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return "image", w, h
    if data[:2] == b"\xff\xd8" and (size := _jpeg_size(data)):
        return "image", size[0], size[1]
    if data[:5] == b"%PDF-":
        from pypdf import PdfReader

        try:
            box = PdfReader(io.BytesIO(data)).pages[0].mediabox
            return "pdf", float(box.width), float(box.height)
        except Exception:  # noqa: BLE001 - damaged or encrypted
            raise CadPlanError("the PDF could not be read") from None
    raise CadPlanError("not a PNG, JPEG or PDF plan")


def preview_raster(data: bytes, calibration: Optional[Calibration]) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise CadPlanTooLarge(f"plans above {MAX_BYTES // (1024 * 1024)} MB are not read")
    kind, w, h = _size(data)
    if not (0 < w <= 100_000 and 0 < h <= 100_000):
        raise CadPlanError("the plan's size could not be read")
    scale = calibrate(*calibration) if calibration else None
    return {"source": kind, "size_units": [round(w), round(h)], "mm_per_unit": round(scale, 6) if scale else None,
            "width_mm": round(w * scale, 1) if scale else None, "height_mm": round(h * scale, 1) if scale else None,
            "needs": [] if scale else ["calibration"], "items": [], "warnings": []}
