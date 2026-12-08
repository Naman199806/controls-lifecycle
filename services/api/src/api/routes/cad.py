"""Fixture and bracket generator (brief 83): simple parts from parametric templates; a person approves.

GET  /cad/templates                    the templates: typed parameters (mm, ranges), processes, materials, notes
POST /cad/check                        validate parameters and run the DFM checks (nothing stored)
POST /cad/suggest                      AI proposes a template and parameter values with reasons (nothing stored)
POST /cad/parts                        save a draft part (parameters + checks, computed here, never trusted)
GET  /cad/parts                        parts, filter by proposal / machine / status (cursor paged)
GET  /cad/parts/{id}                   one part with checks, key dimensions, files and what blocks approval
PUT  /cad/parts/{id}                   new title / parameters for a draft (checks re-run, files dropped)
POST /cad/parts/{id}/build             build STEP / STL / GLB / PDF in the worker (202 + job_id)
GET  /cad/parts/{id}/files/{kind}      download step | stl | glb | pdf
POST /cad/parts/{id}/approve           a person approves: every check passed and files built from these parameters

Geometry is code (``cad`` package); the AI only fills parameter values, a person edits them, and fixed DFM rules
with cited sources decide whether a part can be approved. Nothing labels a part safety-rated or a guard
compliant: guards carry a fixed note that a qualified person must assess them. Read-only toward the plant.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..core.errors import error_body
from ..db import tenant_db
from ..deps import require
from .jobs import JobAccepted, _accept, _idem

router = APIRouter(tags=["cad"])
log = logging.getLogger("api.cad")

JOB_KIND = "build_cad_part"
FILE_KINDS = ("step", "stl", "glb", "pdf")
MEDIA_TYPES = {"step": "application/step", "stl": "model/stl", "glb": "model/gltf-binary", "pdf": "application/pdf"}
AI_LABEL = "AI suggestion · edit and check before use"
MAX_REQUEST = 2000

TemplateKey = Literal["sensor_bracket", "mounting_plate", "sensor_clamp", "guard_panel", "v_block"]
FileKind = Literal["step", "stl", "glb", "pdf"]
Scalar = float | int | str


# ---- schemas ------------------------------------------------------------------------------

class ParamOut(BaseModel):
    name: str
    label: str
    kind: Literal["number", "integer", "choice"]
    default: Scalar
    unit: Literal["mm", "deg", "pcs", ""]
    min: Optional[float] = None
    max: Optional[float] = None
    choices: list[str] = []
    help: str = ""
    step: Optional[float] = None


class Option(BaseModel):
    key: str
    label: str


class MaterialOut(Option):
    processes: list[str]


class TemplateOut(BaseModel):
    key: TemplateKey
    label: str
    summary: str
    family: Literal["bracket", "plate", "clamp", "guard", "nest"]
    version: str
    is_guard: bool
    notes: list[str] = Field(description="Fixed notes printed on every drawing (draft, not safety-rated, guard note)")
    params: list[ParamOut]
    processes: list[Option]
    materials: list[MaterialOut]


class RuleOut(BaseModel):
    id: str
    title: str
    source: str


class TemplateList(BaseModel):
    items: list[TemplateOut]
    checks_version: str
    rules: list[RuleOut]
    geometry_available: bool = Field(description="False when this server cannot build files (no cad extra)")


class CheckOut(BaseModel):
    rule_id: str
    title: str
    subject: str
    status: Literal["pass", "fail"]
    measured: Optional[float]
    required: Optional[float]
    unit: str
    message: str
    source: str


class DimensionOut(BaseModel):
    label: str
    text: str


class CheckIn(BaseModel):
    template: TemplateKey
    parameters: dict[str, Scalar] = Field(default_factory=dict)


class CheckResult(BaseModel):
    template: TemplateKey
    parameters: dict[str, Scalar] = Field(description="Complete, normalised parameters (defaults filled)")
    checks: list[CheckOut]
    passed: bool = Field(description="True when no check failed; a failed check blocks approval")
    checks_version: str
    notes: list[str]
    dimensions: list[DimensionOut]


class SuggestIn(BaseModel):
    request: str = Field(default="", max_length=MAX_REQUEST,
                         description="Short request, e.g. 'bracket for an M18 prox, 40 mm standoff'")
    template: Optional[TemplateKey] = Field(default=None, description="Keep this template; the AI fills it")
    proposal_id: Optional[UUID] = Field(default=None, description="Start from an improvement proposal")


class ProposedValueOut(BaseModel):
    name: str
    value: Scalar
    reason: str


class DroppedOut(BaseModel):
    name: str
    reason: str


class SuggestOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed"]
    message: Optional[str]
    label: str
    model: Optional[str]
    template: Optional[TemplateKey]
    template_reason: str
    values: list[ProposedValueOut] = Field(description="Values the AI proposed, each with its reason")
    dropped: list[DroppedOut] = Field(description="Values the fixed rules removed, with why")
    result: Optional[CheckResult] = Field(description="Defaults + proposed values, with the DFM checks")


class PartCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    template: TemplateKey
    parameters: dict[str, Scalar] = Field(default_factory=dict)
    proposal_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    origin: Literal["ai", "manual"] = "manual"
    request: Optional[str] = Field(default=None, max_length=MAX_REQUEST)
    ai_reasons: dict[str, str] = Field(default_factory=dict, description="Reasons the AI gave, per parameter")
    model: Optional[str] = Field(default=None, max_length=200)


class PartUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    parameters: dict[str, Scalar] = Field(default_factory=dict)


class FileOut(BaseModel):
    kind: FileKind
    bytes: int
    media_type: str
    href: str


class BuildOut(BaseModel):
    state: Literal["none", "queued", "ready", "failed"]
    job_id: Optional[str]
    error_code: Optional[str]
    error: Optional[str]
    files: list[FileOut]
    volume_mm3: Optional[float]
    bbox_mm: Optional[list[float]]


class PartOut(BaseModel):
    id: UUID
    title: str
    template: TemplateKey
    template_label: str
    template_version: str
    is_guard: bool
    parameters: dict[str, Scalar]
    quantity: int
    process: str
    material: str
    checks: list[CheckOut]
    checks_passed: bool
    checks_version: str
    notes: list[str]
    dimensions: list[DimensionOut]
    status: Literal["draft", "approved"]
    origin: Literal["ai", "manual"]
    label: str
    request: Optional[str]
    ai_reasons: dict[str, str]
    model: Optional[str]
    proposal_id: Optional[UUID]
    proposal_title: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    machine_href: Optional[str]
    build: BuildOut
    can_approve: bool
    approve_blockers: list[str] = Field(description="Why it cannot be approved yet (empty when it can)")
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    approval_note: Optional[str]
    created_at: datetime
    updated_at: datetime


class PartPage(BaseModel):
    items: list[PartOut]
    next_cursor: Optional[str] = None


class ApproveIn(BaseModel):
    confirm: bool = Field(description="The person confirms they checked the drawing and the checks")
    note: Optional[str] = Field(default=None, max_length=1000)


# ---- helpers ------------------------------------------------------------------------------

def _cad():
    try:
        import cad
    except ImportError:
        raise HTTPException(503, "The CAD generator is not installed on this server") from None
    return cad


class CadRequestError(Exception):
    """A cad error to return as 422 with its code and per-parameter errors."""

    def __init__(self, exc: Any):
        super().__init__(str(exc))
        self.exc = exc

    def response(self) -> JSONResponse:
        body = error_body(self.exc.code, self.exc.message or self.exc.code)
        body["error"]["details"] = self.exc.details
        return JSONResponse(status_code=422, content=body)


def _evaluate(template: str, parameters: dict[str, Any]):
    cad = _cad()
    try:
        return cad.evaluate(template, parameters)
    except (cad.CadParamsInvalid, cad.CadTemplateUnknown) as exc:
        raise CadRequestError(exc) from None


def _result(e: Any) -> CheckResult:
    from cad import CHECKS_VERSION

    return CheckResult(template=e.template.key, parameters=e.params, checks=[CheckOut(**c.to_dict()) for c in e.checks],
                       passed=e.passed, checks_version=CHECKS_VERSION, notes=e.notes,
                       dimensions=[DimensionOut(label=d.label, text=d.text()) for d in e.dimensions])


def _repo():
    import store

    repo = getattr(store, "cad_parts", None)
    if repo is None:  # not re-exported by store/__init__ yet (see PR notes)
        from store import cad_parts as repo
    return repo


def _blockers(p: Any) -> list[str]:
    if p.status != "draft":
        return ["Already approved"]
    out = []
    if not p.checks_passed:
        n = sum(1 for c in p.checks if c.get("status") == "fail")
        out.append(f"{n} DFM check{'s' if n != 1 else ''} failed: fix the parameters")
    if not p.files_current:
        out.append({"queued": "Files are being built", "failed": "The last build failed: build again"}.get(
            p.build_state, "Build the files (STEP, STL, GLB, PDF) first"))
    return out


def part_out(p: Any) -> PartOut:
    cad = _cad()
    t = cad.get_template(p.template)
    params = dict(p.parameters)
    try:
        dims = [DimensionOut(label=d.label, text=d.text()) for d in t.dimensions(params)]
    except Exception:  # noqa: BLE001 - parameters saved by an older template version
        dims = []
    files = [FileOut(kind=k, bytes=int(f.get("bytes") or 0), media_type=MEDIA_TYPES[k],
                     href=f"/cad/parts/{p.id}/files/{k}") for k, f in sorted(p.files.items()) if k in FILE_KINDS]
    blockers = _blockers(p)
    info = p.build_info or {}
    return PartOut(
        id=p.id, title=p.title, template=p.template, template_label=t.label, template_version=p.template_version,
        is_guard=t.is_guard, parameters=params, quantity=p.quantity, process=p.process, material=p.material,
        checks=[CheckOut(**c) for c in p.checks], checks_passed=p.checks_passed, checks_version=p.checks_version,
        notes=t.all_notes(), dimensions=dims, status=p.status, origin=p.origin,
        label=AI_LABEL if p.origin == "ai" else "Entered by a person · draft until approved",
        request=p.request, ai_reasons=dict(p.ai_reasons or {}), model=p.model, proposal_id=p.proposal_id,
        proposal_title=p.proposal_title, machine_id=p.machine_id, machine_name=p.machine_name,
        machine_href=f"/machines/{p.machine_id}" if p.machine_id else None,
        build=BuildOut(state=p.build_state, job_id=p.build_job_id, error_code=p.build_error_code,
                       error=p.build_error, files=files if p.files_current else [],
                       volume_mm3=info.get("volume_mm3"), bbox_mm=info.get("bbox_mm")),
        can_approve=not blockers, approve_blockers=blockers, approved_by=p.approved_by, approved_at=p.approved_at,
        approval_note=p.approval_note, created_at=p.created_at, updated_at=p.updated_at)


def get_cad_llm():
    """The provider, or None when none is configured (people fill the parameters by hand then)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.cad_params import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _proposal_context(principal: Any, proposal_id: UUID) -> tuple[str, Optional[UUID]]:
    import store

    with tenant_db(principal) as s:
        p = store.proposals.get(s, proposal_id)
    parts = [f"Proposal: {p.title}", f"What: {p.what}"]
    if p.why:
        parts.append(f"Why: {p.why}")
    if p.machine_name:
        parts.append(f"Machine: {p.machine_name}")
    return "\n".join(parts), p.machine_id


