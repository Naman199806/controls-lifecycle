"""Shared request dependencies: auth, streaming upload reader, LLM client.Shared auth and in-memory multipart upload helpers. Uploaded bytes never touch disk."""

from __future__ import annotations

import hmac
import os

from ai.core.config import get_llm
from ai.core.llm import LLMClient
from fastapi import HTTPException, Request
from python_multipart.multipart import MultipartParser, parse_options_header

MAX_BYTES = 25 * 1024 * 1024
MULTIPART_OVERHEAD = 64 * 1024  # boundaries and headers on top of the file itself
MAX_FIELD_BYTES = 8 * 1024  # small text form fields (e.g. nameplate hint)


def check_auth(request: Request) -> None:
    expected = os.environ.get("INGEST_API_KEY")
    if not expected:
        if os.environ.get("APP_ENV") == "dev":
            return
        raise HTTPException(503, "Server auth is not configured (set INGEST_API_KEY)")
    supplied = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(401, "Invalid or missing X-API-Key")


def _too_large(max_bytes: int) -> HTTPException:
    return HTTPException(413, f"File too large ({max_bytes // (1024 * 1024)} MB max)")


async def read_upload(
    request: Request, max_bytes: int = MAX_BYTES, fields: tuple[str, ...] = ()
) -> tuple[str, bytes, dict[str, str]]:
    """Stream the multipart body into memory, enforcing the size cap as bytes arrive.

    Returns (filename, file bytes, {field: text}) for the requested small text fields.
    """
    ctype, params = parse_options_header(request.headers.get("content-type", ""))
    if ctype != b"multipart/form-data" or b"boundary" not in params:
        raise HTTPException(400, "Expected multipart/form-data upload with a 'file' field")

    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes + MULTIPART_OVERHEAD:
        raise _too_large(max_bytes)

    wanted = {f.encode() for f in fields}
    state = {"hdr": b"", "val": b"", "headers": {}, "kind": None, "name": None,
             "filename": None, "found": False}
    chunks: list[bytes] = []
    field_chunks: dict[bytes, bytearray] = {}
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
        name = p.get(b"name")
        state["kind"] = None
        if name == b"file" and not state["found"]:
            state["kind"] = "file"
            state["found"] = True
            state["filename"] = p.get(b"filename", b"").decode("utf-8", "replace")
        elif name in wanted:
            state["kind"] = "field"
            state["name"] = name
            field_chunks.setdefault(name, bytearray())

    def on_part_data(data, start, end):
        nonlocal size
        if state["kind"] == "file":
            size += end - start
            if size > max_bytes:
                raise _too_large(max_bytes)
            chunks.append(data[start:end])
        elif state["kind"] == "field":
            buf = field_chunks[state["name"]]
            buf += data[start:end]
            if len(buf) > MAX_FIELD_BYTES:
                raise HTTPException(413, f"Form field '{state['name'].decode()}' too large")

    def on_part_end():
        state["headers"] = {}
        state["kind"] = None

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
    texts = {k.decode(): bytes(v).decode("utf-8", "replace") for k, v in field_chunks.items()}
    return state["filename"], b"".join(chunks), texts


def get_llm_dep() -> LLMClient:
    """LLM client for AI routes (overridden with FakeLLM in tests). 503 when not configured."""
    try:
        return get_llm()
    except Exception:
        raise HTTPException(503, "AI provider not configured")
