"""POST /migration/plan: rank replacement candidates and write a hardware migration plan.

The migration center (moving a plant from its current tools to Racklore, brief 105) is on this same
router, further down: sources, projects, mapping templates, dry run, import, parallel-run re-sync,
reconciliation and the optional cut-over checklist.

Every verdict comes from ``rules.evaluate_replacement`` here, before the AI feature runs.
The AI only explains. When AI is not configured the route answers 503 *with* the full body:
the deterministic ranking and plan.
"""
from __future__ import annotations

from typing import Optional

from ai.core import switch as ai_switch
from ai.core.llm import LLMClient
from ai.features.migration import MigrationCandidate, plan_migration
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from rules import CandidatePart, Context, RuleSet, evaluate_replacement

from ..deps import get_llm_dep, require
from ..schemas.migration import MigrationPlanRequest, MigrationPlanResponse, RankedOptionOut
from .verdict import get_rules_dep

router = APIRouter()


def optional_llm(request: Request) -> Optional[LLMClient]:
    """The configured LLM, or None (the route then degrades to the deterministic plan).

    Resolves ``get_llm_dep`` through the app's dependency overrides so tests can inject FakeLLM.
    """
    provider = request.app.dependency_overrides.get(get_llm_dep, get_llm_dep)
    try:
        return provider()
    except HTTPException:
        return None


def _label(catalog_number: str, series: Optional[str]) -> str:
    if series and "/" not in catalog_number:
        return f"{catalog_number}/{series}"
    return catalog_number


@router.post(
    "/migration/plan",
    dependencies=[Depends(require("ai:use"))],
    response_model=MigrationPlanResponse,
    responses={503: {"model": MigrationPlanResponse,
                     "description": "AI not configured: deterministic ranking and plan"}},
)
def migration_plan(
    body: MigrationPlanRequest,
    rule_set: RuleSet = Depends(get_rules_dep),
    llm: Optional[LLMClient] = Depends(optional_llm),
):
    installed = body.installed.to_device()
    context = Context(controller_firmware=body.context.controller_firmware if body.context else None)
    candidates: list[MigrationCandidate] = []
    try:
        for c in body.candidates:
            part = CandidatePart(catalog_number=c.catalog_number, series=c.series,
                                 firmware=c.firmware, vendor=c.manufacturer)
            verdict = evaluate_replacement(installed, part, context, rules=rule_set)
            candidates.append(MigrationCandidate(catalog_number=_label(c.catalog_number, c.series),
                                                 verdict=verdict))
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    plan = plan_migration(llm, installed, candidates, body.logic_refs, body.matches)
    out = MigrationPlanResponse(
        ranked=[RankedOptionOut(**r.model_dump()) for r in plan.ranked],
        plan_markdown=plan.plan_markdown,
        warnings=plan.warnings,
    )
    if ai_switch.is_off():          # the company turned AI off: the fixed rules' plan is the answer, not an outage
        out.warnings = [*out.warnings, ai_switch.MESSAGE]
    elif llm is None:
        return JSONResponse(status_code=503, content=out.model_dump(mode="json"))
    return out



# =============================================================================================
# Migration center (brief 105): move a plant from its current tools to Racklore, read-only.
#
# GET  /migration/sources                        source cards: what we take, how, what we never do
# GET  /migration/projects                       projects, newest first
# POST /migration/projects                       start one (line first, or a plant)
# GET  /migration/projects/{id}                  progress: phase, steps done, counts per entity, open issues
# GET  /migration/projects/{id}/steps            the step log (each with its report)
# POST /migration/projects/{id}/detect           which entity a file holds, column mapping (saved template wins)
# POST /migration/projects/{id}/dry-run          counts, duplicates, unmatched machines, rejected rows; writes nothing
# POST /migration/projects/{id}/import           through the existing importers; a step report is kept
# POST /migration/projects/{id}/resync           parallel run: re-import (upsert, never delete) + reconciliation
# PUT  /migration/projects/{id}/phase            discover -> line_pilot -> parallel_run -> expand -> cutover
# PUT  /migration/projects/{id}/cutover          optional checklist and sign-off (the customer decides)
# GET  /migration/templates                      saved mapping templates of the tenant
# PUT  /migration/templates/{source}/{entity}    save one (reused next time and for other lines)
#
# Nothing is written to, or deleted from, the source system in any phase. No AI: mapping detection,
# dry runs and reconciliation are deterministic (parser.migration); imports are the existing importers.
# =============================================================================================

