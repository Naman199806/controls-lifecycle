"""SOPs, one-point lessons and the skills matrix, per line (brief 95).

GET   /sops/layout                          step and hazard kinds, skill levels, policy and sources
GET   /lines/{id}/sops                      the line's SOPs and OPLs (kind, status, machine filters; cursor paged)
POST  /lines/{id}/sops                      a blank SOP / OPL written by hand
POST  /incidents/{id}/sops                  one click on a resolved incident: cited AI draft + parts from the record
POST  /problem-reports/{id}/sops            one click on an approved 3D / 8D: same, with the confirmed root cause
GET   /sops/{id}                            one SOP with its safety check, AI draft markers and history
PUT   /sops/{id}                            a person edits the document (drafts only)
POST  /sops/{id}/status                     in_review / approved (rules.sop must pass; approve needs review:write)
GET   /sops/{id}/export.pdf                 print layout; ?version=N for an approved version
GET   /sops/{id}/signoffs, POST ...         sign-offs on the approved version (evidence for the skills matrix)
GET   /machines/{id}/sops                   approved SOPs for a machine, the fault code's first (troubleshoot / HMI)
GET   /lines/{id}/skills                    the skills matrix: derived skills, confirmed levels, proposals, gaps
POST  /lines/{id}/people                    add a person to the line's crew (name, shift)
PATCH /skill-people/{id}                    rename, change shift, deactivate
PUT   /lines/{id}/skills/levels             a supervisor confirms a level 0-4 (review:write); never automatic

AI drafts and cites; rules.sop decides whether an SOP may be approved and what the evidence proposes; a person
edits, approves and confirms levels. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import importlib
import io
import logging
import re
import time
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from rules.sop import (
    LEVELS, STEP_LABELS, CheckResult, FaultRef, LevelRef, MachineRef, PersonRef, SkillDef, SkillEvidence, SopDoc,
    check_sop, code_key, derive_skills, layout, skills_matrix,
)

from ..core.ai_switch import why_no_ai
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["sops"])
log = logging.getLogger("api.sops")

Kind = Literal["sop", "opl"]
Status = Literal["draft", "in_review", "approved"]
MAX_EVENTS = 150
MAX_MACHINES = 200
MAX_FAULTS_PER_MACHINE = 100
EVENT_LABELS = {"note": "Note", "observation": "Observation", "action": "Tried", "check": "Checked",
                "part_used": "Part used", "handover": "Handover", "measurement": "Measurement", "photo": "Photo",
                "ai_suggestion": "AI suggestion"}


# ---- schemas ------------------------------------------------------------------------------------

class DraftItemOut(BaseModel):
    origin: Literal["ai", "record"]
    cites: list[str]


class SopDroppedOut(BaseModel):
    path: str
    reason: str


class SopDraftMetaOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_evidence", "skipped"]
    message: Optional[str] = None
    model: Optional[str] = None
    label: str = ""
    items: dict[str, DraftItemOut] = Field(default_factory=dict,
                                           description="Per path ('steps[2]'): AI or the record, and the cited facts")
    dropped: list[SopDroppedOut] = Field(default_factory=list, description="AI lines the rules removed, with why")


class HistoryOut(BaseModel):
    version: int
    from_status: Optional[Status]
    to_status: Status
    reason: Optional[str]
    changed_by: Optional[UUID]
    changed_at: datetime


class SopOut(BaseModel):
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    kind: Kind
    status: Status
    title: str
    doc: SopDoc
    check: CheckResult = Field(description="rules.sop.check_sop: whether it may go to review and be approved")
    draft: SopDraftMetaOut
    source_incident_id: Optional[UUID]
    source_report_id: Optional[UUID]
    version: int
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    href: str = Field(description="Link inside the tenant (sign-in required)")
    phone_href: str
    pdf_path: str
    history: Optional[list[HistoryOut]] = None


class SopList(BaseModel):
    items: list[SopOut]
    next_cursor: Optional[str] = None


class SopCreateIn(BaseModel):
    kind: Kind = "sop"
    title: str = Field(min_length=1, max_length=300)
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = Field(default=None, max_length=100)


class FromSourceIn(BaseModel):
    kind: Kind = "sop"
    draft: bool = Field(default=True, description="Let the AI draft it from the record (cited)")
    title: Optional[str] = Field(default=None, max_length=300)


class SopUpdateIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=300)
    doc: dict[str, Any]
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = Field(default=None, max_length=100)


class SopStatusIn(BaseModel):
    status: Status
    reason: Optional[str] = Field(default=None, max_length=1000)


class SopLayoutOut(BaseModel):
    step_kinds: list[dict[str, str]]
    hazard_kinds: list[str]
    levels: list[dict[str, Any]]
    fix_level: int
    max_opl_steps: int
    policy_version: str
    source: str


class SignoffIn(BaseModel):
    person_id: UUID
    trainer_person_id: Optional[UUID] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class SignoffOut(BaseModel):
    id: UUID
    sop_id: UUID
    sop_version: int
    sop_title: str
    person_id: UUID
    person_name: str
    trainer_person_id: Optional[UUID]
    trainer_name: Optional[str]
    note: Optional[str]
    signed_at: datetime


class SignoffList(BaseModel):
    items: list[SignoffOut]


class SopMatchOut(BaseModel):
    id: UUID
    kind: Kind
    title: str
    fault_code: Optional[str]
    version: int
    match: Literal["fault_code", "machine"]
    href: str
    phone_href: str


class SopMatchList(BaseModel):
    items: list[SopMatchOut]


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    shift: str = Field(default="", max_length=40)
    role: Optional[str] = Field(default=None, max_length=80)


class PersonPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    shift: Optional[str] = Field(default=None, max_length=40)
    role: Optional[str] = Field(default=None, max_length=80)
    active: Optional[bool] = None


class SopPersonOut(BaseModel):
    id: UUID
    line_id: UUID
    name: str
    shift: str
    role: Optional[str]
    active: bool


class LevelIn(BaseModel):
    person_id: UUID
    skill_key: str = Field(min_length=1, max_length=200)
    level: int = Field(ge=0, le=4)
    note: Optional[str] = Field(default=None, max_length=1000)


class SkillOut(BaseModel):
    id: Optional[UUID] = Field(description="Null until a level is first confirmed for this derived skill")
    key: str
    name: str
    kind: Literal["machine", "fault_code"]
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    sop_count: int = 0
    sop_href: Optional[str] = None


class CellOut(BaseModel):
    person_id: UUID
    skill_key: str
    level: int
    label: str
    proposed_level: Optional[int]
    proposed_label: Optional[str]
    reasons: list[str]
    evidence: list[SkillEvidence]
    confirmed_at: Optional[datetime] = None


class GapOut(BaseModel):
    skill_key: str
    skill_name: str
    shift: str
    severity: Literal["nobody", "single"]
    best_level: int
    people: list[str]
    message: str
    machine_id: Optional[UUID]
    sop_href: Optional[str]


class MatrixOut(BaseModel):
    line_id: UUID
    line_name: str
    skills: list[SkillOut]
    people: list[SopPersonOut]
    shifts: list[str]
    cells: list[CellOut]
    gaps: list[GapOut]
    min_level: int
    levels: list[dict[str, Any]]
    note: str = ("Levels change only when a supervisor confirms them. Evidence (incidents fixed, SOP sign-offs, "
                 "people trained) proposes a level; nothing is promoted automatically.")
    policy_version: str
    source: str


# ---- dependencies -------------------------------------------------------------------------------

def _mod(name: str):
    import store

    mod = getattr(store, name, None)
    if mod is None:
        try:
            mod = importlib.import_module(f"store.{name}")
        except ImportError:
            mod = None
    return mod


def _repo():
    mod = _mod("sops")      # not re-exported by store/__init__ yet (see PR notes)
    if mod is None:
        raise HTTPException(503, "SOPs are not available on this server yet")
    return mod


def _incidents():
    mod = _mod("incidents")
    if mod is None:
        raise HTTPException(503, "Incidents are not available on this server yet")
    return mod


def get_sop_llm():
    """The provider, or None when none is configured (no draft then; people write the SOP by hand)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, feature: str, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=feature, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


