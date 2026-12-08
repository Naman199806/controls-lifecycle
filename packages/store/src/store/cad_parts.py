"""CAD part repository (brief 83): simple parts made from parametric templates, with DFM checks and files.

The caller (API) validates parameters and runs the checks with the cad package; this module stores what it
is given and guards the transitions: parameters change only on a draft (which drops the built files), a
build result is kept only when it was built from the current parameters (``params_hash``), and approval
needs every check passed and files built from the current parameters. The table enforces the same.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

TEMPLATES = ("sensor_bracket", "mounting_plate", "sensor_clamp", "guard_panel", "v_block")
STATUSES = ("draft", "approved")
BUILD_STATES = ("none", "queued", "ready", "failed")
FILE_KINDS = ("step", "stl", "glb", "pdf")


def params_hash(template: str, template_version: str, parameters: dict[str, Any]) -> str:
    """Stable fingerprint of what the geometry is built from."""
    blob = json.dumps({"t": template, "v": template_version, "p": parameters}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


@dataclass(frozen=True)
class PartIn:
    title: str
    template: str
    template_version: str
    parameters: dict[str, Any]
    quantity: int
    process: str
    material: str
    checks: list[dict[str, Any]]
    checks_version: str
    checks_passed: bool
    origin: str = "manual"
    request: Optional[str] = None
    ai_reasons: dict[str, str] = field(default_factory=dict)
    model: Optional[str] = None
    proposal_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None


@dataclass(frozen=True)
class Part:
    id: UUID
    title: str
    template: str
    template_version: str
    parameters: dict[str, Any]
    quantity: int
    process: str
    material: str
    checks: list[dict[str, Any]]
    checks_version: str
    checks_passed: bool
    status: str
    origin: str
    request: Optional[str]
    ai_reasons: dict[str, str]
    model: Optional[str]
    proposal_id: Optional[UUID]
    proposal_title: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    build_state: str
    build_job_id: Optional[str]
    build_error_code: Optional[str]
    build_error: Optional[str]
    built_params_hash: Optional[str]
    files: dict[str, dict[str, Any]]
    build_info: dict[str, Any]
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    approval_note: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime

    @property
    def params_hash(self) -> str:
        return params_hash(self.template, self.template_version, self.parameters)

    @property
    def files_current(self) -> bool:
        """Files exist and were built from the current parameters."""
        return self.build_state == "ready" and self.built_params_hash == self.params_hash and bool(self.files)


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


_COLS = ("c.id, c.title, c.template, c.template_version, c.parameters, c.quantity, c.process, c.material, c.checks, "
         "c.checks_version, c.checks_passed, c.status, c.origin, c.request, c.ai_reasons, c.model, c.proposal_id, "
         "p.title as proposal_title, c.machine_id, m.name as machine_name, c.build_state, c.build_job_id, "
         "c.build_error_code, c.build_error, c.built_params_hash, c.files, c.build_info, c.approved_by, "
         "c.approved_at, c.approval_note, c.created_by, c.created_at, c.updated_at")
_FROM = ("from cad_part c left join improvement_proposal p on p.id = c.proposal_id "
         "left join machine m on m.id = c.machine_id")


def _map(r: Any) -> Part:
    return Part(
        id=r.id, title=r.title, template=r.template, template_version=r.template_version,
        parameters=_json(r.parameters, {}), quantity=r.quantity, process=r.process, material=r.material,
        checks=_json(r.checks, []), checks_version=r.checks_version, checks_passed=r.checks_passed, status=r.status,
        origin=r.origin, request=r.request, ai_reasons=_json(r.ai_reasons, {}), model=r.model,
        proposal_id=r.proposal_id, proposal_title=r.proposal_title, machine_id=r.machine_id,
        machine_name=r.machine_name, build_state=r.build_state, build_job_id=r.build_job_id,
        build_error_code=r.build_error_code, build_error=r.build_error, built_params_hash=r.built_params_hash,
        files=_json(r.files, {}), build_info=_json(r.build_info, {}), approved_by=r.approved_by,
        approved_at=r.approved_at, approval_note=r.approval_note, created_by=r.created_by, created_at=r.created_at,
        updated_at=r.updated_at)


def _validate_core(title: str, template: str, parameters: Any, quantity: int, checks: Any) -> None:
    if not title or not title.strip() or len(title) > 200:
        raise _bad("title", "title must be 1 to 200 characters")
    if template not in TEMPLATES:
        raise _bad("template", f"template must be one of {list(TEMPLATES)}", allowed=list(TEMPLATES))
    if not isinstance(parameters, dict):
        raise _bad("parameters", "parameters must be an object")
    if not isinstance(quantity, int) or not 1 <= quantity <= 1000:
        raise _bad("quantity", "quantity must be 1 to 1000")
    if not isinstance(checks, list):
        raise _bad("checks", "checks must be a list")


def _validate(p: PartIn) -> None:
    _validate_core(p.title, p.template, p.parameters, p.quantity, p.checks)
    if p.origin not in ("ai", "manual"):
        raise _bad("origin", "origin must be ai or manual", allowed=["ai", "manual"])
    if p.request is not None and len(p.request) > 2000:
        raise _bad("request", "request must be at most 2000 characters")


# ---- write ---------------------------------------------------------------------------------

def create(s: TenantSession, p: PartIn) -> Part:
    """Store a draft part with its parameters and checks (no files yet)."""
    _validate(p)
    if p.proposal_id is not None:
        require_visible(s, "improvement_proposal", p.proposal_id)
    if p.machine_id is not None:
        require_visible(s, "machine", p.machine_id)
    pid = uuid7()
    execute(s, "insert into cad_part (id, tenant_id, proposal_id, machine_id, title, template, template_version, "
               "parameters, quantity, process, material, checks, checks_version, checks_passed, origin, request, "
               "ai_reasons, model, created_by) values (:id, :t, :prop, :m, :title, :tpl, :tv, cast(:params as jsonb), "
               ":q, :proc, :mat, cast(:checks as jsonb), :cv, :cp, :origin, :req, cast(:why as jsonb), :model, :u)",
            id=pid, t=s.tenant_id, prop=p.proposal_id, m=p.machine_id, title=p.title.strip(), tpl=p.template,
            tv=p.template_version, params=json.dumps(p.parameters), q=p.quantity, proc=p.process, mat=p.material,
            checks=json.dumps(p.checks), cv=p.checks_version, cp=p.checks_passed, origin=p.origin,
            req=p.request or None, why=json.dumps(p.ai_reasons or {}), model=(p.model or None) and p.model[:200],
            u=s.user_id)
    return get(s, pid)


def _draft(s: TenantSession, part_id: UUID, action: str) -> Part:
    cur = get(s, part_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"an approved part cannot {action}; make a new part instead",
                                     details={"status": cur.status})
    return cur


def update_parameters(s: TenantSession, part_id: UUID, *, title: str, template_version: str,
                      parameters: dict[str, Any], quantity: int, process: str, material: str,
                      checks: list[dict[str, Any]], checks_version: str, checks_passed: bool) -> Part:
    """New parameters and checks for a draft. Built files no longer match, so they are dropped."""
    cur = _draft(s, part_id, "change")
    _validate_core(title, cur.template, parameters, quantity, checks)
    execute(s, "update cad_part set title = :title, template_version = :tv, parameters = cast(:params as jsonb), "
               "quantity = :q, process = :proc, material = :mat, checks = cast(:checks as jsonb), checks_version = :cv, "
               "checks_passed = :cp, build_state = 'none', build_job_id = null, build_error_code = null, "
               "build_error = null, built_params_hash = null, files = '{}'::jsonb, build_info = '{}'::jsonb, "
               "updated_at = now() where id = :id and status = 'draft'",
            title=title.strip(), tv=template_version, params=json.dumps(parameters), q=quantity, proc=process,
            mat=material, checks=json.dumps(checks), cv=checks_version, cp=checks_passed, id=part_id)
    return get(s, part_id)


def mark_queued(s: TenantSession, part_id: UUID) -> Part:
    """A build was asked for (the job id follows with ``set_build_job``)."""
    _draft(s, part_id, "be rebuilt")
    execute(s, "update cad_part set build_state = 'queued', build_job_id = null, build_error_code = null, "
               "build_error = null, updated_at = now() where id = :id", id=part_id)
    return get(s, part_id)


def set_build_job(s: TenantSession, part_id: UUID, job_id: str) -> None:
    execute(s, "update cad_part set build_job_id = :j where id = :id", j=job_id[:100], id=part_id)


def record_build(s: TenantSession, part_id: UUID, *, built_hash: str, files: dict[str, dict[str, Any]],
                 info: dict[str, Any]) -> tuple[Part, bool]:
    """Keep the files when they were built from the current parameters of a draft. (part, applied)."""
    cur = get(s, part_id)
    if cur.status != "draft" or cur.params_hash != built_hash:
        return cur, False
    if set(files) - set(FILE_KINDS):
        raise _bad("files", f"file kinds must be in {list(FILE_KINDS)}")
    n = execute(s, "update cad_part set build_state = 'ready', build_error_code = null, build_error = null, "
                   "built_params_hash = :h, files = cast(:f as jsonb), build_info = cast(:i as jsonb), "
                   "updated_at = now() where id = :id and status = 'draft'",
                h=built_hash, f=json.dumps(files), i=json.dumps(info), id=part_id)
    return get(s, part_id), n == 1


def record_build_failed(s: TenantSession, part_id: UUID, *, built_hash: str, code: str, message: str) -> Part:
    cur = get(s, part_id)
    if cur.status != "draft" or cur.params_hash != built_hash:
        return cur
    execute(s, "update cad_part set build_state = 'failed', build_error_code = :c, build_error = :m, "
               "updated_at = now() where id = :id and status = 'draft'", c=code[:100], m=message[:1000], id=part_id)
    return get(s, part_id)


def approve(s: TenantSession, part_id: UUID, *, note: Optional[str] = None) -> Part:
    """A person approves the draft. Needs every DFM check passed and files built from these parameters."""
    cur = _draft(s, part_id, "be approved again")
    if not cur.checks_passed:
        failed = [c.get("rule_id") for c in cur.checks if c.get("status") == "fail"]
        raise StoreInvalidTransition("a part with a failed DFM check cannot be approved",
                                     details={"reason": "checks_failed", "failed": failed})
    if not cur.files_current:
        raise StoreInvalidTransition("build the files from the current parameters before approving",
                                     details={"reason": "files_not_current", "build_state": cur.build_state})
    n = execute(s, "update cad_part set status = 'approved', approved_by = :u, approved_at = now(), "
                   "approval_note = :n, updated_at = now() where id = :id and status = 'draft' "
                   "and built_params_hash = :h",
                u=s.user_id, n=(note or None) and note[:1000], id=part_id, h=cur.params_hash)
    if n != 1:
        raise StoreInvalidTransition("the part changed meanwhile; reload it", details={"reason": "changed"})
    return get(s, part_id)


# ---- read ----------------------------------------------------------------------------------

def get(s: TenantSession, part_id: UUID) -> Part:
    r = one_or_none(s, f"select {_COLS} {_FROM} where c.id = :id", id=part_id)
    if r is None:
        raise StoreNotFound(f"cad part {part_id} not found", details={"table": "cad_part", "id": str(part_id)})
    return _map(r)


def list_parts(s: TenantSession, *, proposal_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
               status: Optional[str] = None, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Part]:
    """Parts, oldest first (UUIDv7 ids sort by creation), keyset paged."""
    where: list[str] = []
    params: dict[str, Any] = {}
    if proposal_id is not None:
        where.append("proposal_id = :p")
        params["p"] = proposal_id
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        where.append("status = :st")
        params["st"] = status
    ids = paged_by_id(s, "cad_part", "select id from cad_part", where, params, cursor, limit, lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _map(r) for r in rows(s, f"select {_COLS} {_FROM} where c.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


__all__ = ["BUILD_STATES", "FILE_KINDS", "STATUSES", "TEMPLATES", "Part", "PartIn", "approve", "create", "get",
           "list_parts", "mark_queued", "params_hash", "record_build", "record_build_failed", "set_build_job",
           "update_parameters"]
