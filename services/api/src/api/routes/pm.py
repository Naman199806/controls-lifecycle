"""PM optimiser and PFMEA, per line (brief 94). Line-first: every list is a line's; the plant view rolls lines up.

GET    /lines/{id}/pm                           line overview: per machine MTBF / MTTR, failure pattern, tasks, open
                                                recommendations; counts
GET    /lines/{id}/pm/tasks                     PM tasks of the line (?status, ?machine_id), keyset paged
POST   /lines/{id}/pm/tasks                     a person adds a task to a machine of the line
POST   /lines/{id}/pm/tasks/import              CSV of PM tasks (machine, title, kind, interval_days, ...)
POST   /lines/{id}/pm/tasks/from-cmms           tasks from the preventive work orders the CMMS sync brought in
PATCH  /pm/tasks/{id}                           edit a task (this app only; the CMMS changes through the export)
POST   /pm/tasks/{id}/review                    accept or reject a suggested task (AI from a manual)
POST   /pm/tasks/{id}/retire                    retire a task, with why
POST   /machines/{id}/pm/manual-suggestions     AI reads a manual's maintenance schedule -> suggested tasks, cited
GET    /machines/{id}/pm                        one machine: stats, failure pattern, tasks, recommendations
POST   /lines/{id}/pm/analyse                   rules.reliability on every machine -> recommendations (never applied)
GET    /lines/{id}/pm/recommendations           recommendations of the line (?status)
POST   /pm/recommendations/{id}/decision        a person accepts or rejects (reason required to reject)
GET    /lines/{id}/pm/export.csv                accepted recommendations as a CSV for the CMMS (marks them exported)
GET    /lines/{id}/pfmea                        PFMEA rows with S / O / D, RPN, action priority, check, data basis
POST   /lines/{id}/pfmea/propose                rows from incidents and approved 8D root causes (occurrence from data)
POST   /lines/{id}/pfmea                        a person adds a row
PUT    /pfmea/{id}                              an engineer edits a row (approved rows reopen as the next version)
POST   /pfmea/{id}/status                       draft | approved (review:write; rules.pfmea.check_row must pass)
DELETE /pfmea/{id}                              discard a proposed row
GET    /lines/{id}/pfmea/export.xlsx            the PFMEA in the standard sheet layout
GET    /lines/{id}/pm/audit                     PM audit (brief 156): rules.pm_audit flags per machine, with records
POST   /lines/{id}/pm/audit/summary             AI: at most two sentences over the audit flags, citing them

Fixed rules decide (rules.reliability, rules.pfmea); AI only reads manuals and proposes cited tasks; a person
accepts. Read-only toward PLCs, MES and the CMMS: the CMMS gets a CSV people import themselves.
"""
from __future__ import annotations

import csv
import hashlib
import importlib
import io
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from rules import pfmea as pf
from rules import pm_audit
from rules import reliability as rel

from ..core.ai_switch import why_no_ai
from ..db import tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["pm"])
log = logging.getLogger("api.pm")

TaskKind = Literal["inspection", "lubrication", "cleaning", "adjustment", "calibration", "condition_check",
                   "replacement", "overhaul", "other"]
# How CMMS exports spell a task kind (Maximo, SAP PM, Fiix, hand-made sheets) -> our kind. Unknown words stay "other".
_KIND_WORDS = {
    "inspect": "inspection", "insp": "inspection", "check": "inspection", "visual": "inspection",
    "lube": "lubrication", "lubricate": "lubrication", "grease": "lubrication", "oil": "lubrication",
    "clean": "cleaning", "wash": "cleaning", "cip": "cleaning",
    "adjust": "adjustment", "tension": "adjustment", "align": "adjustment",
    "calibrate": "calibration", "cal": "calibration",
    "measure": "condition_check", "vibration": "condition_check", "thermography": "condition_check", "cbm": "condition_check",
    "replace": "replacement", "change": "replacement", "swap": "replacement",
    "rebuild": "overhaul", "overhaul": "overhaul",
}


def _task_kind(raw: Optional[str]) -> str:
    """A CMMS kind word to our task kind: exact kinds pass, common synonyms map, anything else is "other"."""
    word = (raw or "").strip().lower().replace(" ", "_").replace("-", "_")
    if word in rel.TASK_KINDS:
        return word
    return _KIND_WORDS.get(word, _KIND_WORDS.get(word.rstrip("s"), "other"))


TaskStatus = Literal["active", "suggested", "rejected", "retired"]
RecStatus = Literal["proposed", "accepted", "rejected", "superseded"]
PfmeaStatus = Literal["proposed", "draft", "approved"]
DEFAULT_WINDOW_DAYS = 365
MAX_WINDOW_DAYS = 3650
CSV_MAX_BYTES = 2 * 1024 * 1024
MAX_MANUAL_PAGES = 400
MAX_LIST = 500
AI_LABEL = "AI suggestion from the manual · needs review"
NOT_APPLIED = ("Recommendations are never applied automatically. Accept the ones you agree with, then import "
               "the CSV export into your CMMS.")
CSV_COLUMNS = ("recommendation_id", "line", "machine", "cmms_task_id", "task", "action", "current_interval_days",
               "proposed_interval_days", "rule", "reason", "decided_by", "decided_at")


# ---- schemas ------------------------------------------------------------------------------

class PmCitation(BaseModel):
    document_id: Optional[str] = None
    page: Optional[int] = None
    line: Optional[int] = None
    quote: Optional[str] = None