import json as _json  # noqa: E402
from datetime import datetime as _dt  # noqa: E402
from datetime import timezone as _tz  # noqa: E402
from pathlib import PurePath  # noqa: E402
from typing import Any, Literal  # noqa: E402
from uuid import UUID  # noqa: E402

from fastapi import Query  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from ..db import tenant_db  # noqa: E402
from ..deps import read_upload  # noqa: E402

SYNC_MAX_BYTES = 5 * 1024 * 1024        # migration files are imported inline; bigger: split the export
_EXTS = {".csv", ".txt", ".xlsx"}
_UPLOAD_FIELDS = ("entity", "column_map")
Phase = Literal["discover", "line_pilot", "parallel_run", "expand", "cutover"]
Scope = Literal["line", "plant"]
StepKind = Literal["map", "dry_run", "import", "resync", "phase", "cutover"]
StepStatus = Literal["done", "warning", "failed"]
PHASE_LABELS = {"discover": "Discover", "line_pilot": "Line pilot", "parallel_run": "Parallel run",
                "expand": "Expand lines", "cutover": "Cut-over (optional)"}


class MigrationSourceOut(BaseModel):
    key: str
    label: str
    group: Literal["cmms", "spreadsheet", "sql", "mes", "historian", "projects", "manuals"]
    entities: list[str]
    methods: list[Literal["file_export", "read_only_api", "read_only_sql", "folder"]]
    takes: str
    how: str
    never: str
    doc: str
    api_sync: Optional[str] = None
    handoff: Optional[str] = None


class MigrationSourceList(BaseModel):
    items: list[MigrationSourceOut]


class MigrationProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=40)
    scope: Scope = "line"
    plant_id: UUID
    line_id: Optional[UUID] = None


class MigrationProjectOut(BaseModel):
    id: UUID
    name: str
    source: str
    source_label: str
    scope: Scope
    plant_id: UUID
    line_id: Optional[UUID]
    phase: Phase
    cutover: dict[str, Any]
    created_at: _dt
    updated_at: _dt


class MigrationProjectPage(BaseModel):
    items: list[MigrationProjectOut]
    next_cursor: Optional[str] = None


class MigrationStepOut(BaseModel):
    id: UUID
    kind: StepKind
    entity: Optional[str]
    status: StepStatus
    filename: Optional[str]
    counts: dict[str, Any]
    report: dict[str, Any]
    created_at: _dt


class MigrationStepPage(BaseModel):
    items: list[MigrationStepOut]
    next_cursor: Optional[str] = None


class MigrationIssueOut(BaseModel):
    entity: str
    kind: Literal["rejected_rows", "duplicates", "unmatched_machines", "missing_in_racklore"]
    count: int
    step_id: str
    step_kind: str


class MigrationPhaseOut(BaseModel):
    key: Phase
    label: str
    state: Literal["done", "current", "next", "later"]


class MigrationProgressOut(BaseModel):
    project: MigrationProjectOut
    phases: list[MigrationPhaseOut]
    steps_done: dict[str, int]
    counts: dict[str, dict[str, Any]]
    open_issues: list[MigrationIssueOut]
    latest_steps: list[MigrationStepOut]
    resync_how: str                     # how the parallel run stays current for this source


class MigrationMappingOut(BaseModel):
    source: str
    entity: str
    entities: list[str]                 # what this source can provide (pick another if detection was wrong)
    importer_format: str
    headers: list[str]
    fields: list[str]
    column_map: dict[str, str]
    matched_by: dict[str, Literal["importer_profile", "source_profile", "synonym", "template"]]
    missing: list[list[str]]
    unmapped_headers: list[str]
    template_version: Optional[int] = None
    importable: bool