def _filename(title: str, kind: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:60] or "part"
    return f"{s}.{kind}"


# ---- routes -------------------------------------------------------------------------------

@router.get("/cad/templates", response_model=TemplateList)
def list_templates(principal=Depends(require("plant:read"))) -> TemplateList:
    cad = _cad()
    return TemplateList(items=[TemplateOut(**t.to_dict()) for t in cad.TEMPLATES.values()],
                        checks_version=cad.CHECKS_VERSION,
                        rules=[RuleOut(id=r.id, title=r.title, source=r.source) for r in cad.RULES.values()],
                        geometry_available=cad.geometry_available())


@router.post("/cad/check", response_model=CheckResult)
def check_parameters(body: CheckIn, principal=Depends(require("plant:read"))):
    try:
        return _result(_evaluate(body.template, body.parameters))
    except CadRequestError as e:
        return e.response()


@router.post("/cad/suggest", response_model=SuggestOut)
def suggest(body: SuggestIn, principal=Depends(require("ai:use")), llm=Depends(get_cad_llm)) -> SuggestOut:
    from ai.features.cad_params import TemplateBrief, suggest_parameters

    cad = _cad()
    context = ""
    if body.proposal_id is not None:
        context, _ = _proposal_context(principal, body.proposal_id)
    if not body.request.strip() and not context:
        raise HTTPException(422, "Describe the part, or start from a proposal")
    briefs = [TemplateBrief.from_dict(t.to_dict()) for t in cad.TEMPLATES.values()]
    started = time.monotonic()
    s = suggest_parameters(llm, body.request, briefs, template=body.template, context=context)
    _log_usage(principal, s.model, s.usage, round((time.monotonic() - started) * 1000))
    result = None
    if s.template is not None:
        # every value is in range on its own, so defaults + values always validate
        result = _result(cad.evaluate(s.template, {v.name: v.value for v in s.values}))
    log.info("cad suggestion", extra={"event": "cad_suggest", "ai_status": s.ai_status, "template": s.template,
                                      "values": len(s.values), "dropped": len(s.dropped)})
    return SuggestOut(ai_status=s.ai_status, message=s.message, label=AI_LABEL, model=s.model, template=s.template,
                      template_reason=s.template_reason,
                      values=[ProposedValueOut(name=v.name, value=v.value, reason=v.reason) for v in s.values],
                      dropped=[DroppedOut(name=d.name, reason=d.reason) for d in s.dropped], result=result)