class TaskOut(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: Optional[str]
    line_id: Optional[UUID]
    title: str
    kind: TaskKind
    interval_days: Optional[int]
    interval_hours: Optional[int]
    failure_mode: Optional[str]
    fault_codes: list[str]
    source: Literal["cmms", "csv", "manual_ai", "person"]
    external_id: Optional[str]
    status: TaskStatus
    citation: Optional[PmCitation]
    last_done_at: Optional[datetime]
    review_reason: Optional[str]
    reviewed_at: Optional[datetime]
    label: Optional[str] = Field(default=None, description="Set on AI suggestions")
    created_at: datetime


class TaskPage(BaseModel):
    items: list[TaskOut]
    next_cursor: Optional[str] = None


class TaskIn(BaseModel):
    machine_id: UUID
    title: str = Field(min_length=1, max_length=300)
    kind: TaskKind = "other"
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    interval_hours: Optional[int] = Field(default=None, ge=1, le=200000)
    failure_mode: Optional[str] = Field(default=None, max_length=300)
    fault_codes: list[str] = Field(default_factory=list, max_length=50)
    external_id: Optional[str] = Field(default=None, max_length=200)


class TaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    kind: Optional[TaskKind] = None
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    interval_hours: Optional[int] = Field(default=None, ge=1, le=200000)
    failure_mode: Optional[str] = Field(default=None, max_length=300)
    fault_codes: Optional[list[str]] = Field(default=None, max_length=50)


class ReviewIn(BaseModel):
    accept: bool
    reason: Optional[str] = Field(default=None, max_length=1000)


class RetireIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class RejectedRow(BaseModel):
    row: int
    reason: str
    unknown_machine: Optional[str] = None   # a machine name the line does not have: a person may say which it is


class TaskImportOut(BaseModel):
    created: int
    updated: int
    rejected: list[RejectedRow]
    tasks: list[TaskOut]


class ManualSuggestIn(BaseModel):
    document_id: UUID


class PmDroppedOut(BaseModel):
    reason: str
    page: Optional[int] = None
    title: Optional[str] = None


class ManualSuggestOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_schedule"]
    message: Optional[str] = None
    model: Optional[str] = None
    label: str = AI_LABEL
    suggested: list[TaskOut]
    dropped: list[PmDroppedOut]
    assumptions: list[str]


class AnalyseIn(BaseModel):
    window_days: int = Field(default=DEFAULT_WINDOW_DAYS, ge=30, le=MAX_WINDOW_DAYS)
    until: Optional[datetime] = Field(default=None, description="End of the window (default now, UTC)")
    target_reliability: float = Field(default=rel.DEFAULT_TARGET_RELIABILITY, ge=0.5, lt=1.0)
    machine_id: Optional[UUID] = Field(default=None, description="Only this machine of the line")


class RecommendationOut(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: Optional[str]
    line_id: Optional[UUID]
    pm_task_id: Optional[UUID]
    cmms_task_id: Optional[str]
    title: str
    fault_code: Optional[str]
    action: Literal["keep", "extend", "shorten", "add", "remove"]
    current_interval_days: Optional[int]
    proposed_interval_days: Optional[int]
    data_status: Literal["ok", "not_enough_data"]
    rule_id: str
    rule: str
    reasons: list[str]
    assumptions: list[str]
    evidence: list[rel.Evidence]
    stats: Optional[rel.ReliabilityStats]
    fit: Optional[rel.WeibullFit]
    policy_version: str
    source: str
    window_start: datetime
    window_end: datetime
    status: RecStatus
    decision_reason: Optional[str]
    decided_at: Optional[datetime]
    exported_at: Optional[datetime]
    created_at: datetime


class RecommendationPage(BaseModel):
    items: list[RecommendationOut]
    next_cursor: Optional[str] = None
    note: str = NOT_APPLIED


class AnalyseOut(BaseModel):
    window_start: datetime
    window_end: datetime
    machines: int
    recommendations: list[RecommendationOut]
    counts: dict[str, int]
    note: str = NOT_APPLIED


class PmDecisionIn(BaseModel):
    accept: bool
    reason: Optional[str] = Field(default=None, max_length=1000)


class MachineReliabilityOut(BaseModel):
    machine_id: UUID
    machine_name: str
    stats: rel.ReliabilityStats
    fit: rel.WeibullFit
    tasks: int
    suggested_tasks: int
    open_recommendations: int
    href: str


class LinePmOut(BaseModel):
    line_id: UUID
    window_start: datetime
    window_end: datetime
    machines: list[MachineReliabilityOut]
    counts: dict[str, int]
    pfmea_by_priority: dict[str, int]
    policy_version: str = rel.POLICY_VERSION
    source: str = rel.SOURCE
    note: str = NOT_APPLIED


class MachinePmOut(BaseModel):
    machine_id: UUID
    machine_name: str
    line_id: Optional[UUID]
    reliability: MachineReliabilityOut
    tasks: list[TaskOut]
    recommendations: list[RecommendationOut]


class PfmeaItemOut(BaseModel):
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    row: pf.PfmeaRow
    score: pf.RowScore
    check: pf.CheckResult
    basis: Optional[pf.RowBasis]
    data_note: Optional[str] = Field(default=None, description="When the data now says a different occurrence")
    origin: Literal["data", "person"]
    status: PfmeaStatus
    version: int
    incident_ids: list[str]
    incident_hrefs: list[str]
    problem_report_id: Optional[UUID]
    problem_report_href: Optional[str]
    approved_at: Optional[datetime]
    updated_at: datetime


class PfmeaPage(BaseModel):
    items: list[PfmeaItemOut]
    next_cursor: Optional[str] = None
    policy_version: str = pf.POLICY_VERSION
    source: str = pf.SOURCE


class ProposeIn(BaseModel):
    window_days: int = Field(default=DEFAULT_WINDOW_DAYS, ge=30, le=MAX_WINDOW_DAYS)
    until: Optional[datetime] = None


class ProposeOut(BaseModel):
    created: int
    refreshed: int
    items: list[PfmeaItemOut]


class PfmeaCreateIn(BaseModel):
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = Field(default=None, max_length=100)
    row: dict[str, Any]


class PfmeaUpdateIn(BaseModel):
    row: dict[str, Any]


class PfmeaStatusIn(BaseModel):
    status: Literal["draft", "approved"]


# ---- dependencies -------------------------------------------------------------------------

def _repo():
    import store

    mod = getattr(store, "pm_plans", None)
    if mod is None:   # not re-exported by store/__init__ yet (see PR notes)
        mod = importlib.import_module("store.pm_plans")
    return mod


def get_pm_llm():
    """The provider, or None when none is configured (no manual suggestions then; people add tasks by hand)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _window(days: int, until: Optional[datetime]) -> tuple[datetime, datetime]:
    end = until or _now()
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return end - timedelta(days=days), end


def _log_usage(principal: Any, feature: str, model: Optional[str], tokens_in: int, tokens_out: int,
               latency_ms: int) -> None:
    import store

    from .. import db

    if not model or not (tokens_in or tokens_out):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=feature, model=model,
                                      input_tokens=tokens_in, output_tokens=tokens_out, latency_ms=latency_ms,
                                      cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _manual_pages(principal: Any, machine_id: UUID, document_id: UUID) -> tuple[list[Any], Optional[str]]:
    """The pages of a manual uploaded for this machine (brief 66), and a hint (machine name)."""
    import store.manual_parts as manual_parts
    from jobqueue import get_documents
    from parser.documents import read_pdf
    from store import documents, machines

    with tenant_db(principal) as s:
        m = machines.get(s, machine_id)
        if not any(x.document_id == document_id for x in manual_parts.list_manuals(s, machine_id)):
            raise HTTPException(404, "Manual not found for this machine; upload it on the machine's Manuals tab")
        doc = documents.get(s, document_id)
    pdf = read_pdf(get_documents().get(doc.storage_ref, principal.tenant_id))
    return list(pdf.pages)[:MAX_MANUAL_PAGES], m.name


# ---- mapping ------------------------------------------------------------------------------

def task_out(t: Any) -> TaskOut:
    return TaskOut(id=t.id, machine_id=t.machine_id, machine_name=t.machine_name, line_id=t.line_id, title=t.title,
                   kind=t.kind, interval_days=t.interval_days, interval_hours=t.interval_hours,
                   failure_mode=t.failure_mode, fault_codes=list(t.fault_codes), source=t.source,
                   external_id=t.external_id, status=t.status,
                   citation=PmCitation.model_validate(t.citation) if t.citation else None, last_done_at=t.last_done_at,
                   review_reason=t.review_reason, reviewed_at=t.reviewed_at,
                   label=AI_LABEL if t.source == "manual_ai" and t.status == "suggested" else None,
                   created_at=t.created_at)


def rec_out(r: Any) -> RecommendationOut:
    d = dict(r.detail or {})
    return RecommendationOut(
        id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id, pm_task_id=r.pm_task_id,
        cmms_task_id=r.task_external_id, title=r.title, fault_code=r.fault_code, action=r.action,
        current_interval_days=r.current_interval_days, proposed_interval_days=r.proposed_interval_days,
        data_status=r.data_status, rule_id=r.rule_id, rule=d.get("rule") or rel.RULES.get(r.rule_id, r.rule_id),
        reasons=list(d.get("reasons") or []), assumptions=list(d.get("assumptions") or []),
        evidence=[rel.Evidence.model_validate(e) for e in d.get("evidence") or []],
        stats=rel.ReliabilityStats.model_validate(d["stats"]) if d.get("stats") else None,
        fit=rel.WeibullFit.model_validate(d["fit"]) if d.get("fit") else None, policy_version=r.policy_version,
        source=d.get("source") or rel.SOURCE, window_start=r.window_start, window_end=r.window_end, status=r.status,
        decision_reason=r.decision_reason, decided_at=r.decided_at, exported_at=r.exported_at,
        created_at=r.created_at)


def _row(content: dict[str, Any]) -> pf.PfmeaRow:
    try:
        return pf.PfmeaRow.model_validate(content or {})
    except ValidationError as e:
        raise HTTPException(422, f"Invalid PFMEA row: {e.errors()[0]['msg']}") from None


def item_out(it: Any) -> PfmeaItemOut:
    row = _row(it.content)
    basis = pf.RowBasis.model_validate(it.basis) if it.basis else None
    note = None
    if basis and basis.occurrence.rating is not None and basis.occurrence.rating != row.occurrence:
        have = f"O{row.occurrence}" if row.occurrence else "no occurrence"
        note = f"The failure data now says O{basis.occurrence.rating} (row has {have}). {basis.occurrence.message}"
    return PfmeaItemOut(
        id=it.id, line_id=it.line_id, machine_id=it.machine_id, machine_name=it.machine_name, fault_code=it.fault_code,
        row=row, score=pf.score_row(row), check=pf.check_row(row), basis=basis, data_note=note, origin=it.origin,
        status=it.status, version=it.version, incident_ids=list(it.incident_ids),
        incident_hrefs=[f"/incidents/{i}" for i in it.incident_ids],
        problem_report_id=it.problem_report_id,
        problem_report_href=None if it.problem_report_id is None or it.report_incident_id is None
        else f"/incidents/{it.report_incident_id}/report?id={it.problem_report_id}",
        approved_at=it.approved_at, updated_at=it.updated_at)


def _scores(row: pf.PfmeaRow) -> Any:
    sc = pf.score_row(row)
    return _repo().Scores(severity=row.severity, occurrence=row.occurrence, detection=row.detection, rpn=sc.rpn,
                          action_priority=sc.action_priority)


def _failure_records(fails: list[Any]) -> list[rel.FailureRecord]:
    return [rel.FailureRecord(at=f.at, repair_minutes=f.repair_minutes, fault_code=f.fault_code, source=f.source,
                              ref=str(f.id), label=(f.label or "")[:300]) for f in fails]


def _task_ref(t: Any) -> rel.PmTaskRef:
    return rel.PmTaskRef(id=str(t.id), title=t.title, kind=t.kind, interval_days=t.interval_days,
                         failure_mode=t.failure_mode, fault_codes=list(t.fault_codes))


def _line_of(s: Any, line_id: UUID) -> Any:
    from store import lines

    return lines.get(s, line_id)


def _machine_on_line(s: Any, machine_id: UUID, line_id: UUID) -> Any:
    from store import machines

    m = machines.get(s, machine_id)
    if m.line_id != line_id and str(m.line_id) != str(line_id):
        raise HTTPException(422, "The machine is not on this line")
    return m


def _all(fn, *args, **kw) -> list[Any]:
    """Every page of a keyset-paged store list, capped at MAX_LIST."""
    out, cursor = [], None
    while True:
        page = fn(*args, cursor=cursor, limit=200, **kw)
        out += page.items
        cursor = page.next_cursor
        if not cursor or len(out) >= MAX_LIST:
            return out[:MAX_LIST]


def _reliability(s: Any, m_id: UUID, name: str, start: datetime, end: datetime,
                 tasks: list[Any], recs: list[Any]) -> MachineReliabilityOut:
    st = rel.reliability_stats(_failure_records(_repo().failures(s, m_id, since=start, until=end)), start, end)
    return MachineReliabilityOut(
        machine_id=m_id, machine_name=name, stats=st, fit=rel.weibull_fit(st.intervals_days),
        tasks=sum(1 for t in tasks if t.machine_id == m_id and t.status == "active"),
        suggested_tasks=sum(1 for t in tasks if t.machine_id == m_id and t.status == "suggested"),
        open_recommendations=sum(1 for r in recs if r.machine_id == m_id and r.status == "proposed"),
        href=f"/machines/{m_id}/pm")


# ---- line overview ----------------------------------------------------------------------------

@router.get("/lines/{line_id}/pm", response_model=LinePmOut)
def line_pm(line_id: UUID, window_days: int = Query(DEFAULT_WINDOW_DAYS, ge=30, le=MAX_WINDOW_DAYS),
            until: Optional[datetime] = None, principal=Depends(require("plant:read"))) -> LinePmOut:
    start, end = _window(window_days, until)
    repo = _repo()
    with tenant_db(principal) as s:
        _line_of(s, line_id)
        ms = repo.line_machines(s, line_id)
        tasks = _all(repo.list_tasks, s, line_id=line_id)
        recs = _all(repo.list_recommendations, s, line_id=line_id, status=["proposed", "accepted"])
        rows = _all(repo.list_items, s, line_id)
        machines = [_reliability(s, m.id, m.name, start, end, tasks, recs) for m in ms]
    by_ap = {"H": 0, "M": 0, "L": 0, "unscored": 0}
    for it in rows:
        by_ap[it.action_priority or "unscored"] += 1
    counts = {"tasks": sum(1 for t in tasks if t.status == "active"),
              "suggested_tasks": sum(1 for t in tasks if t.status == "suggested"),
              "proposed": sum(1 for r in recs if r.status == "proposed"),
              "accepted_not_exported": sum(1 for r in recs if r.status == "accepted" and r.exported_at is None),
              "pfmea_rows": len(rows), "pfmea_approved": sum(1 for r in rows if r.status == "approved")}
    return LinePmOut(line_id=line_id, window_start=start, window_end=end, machines=machines, counts=counts,
                     pfmea_by_priority=by_ap)


# ---- tasks --------------------------------------------------------------------------------

@router.get("/lines/{line_id}/pm/tasks", response_model=TaskPage)
def list_line_tasks(line_id: UUID, status: Optional[TaskStatus] = None, machine_id: Optional[UUID] = None,
                    cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                    principal=Depends(require("plant:read"))) -> TaskPage:
    with tenant_db(principal) as s:
        if machine_id is not None:
            _machine_on_line(s, machine_id, line_id)
        page = _repo().list_tasks(s, line_id=line_id, machine_id=machine_id, status=status, cursor=cursor,
                                  limit=limit)
    return TaskPage(items=[task_out(t) for t in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/pm/tasks", response_model=TaskOut, status_code=201)
def add_task(line_id: UUID, body: TaskIn, principal=Depends(require("plant:write"))) -> TaskOut:
    repo = _repo()
    with tenant_db(principal) as s:
        _machine_on_line(s, body.machine_id, line_id)
        t = repo.create_task(s, repo.TaskIn(machine_id=body.machine_id, title=body.title, source="person",
                                            kind=body.kind, interval_days=body.interval_days,
                                            interval_hours=body.interval_hours, failure_mode=body.failure_mode,
                                            fault_codes=body.fault_codes, external_id=body.external_id))
    return task_out(t)


@router.patch("/pm/tasks/{task_id}", response_model=TaskOut)
def edit_task(task_id: UUID, body: TaskPatch, principal=Depends(require("plant:write"))) -> TaskOut:
    with tenant_db(principal) as s:
        t = _repo().update_task(s, task_id, **body.model_dump(exclude_unset=True))
    return task_out(t)


@router.post("/pm/tasks/{task_id}/review", response_model=TaskOut)
def review_task(task_id: UUID, body: ReviewIn, principal=Depends(require("plant:write"))) -> TaskOut:
    with tenant_db(principal) as s:
        t = _repo().review_task(s, task_id, accept=body.accept, reason=body.reason)
    log.info("pm_task_review", extra={"event": "pm_task_review", "code": "accept" if body.accept else "reject"})
    return task_out(t)


@router.post("/pm/tasks/{task_id}/retire", response_model=TaskOut)
def retire_task(task_id: UUID, body: RetireIn, principal=Depends(require("plant:write"))) -> TaskOut:
    with tenant_db(principal) as s:
        t = _repo().retire_task(s, task_id, reason=body.reason)
    return task_out(t)


def _csv_rows(data: bytes) -> list[dict[str, str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(422, "The CSV has no header row")
    return [{(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items() if k}
            for r in reader]


def _int(v: str, name: str, hi: int) -> Optional[int]:
    if not v:
        return None
    try:
        n = int(float(v))
    except ValueError:
        raise ValueError(f"{name} is not a number") from None
    if not 1 <= n <= hi:
        raise ValueError(f"{name} must be 1 to {hi}")
    return n


@router.post("/lines/{line_id}/pm/tasks/import", response_model=TaskImportOut)
async def import_tasks_csv(line_id: UUID, request: Request,
                           principal=Depends(require("plant:write"))) -> TaskImportOut:
    """CSV columns: machine (name or id), title, kind, interval_days, interval_hours, failure_mode,
    fault_codes (separated by ;), task_id (the CMMS id), last_done (YYYY-MM-DD)."""
    filename, data, _ = await read_upload(request, CSV_MAX_BYTES)
    if not (filename or "").lower().endswith((".csv", ".txt")):
        raise HTTPException(415, "PM task lists must be a .csv export")
    rows = _csv_rows(data)
    if len(rows) > 2000:
        raise HTTPException(413, "At most 2000 PM tasks per file")
    repo = _repo()
    rejected: list[RejectedRow] = []
    items = []
    with tenant_db(principal) as s:
        _line_of(s, line_id)
        ms = repo.line_machines(s, line_id)
        by_name = {m.name.casefold(): m.id for m in ms}
        by_id = {str(m.id): m.id for m in ms}
        known = getattr(repo, "known_machine", None)     # names a person answered for (brief 329)
        expected = ", ".join(sorted(m.name for m in ms)) or "none yet"
        for n, r in enumerate(rows, start=2):
            ref = r.get("machine") or r.get("machine_name") or r.get("asset") or ""
            mid = by_id.get(ref) or by_name.get(ref.casefold()) or by_id.get((known(s, ref, line_id) if known else None) or "")
            if mid is None:
                rejected.append(RejectedRow(row=n, unknown_machine=ref or None,
                                            reason=f"machine '{ref}' is not on this line. Expected one of: {expected}"))
                continue
            kind = _task_kind(r.get("kind"))
            try:
                last = datetime.fromisoformat(r["last_done"]).replace(tzinfo=timezone.utc) if r.get("last_done") \
                    else None
                items.append(repo.TaskIn(
                    machine_id=mid, title=r.get("title") or r.get("task") or "", source="csv", kind=kind,
                    interval_days=_int(r.get("interval_days", ""), "interval_days", 3650),
                    interval_hours=_int(r.get("interval_hours", ""), "interval_hours", 200000),
                    failure_mode=r.get("failure_mode") or None,
                    fault_codes=[c for c in (r.get("fault_codes") or "").split(";") if c.strip()],
                    external_id=r.get("task_id") or r.get("external_id") or None, last_done_at=last))
            except ValueError as e:
                rejected.append(RejectedRow(row=n, reason=str(e)))
                continue
            if not items[-1].title.strip():
                items.pop()
                rejected.append(RejectedRow(row=n, reason="title is empty"))
        got = repo.import_tasks(s, items)
    return TaskImportOut(created=len(got.created), updated=len(got.updated), rejected=rejected[:200],
                         tasks=[task_out(t) for t in got.created + got.updated][:MAX_LIST])


@router.post("/lines/{line_id}/pm/tasks/from-cmms", response_model=TaskImportOut)
def tasks_from_cmms(line_id: UUID, principal=Depends(require("plant:write"))) -> TaskImportOut:
    """PM tasks from the preventive work orders the CMMS sync imported (read-only, brief 81): one task per
    machine and work description, its interval the median gap between the work orders (needs 3)."""
    repo = _repo()
    items = []
    with tenant_db(principal) as s:
        _line_of(s, line_id)
        for m in repo.line_machines(s, line_id):
            groups: dict[str, list[Any]] = {}
            for w in repo.preventive_work_orders(s, m.id):
                key = " ".join((w.description or "").split()).casefold()[:200]
                if key:
                    groups.setdefault(key, []).append(w)
            for key, ws in groups.items():
                items.append(repo.TaskIn(
                    machine_id=m.id, title=" ".join((ws[-1].description or "").split())[:300], source="cmms",
                    kind="other", interval_days=rel.infer_interval_days([w.opened_at for w in ws]),
                    external_id="desc:" + hashlib.sha1(key.encode()).hexdigest()[:16],
                    last_done_at=max(w.opened_at for w in ws)))
        got = repo.import_tasks(s, items)
    return TaskImportOut(created=len(got.created), updated=len(got.updated), rejected=[],
                         tasks=[task_out(t) for t in got.created + got.updated][:MAX_LIST])


@router.post("/machines/{machine_id}/pm/manual-suggestions", response_model=ManualSuggestOut)
def manual_suggestions(machine_id: UUID, body: ManualSuggestIn, principal=Depends(require("ai:use")),
                       llm=Depends(get_pm_llm)) -> ManualSuggestOut:
    from ai.features.pm_tasks import ASSUMPTIONS, FEATURE, candidate_lines, suggest_pm_tasks

    repo = _repo()
    pages, hint = _manual_pages(principal, machine_id, body.document_id)
    if llm is None:
        return ManualSuggestOut(ai_status="not_configured", message=why_no_ai("No AI provider is configured.") + " Add PM tasks "
                                "by hand or import a CSV.", suggested=[], dropped=[], assumptions=list(ASSUMPTIONS))
    if not candidate_lines(pages):
        return ManualSuggestOut(ai_status="no_schedule", message="No line in this manual states a maintenance "
                                "interval.", suggested=[], dropped=[], assumptions=list(ASSUMPTIONS))
    with tenant_db(principal) as s:
        known = {(t.title.casefold(), (t.citation or {}).get("page"))
                 for t in _all(repo.list_tasks, s, machine_id=machine_id)
                 if t.source == "manual_ai" and (t.citation or {}).get("document_id") == str(body.document_id)}
    t0 = time.monotonic()
    try:
        out = suggest_pm_tasks(llm, pages, hint=hint, known=known)
    except Exception as exc:  # noqa: BLE001 - a provider outage degrades the feature, never the app
        log.warning("pm_manual_ai_failed", extra={"error_class": type(exc).__name__})
        return ManualSuggestOut(ai_status="failed", message="The AI could not read the manual right now.",
                                suggested=[], dropped=[], assumptions=list(ASSUMPTIONS))
    _log_usage(principal, FEATURE, out.model, out.input_tokens, out.output_tokens, int((time.monotonic() - t0) * 1000))
    with tenant_db(principal) as s:
        made = [repo.create_task(s, repo.TaskIn(
            machine_id=machine_id, title=x.title, source="manual_ai", status="suggested", kind=x.kind,
            interval_days=x.interval_days, interval_hours=x.interval_hours, failure_mode=x.failure_mode,
            citation={"document_id": str(body.document_id), "page": x.page, "line": x.line, "quote": x.quote}))
            for x in out.suggestions]
    return ManualSuggestOut(ai_status="ok" if out.failed_chunks == 0 or made else "failed", model=out.model,
                            suggested=[task_out(t) for t in made],
                            dropped=[PmDroppedOut(reason=d.reason, page=d.page, title=d.title) for d in out.dropped],
                            assumptions=list(out.assumptions))


# ---- recommendations ------------------------------------------------------------------------

def _analyse_machine(s: Any, m_id: UUID, start: datetime, end: datetime, target: float) -> list[Any]:
    repo = _repo()
    tasks = [t for t in _all(repo.list_tasks, s, machine_id=m_id, status="active")]
    fails = _failure_records(repo.failures(s, m_id, since=start, until=end))
    drift = repo.drift_events(s, m_id, since=start, until=end)
    pm_done = len(repo.preventive_work_orders(s, m_id, since=start, until=end))
    try:
        recs = rel.recommend_for_machine([_task_ref(t) for t in tasks], fails, window_start=start, window_end=end,
                                         drift_events=drift, pm_done=pm_done, target_reliability=target)
    except rel.ReliabilityInputError as e:
        raise HTTPException(422, e.message) from None
    return repo.save_analysis(s, m_id, [repo.RecommendationIn(
        machine_id=m_id, title=r.title, action=r.action, data_status=r.data_status, rule_id=r.rule_id,
        policy_version=r.policy_version, window_start=start, window_end=end,
        pm_task_id=UUID(r.task_id) if r.task_id else None, fault_code=r.fault_code,
        current_interval_days=r.current_interval_days, proposed_interval_days=r.proposed_interval_days,
        detail=r.model_dump(mode="json")) for r in recs])


@router.post("/lines/{line_id}/pm/analyse", response_model=AnalyseOut)
def analyse_line(line_id: UUID, body: AnalyseIn, principal=Depends(require("plant:write"))) -> AnalyseOut:
    start, end = _window(body.window_days, body.until)
    repo = _repo()
    out: list[Any] = []
    with tenant_db(principal) as s:
        _line_of(s, line_id)
        ms = repo.line_machines(s, line_id)
        if body.machine_id is not None:
            ms = [m for m in ms if m.id == body.machine_id]
            if not ms:
                raise HTTPException(422, "The machine is not on this line")
        for m in ms:
            out += _analyse_machine(s, m.id, start, end, body.target_reliability)
    counts: dict[str, int] = {a: 0 for a in ("keep", "extend", "shorten", "add", "remove", "not_enough_data")}
    for r in out:
        counts[r.action] += 1
        counts["not_enough_data"] += r.data_status == "not_enough_data"
    log.info("pm_analyse", extra={"event": "pm_analyse", "code": str(len(out))})
    return AnalyseOut(window_start=start, window_end=end, machines=len(ms), recommendations=[rec_out(r) for r in out],
                      counts=counts)


@router.get("/lines/{line_id}/pm/recommendations", response_model=RecommendationPage)
def list_line_recommendations(line_id: UUID, status: Optional[RecStatus] = None, cursor: Optional[str] = None,
                              limit: int = Query(50, ge=1, le=200),
                              principal=Depends(require("plant:read"))) -> RecommendationPage:
    with tenant_db(principal) as s:
        page = _repo().list_recommendations(s, line_id=line_id, status=status, cursor=cursor, limit=limit)
    return RecommendationPage(items=[rec_out(r) for r in page.items], next_cursor=page.next_cursor)


@router.post("/pm/recommendations/{rec_id}/decision", response_model=RecommendationOut)
def decide_recommendation(rec_id: UUID, body: PmDecisionIn,
                          principal=Depends(require("plant:write"))) -> RecommendationOut:
    with tenant_db(principal) as s:
        r = _repo().decide(s, rec_id, accept=body.accept, reason=body.reason)
    log.info("pm_decision", extra={"event": "pm_decision", "code": r.status})
    return rec_out(r)


def _cell(v: Any) -> str:
    """CSV cell safe to open in a spreadsheet (no formula injection)."""
    t = "" if v is None else str(v)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t


@router.get("/lines/{line_id}/pm/export.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}}})
def export_csv(line_id: UUID, include_exported: bool = False,
               principal=Depends(require("plant:write"))) -> Response:
    """Accepted recommendations for the CMMS. People import this file; this app never writes to the CMMS."""
    with tenant_db(principal) as s:
        line = _line_of(s, line_id)
        got = _repo().export_accepted(s, line_id, include_exported=include_exported)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for r in got:
        o = rec_out(r)
        w.writerow([_cell(x) for x in (r.id, line.name, r.machine_name, r.task_external_id, r.title, r.action,
                                       r.current_interval_days, r.proposed_interval_days, r.rule_id,
                                       " ".join(o.reasons)[:1000], r.decided_by, r.decided_at)])
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="pm-changes-{line_id}.csv"'})


@router.get("/machines/{machine_id}/pm", response_model=MachinePmOut)
def machine_pm(machine_id: UUID, window_days: int = Query(DEFAULT_WINDOW_DAYS, ge=30, le=MAX_WINDOW_DAYS),
               until: Optional[datetime] = None, principal=Depends(require("plant:read"))) -> MachinePmOut:
    from store import machines

    start, end = _window(window_days, until)
    repo = _repo()
    with tenant_db(principal) as s:
        m = machines.get(s, machine_id)
        tasks = _all(repo.list_tasks, s, machine_id=machine_id)
        recs = _all(repo.list_recommendations, s, machine_id=machine_id, status=["proposed", "accepted"])
        relo = _reliability(s, machine_id, m.name, start, end, tasks, recs)
    return MachinePmOut(machine_id=machine_id, machine_name=m.name, line_id=m.line_id, reliability=relo,
                        tasks=[task_out(t) for t in tasks], recommendations=[rec_out(r) for r in recs])


# ---- PFMEA --------------------------------------------------------------------------------

@router.get("/lines/{line_id}/pfmea", response_model=PfmeaPage)
def list_pfmea(line_id: UUID, status: Optional[PfmeaStatus] = None, cursor: Optional[str] = None,
               limit: int = Query(100, ge=1, le=200), principal=Depends(require("plant:read"))) -> PfmeaPage:
    with tenant_db(principal) as s:
        page = _repo().list_items(s, line_id, status=status, cursor=cursor, limit=limit)
    return PfmeaPage(items=[item_out(i) for i in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/pfmea/propose", response_model=ProposeOut)
def propose_pfmea(line_id: UUID, body: ProposeIn, principal=Depends(require("plant:write"))) -> ProposeOut:
    start, end = _window(body.window_days, body.until)
    repo = _repo()
    created = refreshed = 0
    out = []
    with tenant_db(principal) as s:
        _line_of(s, line_id)
        modes = repo.failure_modes(s, line_id, since=start, until=end)
        causes = repo.approved_causes(s, line_id)
        for m in modes:
            cause = next((c for c in causes if c.machine_id == m.machine_id
                          and (c.fault_code or "").casefold() == m.fault_code.casefold()), None)
            data = pf.FailureModeData(
                machine_name=m.machine_name or "", process_step=m.machine_name or "", fault_code=m.fault_code,
                title=m.title[:pf.MAX_TEXT], failures=m.failures, window_days=(end - start).days,
                worst_incident_severity=m.worst_severity, root_cause=cause.root_cause if cause else None,
                root_cause_category=cause.root_cause_category if cause else None,
                permanent_fixes=list(cause.permanent_fixes) if cause else [],
                incident_ids=[str(i) for i in m.incident_ids], report_ids=[str(cause.report_id)] if cause else [])
            (p,) = pf.propose_rows([data])
            basis = p.basis.model_dump(mode="json")
            have = repo.find_data_item(s, line_id, m.machine_id, m.fault_code)
            if have is not None:
                out.append(repo.refresh_basis(s, have.id, basis, incident_ids=p.incident_ids,
                                              incident_id=m.latest_incident_id))
                refreshed += 1
                continue
            out.append(repo.create_item(s, repo.PfmeaIn(
                line_id=line_id, machine_id=m.machine_id, fault_code=m.fault_code, origin="data",
                content=p.row.model_dump(mode="json"), scores=_scores(p.row), basis=basis,
                incident_id=m.latest_incident_id, problem_report_id=cause.report_id if cause else None,
                incident_ids=p.incident_ids)))
            created += 1
    return ProposeOut(created=created, refreshed=refreshed, items=[item_out(i) for i in out])


@router.post("/lines/{line_id}/pfmea", response_model=PfmeaItemOut, status_code=201)
def add_pfmea(line_id: UUID, body: PfmeaCreateIn, principal=Depends(require("plant:write"))) -> PfmeaItemOut:
    row = _row(body.row)
    repo = _repo()
    with tenant_db(principal) as s:
        if body.machine_id is not None:
            _machine_on_line(s, body.machine_id, line_id)
        it = repo.create_item(s, repo.PfmeaIn(line_id=line_id, machine_id=body.machine_id, fault_code=body.fault_code,
                                              content=row.model_dump(mode="json"), scores=_scores(row)))
    return item_out(it)


@router.put("/pfmea/{item_id}", response_model=PfmeaItemOut)
def edit_pfmea(item_id: UUID, body: PfmeaUpdateIn, principal=Depends(require("plant:write"))) -> PfmeaItemOut:
    row = _row(body.row)
    with tenant_db(principal) as s:
        it = _repo().update_item(s, item_id, content=row.model_dump(mode="json"), scores=_scores(row))
    return item_out(it)


@router.post("/pfmea/{item_id}/status", response_model=PfmeaItemOut)
def pfmea_status(item_id: UUID, body: PfmeaStatusIn, principal=Depends(require("plant:write"))) -> PfmeaItemOut:
    if body.status == "approved" and not principal.has_scope("review:write"):
        raise HTTPException(403, "Missing scope: review:write")
    repo = _repo()
    with tenant_db(principal) as s:
        cur = repo.get_item(s, item_id)
        if body.status == "approved":
            res = pf.check_row(_row(cur.content))
            if not res.ok:
                raise HTTPException(422, "Not ready to approve: " + "; ".join(i.message for i in res.issues))
        it = repo.set_item_status(s, item_id, body.status)
    log.info("pfmea_status", extra={"event": "pfmea_status", "code": body.status})
    return item_out(it)


@router.delete("/pfmea/{item_id}", status_code=204, response_class=Response)
def discard_pfmea(item_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    with tenant_db(principal) as s:
        _repo().discard_item(s, item_id)
    return Response(status_code=204)


@router.get("/lines/{line_id}/pfmea/export.xlsx", response_class=Response,
            responses={200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}}})
def export_pfmea(line_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    with tenant_db(principal) as s:
        line = _line_of(s, line_id)
        items = _all(_repo().list_items, s, line_id)
    rows = [_row(i.content) for i in items]
    table = pf.xlsx_rows(rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "PFMEA"
    ws.append([f"Process FMEA · {line.name}"])
    ws.append([f"Exported {_now():%Y-%m-%d %H:%M} UTC · {pf.POLICY_VERSION}"])
    ws.append([])
    ws.append(table[0] + ["Status", "Version"])
    for cell in ws[4]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E5E7EB")
    fills = {"H": "FECACA", "M": "FDE68A", "L": "D1FAE5"}
    ap_col = pf.COLUMNS.index("AP") + 1
    for it, vals in zip(items, table[1:]):
        ws.append([_cell(v) if isinstance(v, str) else v for v in vals] + [it.status, it.version])
        ap = ws.cell(row=ws.max_row, column=ap_col)
        if ap.value in fills:
            ap.fill = PatternFill("solid", fgColor=fills[ap.value])
    for col in ws.iter_cols(min_row=4):
        for c in col:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A5"
    src = wb.create_sheet("Source")
    src.append(["Rules", pf.SOURCE])
    src.append(["Policy", pf.POLICY_VERSION])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="pfmea-{line_id}.xlsx"'})

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
Citation = PmCitation
DecisionIn = PmDecisionIn
DroppedOut = PmDroppedOut


# ---- PM audit (brief 156) ---------------------------------------------------------------------
# GET  /lines/{id}/pm/audit            rules.pm_audit on every machine of the line: flags with their records
# POST /lines/{id}/pm/audit/summary    AI: at most two sentences over the flags, citing them (ai:use)
# Fixed rules raise every flag; the summary only explains. Nothing is applied: people change PM tasks here or in
# the CMMS themselves.

AUDIT_MANUALS_PER_MACHINE = 3
AUDIT_MAX_WORK_ORDERS = 2000
AUDIT_NOTE = ("Fixed rules raise every flag from the PM work orders, stops and manuals shown with it. Nothing is "
              "changed automatically: a person decides, then edits the PM task or the CMMS.")


class PmAuditWindowIn(BaseModel):
    window_days: int = Field(default=DEFAULT_WINDOW_DAYS, ge=90, le=MAX_WINDOW_DAYS)
    until: Optional[datetime] = None


class PmAuditOut(BaseModel):
    line_id: UUID
    line_name: str
    window_start: datetime
    window_end: datetime
    audit: pm_audit.PmAuditLine
    manual_notes: list[str] = Field(default_factory=list, description="Manuals that could not be read")
    note: str = AUDIT_NOTE


class PmAuditCiteOut(BaseModel):
    id: str
    machine: str
    rule: str


class PmAuditSummaryOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_flags"]
    text: Optional[str] = None
    cites: list[PmAuditCiteOut] = Field(default_factory=list)
    message: Optional[str] = None
    model: Optional[str] = None
    label: str = "AI suggestion · needs review · cites the rule flags"


def _audit_task(t: Any) -> pm_audit.PmAuditTask:
    return pm_audit.PmAuditTask(id=str(t.id), title=t.title, kind=t.kind, interval_days=t.interval_days,
                                interval_hours=t.interval_hours, fault_codes=list(t.fault_codes),
                                external_id=t.external_id)


def _audit_pm_done(s: Any, machine_id: UUID, start: datetime, end: datetime) -> list[pm_audit.PmAuditDone]:
    """Completed preventive work orders of a machine in the window (CMMS copies, read-only): newest first pages."""
    from store import work_orders

    out: list[pm_audit.PmAuditDone] = []
    cursor, seen = None, 0
    while True:
        page = work_orders.list_by_machine(s, machine_id, cursor=cursor, limit=200)
        for w in page.items:
            seen += 1
            if w.type != "preventive" or w.closed_at is None or not (start <= w.closed_at <= end):
                continue
            out.append(pm_audit.PmAuditDone(
                ref=(w.external_id or str(w.id))[:100], at=w.closed_at, description=(w.description or "")[:2000],
                failure_code=w.failure_code, part_ref=(w.part_ref or w.raw_part_ref or None),
                label=f"WO {w.external_id}: {w.description or ''}".strip()[:300]))
        cursor = page.next_cursor
        oldest = page.items[-1].opened_at if page.items else None
        if not cursor or seen >= AUDIT_MAX_WORK_ORDERS or (oldest is not None and oldest < start):
            return out


def _audit_manual_pages(principal: Any, machine_id: UUID) -> tuple[list[pm_audit.PmAuditManualPage], list[str]]:
    """Text of the machine's newest manuals (brief 66), for PMA-4. A manual that cannot be read is noted, not fatal."""
    import store.manual_parts as manual_parts
    from jobqueue import get_documents
    from parser.documents import read_pdf
    from store import documents

    with tenant_db(principal) as s:
        mans = manual_parts.list_manuals(s, machine_id)[:AUDIT_MANUALS_PER_MACHINE]
        docs = [(m.document_id, m.filename, documents.get(s, m.document_id)) for m in mans]
    pages: list[pm_audit.PmAuditManualPage] = []
    notes: list[str] = []
    for doc_id, name, doc in docs:
        try:
            pdf = read_pdf(get_documents().get(doc.storage_ref, principal.tenant_id))
        except Exception as exc:  # noqa: BLE001 - one unreadable manual never fails the audit
            log.warning("pm_audit_manual_unreadable", extra={"error_class": type(exc).__name__})
            notes.append(f"{name}: could not be read, so its intervals were not checked")
            continue
        pages += [pm_audit.PmAuditManualPage(document_id=str(doc_id), page=p.number, text=p.text, filename=name)
                  for p in list(pdf.pages)[:MAX_MANUAL_PAGES]]
    return pages, notes


def _run_audit(line_id: UUID, window_days: int, until: Optional[datetime], principal: Any) -> PmAuditOut:
    start, end = _window(window_days, until)
    repo = _repo()
    with tenant_db(principal) as s:
        line = _line_of(s, line_id)
        rows = []
        for m in repo.line_machines(s, line_id):
            tasks = _all(repo.list_tasks, s, machine_id=m.id, status="active")
            rows.append((m, tasks, _audit_pm_done(s, m.id, start, end),
                         _failure_records(repo.failures(s, m.id, since=start, until=end))))
    inputs, notes = [], []
    for m, tasks, done, stops in rows:
        pages, why = _audit_manual_pages(principal, m.id) if tasks else ([], [])
        notes += [f"{m.name} · {n}" for n in why]
        inputs.append(pm_audit.PmAuditMachineInput(
            machine_id=str(m.id), machine_name=m.name, tasks=[_audit_task(t) for t in tasks], done=done,
            stops=stops, manual_pages=pages))
    return PmAuditOut(line_id=line_id, line_name=getattr(line, "name", ""), window_start=start, window_end=end,
                      audit=pm_audit.audit_line(inputs, as_of=end), manual_notes=notes)


@router.get("/lines/{line_id}/pm/audit", response_model=PmAuditOut)
def line_pm_audit(line_id: UUID, window_days: int = Query(DEFAULT_WINDOW_DAYS, ge=90, le=MAX_WINDOW_DAYS),
                  until: Optional[datetime] = None, principal=Depends(require("plant:read"))) -> PmAuditOut:
    return _run_audit(line_id, window_days, until, principal)


@router.post("/lines/{line_id}/pm/audit/summary", response_model=PmAuditSummaryOut)
def line_pm_audit_summary(line_id: UUID, body: PmAuditWindowIn, principal=Depends(require("ai:use")),
                          llm=Depends(get_pm_llm)) -> PmAuditSummaryOut:
    from ai.features.pm_audit_summary import FEATURE, LABEL, FlagFact, summarize

    out = _run_audit(line_id, body.window_days, body.until, principal)
    facts = [FlagFact(id=f.id, machine=f.machine_name, rule=f.title, text=f.why)
             for m in out.audit.machines for f in m.flags]
    t0 = time.monotonic()
    got = summarize(llm, facts, line=out.line_name)
    _log_usage(principal, FEATURE, got.model, got.usage.input_tokens, got.usage.output_tokens,
               int((time.monotonic() - t0) * 1000))
    return PmAuditSummaryOut(ai_status=got.ai_status, text=got.text, message=got.message, model=got.model,
                             cites=[PmAuditCiteOut(id=c.id, machine=c.machine, rule=c.rule) for c in got.cites],
                             label=LABEL)
