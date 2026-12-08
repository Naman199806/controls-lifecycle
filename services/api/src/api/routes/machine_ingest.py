"""POST /machines/{id}/ingest: upload a project file whose devices land on a machine (api-contract-v3).

GET /machines/{id}/robot: the robot section of the machine page, from uploaded robot exports (brief 74).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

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


# --- GET /machines/{id}/robot: robot programs, controller, I/O and last alarms (brief 74) -------------
# Built only from files the plant exported and uploaded (document.metadata); nothing talks to a robot.

LAST_ALARMS = 10
MAX_LIST = 500


class RobotController(BaseModel):
    vendor: str
    robot_name: Optional[str] = None
    controller_model: Optional[str] = None
    robot_model: Optional[str] = None
    software_version: Optional[str] = None
    file: Optional[str] = None


class RobotProgramOut(BaseModel):
    vendor: str
    name: str
    kind: str
    module: Optional[str] = None
    comment: Optional[str] = None
    line_count: int = 0
    motion_count: int = 0
    io_count: int = 0
    calls: list[str] = []
    file: Optional[str] = None


class RobotSignalOut(BaseModel):
    vendor: str
    name: str
    kind: str
    direction: str
    comment: Optional[str] = None
    used_by: list[str] = []


class RobotAlarmOut(BaseModel):
    code: str
    text: str
    occurred_at: str
    severity: str
    raw_severity: Optional[str] = None


class RobotDocumentOut(BaseModel):
    id: UUID
    kind: str
    filename: Optional[str] = None
    created_at: datetime


class RobotSection(BaseModel):
    controllers: list[RobotController]
    programs: list[RobotProgramOut]
    io: list[RobotSignalOut]
    io_count: int
    called_routines: list[str]
    missing_routines: list[str]
    tools: list[str]
    work_objects: list[str]
    last_alarms: list[RobotAlarmOut]
    alarm_count: int
    alarms_by_severity: dict[str, int]
    documents: list[RobotDocumentOut]


def build_robot_section(docs: list) -> RobotSection:
    """Merge the machine's robot documents (newest first): newest file wins per program/controller."""
    controllers: dict[tuple, RobotController] = {}
    programs: dict[tuple, RobotProgramOut] = {}
    io: dict[tuple, RobotSignalOut] = {}
    tools: set[str] = set()
    wobjs: set[str] = set()
    alarms: dict[tuple, dict] = {}
    for d in docs:
        m = d.metadata or {}
        vendor = m.get("vendor") or ""
        if d.kind == "robot_alarm_csv":
            for a in m.get("alarms") or []:
                alarms.setdefault((a.get("code"), a.get("occurred_at")), a)
            continue
        if any(m.get(k) for k in ("controller_model", "robot_model", "software_version")):
            controllers.setdefault((vendor, m.get("robot_name")), RobotController(
                vendor=vendor, robot_name=m.get("robot_name"), controller_model=m.get("controller_model"),
                robot_model=m.get("robot_model"), software_version=m.get("software_version"), file=d.filename))
        for p in m.get("programs") or []:
            key = (vendor, (m.get("module") or "").lower(), str(p.get("name", "")).lower())
            programs.setdefault(key, RobotProgramOut(
                vendor=vendor, name=p.get("name", ""), kind=p.get("kind", "program"), module=m.get("module"),
                comment=p.get("comment"), line_count=p.get("line_count") or 0,
                motion_count=p.get("motion_count") or 0, io_count=len(p.get("io") or []),
                calls=list(p.get("calls") or []), file=d.filename))
        for sig in m.get("io") or []:
            key = (vendor, str(sig.get("name", "")).lower())
            cur = io.get(key)
            if cur is None:
                io[key] = RobotSignalOut(vendor=vendor, name=sig.get("name", ""), kind=sig.get("kind", ""),
                                         direction=sig.get("direction", ""), comment=sig.get("comment"),
                                         used_by=list(sig.get("used_by") or []))
            else:
                cur.used_by = sorted(set(cur.used_by) | set(sig.get("used_by") or []))
                cur.comment = cur.comment or sig.get("comment")
        tools.update(m.get("tools") or [])
        wobjs.update(m.get("work_objects") or [])

    prog_list = sorted(programs.values(), key=lambda p: (p.vendor, p.name.lower()))
    defined = {(p.vendor, p.name.lower()) for p in prog_list}
    called = {(p.vendor, c) for p in prog_list for c in p.calls}
    missing = sorted({c for v, c in called if (v, c.lower()) not in defined}, key=str.lower)
    alarm_list = sorted(alarms.values(), key=lambda a: a.get("occurred_at") or "", reverse=True)
    by_sev: dict[str, int] = {}
    for a in alarm_list:
        by_sev[a.get("severity") or "unknown"] = by_sev.get(a.get("severity") or "unknown", 0) + 1
    return RobotSection(
        controllers=list(controllers.values()),
        programs=prog_list[:MAX_LIST],
        io=sorted(io.values(), key=lambda s: (s.vendor, s.kind, s.name.lower()))[:MAX_LIST],
        io_count=len(io),
        called_routines=sorted({c for _, c in called}, key=str.lower),
        missing_routines=missing,
        tools=sorted(tools, key=str.lower), work_objects=sorted(wobjs, key=str.lower),
        last_alarms=[RobotAlarmOut(**{k: a.get(k) for k in RobotAlarmOut.model_fields}) for a in alarm_list[:LAST_ALARMS]],
        alarm_count=len(alarm_list), alarms_by_severity=by_sev,
        documents=[RobotDocumentOut(id=d.id, kind=d.kind, filename=d.filename, created_at=d.created_at) for d in docs],
    )


def _robot_docs(principal, machine_id: UUID) -> list:
    from store import documents

    with tenant_db(principal) as s:
        return documents.list_for_machine(s, machine_id)


@router.get("/machines/{machine_id}/robot", response_model=RobotSection)
async def machine_robot(machine_id: UUID, principal=Depends(require("plant:read"))) -> RobotSection:
    """Robot programs, controller, I/O map and last alarms from uploaded robot exports (read-only)."""
    docs = await run_in_threadpool(_robot_docs, principal, machine_id)
    return build_robot_section(docs)
