"""convert_machine_model: one uploaded STEP / IGES model -> three light GLB levels in object storage (brief 314).

The source is only read; the conversion runs in a limited child process (``cad.convert_model``). A result is recorded
only while its source is still the machine's latest upload. Without the CAD kernel (the worker's ``cad`` extra) the
job fails permanently with CAD_BUILD_UNAVAILABLE and the model row says why.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any, Callable, Optional
from uuid import UUID

from jobqueue.errors import PermanentJobError

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job

KIND = "convert_machine_model"


def convert_model(engine, tenant_id: str | UUID, user_id: str | UUID, machine_id: str | UUID, sha256: str, *,
                  session: Optional[Callable[..., Any]] = None, repo: Any = None, documents: Any = None) -> dict:
    """Convert and store the levels of one upload. Returns counts (no file contents)."""
    import cad
    import store

    session = session or store.tenant_session
    if repo is None:
        from store import machine_models as repo
    documents = documents or deps.documents()
    mid = UUID(str(machine_id))
    tenant = str(tenant_id)
    stale = {"machine_id": str(mid), "applied": False, "reason": "a newer model was uploaded"}

    with session(engine, tenant_id, user_id) as s:
        model = repo.get(s, mid)
    if model.source_sha256 != sha256:
        return stale
    data = documents.get(model.source_ref, tenant)            # storage errors are retryable job errors
    try:
        made = cad.convert_model(model.file_name, data)
    except cad.CadError as exc:
        with session(engine, tenant_id, user_id) as s:
            repo.record_failed(s, mid, sha256, code=exc.code, message=exc.message or exc.code)
        logs.log_event("cad_model_failed", logging.WARNING, code=exc.code)
        raise PermanentJobError(exc.message or exc.code, exc.code) from None

    lods = []
    for level, lod in enumerate(made.lods):
        ref = f"models/{mid}/{sha256[:16]}-lod{level}.glb"
        documents.put(ref, tenant, lod.glb)
        lods.append({"ref": ref, "bytes": len(lod.glb), "triangles": lod.triangles,
                     "sha256": hashlib.sha256(lod.glb).hexdigest()})
    with session(engine, tenant_id, user_id) as s:
        applied = repo.record_ready(s, mid, sha256, lods=lods, size_mm=list(made.size_mm))
    if not applied:
        return stale
    logs.log_event("cad_model_done", bytes=sum(x["bytes"] for x in lods))
    return {"machine_id": str(mid), "applied": True, "size_mm": list(made.size_mm),
            "lods": [{"bytes": x["bytes"], "triangles": x["triangles"]} for x in lods]}


@app.task(bind=True, name="worker.convert_machine_model", acks_late=True)
def convert_machine_model(self, machine_id: str, sha256: str, user_id: str, request_id: str, tenant_id: str,
                          job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        return convert_model(_store_engine(), tenant_id, user_id, machine_id, sha256)
    return run_job(self, KIND, job_id, request_id, tenant_id, work)


__all__ = ["KIND", "convert_machine_model", "convert_model"]
