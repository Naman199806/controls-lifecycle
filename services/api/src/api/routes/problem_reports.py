"""Problem-solving reports: 3D / 8D drafted from the incident timeline, root cause tools, review, approval,
PDF export and the learning loop (brief 89).

GET  /incidents/{id}/reports                 reports of an incident
POST /incidents/{id}/reports                 open a 3D or 8D: record prefill + cited AI draft + recurrence check
GET  /problem-reports/layout/{kind}          the disciplines and required fields of a 3D or 8D
GET  /problem-reports/{id}                   one report with its check, recurrence, AI draft markers and history
PUT  /problem-reports/{id}                   a person edits the disciplines and root cause work (drafts only)
POST /problem-reports/{id}/check             rerun the completeness and recurrence rules
POST /problem-reports/{id}/status            in_review (rules must pass), approved (review:write), draft (why)
POST /problem-reports/{id}/suggest-causes    confirmed root causes first, then AI candidate causes (6M, cited)
GET  /problem-reports/{id}/export.pdf        clean standard layout; ?version=N for an approved version
GET  /machines/{id}/confirmed-knowledge      approved root causes for a machine (and its model) + fault code
GET  /lines/{id}/problem-solving             open long-term actions, recurrences and report counts of a line

Incidents (brief 88) are read only through ``store.incidents`` (get, list_events, list_actions, list_similar).
AI drafts and suggests, always cited and labelled; rules.problem_solving decides whether a report may go to
review and what counts as a recurrence; a person edits, accepts, rejects and approves. "Learning" is
retrieval of approved reports, never model training on plant data. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import importlib
import io
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from rules.problem_solving import (
    DEFAULT_WINDOW_DAYS, MAX_WINDOW_DAYS, POLICY_VERSION, SIX_M, SOURCE, CheckResult, Discipline, DisciplineSpec,
    Evidence, Occurrence, ProblemSolvingInputError, Rca, Recurrence, Report, ReportAction, check_recurrence,
    check_report, confirmed_knowledge, layout, open_long_term_actions,
)

from ..core.ai_switch import why_no_ai
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["problem-reports"])
log = logging.getLogger("api.problem_reports")

Kind = Literal["3d", "8d"]
Status = Literal["draft", "in_review", "approved"]
AI_SUGGEST_LABEL = "AI suggestion · needs review: accept with evidence or reject"
CONFIRMED_LABEL = "Confirmed root cause · approved report"
LEARNING_NOTE = ("Ranked from reports people approved (retrieval of confirmed knowledge). No model is trained on "
                 "plant data.")
MAX_EVENTS = 100
MAX_SIMILAR = 20
MAX_LINE_REPORTS = 200
EVENT_LABELS = {"note": "Note", "observation": "Observation", "action": "Tried", "check": "Checked",
                "part_used": "Part used", "handover": "Handover", "status_change": "Status change",
                "measurement": "Measurement", "photo": "Photo", "ai_suggestion": "AI suggestion"}


# ---- schemas ------------------------------------------------------------------------------

class DroppedOut(BaseModel):
    discipline: str
    field: str
    reason: str


class DraftFieldOut(BaseModel):
    origin: Literal["ai", "record"]
    cites: list[str]
    text: str


class DraftMetaOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_evidence", "skipped"]
    message: Optional[str] = None
    model: Optional[str] = None
    label: str = ""
    fields: dict[str, DraftFieldOut] = Field(
        default_factory=dict, description="Per 'D1.what': where the drafted text came from and the fact ids it cites")
    dropped: list[DroppedOut] = Field(default_factory=list, description="AI lines the rules removed, with why")


class HistoryOut(BaseModel):
    version: int
    from_status: Optional[Status]
    to_status: Status
    reason: Optional[str]
    changed_by: Optional[UUID]
    changed_at: datetime


class ReportOut(BaseModel):
    id: UUID
    incident_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    line_id: Optional[UUID]
    fault_code: Optional[str]
    started_at: Optional[datetime]
    kind: Kind
    status: Status
    title: str
    disciplines: dict[str, Discipline]
    rca: Rca
    layout: list[DisciplineSpec]
    check: CheckResult = Field(description="rules.problem_solving.check_report: whether it may go to review")
    recurrence: Optional[Recurrence]
    draft: DraftMetaOut
    root_cause: Optional[str]
    root_cause_category: Optional[str]
    permanent_fixes: list[str]
    version: int
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    share_path: str = Field(description="Link inside the tenant (sign-in required)")
    pdf_path: str
    history: Optional[list[HistoryOut]] = None


class ReportList(BaseModel):
    items: list[ReportOut]


class CreateIn(BaseModel):
    kind: Kind = "3d"
    draft: bool = Field(default=True, description="Let the AI draft the disciplines from the incident log (cited)")
    title: Optional[str] = Field(default=None, max_length=300)
    window_days: int = Field(default=DEFAULT_WINDOW_DAYS, ge=1, le=MAX_WINDOW_DAYS)


class UpdateIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=300)
    disciplines: dict[str, Any]
    rca: dict[str, Any]


class CheckIn(BaseModel):
    window_days: int = Field(default=DEFAULT_WINDOW_DAYS, ge=1, le=MAX_WINDOW_DAYS)


class StatusIn(BaseModel):
    status: Status
    reason: Optional[str] = Field(default=None, max_length=1000)


class LayoutOut(BaseModel):
    kind: Kind
    disciplines: list[DisciplineSpec]
    six_m: list[str]
    policy_version: str
    source: str


class ConfirmedOut(BaseModel):
    report_id: UUID
    incident_id: UUID
    kind: Kind
    title: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    root_cause: str
    root_cause_category: Optional[str]
    permanent_fixes: list[str]
    version: int
    approved_at: datetime
    match: Literal["machine_and_fault_code", "model_and_fault_code", "machine", "fault_code"]
    href: str
    label: str


class ConfirmedList(BaseModel):
    items: list[ConfirmedOut]
    note: str = LEARNING_NOTE


class SuggestionOut(BaseModel):
    id: str
    category: str
    text: str
    status: Literal["suggested"] = "suggested"
    origin: Literal["ai"] = "ai"
    evidence: list[Evidence]


class SuggestOut(BaseModel):
    confirmed: list[ConfirmedOut] = Field(description="Approved root causes for this machine / fault code, first")
    suggestions: list[SuggestionOut] = Field(description="AI candidate causes to accept (with evidence) or reject")
    dropped: list[str]
    ai_status: Literal["ok", "not_configured", "failed", "no_evidence"]
    message: Optional[str] = None
    label: str = AI_SUGGEST_LABEL
    note: str = LEARNING_NOTE


class LineActionOut(BaseModel):
    report_id: UUID
    report_title: str
    kind: Kind
    report_href: str
    id: str
    title: str
    action_kind: str
    owner: Optional[str]
    due_on: Optional[str]
    proposal_id: Optional[str]
    part_ids: list[str]


class LineRecurrenceOut(BaseModel):
    report_id: UUID
    title: str
    kind: Kind
    message: str
    suggest_kind: Optional[Kind]
    href: str


class LineProblemSolvingOut(BaseModel):
    open_long_term_actions: list[LineActionOut]
    recurrences: list[LineRecurrenceOut]
    counts: dict[str, int]


# ---- dependencies -------------------------------------------------------------------------

def _import_incidents():
    try:
        return importlib.import_module("store.incidents")
    except ImportError:
        return None


def _incidents():
    """Brief 88's repository. Until it is deployed, report routes answer 503 instead of failing at import."""
    import store

    mod = getattr(store, "incidents", None) or _import_incidents()
    if mod is None:
        raise HTTPException(503, "Incidents are not available on this server yet; problem reports need them")
    return mod


