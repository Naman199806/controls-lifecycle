"""Nameplate / module label photo -> proposed structured device record.

AI only transcribes what is visible. It never decides compatibility or whether a part is safe
to install; the deterministic post-checks here only sanity-check the transcription.
"""
from __future__ import annotations

import json
import re
from typing import Literal, Optional

from parser import AppError
from parser.core.catalog import normalize_catalog_number
from pydantic import BaseModel, Field, ValidationError, field_validator

from ai.core.llm import ImagePart, LLMClient, Message

MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_MEDIA_TYPES = {"image/jpeg", "image/png", "image/webp"}

ProductType = Literal["plc_module", "drive", "servo_controller", "hmi",
                      "ultrasonic_generator", "power_supply", "other"]

# Characters that can legitimately appear in a printed catalog number.
_CATALOG_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-/.]*$")

# Catalog prefix -> vendor (full names). Source: vendors' published catalog-number schemes.
_PREFIX_VENDOR: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(1756|1769|1734|1738|1747|1762|1763|1766|1768|1771|1783|1785|1790|1794|"
                r"2080|2085|2094|2198|2711P?|20[A-Z]|22[A-Z]|25[A-Z])-"), "Rockwell Automation"),
    (re.compile(r"^(6ES7|6SL3|6AV[0-9]|6EP[0-9]|6GK[0-9]|6SE[0-9]|3RW|3RV)"), "Siemens"),
    (re.compile(r"^(FX[0-9A-Z]*|MR-|GT[0-9]|Q[0-9]{2}|QJ|QX|QY|AJ|A[0-9]|MELSEC|FR-)"
                ), "Mitsubishi Electric"),
]

_VENDOR_ALIASES = {
    "rockwell automation": "Rockwell Automation", "rockwell": "Rockwell Automation",
    "allen-bradley": "Rockwell Automation", "allen bradley": "Rockwell Automation",
    "ab": "Rockwell Automation",
    "siemens": "Siemens", "siemens ag": "Siemens",
    "mitsubishi electric": "Mitsubishi Electric", "mitsubishi": "Mitsubishi Electric",
}

SYSTEM_PROMPT = """You transcribe industrial equipment nameplates and module labels from a photo \
(PLC cards, drives, servo press controllers, ultrasonic generators, coating gun controllers).

Rules:
- Transcribe only text that is visible in the image. Never guess or complete a catalog number \
from memory or from partial characters.
- If a field is not visible or you are unsure, return null for it, give it low confidence and \
list it in unreadable_fields.
- Copy the catalog number exactly as printed, including any series letter (e.g. "1756-L61/B").
- Do NOT make any statement about compatibility, replacement parts, or whether anything is \
safe to install. You only transcribe.
- Reply with a single JSON object and nothing else, with keys: manufacturer, catalog_number, \
product_type (one of plc_module, drive, servo_controller, hmi, ultrasonic_generator, \
power_supply, other), serial_number, firmware, voltage, current, frequency, date_code, \
field_confidence (object mapping field name to 0..1), overall_confidence (0..1), \
unreadable_fields (list of field names), notes (short string or null).
"""

class NameplateInputError(AppError, ValueError):
    """Image missing, too large, or unsupported type."""
    code = "AI_INPUT_INVALID"


class NameplateExtractionError(AppError, RuntimeError):
    """Model never returned valid JSON for the schema."""
    code = "AI_EXTRACTION_FAILED"


class _ModelReply(BaseModel):
    manufacturer: Optional[str] = None
    catalog_number: Optional[str] = None
    product_type: ProductType = "other"
    serial_number: Optional[str] = None
    firmware: Optional[str] = None
    voltage: Optional[str] = None
    current: Optional[str] = None
    frequency: Optional[str] = None
    date_code: Optional[str] = None
    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = 0.0
    unreadable_fields: list[str] = Field(default_factory=list)
    notes: Optional[str] = None

    @field_validator("overall_confidence")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return min(1.0, max(0.0, v))

    @field_validator("field_confidence")
    @classmethod
    def _clamp_all(cls, v: dict[str, float]) -> dict[str, float]:
        return {k: min(1.0, max(0.0, x)) for k, x in v.items()}


