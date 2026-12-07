"""POST /nameplate (AI extraction; proposes only)."""
from __future__ import annotations

from typing import Optional

from ai.core.llm import LLMClient
from ai.features.nameplate import NameplateExtractionError, NameplateInputError, extract_nameplate
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ..deps import require, get_llm_dep, read_upload
from ..schemas import NameplateOut

NAMEPLATE_MAX_BYTES = 10 * 1024 * 1024

router = APIRouter(dependencies=[Depends(require("ai:use"))])


def _sniff_image(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("/nameplate", response_model=NameplateOut)
async def nameplate(request: Request, llm: LLMClient = Depends(get_llm_dep)) -> NameplateOut:
    _, data, fields = await read_upload(request, NAMEPLATE_MAX_BYTES, fields=("hint",))
    media_type = _sniff_image(data)
    if media_type is None:
        raise HTTPException(415, "Nameplate must be a JPEG, PNG or WebP image")
    hint = (fields.get("hint") or "").strip() or None
    try:
        p = await run_in_threadpool(extract_nameplate, llm, data, media_type, hint)
    except NameplateInputError as exc:
        raise HTTPException(415, str(exc))
    except NameplateExtractionError:
        raise HTTPException(502, "Could not read the nameplate; try a clearer photo")
    notes = ([p.notes] if p.notes else []) + list(p.warnings)
    return NameplateOut(
        manufacturer=p.manufacturer,
        catalog_number=p.catalog_number,
        catalog_number_normalized=p.catalog_number_normalized,
        series=p.series,
        product_type=p.product_type,
        serial_number=p.serial_number,
        firmware=p.firmware,
        voltage=p.voltage,
        current=p.current,
        frequency=p.frequency,
        date_code=p.date_code,
        confidence=dict(p.field_confidence),
        overall_confidence=p.overall_confidence,
        unreadable_fields=list(p.unreadable_fields),
        notes=notes,
    )