def _repo():
    import store

    mod = getattr(store, "problem_reports", None)
    if mod is None:   # not re-exported by store/__init__ yet (see PR notes)
        mod = importlib.import_module("store.problem_reports")
    return mod


def get_problem_report_llm():
    """The provider, or None when none is configured (no draft then; people write the report by hand)."""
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


# ---- mapping ------------------------------------------------------------------------------

def _share(r: Any) -> str:
    return f"/incidents/{r.incident_id}/report?id={r.id}"


def _model(kind: str, disciplines: dict, rca: dict) -> Report:
    return Report(kind=kind, disciplines=disciplines or {}, rca=rca or {})


def report_out(r: Any, history: Optional[list[Any]] = None) -> ReportOut:
    rep = _model(r.kind, r.disciplines, r.rca)
    meta = dict(r.draft_meta or {})
    meta.setdefault("ai_status", "skipped")
    return ReportOut(
        id=r.id, incident_id=r.incident_id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id,
        fault_code=r.fault_code, started_at=r.started_at, kind=r.kind, status=r.status, title=r.title,
        disciplines={k: rep.disciplines[k] for k in (d.key for d in layout(r.kind))}, rca=rep.rca,
        layout=list(layout(r.kind)), check=check_report(rep),
        recurrence=Recurrence.model_validate(r.recurrence) if r.recurrence else None,
        draft=DraftMetaOut.model_validate(meta), root_cause=r.root_cause, root_cause_category=r.root_cause_category,
        permanent_fixes=list(r.permanent_fixes), version=r.version, approved_by=r.approved_by,
        approved_at=r.approved_at, created_at=r.created_at, updated_at=r.updated_at, share_path=_share(r),
        pdf_path=f"/problem-reports/{r.id}/export.pdf",
        history=None if history is None else [
            HistoryOut(version=h.version, from_status=h.from_status, to_status=h.to_status, reason=h.reason,
                       changed_by=h.changed_by, changed_at=h.changed_at) for h in history])


