"""Ticket files and sample tickets on the server (brief 203).

POST   /tickets/{id}/files?name=&upload_id=     send one file as the raw request body (25 MB). A picture also gets a phone-size copy.
                                                A retry with the same ``upload_id`` returns the file already stored: a phone that lost its
                                                connection can send again without making a second copy.
GET    /ticket-attachments/{id}/link            a short-lived (5 minute) download link; ``?preview=true`` for the phone-size copy
GET    /public/ticket-files/{token}             the bytes for a valid link. The token is the access; it expires and is rate limited
DELETE /ticket-attachments/{id}                 remove = hide: the row and the bytes stay for audit, nothing shows or downloads again
POST   /plants/{plant_id}/tickets/samples       "Load sample tickets": a few made-up tickets labelled sample (once per plant)

Files live in the document store (``jobqueue.get_documents``: local disk in dev, S3 in production), under
``tickets/<tenant id>/<ticket id>/``: private, per tenant, never a public bucket link. Who may see a file is who may open its
ticket (row-level security): a restricted ticket's files are a 404 to everyone else. Read-only toward PLCs, MES and CMMS.
The link secret is ``FILE_LINK_SECRET`` (falls back to ``SUPABASE_JWT_SECRET``); with neither the routes answer 503.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from parser.core import clean_upload
from pydantic import BaseModel, Field

from ..core.rate_limit import InMemoryTokenBucket
from ..db import tenant_db
from ..deps import require
from .tickets import TicketDetailOut, detail_out

router = APIRouter(tags=["tickets"])
public_router = APIRouter(tags=["tickets"])
log = logging.getLogger("api.ticket_files")

MAX_BYTES = 25 * 1024 * 1024
LINK_SECONDS = 300
PREVIEW_PX = 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
INLINE_TYPES = IMAGE_TYPES
PUBLIC_PER_MIN = 120
_bucket = InMemoryTokenBucket()


class LinkOut(BaseModel):
    url: str = Field(description="Path on this API; open it within 5 minutes")
    expires_at: datetime
    name: str
    mime: str


class SamplesIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


# ---- signed links (pure; tested without a database) -------------------------------------------------------------

def _secret() -> bytes:
    s = os.environ.get("FILE_LINK_SECRET") or os.environ.get("SUPABASE_JWT_SECRET")
    if not s:
        raise HTTPException(503, "File links are not configured (FILE_LINK_SECRET).")
    return s.encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_link(*, tenant_id: str, key: str, name: str, mime: str, now: Optional[float] = None, ttl: int = LINK_SECONDS) -> tuple[str, float]:
    exp = (now if now is not None else time.time()) + ttl
    body = _b64(json.dumps({"t": str(tenant_id), "k": key, "n": name, "m": mime, "e": exp}, separators=(",", ":")).encode())
    return f"{body}.{_b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())}", exp


def read_link(token: str, *, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The claims of a valid, unexpired token; None for anything else (one answer, so a token cannot be probed)."""
    try:
        body, sig = token.split(".", 1)
        if not hmac.compare_digest(_b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest()), sig):
            return None
        claims = json.loads(_unb64(body))
    except HTTPException:
        raise
    except Exception:
        return None
    if float(claims.get("e", 0)) <= (now if now is not None else time.time()):
        return None
    if not str(claims.get("k", "")).startswith(f"tickets/{claims.get('t')}/"):
        return None
    return claims


def safe_name(name: str) -> str:
    base = re.sub(r"[^\w.\- ]+", "_", name.replace("\\", "/").split("/")[-1]).strip(" .") or "file"
    return base[:120]


def make_preview(data: bytes, mime: str) -> Optional[bytes]:
    """A phone-size JPEG of a picture; None when it is not a picture (or cannot be read). The full picture is kept beside it."""
    if mime not in IMAGE_TYPES:
        return None
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((PREVIEW_PX, PREVIEW_PX))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=80)
            return out.getvalue()
    except Exception:
        log.info("preview_failed", extra={"event": "ticket_preview_failed"})
        return None


def _repo():
    from store import tickets

    return tickets


def _docs():
    from jobqueue import get_documents

    return get_documents()


def _need(principal: Any, scope: str) -> None:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")


def _by(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), name.strip()


# ---- routes -----------------------------------------------------------------------------------------------------