class NameplateProposal(BaseModel):
    manufacturer: Optional[str] = None
    catalog_number: Optional[str] = None
    catalog_number_normalized: Optional[str] = None
    series: Optional[str] = None
    product_type: ProductType = "other"
    serial_number: Optional[str] = None
    firmware: Optional[str] = None
    voltage: Optional[str] = None
    current: Optional[str] = None
    frequency: Optional[str] = None
    date_code: Optional[str] = None
    field_confidence: dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = 0.0
    unreadable_fields: list[str] = Field(default_factory=list)
    notes: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)  # deterministic post-check findings


def _validate_image(image_bytes: bytes, media_type: str) -> None:
    if media_type not in ALLOWED_MEDIA_TYPES:
        raise NameplateInputError(f"unsupported media type {media_type!r}; use jpeg, png or webp")
    if not image_bytes:
        raise NameplateInputError("empty image")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise NameplateInputError("image larger than 10 MB")


def _parse_reply(text: str) -> _ModelReply:
    s = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return _ModelReply.model_validate(data)
    except (ValueError, ValidationError) as exc:  # JSONDecodeError is a ValueError
        raise NameplateExtractionError(f"invalid model reply: {exc}") from exc


def _canonical_vendor(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    return _VENDOR_ALIASES.get(" ".join(name.lower().split()))


def _vendor_for_catalog(catalog: str) -> Optional[str]:
    c = catalog.strip().upper().replace(" ", "")
    for pattern, vendor in _PREFIX_VENDOR:
        if pattern.match(c):
            return vendor
    return None


def _postcheck(r: _ModelReply) -> NameplateProposal:
    p = NameplateProposal(**r.model_dump())
    unreadable = set(p.unreadable_fields)

    if p.manufacturer:
        p.manufacturer = _canonical_vendor(p.manufacturer) or p.manufacturer.strip()

    if p.catalog_number is not None:
        p.catalog_number = p.catalog_number.strip()
        if not p.catalog_number or not _CATALOG_OK.match(p.catalog_number):
            p.warnings.append(
                f"Rejected catalog number {p.catalog_number!r}: contains characters that "
                "cannot appear on a label")
            p.catalog_number = None
            unreadable.add("catalog_number")
            p.field_confidence["catalog_number"] = 0.0
            p.overall_confidence = min(p.overall_confidence, 0.4)

    if p.catalog_number:
        p.catalog_number_normalized, p.series = normalize_catalog_number(p.catalog_number)
        vendor = _canonical_vendor(p.manufacturer)
        implied = _vendor_for_catalog(p.catalog_number)
        if vendor and implied and vendor != implied:
            prefix = p.catalog_number.split("-")[0].strip().upper() + "-"
            p.warnings.append(
                f"Manufacturer {p.manufacturer!r} disagrees with catalog prefix {prefix} "
                f"(normally {implied}); verify against the photo")
            p.field_confidence["manufacturer"] = min(p.field_confidence.get("manufacturer", 1.0), 0.3)
            p.field_confidence["catalog_number"] = min(p.field_confidence.get("catalog_number", 1.0), 0.3)
            p.overall_confidence = min(p.overall_confidence, 0.4)

    p.unreadable_fields = sorted(unreadable)
    return p


def extract_nameplate(llm: LLMClient, image_bytes: bytes, media_type: str,
                      hint: Optional[str] = None) -> NameplateProposal:
    """Propose a device record from a nameplate photo. One retry on malformed model output."""
    _validate_image(image_bytes, media_type)
    text = "Transcribe this nameplate."
    if hint:
        text += f" Context from the technician (may be wrong, do not trust over the image): {hint}"
    msg = Message("user", text, images=[ImagePart(media_type, image_bytes)])

    last: Optional[NameplateExtractionError] = None
    for _ in range(2):
        resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=1024, temperature=0.0)
        try:
            return _postcheck(_parse_reply(resp.text))
        except NameplateExtractionError as exc:
            last = exc
    raise NameplateExtractionError(f"model returned invalid JSON twice: {last}")