def _confirmed_out(k: Any) -> ConfirmedOut:
    return ConfirmedOut(
        report_id=k.report_id, incident_id=k.incident_id, kind=k.kind, title=k.title, machine_id=k.machine_id,
        machine_name=k.machine_name, fault_code=k.fault_code, root_cause=k.root_cause,
        root_cause_category=k.root_cause_category, permanent_fixes=list(k.permanent_fixes), version=k.version,
        approved_at=k.approved_at, match=k.match, href=f"/incidents/{k.incident_id}/report?id={k.report_id}",
        label=f"{CONFIRMED_LABEL} ({k.kind.upper()} v{k.version}, {k.approved_at:%Y-%m-%d})")


def _iso(d: Any) -> str:
    return d.strftime("%Y-%m-%d %H:%M UTC") if isinstance(d, datetime) else str(d)


# ---- the incident as facts -----------------------------------------------------------------

def _current_events(events: list[Any]) -> list[Any]:
    """Events still standing: an event corrected by a later one (``corrects``) is superseded."""
    superseded = {getattr(e, "corrects", None) for e in events} - {None}
    return [e for e in events if e.id not in superseded][:MAX_EVENTS]


def _event_detail(e: Any) -> str:
    data = getattr(e, "data", None) or {}
    bits = [e.text or ""]
    if data.get("value") is not None:
        bits.append(f"{data['value']} {data.get('unit') or ''}".strip())
    if data.get("part_id"):
        bits.append(f"part {data['part_id']}")
    if data.get("to") or data.get("from"):
        bits.append(f"handover {data.get('from') or '?'} to {data.get('to') or '?'}")
    return "; ".join(b for b in bits if b)


def _downtime_minutes(inc: Any) -> Optional[float]:
    if inc.started_at and getattr(inc, "resolved_at", None):
        return round((inc.resolved_at - inc.started_at).total_seconds() / 60, 1)
    return None


def _facts(inc: Any, machine_name: Optional[str], events: list[Any], actions: list[Any]):
    from ai.features.problem_report import Fact, IncidentFacts

    facts = [Fact("incident", "incident", f"Incident: {inc.title}",
                  ", ".join(x for x in (f"severity {inc.severity}" if getattr(inc, "severity", None) else None,
                                        f"started {_iso(inc.started_at)}",
                                        f"resolved {_iso(inc.resolved_at)}" if getattr(inc, "resolved_at", None)
                                        else None, machine_name, inc.summary or None) if x))]
    mins = _downtime_minutes(inc)
    if mins is not None:
        facts.append(Fact("downtime", "downtime", "Downtime", f"{mins:g} min from start to resolved"))
    for e in events:
        label = EVENT_LABELS.get(e.kind, e.kind) + (f": {e.result.replace('_', ' ')}" if getattr(e, "result", None)
                                                    else "")
        facts.append(Fact(f"ev:{e.id}", "event", label, _event_detail(e), ts=e.ts.isoformat() if e.ts else None))
    for a in actions:
        due = f", due {a.due_on}" if getattr(a, "due_on", None) else ""
        facts.append(Fact(f"act:{a.id}", "action", f"{a.kind.capitalize()} action: {a.title}", f"{a.status}{due}"))
    return IncidentFacts(incident_id=str(inc.id), title=inc.title, machine_name=machine_name,
                         fault_code=inc.fault_code, facts=tuple(facts))


def _evidence_for(fact_id: str, facts: dict[str, Any]) -> Evidence:
    f = facts.get(fact_id)
    label = (f.label if f else fact_id)[:300]
    if fact_id.startswith("ev:"):
        return Evidence(kind="event", ref=fact_id[3:], label=label)
    if fact_id.startswith("act:"):
        return Evidence(kind="action", ref=fact_id[4:], label=label)
    if fact_id.startswith("report:"):
        return Evidence(kind="report", ref=fact_id[7:], label=label)
    if fact_id.startswith("manual:"):
        return Evidence(kind="manual", ref=fact_id[7:], label=label)
    if fact_id.startswith("incident:"):
        return Evidence(kind="incident", ref=fact_id[9:], label=label)
    if fact_id == "incident":
        return Evidence(kind="incident", ref="", label=label)
    if fact_id == "downtime":
        return Evidence(kind="downtime", ref="downtime", label=label)
    return Evidence(kind="document", ref=fact_id, label=label)