# ---- mapping ------------------------------------------------------------------------------------

def _href(x: Any) -> str:
    return f"/lines/{x.line_id}/sops/{x.id}"


def _doc(kind: str, content: dict) -> SopDoc:
    return SopDoc.model_validate({**(content or {}), "kind": kind})


def sop_out(x: Any, history: Optional[list[Any]] = None) -> SopOut:
    doc = _doc(x.kind, x.content)
    meta = dict(x.draft_meta or {})
    meta.setdefault("ai_status", "skipped")
    return SopOut(
        id=x.id, line_id=x.line_id, line_name=x.line_name, machine_id=x.machine_id, machine_name=x.machine_name,
        fault_code=x.fault_code, kind=x.kind, status=x.status, title=x.title, doc=doc, check=check_sop(doc),
        draft=SopDraftMetaOut.model_validate(meta), source_incident_id=x.source_incident_id,
        source_report_id=x.source_report_id, version=x.version, approved_by=x.approved_by, approved_at=x.approved_at,
        created_at=x.created_at, updated_at=x.updated_at, href=_href(x), phone_href=f"{_href(x)}?view=phone",
        pdf_path=f"/sops/{x.id}/export.pdf",
        history=None if history is None else [
            HistoryOut(version=h.version, from_status=h.from_status, to_status=h.to_status, reason=h.reason,
                       changed_by=h.changed_by, changed_at=h.changed_at) for h in history])


