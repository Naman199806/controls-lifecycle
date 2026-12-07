"""Ingest API. Uploaded bytes are held in memory only, never written to disk."""

from __future__ import annotations

import hmac
import os
from pathlib import PurePath

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from python_multipart.multipart import MultipartParser, parse_options_header

from .registry import NotImplementedYet, ParserError, REGISTRY, WrongContent
from .schemas import IngestResponse

MAX_BYTES = 25 * 1024 * 1024
MULTIPART_OVERHEAD = 64 * 1024  # boundaries and headers on top of the file itself

app = FastAPI(title="Controls Lifecycle Ingest API", version="0.1.0")


@app.exception_handler(RequestValidationError)
async def _validation_as_string(request: Request, exc: RequestValidationError) -> JSONResponse:
    parts = []
    for e in exc.errors()[:5]:
        loc = ".".join(str(x) for x in e.get("loc", ()) if x != "body")
        parts.append(f"{loc}: {e.get('msg', 'invalid')}" if loc else str(e.get("msg", "invalid")))
    return JSONResponse(status_code=422, content={"detail": "; ".join(parts) or "Invalid request"})


@app.exception_handler(Exception)
async def _no_stack_traces(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


def _check_auth(request: Request) -> None:
    expected = os.environ.get("INGEST_API_KEY")
    if not expected:
        if os.environ.get("APP_ENV") == "dev":
            return
        raise HTTPException(503, "Server auth is not configured (set INGEST_API_KEY)")
    supplied = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Invalid or missing X-API-Key")


async def _read_upload(request: Request) -> tuple[str, bytes]:
    """Stream the multipart body into memory, enforcing the size cap as bytes arrive."""
    ctype, params = parse_options_header(request.headers.get("content-type", ""))
    if ctype != b"multipart/form-data" or b"boundary" not in params:
        raise HTTPException(400, "Expected multipart/form-data upload with a 'file' field")

    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES + MULTIPART_OVERHEAD:
        raise HTTPException(413, "File too large (25 MB max)")

    state = {"hdr": b"", "val": b"", "headers": {}, "is_file": False, "filename": None, "found": False}
    chunks: list[bytes] = []
    size = 0

    def on_header_field(data, start, end):
        state["hdr"] += data[start:end]

    def on_header_value(data, start, end):
        state["val"] += data[start:end]

    def on_header_end():
        state["headers"][state["hdr"].lower()] = state["val"]
        state["hdr"] = state["val"] = b""

    def on_headers_finished():
        disp = state["headers"].get(b"content-disposition", b"")
        _, p = parse_options_header(disp)
        state["is_file"] = p.get(b"name") == b"file" and not state["found"]
        if state["is_file"]:
            state["found"] = True
            fn = p.get(b"filename", b"")
            state["filename"] = fn.decode("utf-8", "replace")

    def on_part_data(data, start, end):
        nonlocal size
        if state["is_file"]:
            size += end - start
            if size > MAX_BYTES:
                raise HTTPException(413, "File too large (25 MB max)")
            chunks.append(data[start:end])

    def on_part_end():
        state["headers"] = {}
        state["is_file"] = False

    parser = MultipartParser(params[b"boundary"], {
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
    })
    try:
        async for chunk in request.stream():
            parser.write(chunk)
        parser.finalize()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "Malformed multipart body")

    if not state["found"] or not state["filename"]:
        raise HTTPException(400, "Missing 'file' upload field")
    return state["filename"], b"".join(chunks)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/ingest/file", response_model=IngestResponse)
async def ingest_file(request: Request) -> IngestResponse:
    _check_auth(request)
    filename, data = await _read_upload(request)

    ext = PurePath(filename.replace("\\", "/")).suffix.lower()
    handler = REGISTRY.get(ext)
    if handler is None:
        raise HTTPException(415, f"Unsupported file type '{ext or filename}'. Accepted: {', '.join(sorted(REGISTRY))}")
    try:
        return handler(data)
    except WrongContent as exc:
        raise HTTPException(415, str(exc))
    except ParserError as exc:
        raise HTTPException(422, str(exc))
    except NotImplementedYet as exc:
        raise HTTPException(501, str(exc))


from .routes_v2 import router as _v2_router  # noqa: E402

app.include_router(_v2_router)