class MigrationDryRunOut(BaseModel):
    entity: str
    format: str
    column_map: dict[str, str]
    total_rows: int
    valid_rows: int
    will_create: int
    will_update: int
    rejected: list[dict[str, Any]]
    duplicates: list[dict[str, Any]]
    unmatched: list[dict[str, Any]]
    counts: dict[str, int]
    importable: bool
    written: bool
    warnings: list[str]


class MigrationDryRunStepOut(BaseModel):
    step: MigrationStepOut
    report: MigrationDryRunOut


class MigrationImportStepOut(BaseModel):
    step: MigrationStepOut
    report: MigrationDryRunOut
    import_id: UUID
    import_kind: Literal["assets", "work_orders", "kpis"]
    review_hint: str


class MigrationReconciliationOut(BaseModel):
    entity: str
    source_count: int
    ours_count: Optional[int]
    matched: int
    missing: list[dict[str, Any]]
    recent_missing: list[dict[str, Any]]
    only_in_ours: Optional[int]
    recent_days: int
    in_sync: bool


class MigrationResyncOut(BaseModel):
    step: MigrationStepOut
    before: MigrationReconciliationOut
    after: MigrationReconciliationOut
    import_id: UUID


class MigrationPhaseIn(BaseModel):
    phase: Phase


class MigrationCutoverIn(BaseModel):
    move_first: list[str] = Field(default_factory=list, max_length=20)
    stays_in_source: list[str] = Field(default_factory=list, max_length=20)
    notes: str = Field(default="", max_length=2000)
    sign_off: bool = False


class MigrationTemplateIn(BaseModel):
    column_map: dict[str, str]
    project_id: Optional[UUID] = None   # log a 'map' step on this project


class MigrationTemplateOut(BaseModel):
    id: UUID
    source: str
    entity: str
    column_map: dict[str, str]
    version: int
    updated_at: _dt


class MigrationTemplateList(BaseModel):
    items: list[MigrationTemplateOut]


# ---- helpers --------------------------------------------------------------------------------

def _center():
    from parser import migration as pm
    return pm


def _source_label(source: str) -> str:
    src = _center().SOURCES.get(source)
    return src.label if src else source


def _project_out(p: Any) -> MigrationProjectOut:
    return MigrationProjectOut(id=p.id, name=p.name, source=p.source, source_label=_source_label(p.source), scope=p.scope,
                      plant_id=p.plant_id, line_id=p.line_id, phase=p.phase, cutover=p.cutover,
                      created_at=p.created_at, updated_at=p.updated_at)


def _step_out(st: Any) -> MigrationStepOut:
    return MigrationStepOut(id=st.id, kind=st.kind, entity=st.entity, status=st.status, filename=st.filename,
                   counts=st.counts, report=st.report, created_at=st.created_at)


def _template_out(t: Any) -> MigrationTemplateOut:
    return MigrationTemplateOut(id=t.id, source=t.source, entity=t.entity, column_map=t.column_map, version=t.version,
                       updated_at=t.updated_at)


def _resync_how(source: str) -> str:
    src = _center().SOURCES.get(source)
    if src is None:
        return "Repeat the export and upload it here."
    if src.api_sync:
        return (f"Connect {src.label} read-only under Settings > Integrations for a scheduled sync, or repeat "
                "the export into the collector's watched folder; upload it here to reconcile.")
    if "read_only_sql" in src.methods:
        return ("The on-site collector re-runs the allow-listed SELECT queries on a schedule and drops CSV into "
                "its watched folder; upload the latest file here to reconcile.")
    return "Schedule the same export into the collector's watched folder (or repeat it); upload it here to reconcile."


def _phases(current: str) -> list[MigrationPhaseOut]:
    from store.migrations_plan import PHASES
    i = PHASES.index(current)
    return [MigrationPhaseOut(key=p, label=PHASE_LABELS[p],
                     state="done" if j < i else "current" if j == i else "next" if j == i + 1 else "later")
            for j, p in enumerate(PHASES)]


