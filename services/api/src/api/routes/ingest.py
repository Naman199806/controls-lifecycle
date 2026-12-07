"""POST /ingest/file: controller file upload -> installed base."""
from __future__ import annotations

from pathlib import PurePath

from fastapi import APIRouter, HTTPException, Request

from ..deps import check_auth, read_upload
from ..schemas import IngestResponse
from .ingest_registry import REGISTRY, NotImplementedYet, ParserError, WrongContent

router = APIRouter(tags=["ingest"])


@router.post("/ingest/file", response_model=IngestResponse)
async def ingest_file(request: Request) -> IngestResponse:
    check_auth(request)
    filename, data, _ = await read_upload(request)

    ext = PurePath(filename.replace("\\", "/")).suffix.lower()
    handler = REGISTRY.get(ext)
    if handler is None:
        accepted = ", ".join(sorted(REGISTRY))
        raise HTTPException(415, f"Unsupported file type '{ext or filename}'. Accepted: {accepted}")
    try:
        return handler(data)
    except WrongContent as exc:
        raise HTTPException(415, str(exc))
    except ParserError as exc:
        raise HTTPException(422, str(exc))
    except NotImplementedYet as exc:
        raise HTTPException(501, str(exc))