def _iso(d: Any) -> str:
    return d.strftime("%Y-%m-%d %H:%M UTC") if isinstance(d, datetime) else str(d)


def _invalid(e: ValidationError) -> HTTPException:
    first = e.errors()[0]
    where = ".".join(str(x) for x in first.get("loc", ()))
    return HTTPException(422, f"Invalid SOP content at {where or 'document'}: {first.get('msg')}")


# ---- the record as facts ------------------------------------------------------------------------

def _current_events(events: list[Any]) -> list[Any]:
    superseded = {getattr(e, "corrects", None) for e in events} - {None}
    return [e for e in events if e.id not in superseded and getattr(e, "superseded_by", None) is None][:MAX_EVENTS]


def _part_of(e: Any) -> Optional[tuple[str, int, str]]:
    data = getattr(e, "data", None) or {}
    catalog = data.get("catalog") or data.get("raw") or data.get("part_id")
    if e.kind != "part_used" or not isinstance(catalog, str) or not catalog.strip():
        return None
    qty = data.get("qty", 1)
    qty = qty if isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= 10000 else 1
    return catalog.strip()[:80], qty, (e.text or "")[:300]


def _facts(inc: Any, events: list[Any], actions: list[Any], reports: list[Any]):
    from ai.features.sop import Fact, SopFacts

    fix = getattr(inc, "fix_text", None)
    facts = [Fact("incident", "incident", f"Incident: {inc.title}",
                  ", ".join(x for x in (f"status {inc.status}", f"started {_iso(inc.started_at)}",
                                        f"fix: {fix}" if fix else None, getattr(inc, "summary", None) or None) if x))]
    for e in events:
        if e.kind == "photo":
            facts.append(Fact(f"photo:{e.id}", "photo", "Photo", e.text or "photo", ref=f"{inc.id}/{e.id}",
                              ts=e.ts.isoformat() if e.ts else None))
            continue
        label = EVENT_LABELS.get(e.kind, e.kind) + (f": {e.result.replace('_', ' ')}" if getattr(e, "result", None)
                                                    else "")
        detail = e.text or ""
        part = _part_of(e)
        if part:
            detail = f"{detail}; part {part[0]} x{part[1]}".strip("; ")
        facts.append(Fact(f"ev:{e.id}", "event", label, detail, ts=e.ts.isoformat() if e.ts else None))
    for a in actions:
        facts.append(Fact(f"act:{a.id}", "action", f"{a.kind.capitalize()} action: {a.title}", a.status))
    for r in reports:
        if r.status != "approved":
            continue
        fixes = ", ".join(r.permanent_fixes or [])
        facts.append(Fact(f"report:{r.id}", "report", f"Approved {r.kind.upper()} v{r.version}: {r.title}",
                          f"root cause: {r.root_cause or 'not stated'}" + (f"; permanent fixes: {fixes}" if fixes else "")))
    return SopFacts(title=inc.title, machine_name=getattr(inc, "machine_name", None), fault_code=inc.fault_code,
                    facts=tuple(facts))