def _column_map(raw: Optional[str]) -> Optional[dict[str, str]]:
    if not raw:
        return None
    try:
        cm = _json.loads(raw)
    except _json.JSONDecodeError:
        raise HTTPException(422, "column_map must be a JSON object of field -> header") from None
    if not isinstance(cm, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in cm.items()):
        raise HTTPException(422, "column_map must be a JSON object of field -> header")
    return cm


async def _upload(request: Request) -> tuple[str, bytes, dict[str, str]]:
    filename, data, fields = await read_upload(request, SYNC_MAX_BYTES, fields=_UPLOAD_FIELDS)
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "Upload a .csv or .xlsx export (PLC projects and manuals: use Add data)")
    return PurePath(filename).name, data, fields


def _mapping(s: Any, project: Any, data: bytes, fields: dict[str, str]):
    """(entity, DetectedMapping, saved template version). The form's column_map wins, then the saved template."""
    from store import migrations_plan as mp
    pm = _center()
    headers = pm.read_headers(data)
    entity = (fields.get("entity") or "").strip() or pm.detect_entity(project.source, headers)
    if not entity:
        raise HTTPException(422, "pick which data this file holds (entity)")
    tpl = mp.get_template(s, project.source, entity)
    explicit = _column_map(fields.get("column_map"))
    template = explicit if explicit is not None else (tpl.column_map if tpl else None)
    m = pm.detect_mapping(project.source, entity, headers, template=template)
    return entity, m, (tpl.version if tpl else None)


def _existing(s: Any, parsed: Any):
    from store import migrations_plan as mp
    pm = _center()
    machines = tuple(pm.ExistingMachine(id=str(m.id), name=m.name, external_id=m.external_id,
                                        source_format=m.source_format, serial=m.serial, line_id=str(m.line_id),
                                        plant_id=str(m.plant_id)) for m in mp.existing_machines(s))
    lines = tuple((str(i), n) for i, n in mp.existing_lines(s))
    known: set[str] = set()
    if parsed.entity in mp.KEYED_ENTITIES:
        known = mp.known_keys(s, parsed.entity, parsed.format, pm.natural_keys(parsed))
    return pm.Existing(machines=machines, lines=lines, known_keys=frozenset(known))


def _counts(report: Any, **extra: Any) -> dict[str, Any]:
    return {"total_rows": report.total_rows, "valid_rows": report.valid_rows, "rejected": len(report.rejected),
            "duplicates": len(report.duplicates), "unmatched": len(report.unmatched),
            "will_create": report.will_create, "will_update": report.will_update, **extra}


def _status(report: Any) -> str:
    return "warning" if (report.rejected or report.duplicates or report.unmatched) else "done"


def _fail(principal: Any, project_id: UUID, kind: str, filename: str, entity: Optional[str], exc: Exception) -> None:
    """Keep a failed step (in its own transaction) so the log shows what went wrong."""
    from store import migrations_plan as mp
    try:
        with tenant_db(principal) as s:
            mp.record_step(s, project_id, kind, status="failed", entity=entity, filename=filename,
                           report={"error": str(exc)[:500], "code": getattr(exc, "code", None),
                                   "missing": getattr(exc, "details", {}).get("missing")})
    except Exception:  # pragma: no cover - the original error is what the caller sees
        pass


def _prepare(s: Any, principal: Any, project_id: UUID, data: bytes, fields: dict[str, str], filename: str,
             kind: str):
    from store import migrations_plan as mp
    pm = _center()
    project = mp.get_project(s, project_id)
    entity = (fields.get("entity") or "").strip() or None
    try:
        entity, m, _ = _mapping(s, project, data, fields)
        parsed = pm.parse_source(entity, data, format=m.importer_format, column_map=m.column_map)
    except pm.MigrationParseError as e:
        _fail(principal, project_id, kind, filename, entity, e)
        raise
    return project, parsed


def _not_importable(entity: str) -> HTTPException:
    return HTTPException(422, f"{entity} is imported per machine (machine page > Process data); "
                              "the dry run here checks the file first")


