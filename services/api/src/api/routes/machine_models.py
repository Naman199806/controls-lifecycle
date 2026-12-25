"""A machine's 3D model (brief 314): upload STEP / IGES, the worker makes light GLB, the line view reads it.

GET    /machine-models                    every machine with an upload: state and the levels of detail it has
POST   /machines/{machine_id}/model       upload or replace the model (202 + job_id)
GET    /machines/{machine_id}/model.glb   one level of detail: ?lod=0 (finest) .. 2
DELETE /machines/{machine_id}/model       take the model off the machine
PUT    /machines/{machine_id}/model/turn  which way it faces: quarter turns, clockwise seen from above (brief 318)

The file is untrusted: its size and first line are checked here, and the worker opens it in a limited child process.
It is only read, never changed. Read-only toward plant systems.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import read_upload, require
from .jobs import JobAccepted, _accept, _idem

router = APIRouter(tags=["machine-models"])

JOB_KIND = "convert_machine_model"


class LodOut(BaseModel):
    lod: int
    bytes: int
    triangles: int


class MachineModelOut(BaseModel):
    machine_id: UUID
    file_name: str
    state: Literal["queued", "ready", "failed"]
    error_code: Optional[str] = None
    error: Optional[str] = None
    job_id: Optional[str] = None
    lods: list[LodOut]
    """Empty until a conversion worked; a newer upload keeps the previous levels until its own are ready."""
    size_mm: Optional[list[float]] = None
    uploaded_at: Optional[datetime] = None
    built_at: Optional[datetime] = None
    turn_deg: int = 0
    tip_x_deg: int = 0
    tip_z_deg: int = 0


class TurnIn(BaseModel):
    turn_deg: Literal[0, 90, 180, 270]


class TipIn(BaseModel):
    tip_x_deg: Literal[0, 90, 180, 270]
    tip_z_deg: Literal[0, 90, 180, 270]


class MachineModelList(BaseModel):
    items: list[MachineModelOut]


Shape = Literal["filler", "press", "labeller", "robot", "cnc", "oven", "tank", "conveyor", "table", "gate",
                "case_packer", "palletizer", "wrapper", "cabinet", "generic", "block"]


class ShapeIn(BaseModel):
    shape: Optional[Shape]
    """Required; null gives the choice back to the rule."""


class MachineShapeOut(BaseModel):
    machine_id: UUID
    category: str
    shape: Optional[Shape] = None
    set_by_name: Optional[str] = None
    set_at: Optional[datetime] = None


class MachineShapeList(BaseModel):
    items: list[MachineShapeOut]


def _repo():
    from store import machine_models

    return machine_models


def _shapes():
    from store import machine_shapes

    return machine_shapes


def _shape(m) -> MachineShapeOut:
    return MachineShapeOut(machine_id=m.machine_id, category=m.category, shape=m.shape, set_by_name=m.set_by_name,
                           set_at=m.set_at)


@router.get("/machines/{machine_id}/line-shapes", response_model=MachineShapeList)
def line_shapes(machine_id: UUID, principal=Depends(require("plant:read"))) -> MachineShapeList:
    with tenant_db(principal) as s:
        return MachineShapeList(items=[_shape(m) for m in _shapes().list_line(s, machine_id)])


@router.put("/machines/{machine_id}/shape", response_model=MachineShapeOut)
def set_shape(machine_id: UUID, body: ShapeIn, principal=Depends(require("plant:write"))) -> MachineShapeOut:
    with tenant_db(principal) as s:
        return _shape(_shapes().set_shape(s, machine_id, body.shape,
                                          fallback_name=principal.email or principal.user_id))


def _out(m) -> MachineModelOut:
    lods = [LodOut(lod=i, bytes=x["bytes"], triangles=x["triangles"]) for i, x in enumerate(m.lods)]
    return MachineModelOut(machine_id=m.machine_id, file_name=m.file_name, state=m.state, error_code=m.error_code,
                           error=m.error, job_id=m.job_id, lods=lods, size_mm=m.size_mm, uploaded_at=m.uploaded_at,
                           built_at=m.built_at, turn_deg=m.turn_deg,
                           tip_x_deg=m.tip_x_deg, tip_z_deg=m.tip_z_deg)


@router.get("/machine-models", response_model=MachineModelList)
def list_models(principal=Depends(require("plant:read"))) -> MachineModelList:
    with tenant_db(principal) as s:
        return MachineModelList(items=[_out(m) for m in _repo().list_all(s)])


@router.post("/machines/{machine_id}/model", status_code=202, response_model=JobAccepted)
async def upload_model(machine_id: UUID, request: Request, principal=Depends(require("plant:write")),
                       idempotency_key: Optional[str] = Header(default=None)) -> JobAccepted:
    import cad
    from jobqueue.documents import get_documents

    idem = _idem(idempotency_key)
    filename, data, _ = await read_upload(request, cad.MAX_MODEL_BYTES)
    fmt = cad.check_model_source(filename, data)                      # 415 / 413, before anything is stored
    sha = hashlib.sha256(data).hexdigest()
    ref = f"models/{machine_id}/{sha[:16]}.{fmt}"

    def save():
        with tenant_db(principal) as s:
            _repo().set_upload(s, machine_id, file_name=filename, source_ref=ref, sha256=sha, size=len(data))
            get_documents().put(ref, principal.tenant_id, data)       # a storage error rolls the row back

    await run_in_threadpool(save)
    accepted = await _accept(JOB_KIND, {"machine_id": str(machine_id), "sha256": sha, "user_id": principal.user_id},
                             idem, principal.tenant_id)

    def remember():
        with tenant_db(principal) as s:
            _repo().set_job(s, machine_id, accepted.job_id)

    await run_in_threadpool(remember)
    return accepted


@router.get("/machines/{machine_id}/model.glb", response_class=Response,
            responses={200: {"content": {"model/gltf-binary": {}}}})
def download_model(machine_id: UUID, lod: int = Query(default=0, ge=0, le=2),
                   principal=Depends(require("plant:read"))) -> Response:
    from jobqueue.documents import get_documents

    with tenant_db(principal) as s:
        model = _repo().get(s, machine_id)
    if lod >= len(model.lods):
        raise HTTPException(404, "This machine has no converted 3D model yet")
    data = get_documents().get(model.lods[lod]["ref"], principal.tenant_id)
    return Response(content=data, media_type="model/gltf-binary",
                    headers={"Cache-Control": "private, max-age=300"})


@router.put("/machines/{machine_id}/model/turn", response_model=MachineModelOut)
def turn_model(machine_id: UUID, body: TurnIn, principal=Depends(require("plant:write"))) -> MachineModelOut:
    with tenant_db(principal) as s:
        _repo().set_turn(s, machine_id, body.turn_deg)
        return _out(_repo().get(s, machine_id))


@router.put("/machines/{machine_id}/model/tip", response_model=MachineModelOut)
def tip_model(machine_id: UUID, body: TipIn, principal=Depends(require("plant:write"))) -> MachineModelOut:
    with tenant_db(principal) as s:
        _repo().set_tip(s, machine_id, body.tip_x_deg, body.tip_z_deg)
        return _out(_repo().get(s, machine_id))


@router.delete("/machines/{machine_id}/model", status_code=204)
def delete_model(machine_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    with tenant_db(principal) as s:
        _repo().delete(s, machine_id)
    return Response(status_code=204)