def _create_from(principal: Any, llm: Any, *, incident_id: UUID, body: FromSourceIn,
                 report_id: Optional[UUID] = None) -> SopOut:
    import store
    from ai.features.sop import AI_LABEL, DRAFT_FEATURE, draft_sop

    inc_repo = _incidents()
    with tenant_db(principal) as s:
        inc = inc_repo.get(s, incident_id)
        if report_id is None and inc.status not in ("resolved", "closed"):
            raise HTTPException(409, "Resolve the incident first: an SOP is written from a fix that worked")
        if inc.line_id is None:
            raise HTTPException(422, "The incident is on no line; SOPs belong to a line")
        events = _current_events(list(inc_repo.list_events(s, incident_id)))
        actions = list(inc_repo.list_actions(s, incident_id))
        reports: list[Any] = []
        pr = _mod("problem_reports")
        if pr is not None:
            try:
                reports = [r for r in pr.list_for_incident(s, incident_id) if r.status == "approved"]
            except Exception as exc:  # noqa: BLE001 - a missing report never blocks the SOP
                log.warning("sop_reports_failed", extra={"error_class": type(exc).__name__})
        if getattr(inc, "machine_name", None) is None and inc.machine_id is not None:
            try:
                inc = _with_machine_name(inc, store.machines.get(s, inc.machine_id).name)
            except Exception:  # noqa: BLE001
                pass
    # parts come from the record: what was fitted, with the event it was logged in
    parts: list[dict[str, Any]] = []
    items: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    for e in events:
        p = _part_of(e)
        if p and p[0].upper() not in seen:
            seen.add(p[0].upper())
            items[f"parts[{len(parts)}]"] = {"origin": "record", "cites": [f"ev:{e.id}"]}
            parts.append({"catalog": p[0], "description": p[2], "qty": p[1], "cites": [f"ev:{e.id}"]})
    meta: dict[str, Any] = {"ai_status": "skipped", "label": "", "items": items, "dropped": []}
    doc: dict[str, Any] = {"kind": body.kind}
    title = body.title
    if body.draft and not principal.has_scope("ai:use"):
        meta.update(message="Your access has no ai:use scope, so the AI did not draft this.")
    elif body.draft and llm is None:
        meta.update(ai_status="not_configured", message=why_no_ai("No AI provider is configured.") + " Write it by hand.")
    elif body.draft:
        started = time.monotonic()
        d = draft_sop(llm, _facts(inc, events, actions, reports), body.kind)
        _log_usage(principal, DRAFT_FEATURE, d.model, d.usage, int((time.monotonic() - started) * 1000))
        doc = dict(d.doc)
        for path, cites in d.items.items():
            items[path] = {"origin": "ai", "cites": cites}
        meta.update(ai_status=d.ai_status, message=d.message, model=d.model, label=AI_LABEL,
                    dropped=[{"path": x.path, "reason": x.reason} for x in d.dropped])
        title = title or d.title
    doc["parts"] = parts
    try:
        valid = SopDoc.model_validate(doc)
    except ValidationError as e:     # the draft passed the AI post-checks; never trust it further than the model
        raise _invalid(e) from None
    prefix = "One-point lesson" if body.kind == "opl" else "SOP"
    with tenant_db(principal) as s:
        x = _repo().create(s, _repo().SopIn(
            line_id=inc.line_id, kind=body.kind, title=(title or f"{prefix}: {inc.title}")[:300],
            machine_id=inc.machine_id, fault_code=inc.fault_code, content=valid.model_dump(mode="json"),
            source_incident_id=inc.id, source_report_id=report_id, draft_meta=meta))
        h = _repo().history(s, x.id)
    log.info("sop_created", extra={"event": "sop_created", "code": body.kind})
    return sop_out(x, h)


def _with_machine_name(inc: Any, name: str) -> Any:
    from dataclasses import is_dataclass, replace

    if is_dataclass(inc) and "machine_name" in getattr(inc, "__dataclass_fields__", {}):
        return replace(inc, machine_name=name)
    return inc


# ---- routes: SOPs -------------------------------------------------------------------------------

@router.get("/sops/layout", response_model=SopLayoutOut)
def sop_layout(principal=Depends(require("plant:read"))) -> SopLayoutOut:
    return SopLayoutOut.model_validate(layout())