ACTION_HOME = {"3d": {"containment": "D2", "corrective": "D3", "preventive": "D3"},
               "8d": {"containment": "D3", "corrective": "D5", "preventive": "D5"}}


def _prefill(kind: str, inc: Any, machine_name: Optional[str], actions: list[Any]):
    """What the record itself says: where / when / how much, and the incident's action items (containment
    short-term; preventive long-term; corrective short-term until a person retags it)."""
    disc: dict[str, dict[str, Any]] = {d.key: {"text": {}, "actions": []} for d in layout(kind)}
    meta: dict[str, dict[str, Any]] = {}
    problem = "D1" if kind == "3d" else "D2"

    def put(key: str, value: str, cites: list[str]) -> None:
        disc[problem]["text"][key] = value
        meta[f"{problem}.{key}"] = {"origin": "record", "cites": cites, "text": value}

    if machine_name:
        put("where", machine_name, ["incident"])
    when = _iso(inc.started_at) + (f" to {_iso(inc.resolved_at)}" if getattr(inc, "resolved_at", None) else "")
    put("when", when, ["incident"])
    mins = _downtime_minutes(inc)
    if mins is not None:
        put("how_much", f"{mins:g} min down (start to resolved)", ["downtime"])
    for a in actions:
        term = "long" if a.kind == "preventive" else "short"
        disc[ACTION_HOME[kind][a.kind]]["actions"].append(ReportAction(
            id=str(a.id), title=a.title[:300], kind=a.kind, term=term, owner=None, due_on=a.due_on,
            status=a.status if a.status in ("open", "done", "cancelled") else "open",
            incident_action_id=str(a.id)).model_dump(mode="json"))
    return disc, meta, problem


def _recurrence(s: Any, *, incident_id: UUID, machine_id: Optional[UUID], fault_code: Optional[str],
                started_at: Optional[datetime], title: str, kind: str, rca: Optional[Rca],
                window_days: int) -> Optional[Recurrence]:
    if started_at is None:
        return None
    cat = rca.root_causes[0].category if rca and rca.root_causes else None
    cur = Occurrence(id=str(incident_id), machine_id=str(machine_id) if machine_id else None, fault_code=fault_code,
                     root_cause_category=cat, started_at=started_at, title=title)
    hist: list[Occurrence] = []
    if machine_id is not None:
        for o in _repo().occurrences(s, machine_id, since=started_at - timedelta(days=window_days)):
            if o.started_at:
                hist.append(Occurrence(id=str(o.incident_id), machine_id=str(o.machine_id), fault_code=o.fault_code,
                                       root_cause_category=o.root_cause_category, started_at=o.started_at,
                                       title=o.title))
        if fault_code:
            for i in _incidents().list_similar(s, machine_id, fault_code, title, MAX_SIMILAR):
                if i.machine_id is not None and i.started_at:
                    hist.append(Occurrence(id=str(i.id), machine_id=str(i.machine_id), fault_code=i.fault_code,
                                           started_at=i.started_at, title=i.title))
    return check_recurrence(cur, hist, kind=kind, window_days=window_days)


# ---- routes: incident reports ------------------------------------------------------------------

@router.get("/incidents/{incident_id}/reports", response_model=ReportList)
def list_incident_reports(incident_id: UUID, principal=Depends(require("plant:read"))) -> ReportList:
    with tenant_db(principal) as s:
        _incidents().get(s, incident_id)                 # 404 for another tenant's incident
        items = _repo().list_for_incident(s, incident_id)
    return ReportList(items=[report_out(r) for r in items])


