"""Async job endpoints: upload -> 202 + job_id, poll GET /jobs/{id}.

File bytes go to the DocumentStore (never the broker); the job carries only a document ref.
Read-only toward plant systems.
"""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path, PurePath
from typing import Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from worker import deps as worker_deps
from worker.status import JobStatus
from worker.submit import get_status, submit

from ..core import get_request_id, tenant_id_var
from ..deps import MAX_BYTES, check_auth, read_upload

NAMEPLATE_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_TENANT = "default"
_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(check_auth)])


class JobAccepted(BaseModel):
    job_id: str
    state: str


def _tenant() -> str:
    return tenant_id_var.get() or DEFAULT_TENANT


def _idem(key: Optional[str]) -> Optional[str]:
    if key is not None and not (1 <= len(key) <= 200):
        raise HTTPException(400, "Idempotency-Key must be 1-200 characters")
    return key


def _store_document(data: bytes, filename: str, tenant: str) -> str:
    """Save bytes via the worker's DocumentStore and return the document ref."""
    ext = re.sub(r"[^a-z0-9.]", "", PurePath(filename).suffix.lower())[:10]
    ref = f"{uuid.uuid4().hex}{ext}"
    store = worker_deps.documents()
    if hasattr(store, "put"):
        store.put(ref, tenant, data)
    elif hasattr(store, "root"):  # LocalDocumentStore (dev); layout <root>/<tenant>/<ref>
        folder = Path(store.root) / tenant
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ref).write_bytes(data)
    else:
        raise HTTPException(503, "Document storage does not support uploads")
    return ref


async def _accept(kind: str, params: dict, idem: Optional[str]) -> JobAccepted:
    job_id = await run_in_threadpool(
        lambda: submit(kind, params, request_id=get_request_id() or "", tenant_id=_tenant(),
                       idempotency_key=idem))
    return JobAccepted(job_id=job_id, state="queued")


@router.post("/ingest", status_code=202, response_model=JobAccepted)
async def jobs_ingest(request: Request, idempotency_key: Optional[str] = Header(None)):
    idem = _idem(idempotency_key)
    filename, data, _ = await read_upload(request, MAX_BYTES)
    ref = await run_in_threadpool(_store_document, data, filename, _tenant())
    return await _accept("ingest_file", {"document_ref": ref, "filename": filename}, idem)


@router.post("/nameplate", status_code=202, response_model=JobAccepted)
async def jobs_nameplate(request: Request, idempotency_key: Optional[str] = Header(None)):
    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, NAMEPLATE_MAX_BYTES, fields=("hint",))
    media = _MEDIA.get(PurePath(filename).suffix.lower())
    if media is None:
        raise HTTPException(415, "Nameplate image must be PNG, JPEG or WebP")
    ref = await run_in_threadpool(_store_document, data, filename, _tenant())
    return await _accept("extract_nameplate",
                         {"document_ref": ref, "media_type": media, "hint": fields.get("hint") or None}, idem)


@router.get("/{job_id}", response_model=JobStatus)
async def jobs_get(job_id: str):
    status = await run_in_threadpool(get_status, job_id, _tenant())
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
