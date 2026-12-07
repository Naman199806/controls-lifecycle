"""POST /machines/{id}/ingest: upload a project file whose devices land on a machine (api-contract-v3)."""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool

from ..db import tenant_db
from ..deps import MAX_BYTES, read_upload, require
from .jobs import JobAccepted, _accept, _store_document

router = APIRouter(tags=["machines"])


def _check_machine(principal, machine_id: UUID) -> None:
    from store import machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)  # 404 for a missing or other-tenant machine


@router.post("/machines/{machine_id}/ingest", status_code=202, response_model=JobAccepted)
async def ingest_into_machine(
    machine_id: UUID,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None),
    principal=Depends(require("ingest:write")),
) -> JobAccepted:
    await run_in_threadpool(_check_machine, principal, machine_id)
    filename, data, _ = await read_upload(request, MAX_BYTES)
    ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
    params = {"document_ref": ref, "filename": filename, "machine_id": str(machine_id),
              "user_id": principal.user_id}
    return await _accept("ingest_into_machine", params, idempotency_key, principal.tenant_id)