def _import(s: Any, project: Any, parsed: Any, data: bytes, filename: str) -> tuple[UUID, str, str]:
    """Write through the existing importer for this entity. Returns (import id, import kind, review hint)."""
    cmap = parsed.column_map or None
    if parsed.entity == "assets":
        from parser.assets import import_assets
        from store import assets
        result = import_assets(data, format=parsed.format, column_map=cmap)
        i = assets.save_import(s, filename, result, plant_id=project.plant_id).import_
        return (i.id, "assets", f"{i.needs_review_rows} machine(s) wait for review (Assets > Unmatched); "
                                "nothing was guessed")
    if parsed.entity == "work_orders":
        from store import work_orders
        wo = work_orders.import_csv(s, data, filename, format=parsed.format, column_map=cmap)
        return (wo.id, "work_orders", f"{wo.imported_rows - wo.matched_rows} work order(s) with no machine wait "
                                      "in Work orders > Unmatched")
    if parsed.entity in ("downtime", "production"):
        from store import kpis
        k = kpis.import_file(s, data, filename, kind=parsed.entity, column_map=cmap)
        return (k.id, "kpis", f"{k.imported_rows - k.matched_rows} row(s) with no machine or line are listed "
                              "on the import for review")
    raise _not_importable(parsed.entity)


def _reconcile(s: Any, parsed: Any):
    from store import migrations_plan as mp
    pm = _center()
    ours = mp.known_keys(s, parsed.entity, parsed.format, pm.natural_keys(parsed))
    return pm.reconcile(parsed, ours=ours, ours_count=mp.count_ours(s, parsed.entity, parsed.format),
                        now=_dt.now(_tz.utc))


def _rec_out(r: Any) -> MigrationReconciliationOut:
    return MigrationReconciliationOut(**r.to_dict())


# ---- sources, projects ----------------------------------------------------------------------

@router.get("/migration/sources", response_model=MigrationSourceList, tags=["migration"])
def list_migration_sources(principal=Depends(require("plant:read"))) -> MigrationSourceList:
    return MigrationSourceList(items=[MigrationSourceOut(**c) for c in _center().source_catalog()])


@router.get("/migration/projects", response_model=MigrationProjectPage, tags=["migration"])
def list_migration_projects(cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=200),
                            principal=Depends(require("plant:read"))) -> MigrationProjectPage:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        page = mp.list_projects(s, cursor=cursor, limit=limit)
    return MigrationProjectPage(items=[_project_out(p) for p in page.items], next_cursor=page.next_cursor)


@router.post("/migration/projects", response_model=MigrationProjectOut, status_code=201, tags=["migration"])
def create_migration_project(body: MigrationProjectIn, principal=Depends(require("plant:write"))) -> MigrationProjectOut:
    from store import migrations_plan as mp
    if body.source not in _center().SOURCES:
        raise HTTPException(422, f"unknown source {body.source!r}")
    with tenant_db(principal) as s:
        p = mp.create_project(s, name=body.name, source=body.source, scope=body.scope, plant_id=body.plant_id,
                              line_id=body.line_id)
    return _project_out(p)


@router.get("/migration/projects/{project_id}", response_model=MigrationProgressOut, tags=["migration"])
def get_migration_progress(project_id: UUID, principal=Depends(require("plant:read"))) -> MigrationProgressOut:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        prog = mp.progress(s, project_id)
    latest = sorted(prog.latest.values(), key=lambda x: x.id, reverse=True)
    return MigrationProgressOut(project=_project_out(prog.project), phases=_phases(prog.project.phase),
                       steps_done=prog.steps_done, counts=prog.counts,
                       open_issues=[MigrationIssueOut(**i) for i in prog.open_issues],
                       latest_steps=[_step_out(x) for x in latest], resync_how=_resync_how(prog.project.source))