@router.get("/lines/{line_id}/sops", response_model=SopList)
def list_line_sops(line_id: UUID, kind: Optional[Kind] = None, status: Optional[Status] = None,
                   machine_id: Optional[UUID] = None, cursor: Optional[str] = Query(default=None, max_length=500),
                   limit: int = Query(default=50, ge=1, le=200),
                   principal=Depends(require("plant:read"))) -> SopList:
    with tenant_db(principal) as s:
        page = _repo().list_for_line(s, line_id, kind=kind, status=status, machine_id=machine_id, cursor=cursor,
                                     limit=limit)
    return SopList(items=[sop_out(x) for x in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/sops", response_model=SopOut, status_code=201)
def create_line_sop(line_id: UUID, body: SopCreateIn, principal=Depends(require("plant:write"))) -> SopOut:
    with tenant_db(principal) as s:
        x = _repo().create(s, _repo().SopIn(line_id=line_id, kind=body.kind, title=body.title,
                                            machine_id=body.machine_id, fault_code=body.fault_code,
                                            content={"kind": body.kind}))
        h = _repo().history(s, x.id)
    return sop_out(x, h)


@router.post("/incidents/{incident_id}/sops", response_model=SopOut, status_code=201)
def create_sop_from_incident(incident_id: UUID, body: FromSourceIn, principal=Depends(require("plant:write")),
                             llm=Depends(get_sop_llm)) -> SopOut:
    return _create_from(principal, llm, incident_id=incident_id, body=body)


@router.post("/problem-reports/{report_id}/sops", response_model=SopOut, status_code=201)
def create_sop_from_report(report_id: UUID, body: FromSourceIn, principal=Depends(require("plant:write")),
                           llm=Depends(get_sop_llm)) -> SopOut:
    pr = _mod("problem_reports")
    if pr is None:
        raise HTTPException(503, "Problem reports are not available on this server yet")
    with tenant_db(principal) as s:
        r = pr.get(s, report_id)
    if r.status != "approved":
        raise HTTPException(409, "Approve the report first: an SOP is written from a confirmed fix")
    return _create_from(principal, llm, incident_id=r.incident_id, body=body, report_id=r.id)


@router.get("/sops/{sop_id}", response_model=SopOut)
def get_sop(sop_id: UUID, principal=Depends(require("plant:read"))) -> SopOut:
    with tenant_db(principal) as s:
        x = _repo().get(s, sop_id)
        h = _repo().history(s, sop_id)
    return sop_out(x, h)


@router.put("/sops/{sop_id}", response_model=SopOut)
def update_sop(sop_id: UUID, body: SopUpdateIn, principal=Depends(require("plant:write"))) -> SopOut:
    with tenant_db(principal) as s:
        cur = _repo().get(s, sop_id)
        try:
            doc = _doc(cur.kind, body.doc)
        except ValidationError as e:
            raise _invalid(e) from None
        extra: dict[str, Any] = {}
        if "machine_id" in body.model_fields_set:
            extra["machine_id"] = body.machine_id
        if "fault_code" in body.model_fields_set:
            extra["fault_code"] = body.fault_code
        x = _repo().update_content(s, sop_id, content=doc.model_dump(mode="json"),
                                   title=(body.title or "").strip() or None, **extra)
        h = _repo().history(s, sop_id)
    return sop_out(x, h)


@router.post("/sops/{sop_id}/status", response_model=SopOut)
def set_sop_status(sop_id: UUID, body: SopStatusIn, principal=Depends(require("plant:write"))) -> SopOut:
    if body.status == "approved" and not principal.has_scope("review:write"):
        raise HTTPException(403, "Missing scope: review:write")
    reason = (body.reason or "").strip() or None
    with tenant_db(principal) as s:
        cur = _repo().get(s, sop_id)
        if body.status in ("in_review", "approved"):
            res = check_sop(_doc(cur.kind, cur.content))
            if not res.ready:
                msgs = "; ".join(i.message for i in res.issues if i.blocking)
                raise HTTPException(422, f"Not ready: {msgs}")
        if body.status == "draft" and cur.status != "draft" and not reason:
            raise HTTPException(422, "Say why the SOP goes back to draft")
        x = _repo().set_status(s, sop_id, body.status, reason=reason)
        h = _repo().history(s, sop_id)
    log.info("sop_status", extra={"event": "sop_status", "code": body.status})
    return sop_out(x, h)


def _signoff_out(o: Any) -> SignoffOut:
    return SignoffOut(id=o.id, sop_id=o.sop_id, sop_version=o.sop_version, sop_title=o.sop_title,
                      person_id=o.person_id, person_name=o.person_name, trainer_person_id=o.trainer_person_id,
                      trainer_name=o.trainer_name, note=o.note, signed_at=o.signed_at)


@router.get("/sops/{sop_id}/signoffs", response_model=SignoffList)
def list_sop_signoffs(sop_id: UUID, principal=Depends(require("plant:read"))) -> SignoffList:
    with tenant_db(principal) as s:
        got = _repo().list_signoffs(s, sop_id)
    return SignoffList(items=[_signoff_out(o) for o in got])


@router.post("/sops/{sop_id}/signoffs", response_model=SignoffOut, status_code=201)
def sign_off_sop(sop_id: UUID, body: SignoffIn, principal=Depends(require("plant:write"))) -> SignoffOut:
    with tenant_db(principal) as s:
        o = _repo().sign_off(s, sop_id, body.person_id, trainer_person_id=body.trainer_person_id,
                             note=(body.note or "").strip() or None)
    return _signoff_out(o)


@router.get("/machines/{machine_id}/sops", response_model=SopMatchList)
def machine_sops(machine_id: UUID, fault_code: Optional[str] = Query(default=None, max_length=100),
                 limit: int = Query(default=5, ge=1, le=20), principal=Depends(require("plant:read"))) -> SopMatchList:
    import store

    with tenant_db(principal) as s:
        store.machines.get(s, machine_id)              # 404 for another tenant's machine
        got = _repo().for_fault(s, machine_id=machine_id, fault_code=fault_code, limit=limit)
    want = code_key(fault_code or "")
    return SopMatchList(items=[SopMatchOut(
        id=x.id, kind=x.kind, title=x.title, fault_code=x.fault_code, version=x.version,
        match="fault_code" if want and code_key(x.fault_code or "") == want else "machine", href=_href(x),
        phone_href=f"{_href(x)}?view=phone") for x in got])


# ---- PDF / print --------------------------------------------------------------------------------

def _slug(v: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", v).strip("-")[:60] or "sop"


def _esc(v: str) -> str:
    from xml.sax.saxutils import escape

    return escape(v or "")


def render_sop_pdf(x: Any, doc: SopDoc, *, version: int, approved: bool, approved_at: Optional[datetime]) -> bytes:
    """Portrait A4 for the binder at the machine: header, hazards and PPE first, tools and parts, numbered
    steps (LOTO steps marked), cautions, approval. Photos are referenced (they open in the app)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    from ..reports.pdf import BODY, CELL, H1, H2, HEAD, MARGIN, MUTED, _c, _NumberedCanvas, _p
    from ..reports.tokens import LINE, SUNKEN

    buf = io.BytesIO()
    w = A4[0] - 2 * MARGIN
    kind = "One-point lesson" if x.kind == "opl" else "Standard operating procedure"
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=14 * mm, title=f"{kind} - {x.title}")
    style = TableStyle([("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)), ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 3)])

    def table(head: list[str], rows: list[list[Any]], fracs: list[float]):
        t = LongTable([[_p(h, HEAD) for h in head]] + [[_p(c) for c in row] for row in rows],
                      colWidths=[w * f for f in fracs], repeatRows=1, hAlign="LEFT")
        t.setStyle(style)
        return t

    state = f"Approved version {version}" if approved else f"{x.status.replace('_', ' ').capitalize()} · version {version} · NOT APPROVED"
    story: list[Any] = [Paragraph(kind, MUTED), Paragraph(_esc(x.title), H1),
                        _p(" · ".join(v for v in (x.line_name, x.machine_name,
                                                  f"fault code {x.fault_code}" if x.fault_code else None, state) if v),
                           BODY), Spacer(1, 6)]
    if doc.key_point:
        story += [Paragraph("Key point", H2), _p(_esc(doc.key_point), BODY)]
    story.append(Paragraph("Hazards", H2))
    story.append(table(["Hazard", "Detail"], [[h.kind.replace("_", " "), h.text] for h in doc.hazards] or
                       [["—", "None listed: not approvable"]], [0.2, 0.8]))
    story.append(Paragraph("PPE", H2))
    story.append(_p(_esc(", ".join(doc.ppe) or "None listed"), BODY))
    if doc.tools or x.kind == "sop":
        story.append(Paragraph("Tools", H2))
        story.append(_p(_esc(", ".join(doc.tools) or "None listed"), BODY))
    if doc.parts:
        story.append(Paragraph("Parts", H2))
        story.append(table(["Catalog number", "Description", "Qty"],
                           [[p.catalog, p.description or "—", str(p.qty)] for p in doc.parts], [0.3, 0.6, 0.1]))
    if doc.steps:
        story.append(Paragraph("Steps", H2))
        story.append(table(["#", "Kind", "Step", "Caution / photo"],
                           [[str(i + 1), STEP_LABELS[s.kind], s.text,
                             "; ".join(v for v in (s.caution, f"photo: {s.photo.caption or 'see app'}" if s.photo
                                                   else "") if v) or "—"]
                            for i, s in enumerate(doc.steps)], [0.05, 0.15, 0.5, 0.3]))
    if doc.photo:
        story.append(_p(_esc(f"Picture: {doc.photo.caption or 'see the app'}"), MUTED))
    if doc.cautions:
        story.append(Paragraph("Cautions", H2))
        for c in doc.cautions:
            story.append(_p(_esc(f"• {c}"), BODY))
    story.append(Paragraph("Approval", H2))
    story.append(_p(f"Approved on {_iso(approved_at)} (version {version})" if approved
                    else "Not approved. Do not use as a work instruction.", BODY))
    story.append(Spacer(1, 6))
    from rules.sop import POLICY_VERSION, SOURCE

    story.append(Paragraph(_esc(f"Checks: rules.sop {POLICY_VERSION}. Sources: {SOURCE}"), CELL))
    story.append(_p("AI-drafted text is marked in the app and was reviewed by a person. Never bypass a guard or "
                    "interlock. Read-only toward the plant.", CELL))

    class _Canvas(_NumberedCanvas):
        footer_left = f"{'OPL' if x.kind == 'opl' else 'SOP'} · {x.title[:70]} · v{version}"

    pdf.build(story, canvasmaker=_Canvas)
    return buf.getvalue()


@router.get("/sops/{sop_id}/export.pdf",
            responses={200: {"content": {"application/pdf": {}}, "description": "The SOP as PDF"}})
def export_sop_pdf(sop_id: UUID, version: Optional[int] = Query(default=None, ge=1),
                   principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        x = _repo().get(s, sop_id)
        if version is not None:
            rev = _repo().approved_version(s, sop_id, version)
            snap = rev.snapshot or {}
            doc = _doc(x.kind, snap.get("content") or {})
            approved, at = True, rev.changed_at
        else:
            doc = _doc(x.kind, x.content)
            approved, at, version = x.status == "approved", x.approved_at, x.version
    pdf = render_sop_pdf(x, doc, version=version, approved=approved, approved_at=at)
    name = f"{'OPL' if x.kind == 'opl' else 'SOP'}-{_slug(x.title)}-v{version}{'' if approved else '-draft'}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- skills matrix ------------------------------------------------------------------------------

def _person_out(p: Any) -> SopPersonOut:
    return SopPersonOut(id=p.id, line_id=p.line_id, name=p.name, shift=p.shift, role=p.role, active=p.active)


def _skill_keys(machine_id: Optional[UUID], fault_code: Optional[str]) -> list[str]:
    if machine_id is None:
        return []
    keys = [f"machine:{machine_id}"]
    if fault_code and code_key(fault_code):
        keys.append(f"fault:{machine_id}:{code_key(fault_code)}")
    return keys


def _matrix_inputs(s: Any, line_id: UUID):
    """Everything the matrix needs, read once: machines, fault codes, people, skills, levels, evidence."""
    import store

    repo = _repo()
    line = store.lines.get(s, line_id)
    machines = list(store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items)
    faults: list[FaultRef] = []
    for m in machines:
        try:
            for f in store.fault_codes.list_for_machine(s, m.id)[:MAX_FAULTS_PER_MACHINE]:
                faults.append(FaultRef(machine_id=str(m.id), code=f.code[:100], label=(f.meaning or "")[:200]))
        except Exception as exc:  # noqa: BLE001 - a machine without a fault library still has its machine skill
            log.warning("sop_fault_codes_failed", extra={"error_class": type(exc).__name__})
    work = list(repo.incident_work(s, line_id))
    for w in work:
        if w.machine_id is not None and w.fault_code:
            faults.append(FaultRef(machine_id=str(w.machine_id), code=w.fault_code[:100]))
    people = repo.list_people(s, line_id)
    stored = repo.list_skills(s, line_id)
    levels = repo.list_levels(s, line_id)
    signoffs = repo.signoffs_for_line(s, line_id)
    approved = [x for x in repo.list_for_line(s, line_id, status="approved", limit=200).items]
    return line, machines, faults, work, people, stored, levels, signoffs, approved


def _evidence(people: list[Any], work: list[Any], signoffs: list[Any]) -> dict[tuple[str, str], list[SkillEvidence]]:
    by_user: dict[str, list[str]] = {}
    for p in people:
        if p.user_id is not None:
            by_user.setdefault(str(p.user_id), []).append(str(p.id))
    out: dict[tuple[str, str], list[SkillEvidence]] = {}

    def add(pid: str, keys: list[str], e: SkillEvidence) -> None:
        for k in keys:
            out.setdefault((pid, k), []).append(e)

    for w in work:
        kind = "incident_fixed" if w.role == "fixed" else "incident_assisted"
        e = SkillEvidence(kind=kind, ref=f"incident:{w.incident_id}", label=w.title[:300], at=w.resolved_at)
        for pid in by_user.get(str(w.user_id), []):
            add(pid, _skill_keys(w.machine_id, w.fault_code), e)
    for o in signoffs:
        keys = _skill_keys(o.machine_id, o.fault_code)
        add(str(o.person_id), keys, SkillEvidence(kind="sop_signoff", ref=f"sop:{o.sop_id}:v{o.sop_version}",
                                                  label=f"Signed off: {o.sop_title}"[:300], at=o.signed_at))
        if o.trainer_person_id is not None:
            add(str(o.trainer_person_id), keys, SkillEvidence(
                kind="trained_other", ref=f"signoff:{o.id}", label=f"Trained {o.person_name}: {o.sop_title}"[:300],
                at=o.signed_at))
    return out


def _build_matrix(s: Any, line_id: UUID) -> tuple[MatrixOut, dict[str, Any], dict[tuple[str, str], list[SkillEvidence]]]:
    line, machines, faults, work, people, stored, levels, signoffs, approved = _matrix_inputs(s, line_id)
    derived = derive_skills([MachineRef(id=str(m.id), name=m.name) for m in machines], faults)
    keys = {d.key for d in derived}
    defs = list(derived) + [SkillDef(key=k.key, name=k.name, kind=k.kind, machine_id=str(k.machine_id or ""),
                                     fault_code=k.fault_code) for k in stored if k.key not in keys]
    stored_by_key = {k.key: k for k in stored}
    evidence = _evidence(people, work, signoffs)
    m = skills_matrix(defs, [PersonRef(id=str(p.id), name=p.name, shift=p.shift) for p in people],
                      [LevelRef(person_id=str(lv.person_id), skill_key=lv.skill_key, level=lv.level) for lv in levels],
                      evidence=evidence)
    sops_by_key: dict[str, list[Any]] = {}
    for x in approved:
        for k in _skill_keys(x.machine_id, x.fault_code):
            sops_by_key.setdefault(k, []).append(x)

    def sop_href(key: str) -> Optional[str]:
        got = sops_by_key.get(key)
        return _href(got[0]) if got else None

    confirmed_at = {(str(lv.person_id), lv.skill_key): lv.confirmed_at for lv in levels}
    skills_out = [SkillOut(id=stored_by_key[d.key].id if d.key in stored_by_key else None, key=d.key, name=d.name,
                           kind=d.kind, machine_id=UUID(d.machine_id) if d.machine_id else None,
                           fault_code=d.fault_code, sop_count=len(sops_by_key.get(d.key, [])),
                           sop_href=sop_href(d.key)) for d in m.skills]
    defs_by_key = {d.key: d for d in m.skills}
    out = MatrixOut(
        line_id=line.id, line_name=line.name, skills=skills_out, people=[_person_out(p) for p in people],
        shifts=m.shifts,
        cells=[CellOut(person_id=UUID(c.person_id), skill_key=c.skill_key, level=c.level, label=c.label,
                       proposed_level=c.proposed_level,
                       proposed_label=LEVELS[c.proposed_level] if c.proposed_level is not None else None,
                       reasons=c.reasons, evidence=c.evidence,
                       confirmed_at=confirmed_at.get((c.person_id, c.skill_key))) for c in m.cells],
        gaps=[GapOut(**g.model_dump(), machine_id=UUID(defs_by_key[g.skill_key].machine_id)
                     if defs_by_key[g.skill_key].machine_id else None, sop_href=sop_href(g.skill_key))
              for g in m.gaps],
        min_level=m.min_level, levels=[{"level": k, "label": v} for k, v in LEVELS.items()],
        policy_version=m.policy_version, source=m.source)
    return out, {d.key: d for d in defs}, evidence


@router.get("/lines/{line_id}/skills", response_model=MatrixOut)
def line_skills(line_id: UUID, principal=Depends(require("plant:read"))) -> MatrixOut:
    with tenant_db(principal) as s:
        out, _, _ = _build_matrix(s, line_id)
    return out


@router.post("/lines/{line_id}/people", response_model=SopPersonOut, status_code=201)
def add_line_person(line_id: UUID, body: PersonIn, principal=Depends(require("plant:write"))) -> SopPersonOut:
    with tenant_db(principal) as s:
        p = _repo().add_person(s, line_id, body.name, shift=body.shift, role=body.role)
    return _person_out(p)


@router.patch("/skill-people/{person_id}", response_model=SopPersonOut)
def update_line_person(person_id: UUID, body: PersonPatch, principal=Depends(require("plant:write"))) -> SopPersonOut:
    fields: dict[str, Any] = {k: getattr(body, k) for k in body.model_fields_set}
    with tenant_db(principal) as s:
        p = _repo().update_person(s, person_id, **fields)
    return _person_out(p)


@router.put("/lines/{line_id}/skills/levels", response_model=CellOut)
def confirm_skill_level(line_id: UUID, body: LevelIn, principal=Depends(require("plant:write"))) -> CellOut:
    """A supervisor (review:write) confirms a level. The evidence the matrix showed is stored with it."""
    if not principal.has_scope("review:write"):
        raise HTTPException(403, "Missing scope: review:write (a supervisor confirms skill levels)")
    with tenant_db(principal) as s:
        _, defs, evidence = _build_matrix(s, line_id)
        d = defs.get(body.skill_key)
        if d is None:
            raise HTTPException(404, "No such skill on this line")
        person = _repo().get_person(s, body.person_id)
        if person.line_id != line_id:
            raise HTTPException(422, "The person is not on this line")
        skill = next(k for k in _repo().sync_skills(s, line_id, [d.model_dump()]) if k.key == d.key)
        ev = evidence.get((str(person.id), d.key), [])
        lv = _repo().confirm_level(s, person.id, skill.id, body.level, evidence=[e.model_dump(mode="json") for e in ev],
                                   note=(body.note or "").strip() or None)
    from rules.sop import propose_level

    prop = propose_level(ev)
    log.info("skill_level_confirmed", extra={"event": "skill_level_confirmed", "code": str(body.level)})
    return CellOut(person_id=lv.person_id, skill_key=lv.skill_key, level=lv.level, label=LEVELS[lv.level],
                   proposed_level=prop.level if prop.level > lv.level else None,
                   proposed_label=LEVELS[prop.level] if prop.level > lv.level else None, reasons=prop.reasons,
                   evidence=ev, confirmed_at=lv.confirmed_at)


__all__ = ["MatrixOut", "SopOut", "get_sop_llm", "render_sop_pdf", "router", "sop_out"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
CreateIn = SopCreateIn
DraftMetaOut = SopDraftMetaOut
DroppedOut = SopDroppedOut
LayoutOut = SopLayoutOut
PersonOut = SopPersonOut
StatusIn = SopStatusIn
UpdateIn = SopUpdateIn