@router.post("/incidents/{incident_id}/reports", response_model=ReportOut, status_code=201)
def create_report(incident_id: UUID, body: CreateIn, principal=Depends(require("plant:write")),
                  llm=Depends(get_problem_report_llm)) -> ReportOut:
    import store
    from ai.features.problem_report import AI_LABEL, DRAFT_FEATURE, draft_report

    inc_repo = _incidents()
    with tenant_db(principal) as s:
        inc = inc_repo.get(s, incident_id)
        events = _current_events(list(inc_repo.list_events(s, incident_id)))
        actions = list(inc_repo.list_actions(s, incident_id))
        machine_name = store.machines.get(s, inc.machine_id).name if inc.machine_id else None
        if any(r.kind == body.kind for r in _repo().list_for_incident(s, incident_id)):
            raise HTTPException(409, f"This incident already has a {body.kind.upper()}")
    disc, fields, problem = _prefill(body.kind, inc, machine_name, actions)
    meta: dict[str, Any] = {"ai_status": "skipped", "label": "", "fields": fields, "dropped": []}
    if body.draft and not principal.has_scope("ai:use"):
        meta.update(message="Your access has no ai:use scope, so the AI did not draft this report.")
    elif body.draft and llm is None:
        meta.update(ai_status="not_configured", message=why_no_ai("No AI provider is configured.") + " Write the report by hand.")
    elif body.draft:
        facts = _facts(inc, machine_name, events, actions)
        started = time.monotonic()
        d = draft_report(llm, facts, body.kind)
        _log_usage(principal, DRAFT_FEATURE, d.model, d.usage, int((time.monotonic() - started) * 1000))
        for dkey, values in d.disciplines.items():
            for fname, ct in values.items():
                if (disc[dkey]["text"].get(fname) or "").strip():
                    continue                              # the record already says it
                disc[dkey]["text"][fname] = ct.text
                fields[f"{dkey}.{fname}"] = {"origin": "ai", "cites": list(ct.cites), "text": ct.text}
        meta.update(ai_status=d.ai_status, message=d.message, model=d.model, label=AI_LABEL,
                    dropped=[{"discipline": x.discipline, "field": x.field, "reason": x.reason} for x in d.dropped])
    if not (disc[problem]["text"].get("what") or "").strip():
        disc[problem]["text"]["what"] = inc.title
        fields[f"{problem}.what"] = {"origin": "record", "cites": ["incident"], "text": inc.title}
    rep = _model(body.kind, disc, {})
    with tenant_db(principal) as s:
        rec = _recurrence(s, incident_id=inc.id, machine_id=inc.machine_id, fault_code=inc.fault_code,
                          started_at=inc.started_at, title=inc.title, kind=body.kind, rca=None,
                          window_days=body.window_days)
        r = _repo().create(s, _repo().ReportIn(
            incident_id=inc.id, kind=body.kind, title=(body.title or inc.title)[:300], machine_id=inc.machine_id,
            line_id=inc.line_id, fault_code=inc.fault_code, started_at=inc.started_at,
            disciplines=rep.model_dump(mode="json")["disciplines"], rca=rep.rca.model_dump(mode="json"),
            draft_meta=meta, recurrence=rec.model_dump(mode="json") if rec else None))
        h = _repo().history(s, r.id)
    log.info("problem_report_created", extra={"event": "problem_report_created", "code": body.kind})
    return report_out(r, h)


# ---- routes: one report -----------------------------------------------------------------------

@router.get("/problem-reports/layout/{kind}", response_model=LayoutOut)
def report_layout(kind: str, principal=Depends(require("plant:read"))) -> LayoutOut:
    try:
        specs = layout(kind)
    except ProblemSolvingInputError as e:
        raise HTTPException(422, e.message) from None
    return LayoutOut(kind=kind, disciplines=list(specs), six_m=list(SIX_M), policy_version=POLICY_VERSION,
                     source=SOURCE)


@router.get("/problem-reports/{report_id}", response_model=ReportOut)
def get_report(report_id: UUID, principal=Depends(require("plant:read"))) -> ReportOut:
    with tenant_db(principal) as s:
        r = _repo().get(s, report_id)
        h = _repo().history(s, report_id)
    return report_out(r, h)


@router.put("/problem-reports/{report_id}", response_model=ReportOut)
def update_report(report_id: UUID, body: UpdateIn, principal=Depends(require("plant:write"))) -> ReportOut:
    with tenant_db(principal) as s:
        cur = _repo().get(s, report_id)
        try:
            rep = _model(cur.kind, body.disciplines, body.rca)
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(x) for x in first.get("loc", ()))
            raise HTTPException(422, f"Invalid report content at {where or 'report'}: {first.get('msg')}") from None
        dumped = rep.model_dump(mode="json")
        r = _repo().update_content(s, report_id, disciplines=dumped["disciplines"], rca=dumped["rca"],
                                   title=(body.title or "").strip() or None)
        h = _repo().history(s, report_id)
    return report_out(r, h)


@router.post("/problem-reports/{report_id}/check", response_model=ReportOut)
def recheck_report(report_id: UUID, body: CheckIn, principal=Depends(require("plant:write"))) -> ReportOut:
    with tenant_db(principal) as s:
        r = _repo().get(s, report_id)
        rec = _recurrence(s, incident_id=r.incident_id, machine_id=r.machine_id, fault_code=r.fault_code,
                          started_at=r.started_at, title=r.title, kind=r.kind,
                          rca=_model(r.kind, r.disciplines, r.rca).rca, window_days=body.window_days)
        r = _repo().set_recurrence(s, report_id, rec.model_dump(mode="json") if rec else None)
        h = _repo().history(s, report_id)
    return report_out(r, h)


