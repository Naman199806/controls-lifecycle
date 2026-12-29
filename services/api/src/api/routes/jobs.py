"""Async job endpoints: upload -> 202 + job_id, poll GET /jobs/{id}.

File bytes go to the DocumentStore (never the broker); the job carries only a document ref.
Read-only toward plant systems.
"""
from __future__ import annotations

import os
import re
import uuid
from pathlib import PurePath
from typing import Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from jobqueue import JobStatus, get_documents, get_status, submit

from ai.core import switch as ai_switch

from .. import key_lines
from ..core.ai_switch import AiOffHTTP
from ..core import get_request_id
from ..db import tenant_db
from ..deps import MAX_BYTES, Principal, read_upload, require

NAMEPLATE_MAX_BYTES = 10 * 1024 * 1024
_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobAccepted(BaseModel):
    job_id: str
    state: str


def _idem(key: Optional[str]) -> Optional[str]:
    if key is not None and not (1 <= len(key) <= 200):
        raise HTTPException(400, "Idempotency-Key must be 1-200 characters")
    return key


def _store_document(data: bytes, filename: str, tenant: str) -> str:
    """Save bytes to the shared DocumentStore and return the document ref."""
    ext = re.sub(r"[^a-z0-9.]", "", PurePath(filename).suffix.lower())[:10]
    ref = f"{uuid.uuid4().hex}{ext}"
    get_documents().put(ref, tenant, data)
    return ref


def _note_job(principal: Principal, job_id: str) -> None:
    """Brief 371: remember which key sent the file, so a key tied to lines reads only its own jobs."""
    from store import api_keys

    with tenant_db(principal) as s:
        api_keys.note_job(s, key_lines.key_id(principal), job_id)


def _sent_by(principal: Principal, job_id: str) -> bool:
    from store import api_keys

    with tenant_db(principal) as s:
        return api_keys.sent_job(s, key_lines.key_id(principal), job_id)


async def _accept(kind: str, params: dict, idem: Optional[str], tenant: str) -> JobAccepted:
    job_id = await run_in_threadpool(
        lambda: submit(kind, params, request_id=get_request_id() or "", tenant_id=tenant,
                       idempotency_key=idem))
    return JobAccepted(job_id=job_id, state="queued")


@router.post("/ingest", status_code=202, response_model=JobAccepted)
async def jobs_ingest(request: Request, idempotency_key: Optional[str] = Header(None),
                      principal: Principal = Depends(require("ingest:write"))):
    idem = _idem(idempotency_key)
    filename, data, _ = await read_upload(request, MAX_BYTES)
    ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
    if idem is not None and key_lines.lines(principal) is not None:
        idem = f"{principal.key_id}:{idem}"[:200]      # the same file from another key is that key's own job
    accepted = await _accept("ingest_file", {"document_ref": ref, "filename": filename}, idem,
                             principal.tenant_id)
    if key_lines.key_id(principal) is not None:
        await run_in_threadpool(_note_job, principal, accepted.job_id)
    return accepted


@router.post("/nameplate", status_code=202, response_model=JobAccepted)
async def jobs_nameplate(request: Request, idempotency_key: Optional[str] = Header(None),
                         principal: Principal = Depends(require("ingest:write"))):
    if not principal.has_scope("ai:use"):
        raise HTTPException(403, "Missing scope: ai:use")
    if await run_in_threadpool(ai_switch.is_off):
        raise AiOffHTTP()
    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, NAMEPLATE_MAX_BYTES, fields=("hint",))
    media = _MEDIA.get(PurePath(filename).suffix.lower())
    if media is None:
        raise HTTPException(415, "Nameplate image must be PNG, JPEG or WebP")
    ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
    return await _accept("extract_nameplate",
                         {"document_ref": ref, "media_type": media, "hint": fields.get("hint") or None}, idem,
                         principal.tenant_id)


@router.get("/{job_id}", response_model=JobStatus)
async def jobs_get(job_id: str, principal: Principal = Depends(require("jobs:read"))):
    status = await run_in_threadpool(get_status, job_id, principal.tenant_id)
    if status is not None and key_lines.lines(principal) is not None \
            and not await run_in_threadpool(_sent_by, principal, job_id):
        status = None
    if status is None:
        raise HTTPException(404, "Job not found")
    return status


def register_readiness(app: FastAPI) -> None:
    """Add a Redis ping to /ready when REDIS_URL is set."""
    url = os.environ.get("REDIS_URL")
    if not url:
        return

    def redis_ok() -> bool:
        import redis
        return bool(redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2).ping())

    app.state.readiness.register("redis", redis_ok)