@router.post("/cad/parts", response_model=PartOut, status_code=201)
def create_part(body: PartCreate, principal=Depends(require("plant:write"))):
    from cad import CHECKS_VERSION

    try:
        e = _evaluate(body.template, body.parameters)
    except CadRequestError as err:
        return err.response()
    repo = _repo()
    reasons = {k: str(v)[:300] for k, v in body.ai_reasons.items() if k in e.params} if body.origin == "ai" else {}
    machine_id = body.machine_id
    with tenant_db(principal) as s:
        if body.proposal_id is not None and machine_id is None:
            import store

            machine_id = store.proposals.get(s, body.proposal_id).machine_id
        part = repo.create(s, repo.PartIn(
            title=body.title, template=e.template.key, template_version=e.template.version, parameters=e.params,
            quantity=e.params["quantity"], process=e.params["process"], material=e.params["material"],
            checks=[c.to_dict() for c in e.checks], checks_version=CHECKS_VERSION, checks_passed=e.passed,
            origin=body.origin, request=body.request, ai_reasons=reasons,
            model=body.model if body.origin == "ai" else None, proposal_id=body.proposal_id, machine_id=machine_id))
    log.info("cad part saved", extra={"event": "cad_part_created", "template": part.template,
                                      "checks_passed": part.checks_passed, "tenant_id": principal.tenant_id})
    return part_out(part)