@router.post("/tickets/{ticket_id}/files", response_model=TicketDetailOut, status_code=201)
async def upload_file(ticket_id: UUID, request: Request, name: str = Query(min_length=1, max_length=200),
                      your_name: str = Query(min_length=1, max_length=120), upload_id: Optional[str] = Query(default=None, min_length=8, max_length=80),
                      principal=Depends(require("plant:write"))) -> TicketDetailOut:
    from store.errors import StoreInvalidInput

    _need(principal, "plant:write")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise StoreInvalidInput("That file is over 25 MB. Send a smaller file.", details={"ticket_code": "TICKET_FILE_TOO_LARGE", "limit": MAX_BYTES})
    data = await request.body()
    mime = (request.headers.get("content-type") or "application/octet-stream").split(";")[0].strip().lower()[:120]
    fname = safe_name(name)
    repo = _repo()
    with tenant_db(principal) as s:
        if upload_id:
            have = repo.find_upload(s, ticket_id, upload_id)
            if have is not None:
                return detail_out(repo.get(s, ticket_id))
        repo.get(s, ticket_id)            # 404 first for a ticket the caller may not open, before any byte is stored
        if not data:
            raise StoreInvalidInput(f"{fname} is empty.", details={"ticket_code": "TICKET_FILE_EMPTY"})
        if len(data) > MAX_BYTES:
            raise StoreInvalidInput(f"{fname} is over 25 MB. Send a smaller file.", details={"ticket_code": "TICKET_FILE_TOO_LARGE", "limit": MAX_BYTES})
        data = await run_in_threadpool(clean_upload, data)   # briefs 323, 332: no hidden data, stored or previewed
        base = f"tickets/{principal.tenant_id}/{ticket_id}/{uuid4().hex}"
        key, preview_key = f"{base}-{fname}", None
        docs = _docs()
        docs.put(key, str(principal.tenant_id), data)
        small = make_preview(data, mime)
        if small is not None:
            preview_key = f"{base}-preview.jpg"
            docs.put(preview_key, str(principal.tenant_id), small)
        repo.record_upload(s, ticket_id, _by(principal, your_name), name=fname, mime=mime, size_bytes=len(data), storage_key=key,
                           preview_key=preview_key, upload_id=upload_id)
        out = detail_out(repo.get(s, ticket_id))
    log.info("ticket_file_added", extra={"event": "ticket_file_added", "size": len(data)})
    return out


@router.get("/ticket-attachments/{attachment_id}/link", response_model=LinkOut)
def file_link(attachment_id: UUID, preview: bool = False, principal=Depends(require("plant:read"))) -> LinkOut:
    _need(principal, "plant:read")
    with tenant_db(principal) as s:
        f = _repo().attachment_file(s, attachment_id)
    key = f["preview_key"] if preview and f["preview_key"] else f["storage_key"]
    is_preview = key == f["preview_key"]
    mime = "image/jpeg" if is_preview else f["mime"]
    token, exp = sign_link(tenant_id=str(principal.tenant_id), key=key, name=f["name"], mime=mime)
    return LinkOut(url=f"/public/ticket-files/{token}", expires_at=datetime.fromtimestamp(exp, tz=timezone.utc), name=f["name"], mime=mime)


@public_router.get("/public/ticket-files/{token}")
def download(token: str, request: Request) -> Response:
    ip = request.client.host if request.client else "unknown"
    ok, _ = _bucket.take(f"ticket-files:{ip}", PUBLIC_PER_MIN, PUBLIC_PER_MIN / 60.0)
    if not ok:
        raise HTTPException(429, "Too many requests. Try again in a minute.")
    claims = read_link(token)
    if claims is None:
        raise HTTPException(404, "This link is not valid or has expired.")
    from jobqueue.errors import DocumentNotFound

    try:
        data = _docs().get(claims["k"], claims["t"])
    except DocumentNotFound:
        raise HTTPException(404, "This link is not valid or has expired.") from None
    mime = claims["m"] if claims["m"] in INLINE_TYPES else "application/octet-stream"
    disp = "inline" if claims["m"] in INLINE_TYPES else "attachment"
    fname = safe_name(claims["n"]).encode("ascii", "replace").decode()
    return Response(data, media_type=mime, headers={"Content-Disposition": f'{disp}; filename="{fname}"', "Cache-Control": "private, no-store",
                                                    "X-Content-Type-Options": "nosniff"})


@router.delete("/ticket-attachments/{attachment_id}", response_model=TicketDetailOut)
def hide_file(attachment_id: UUID, your_name: str = Query(min_length=1, max_length=120), principal=Depends(require("plant:write"))) -> TicketDetailOut:
    from store import routing

    _need(principal, "plant:write")
    repo = _repo()
    with tenant_db(principal) as s:
        return detail_out(repo.hide_attachment(s, attachment_id, _by(principal, your_name), admin=routing.is_admin(s)))


@router.post("/plants/{plant_id}/tickets/samples", response_model=list[TicketDetailOut], status_code=201)
def load_samples(plant_id: UUID, body: SamplesIn, principal=Depends(require("plant:write"))) -> list[TicketDetailOut]:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return [detail_out(t) for t in _repo().load_samples(s, plant_id, _by(principal, body.your_name))]