@router.get("/migration/projects/{project_id}/steps", response_model=MigrationStepPage, tags=["migration"])
def list_migration_steps(project_id: UUID, cursor: Optional[str] = None,
                         limit: int = Query(default=50, ge=1, le=200),
                         principal=Depends(require("plant:read"))) -> MigrationStepPage:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        page = mp.list_steps(s, project_id, cursor=cursor, limit=limit)
    return MigrationStepPage(items=[_step_out(x) for x in page.items], next_cursor=page.next_cursor)


@router.put("/migration/projects/{project_id}/phase", response_model=MigrationProjectOut, tags=["migration"])
def set_migration_phase(project_id: UUID, body: MigrationPhaseIn, principal=Depends(require("plant:write"))) -> MigrationProjectOut:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        return _project_out(mp.set_phase(s, project_id, body.phase))


@router.put("/migration/projects/{project_id}/cutover", response_model=MigrationProjectOut, tags=["migration"])
def set_migration_cutover(project_id: UUID, body: MigrationCutoverIn,
                          principal=Depends(require("plant:write"))) -> MigrationProjectOut:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        p = mp.set_cutover(s, project_id, {"move_first": body.move_first, "stays_in_source": body.stays_in_source,
                                           "notes": body.notes}, sign_off=body.sign_off)
    return _project_out(p)


# ---- mapping --------------------------------------------------------------------------------

@router.post("/migration/projects/{project_id}/detect", response_model=MigrationMappingOut, tags=["migration"])
async def detect_migration_mapping(project_id: UUID, request: Request,
                                   principal=Depends(require("ingest:write"))) -> MigrationMappingOut:
    _, data, fields = await _upload(request)
    return await run_in_threadpool(_detect, principal, project_id, data, fields)


def _detect(principal: Any, project_id: UUID, data: bytes, fields: dict[str, str]) -> MigrationMappingOut:
    from store import migrations_plan as mp
    pm = _center()
    with tenant_db(principal) as s:
        project = mp.get_project(s, project_id)
        entity, m, version = _mapping(s, project, data, fields)
    src = pm.SOURCES[project.source]
    return MigrationMappingOut(**m.to_dict(), entities=[e for e in src.entities if e in pm.ENTITIES],
                      template_version=version, importable=pm.ENTITIES[entity].importable)


@router.get("/migration/templates", response_model=MigrationTemplateList, tags=["migration"])
def list_migration_templates(source: Optional[str] = None,
                             principal=Depends(require("plant:read"))) -> MigrationTemplateList:
    from store import migrations_plan as mp
    with tenant_db(principal) as s:
        return MigrationTemplateList(items=[_template_out(t) for t in mp.list_templates(s, source=source)])


@router.put("/migration/templates/{source}/{entity}", response_model=MigrationTemplateOut, tags=["migration"])
def save_migration_template(source: str, entity: str, body: MigrationTemplateIn,
                            principal=Depends(require("plant:write"))) -> MigrationTemplateOut:
    from store import migrations_plan as mp
    pm = _center()
    if source not in pm.SOURCES:
        raise HTTPException(422, f"unknown source {source!r}")
    if entity not in pm.SOURCES[source].entities or entity not in pm.ENTITIES:
        raise HTTPException(422, f"{pm.SOURCES[source].label} does not provide {entity!r}")
    unknown = sorted(set(body.column_map) - set(pm.ENTITIES[entity].fields))
    if unknown:
        raise HTTPException(422, f"unknown {entity} fields in column_map: {unknown}")
    with tenant_db(principal) as s:
        t = mp.save_template(s, source, entity, body.column_map)
        if body.project_id is not None:
            mp.record_step(s, body.project_id, "map", status="done", entity=entity,
                           counts={"fields": len(body.column_map)},
                           report={"column_map": body.column_map, "template_version": t.version})
    return _template_out(t)


# ---- dry run, import, re-sync ---------------------------------------------------------------

@router.post("/migration/projects/{project_id}/dry-run", response_model=MigrationDryRunStepOut, tags=["migration"])
async def migration_dry_run(project_id: UUID, request: Request,
                            principal=Depends(require("ingest:write"))) -> MigrationDryRunStepOut:
    filename, data, fields = await _upload(request)
    return await run_in_threadpool(_dry_run, principal, project_id, data, fields, filename)


