"""build_cad_part: one draft CAD part -> STEP, STL, GLB and a PDF drawing in object storage (brief 83).

The geometry is built by code (``cad`` package, build123d / Open CASCADE) from the part's stored, validated
parameters; no model is called here. Files go to the document store under ``cad/<part>/<params hash>/``
and their refs are recorded on the part only when the parameters did not change while it was building
(the store compares the hash), so a stale build can never be approved. Needs the worker's ``cad`` extra;
without it the job fails permanently with CAD_BUILD_UNAVAILABLE and the part shows why.
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Any, Callable, Optional
from uuid import UUID

from jobqueue.errors import PermanentJobError

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job

KIND = "build_cad_part"


def _slug(title: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()
    return (s or "part")[:60]


def build_part(engine, tenant_id: str | UUID, user_id: str | UUID, part_id: str | UUID, *,
               session: Optional[Callable[..., Any]] = None, repo: Any = None, documents: Any = None) -> dict:
    """Build and store the files for one draft part. Returns counts and refs (no file contents)."""
    import cad
    import store

    session = session or store.tenant_session
    if repo is None:
        from store import cad_parts as repo
    documents = documents or deps.documents()
    pid = UUID(str(part_id))
    tenant = str(tenant_id)

    with session(engine, tenant_id, user_id) as s:
        part = repo.get(s, pid)
    if part.status != "draft":
        return {"part_id": str(pid), "applied": False, "reason": "approved parts are not rebuilt"}
    built_hash = part.params_hash

    def fail(code: str, message: str) -> PermanentJobError:
        with session(engine, tenant_id, user_id) as s:
            repo.record_build_failed(s, pid, built_hash=built_hash, code=code, message=message)
        logs.log_event("cad_build_failed", logging.WARNING, code=code)
        return PermanentJobError(message, code)

    try:
        template = cad.get_template(part.template)
        if template.version != part.template_version:
            raise fail("CAD_TEMPLATE_CHANGED",
                       f"The {template.label} template changed (v{part.template_version} -> v{template.version}): "
                       "save the parameters again to re-run the checks")
        out = cad.build_outputs(part.template, part.parameters, title=part.title, part_id=str(pid))
    except cad.CadError as exc:
        raise fail(exc.code, exc.message or exc.code) from None

    base = f"cad/{pid}/{built_hash[:16]}/{_slug(part.title)}"
    refs: dict[str, dict[str, Any]] = {}
    for kind, data in out.files.items():
        ref = f"{base}.{kind}"
        documents.put(ref, tenant, data)          # storage errors are retryable job errors
        refs[kind] = {"ref": ref, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    info = {"volume_mm3": out.volume_mm3, "bbox_mm": list(out.bbox_mm)}
    with session(engine, tenant_id, user_id) as s:
        _, applied = repo.record_build(s, pid, built_hash=built_hash, files=refs, info=info)
    logs.log_event("cad_build_done", applied=applied, template=part.template)
    return {"part_id": str(pid), "applied": applied, "files": sorted(refs), **info,
            **({} if applied else {"reason": "the parameters changed while building; build again"})}


@app.task(bind=True, name="worker.build_cad_part", acks_late=True)
def build_cad_part(self, part_id: str, user_id: str, request_id: str, tenant_id: str,
                   job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        return build_part(_store_engine(), tenant_id, user_id, part_id)
    return run_job(self, KIND, job_id, request_id, tenant_id, work)


__all__ = ["KIND", "build_cad_part", "build_part"]