@router.post("/problem-reports/{report_id}/status", response_model=ReportOut)
def set_report_status(report_id: UUID, body: StatusIn, principal=Depends(require("plant:write"))) -> ReportOut:
    if body.status == "approved" and not principal.has_scope("review:write"):
        raise HTTPException(403, "Missing scope: review:write")
    reason = (body.reason or "").strip() or None
    with tenant_db(principal) as s:
        cur = _repo().get(s, report_id)
        rep = _model(cur.kind, cur.disciplines, cur.rca)
        knowledge = None
        if body.status in ("in_review", "approved"):
            res = check_report(rep)
            if not res.ready:
                msgs = "; ".join(i.message for i in res.issues if i.blocking)
                raise HTTPException(422, f"Not ready for review: {msgs}")
        if body.status == "draft" and cur.status != "draft" and not reason:
            raise HTTPException(422, "Say why the report goes back to draft")
        if body.status == "approved":
            k = confirmed_knowledge(rep)
            knowledge = {"root_cause": "; ".join(rc.statement for rc in k.root_causes)[:1000] or None,
                         "root_cause_category": k.root_cause_category, "permanent_fixes": k.permanent_fixes}
        r = _repo().set_status(s, report_id, body.status, reason=reason, knowledge=knowledge)
        h = _repo().history(s, report_id)
    log.info("problem_report_status", extra={"event": "problem_report_status", "code": body.status})
    return report_out(r, h)


@router.post("/problem-reports/{report_id}/suggest-causes", response_model=SuggestOut)
def suggest_report_causes(report_id: UUID, principal=Depends(require("ai:use")),
                          llm=Depends(get_problem_report_llm)) -> SuggestOut:
    import store
    from ai.features.problem_report import CAUSES_FEATURE, Fact, suggest_causes

    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")
    inc_repo = _incidents()
    with tenant_db(principal) as s:
        r = _repo().get(s, report_id)
        inc = inc_repo.get(s, r.incident_id)
        events = _current_events(list(inc_repo.list_events(s, r.incident_id)))
        actions = list(inc_repo.list_actions(s, r.incident_id))
        machine_name = r.machine_name
        confirmed = _repo().confirmed_knowledge(s, machine_id=r.machine_id, fault_code=r.fault_code, limit=5) \
            if (r.machine_id or r.fault_code) else []
        similar = [i for i in inc_repo.list_similar(s, r.machine_id, r.fault_code, r.title, MAX_SIMILAR)
                   if i.id != r.incident_id] if r.machine_id else []
        manuals: list[Any] = []
        if r.machine_id is not None:
            try:
                code = (r.fault_code or "").strip().casefold()
                manuals = [f for f in store.fault_codes.list_for_machine(s, r.machine_id)
                           if code and (getattr(f, "code_key", "") or "").casefold() == code][:5]
            except Exception as exc:  # noqa: BLE001 - one missing section never fails the suggestions
                log.warning("problem_report_manuals_failed", extra={"error_class": type(exc).__name__})
    base = _facts(inc, machine_name, events, actions)
    extra = [Fact(f"report:{k.report_id}", "report", f"Approved {k.kind.upper()} v{k.version}: {k.title}",
                  f"Confirmed root cause ({k.root_cause_category or 'uncategorised'}): {k.root_cause}"
                  + (f"; permanent fixes: {', '.join(k.permanent_fixes)}" if k.permanent_fixes else ""))
             for k in confirmed]
    extra += [Fact(f"incident:{i.id}", "incident_past", f"Past incident {_iso(i.started_at)}: {i.title}",
                   (getattr(i, "summary", None) or "")[:300]) for i in similar]
    extra += [Fact(f"manual:{f.id}", "manual", f"{getattr(f, 'document_filename', None) or 'Manual'} p{f.page}: {f.code}",
                   " ".join(x for x in (getattr(f, "meaning", None), getattr(f, "remedy", None)) if x)[:300])
              for f in manuals]
    facts = base.facts + tuple(extra)
    effect = (r.rca or {}).get("fishbone", {}).get("effect") or r.title
    started = time.monotonic()
    got = suggest_causes(llm, effect, facts)
    _log_usage(principal, CAUSES_FEATURE, got.model, got.usage, int((time.monotonic() - started) * 1000))
    by_id = {f.id: f for f in facts}
    return SuggestOut(
        confirmed=[_confirmed_out(k) for k in confirmed],
        suggestions=[SuggestionOut(id=f"ai-{uuid4().hex[:12]}", category=c.category, text=c.text,
                                   evidence=[_evidence_for(f.id, by_id) for f in c.cites]) for c in got.causes],
        dropped=[f"{d.text}: {d.reason}" for d in got.dropped], ai_status=got.ai_status, message=got.message)