@router.get("/cad/parts", response_model=PartPage)
def list_parts(proposal_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
               status: Optional[Literal["draft", "approved"]] = None, cursor: Optional[str] = None,
               limit: int = Query(default=50, ge=1, le=200), principal=Depends(require("plant:read"))) -> PartPage:
    with tenant_db(principal) as s:
        page = _repo().list_parts(s, proposal_id=proposal_id, machine_id=machine_id, status=status, cursor=cursor,
                                  limit=limit)
    return PartPage(items=[part_out(p) for p in page.items], next_cursor=page.next_cursor)


@router.get("/cad/parts/{part_id}", response_model=PartOut)
def get_part(part_id: UUID, principal=Depends(require("plant:read"))) -> PartOut:
    with tenant_db(principal) as s:
        return part_out(_repo().get(s, part_id))


@router.put("/cad/parts/{part_id}", response_model=PartOut)
def update_part(part_id: UUID, body: PartUpdate, principal=Depends(require("plant:write"))):
    from cad import CHECKS_VERSION

    repo = _repo()
    with tenant_db(principal) as s:
        cur = repo.get(s, part_id)
        try:
            e = _evaluate(cur.template, body.parameters)
        except CadRequestError as err:
            return err.response()
        part = repo.update_parameters(
            s, part_id, title=body.title, template_version=e.template.version, parameters=e.params,
            quantity=e.params["quantity"], process=e.params["process"], material=e.params["material"],
            checks=[c.to_dict() for c in e.checks], checks_version=CHECKS_VERSION, checks_passed=e.passed)
    return part_out(part)