def _dry_run(principal: Any, project_id: UUID, data: bytes, fields: dict[str, str], filename: str) -> MigrationDryRunStepOut:
    from store import migrations_plan as mp
    pm = _center()
    with tenant_db(principal) as s:
        project, parsed = _prepare(s, principal, project_id, data, fields, filename, "dry_run")
        report = pm.dry_run(parsed, _existing(s, parsed), plant_id=str(project.plant_id))
        step = mp.record_step(s, project_id, "dry_run", status=_status(report), entity=parsed.entity,
                              filename=filename, counts=_counts(report), report=report.to_dict())
    return MigrationDryRunStepOut(step=_step_out(step), report=MigrationDryRunOut(**report.to_dict()))


@router.post("/migration/projects/{project_id}/import", response_model=MigrationImportStepOut, tags=["migration"])
async def migration_import(project_id: UUID, request: Request,
                           principal=Depends(require("ingest:write"))) -> MigrationImportStepOut:
    filename, data, fields = await _upload(request)
    return await run_in_threadpool(_import_step, principal, project_id, data, fields, filename)


def _import_step(principal: Any, project_id: UUID, data: bytes, fields: dict[str, str],
                 filename: str) -> MigrationImportStepOut:
    from store import migrations_plan as mp
    pm = _center()
    with tenant_db(principal) as s:
        project, parsed = _prepare(s, principal, project_id, data, fields, filename, "import")
        if not pm.ENTITIES[parsed.entity].importable:
            raise _not_importable(parsed.entity)
        report = pm.dry_run(parsed, _existing(s, parsed), plant_id=str(project.plant_id))
        import_id, kind, hint = _import(s, project, parsed, data, filename)
        step = mp.record_step(s, project_id, "import", status=_status(report), entity=parsed.entity,
                              filename=filename,
                              counts=_counts(report, created=report.will_create, updated=report.will_update),
                              report={**report.to_dict(), "written": True, "import_id": str(import_id),
                                      "import_kind": kind, "review_hint": hint})
    out = MigrationDryRunOut(**{**report.to_dict(), "written": True})
    return MigrationImportStepOut(step=_step_out(step), report=out, import_id=import_id, import_kind=kind, review_hint=hint)


@router.post("/migration/projects/{project_id}/resync", response_model=MigrationResyncOut, tags=["migration"])
async def migration_resync(project_id: UUID, request: Request,
                           principal=Depends(require("ingest:write"))) -> MigrationResyncOut:
    filename, data, fields = await _upload(request)
    return await run_in_threadpool(_resync, principal, project_id, data, fields, filename)


def _resync(principal: Any, project_id: UUID, data: bytes, fields: dict[str, str], filename: str) -> MigrationResyncOut:
    """Parallel run: the source stays the system of record. Reconcile, upsert (never delete), reconcile again."""
    from store import migrations_plan as mp
    pm = _center()
    with tenant_db(principal) as s:
        project, parsed = _prepare(s, principal, project_id, data, fields, filename, "resync")
        if not pm.ENTITIES[parsed.entity].importable:
            raise _not_importable(parsed.entity)
        before = _reconcile(s, parsed)
        report = pm.dry_run(parsed, _existing(s, parsed), plant_id=str(project.plant_id))
        import_id, kind, hint = _import(s, project, parsed, data, filename)
        after = _reconcile(s, parsed)
        status = "done" if after.in_sync and not report.rejected else "warning"
        step = mp.record_step(
            s, project_id, "resync", status=status, entity=parsed.entity, filename=filename,
            counts=_counts(report, created=len(before.missing), updated=before.matched, missing=len(after.missing),
                           only_in_ours=after.only_in_ours),
            report={"before": before.to_dict(), "after": after.to_dict(), "import_id": str(import_id),
                    "import_kind": kind, "review_hint": hint, "rejected": report.rejected,
                    "unmatched": report.unmatched})
    return MigrationResyncOut(step=_step_out(step), before=_rec_out(before), after=_rec_out(after), import_id=import_id)