# ---- PDF ------------------------------------------------------------------------------------

def _slug(v: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", v).strip("-")[:60] or "report"


def render_report_pdf(r: Any, rep: Report, *, version: int, approved: bool, approved_by: Optional[str],
                      approved_at: Optional[datetime]) -> bytes:
    """Portrait A4, standard order: header, disciplines with actions, root cause work, approval, sources."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    from ..reports.pdf import BODY, CELL, H1, H2, HEAD, MARGIN, MUTED, _c, _NumberedCanvas, _p
    from ..reports.tokens import LINE, SUNKEN

    buf = io.BytesIO()
    w = A4[0] - 2 * MARGIN
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=14 * mm, title=f"{r.kind.upper()} report - {r.title}")
    style = TableStyle([("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)), ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 3)])

    def table(head: list[str], rows: list[list[Any]], fracs: list[float]):
        t = LongTable([[_p(h, HEAD) for h in head]] + [[_p(c) for c in row] for row in rows],
                      colWidths=[w * f for f in fracs], repeatRows=1, hAlign="LEFT")
        t.setStyle(style)
        return t

    state = f"Approved version {version}" if approved else f"{r.status.replace('_', ' ').capitalize()} · version {version} · not approved"
    story: list[Any] = [Paragraph(f"{r.kind.upper()} problem-solving report", MUTED), Paragraph(_esc(r.title), H1),
                        _p(" · ".join(x for x in (r.machine_name, f"fault code {r.fault_code}" if r.fault_code else None,
                                                  f"started {_iso(r.started_at)}" if r.started_at else None, state)
                                      if x), BODY), Spacer(1, 6)]
    for spec in layout(r.kind):
        d = rep.disciplines[spec.key]
        story.append(Paragraph(_esc(f"{spec.key} {spec.title}"), H2))
        rows = [[f.label, d.text.get(f.key) or "—"] for f in spec.fields if (d.text.get(f.key) or f.required)]
        if rows:
            story.append(table(["Field", "Content"], rows, [0.22, 0.78]))
        if d.team:
            story.append(table(["Team member", "Role"], [[m.name, m.role] for m in d.team], [0.5, 0.5]))
        if d.actions:
            story.append(Spacer(1, 3))
            story.append(table(["Action", "Kind", "Term", "Owner", "Due", "Status"],
                               [[a.title, a.kind, "long-term (permanent)" if a.term == "long" else "short-term",
                                 a.owner or "—", a.due_on.isoformat() if a.due_on else "—", a.status]
                                for a in d.actions], [0.38, 0.12, 0.16, 0.14, 0.1, 0.1]))
    story.append(Paragraph("Root cause", H2))
    if rep.rca.root_causes:
        story.append(table(["Root cause", "6M", "Kind", "Evidence"],
                           [[rc.statement, rc.category, rc.kind,
                             "; ".join(f"{e.kind} {e.label or e.ref}" for e in rc.evidence) or "none"]
                            for rc in rep.rca.root_causes], [0.4, 0.12, 0.12, 0.36]))
    else:
        story.append(_p("No root cause recorded.", MUTED))
    fw = rep.rca.five_why
    if fw and fw.whys:
        story.append(Paragraph("5-Why", H2))
        story.append(_p(f"Problem: {fw.problem}", BODY))
        story.append(table(["#", "Why", "Evidence"],
                           [[str(i + 1), w_.text, "hypothesis" if w_.hypothesis and not w_.evidence else
                             "; ".join(f"{e.kind} {e.label or e.ref}" for e in w_.evidence) or "—"]
                            for i, w_ in enumerate(fw.whys)], [0.05, 0.55, 0.40]))
    fb = rep.rca.fishbone
    if fb.causes:
        story.append(Paragraph(f"Fishbone (6M): {_esc(fb.effect)}", H2))
        story.append(table(["6M", "Cause", "Status", "Evidence"],
                           [[c.category, c.text, f"{c.status} ({'AI' if c.origin == 'ai' else c.origin})",
                             "; ".join(f"{e.kind} {e.label or e.ref}" for e in c.evidence) or "—"]
                            for m in SIX_M for c in fb.causes if c.category == m], [0.13, 0.42, 0.15, 0.30]))
    if rep.rca.is_is_not:
        story.append(Paragraph("Is / is not", H2))
        story.append(table(["", "Is", "Is not"], [[x.dimension.replace("_", " "), x.is_, x.is_not]
                                                  for x in rep.rca.is_is_not], [0.16, 0.42, 0.42]))
    story.append(Paragraph("Approval", H2))
    story.append(_p(f"Approved by {approved_by} on {_iso(approved_at)} (version {version})" if approved
                    else "Not approved. This is a working copy.", BODY))
    story.append(Spacer(1, 6))
    story.append(Paragraph(_esc(f"Checks: rules.problem_solving {POLICY_VERSION}. Method sources: {SOURCE}"), CELL))
    story.append(_p("AI-drafted text is marked in the app and was reviewed by a person. Read-only toward the plant.",
                    CELL))

    class _Canvas(_NumberedCanvas):
        footer_left = f"{r.kind.upper()} · {r.title[:70]} · v{version}"

    doc.build(story, canvasmaker=_Canvas)
    return buf.getvalue()


def _esc(v: str) -> str:
    from xml.sax.saxutils import escape

    return escape(v or "")


@router.get("/problem-reports/{report_id}/export.pdf",
            responses={200: {"content": {"application/pdf": {}}, "description": "The report as PDF"}})
def export_report_pdf(report_id: UUID, version: Optional[int] = Query(default=None, ge=1),
                      principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        r = _repo().get(s, report_id)
        if version is not None:
            rev = _repo().approved_version(s, report_id, version)
            snap = rev.snapshot or {}
            rep = _model(r.kind, snap.get("disciplines") or {}, snap.get("rca") or {})
            approved, by, at = True, str(rev.changed_by) if rev.changed_by else "unknown", rev.changed_at
        else:
            rep = _model(r.kind, r.disciplines, r.rca)
            approved, by, at = r.status == "approved", str(r.approved_by) if r.approved_by else None, r.approved_at
            version = r.version
    pdf = render_report_pdf(r, rep, version=version, approved=approved, approved_by=by, approved_at=at)
    name = f"{r.kind.upper()}-{_slug(r.title)}-v{version}{'' if approved else '-draft'}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- learning loop ----------------------------------------------------------------------------

@router.get("/machines/{machine_id}/confirmed-knowledge", response_model=ConfirmedList)
def machine_confirmed_knowledge(machine_id: UUID, fault_code: Optional[str] = Query(default=None, max_length=100),
                                limit: int = Query(default=10, ge=1, le=20),
                                principal=Depends(require("plant:read"))) -> ConfirmedList:
    import store

    with tenant_db(principal) as s:
        store.machines.get(s, machine_id)                # 404 for another tenant's machine
        got = _repo().confirmed_knowledge(s, machine_id=machine_id, fault_code=fault_code, limit=limit)
    return ConfirmedList(items=[_confirmed_out(k) for k in got])


@router.get("/lines/{line_id}/problem-solving", response_model=LineProblemSolvingOut)
def line_problem_solving(line_id: UUID, principal=Depends(require("plant:read"))) -> LineProblemSolvingOut:
    with tenant_db(principal) as s:
        reports = _repo().list_for_line(s, line_id, limit=MAX_LINE_REPORTS).items
    actions: list[LineActionOut] = []
    recurrences: list[LineRecurrenceOut] = []
    counts = {k: 0 for k in ("draft", "in_review", "approved")}
    seen: set[str] = set()      # one incident action may sit in a 3D and its 8D: list it once, approved first
    rank = {"approved": 0, "in_review": 1, "draft": 2}
    for r in sorted(reports, key=lambda x: (rank.get(x.status, 3), str(x.id))):
        counts[r.status] = counts.get(r.status, 0) + 1
        rep = _model(r.kind, r.disciplines, r.rca)
        for a in open_long_term_actions(rep):
            key = a.incident_action_id or f"{r.id}:{a.id}"
            if key in seen:
                continue
            seen.add(key)
            actions.append(LineActionOut(report_id=r.id, report_title=r.title, kind=r.kind, report_href=_share(r),
                                         id=a.id, title=a.title, action_kind=a.kind, owner=a.owner,
                                         due_on=a.due_on.isoformat() if a.due_on else None,
                                         proposal_id=a.proposal_id, part_ids=list(a.part_ids)))
        rec = r.recurrence or {}
        if rec.get("recurring") and r.status != "approved":
            recurrences.append(LineRecurrenceOut(report_id=r.id, title=r.title, kind=r.kind,
                                                 message=rec.get("message") or "Recurring problem",
                                                 suggest_kind=rec.get("suggest_kind"), href=_share(r)))
    actions.sort(key=lambda a: (a.due_on is None, a.due_on or ""))
    return LineProblemSolvingOut(open_long_term_actions=actions, recurrences=recurrences, counts=counts)


__all__ = ["AI_SUGGEST_LABEL", "CONFIRMED_LABEL", "LEARNING_NOTE", "ReportOut", "get_problem_report_llm",
           "render_report_pdf", "report_out", "router"]