@router.post("/cad/parts/{part_id}/build", status_code=202, response_model=JobAccepted)
async def build_part(part_id: UUID, principal=Depends(require("plant:write")),
                     idempotency_key: Optional[str] = Header(default=None)):
    idem = _idem(idempotency_key)
    repo = _repo()

    def queue():
        with tenant_db(principal) as s:
            return repo.mark_queued(s, part_id)        # 409 when approved, 404 when not visible

    await run_in_threadpool(queue)
    try:
        accepted = await _accept(JOB_KIND, {"part_id": str(part_id), "user_id": principal.user_id}, idem,
                                 principal.tenant_id)
    except ValueError:  # job kind not registered on this server yet
        def undo():
            with tenant_db(principal) as s:
                cur = repo.get(s, part_id)
                repo.record_build_failed(s, part_id, built_hash=cur.params_hash, code="CAD_BUILD_UNAVAILABLE",
                                         message="Building files is not enabled on this server yet")
        await run_in_threadpool(undo)
        raise HTTPException(503, "Building files is not enabled on this server yet") from None

    def remember():
        with tenant_db(principal) as s:
            repo.set_build_job(s, part_id, accepted.job_id)

    await run_in_threadpool(remember)
    log.info("cad build queued", extra={"event": "cad_build_queued", "job_id": accepted.job_id,
                                        "tenant_id": principal.tenant_id})
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.get("/cad/parts/{part_id}/files/{kind}", response_class=Response,
            responses={200: {"content": {t: {} for t in MEDIA_TYPES.values()}}})
def download_file(part_id: UUID, kind: FileKind, principal=Depends(require("plant:read"))) -> Response:
    from jobqueue.documents import get_documents

    with tenant_db(principal) as s:
        part = _repo().get(s, part_id)
    f = part.files.get(kind) if part.files_current else None
    if not f:
        raise HTTPException(404, f"No {kind.upper()} file for this part yet: build it first")
    data = get_documents().get(f["ref"], principal.tenant_id)
    name = _filename(part.title, kind)
    disposition = "inline" if kind in ("glb", "pdf") else "attachment"
    return Response(content=data, media_type=MEDIA_TYPES[kind],
                    headers={"Content-Disposition": f'{disposition}; filename="{name}"',
                             "Cache-Control": "private, max-age=300"})


@router.post("/cad/parts/{part_id}/approve", response_model=PartOut)
def approve_part(part_id: UUID, body: ApproveIn, principal=Depends(require("plant:write"))) -> PartOut:
    if not body.confirm:
        raise HTTPException(422, "Confirm that you checked the drawing and the DFM checks")
    with tenant_db(principal) as s:
        part = _repo().approve(s, part_id, note=body.note)   # 409 with the reason when the rules block it
    log.info("cad part approved", extra={"event": "cad_part_approved", "template": part.template,
                                         "tenant_id": principal.tenant_id})
    return part_out(part)


__all__ = ["JOB_KIND", "get_cad_llm", "part_out", "router"]
