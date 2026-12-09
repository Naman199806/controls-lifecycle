"""Management of change (brief 125): every change to the line is requested, risk-checked, approved and recorded.

Requests
GET   /lines/{id}/moc                       by status, kind, machine
POST  /lines/{id}/moc                       a draft (reason, machines, risk notes, PFMEA rows, rollback plan); submit=true sends it
GET   /moc/{id}                             with the PFMEA rows and their RPN, today's routing and whether I may approve
PATCH /moc/{id}                             edit a draft (the requester)
POST  /moc/{id}/submit                      draft -> review, routed by rules.moc_routing
POST  /moc/{id}/decisions                   approve | reject | comment (an approver the rules route to)
POST  /moc/{id}/implemented                 the requester: the change was made
POST  /moc/{id}/links                       evidence: a detected PLC change, a parameter, a project, a line-main revision
POST  /moc/{id}/verify                      the requester confirms the result; optional KPI check
GET   /moc/{id}/kpi-check                   OEE before and after implementation from the line's MES data (rules.kpi)

Unapproved changes and the register
GET   /lines/{id}/moc/unapproved            PLC changes with no approved request linked: flagged, never blocked
GET   /lines/{id}/moc/fmea-rows?machine_id=  PFMEA rows the request can cite, with their RPN
GET   /moc/plc-change-status?change_id=     per PLC change: the approved request it is linked to, if any
GET   /lines/{id}/moc/register?format=csv|pdf|json   the audit register

People
GET   /moc/controls-engineers               who a PLC change may be routed to
PUT   /moc/controls-engineers               replace the list (owners and admins)

Who must approve is a fixed rule (``rules.moc_routing``, cited to ISO 9001 8.5.6 and IATF 16949 8.5.6.1): the line
owner (or the backup covering while the owner is away); safety-related changes also a safety reviewer; PLC changes
also a controls engineer. The requester never approves their own change. No LLM decides anything here, and nothing
here connects to or writes to a PLC, MES or CMMS: an unapproved PLC change is only flagged.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from rules import moc_routing as mr
from rules import review_routing as rr

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["moc"])
log = logging.getLogger("api.moc")

Kind = Literal["plc", "parameter", "mechanical", "part_substitution", "procedure"]
Status = Literal["draft", "review", "approved", "rejected", "implemented", "verified"]
Decision = Literal["approve", "reject", "comment"]
KPI_DAYS = 14
UNAPPROVED_LABEL = "Unapproved change"
READ_ONLY_NOTE = "Racklore only reads PLC exports. An unapproved change is flagged here; nothing blocks or changes the PLC."
FORMULA_GUARD = ("=", "+", "-", "@", "\t", "\r")


def get_moc_today() -> date:
    return datetime.now(timezone.utc).date()


# ---- schemas ----------------------------------------------------------------------------------------------

class MocCreateIn(BaseModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=2000)
    machine_ids: list[UUID] = Field(min_length=1, max_length=50)
    risk_notes: Optional[str] = Field(default=None, max_length=4000)
    fmea_row_ids: list[UUID] = Field(default_factory=list, max_length=50)
    rollback_plan: Optional[str] = Field(default=None, max_length=4000)
    safety: bool = Field(default=False, description="The requester says this touches safety")
    your_name: str = Field(min_length=1, max_length=120)
    submit: bool = False


class MocPatchIn(BaseModel):
    kind: Optional[Kind] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    reason: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    machine_ids: Optional[list[UUID]] = Field(default=None, min_length=1, max_length=50)
    risk_notes: Optional[str] = Field(default=None, max_length=4000)
    fmea_row_ids: Optional[list[UUID]] = Field(default=None, max_length=50)
    rollback_plan: Optional[str] = Field(default=None, max_length=4000)
    safety: Optional[bool] = None


class MocSubmitIn(BaseModel):
    safety: Optional[bool] = None


class MocDecisionIn(BaseModel):
    decision: Decision
    comment: Optional[str] = Field(default=None, max_length=2000)
    your_name: Optional[str] = Field(default=None, max_length=120, description="Defaults to your steward name")


class MocLinkIn(BaseModel):
    plc_change_id: Optional[UUID] = None
    parameter_id: Optional[UUID] = None
    project_id: Optional[UUID] = None
    library_revision_id: Optional[UUID] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class MocVerifyIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)
    kpi_check: bool = Field(default=False, description="Keep the OEE before/after check with the verification")


class MocEngineerIn(BaseModel):
    user_id: UUID
    display_name: str = Field(min_length=1, max_length=120)
    away_from: Optional[date] = None
    away_until: Optional[date] = None


class MocEngineersIn(BaseModel):
    engineers: list[MocEngineerIn] = Field(max_length=100)


class MocEngineerOut(BaseModel):
    user_id: UUID
    display_name: str
    away_from: Optional[date]
    away_until: Optional[date]
    away_today: bool


class MocEngineersOut(BaseModel):
    engineers: list[MocEngineerOut]


class MocSlotOut(BaseModel):
    key: str
    label: str
    rule: str
    source: str
    candidates: list[UUID]
    candidate_names: list[str]
    covering: Optional[UUID]
    satisfied_by: Optional[UUID] = None
    satisfied_by_name: Optional[str] = None


class MocRoutingOut(BaseModel):
    state: Literal["routed", "unrouted"]
    approval: Literal["pending", "approved", "rejected", "blocked"]
    safety: bool
    safety_matched: list[str]
    slots: list[MocSlotOut]
    pending: list[str]
    rules: list[str]
    reasons: list[str]
    warnings: list[str]
    can_decide: bool
    source: str


class MocApprovalOut(BaseModel):
    id: UUID
    approver_id: Optional[UUID]
    approver_name: str
    decision: str
    comment: Optional[str]
    covering_for: Optional[str]
    created_at: datetime


class MocLinkOut(BaseModel):
    id: UUID
    plc_change_id: Optional[UUID]
    parameter_id: Optional[UUID]
    project_id: Optional[UUID]
    library_revision_id: Optional[UUID]
    retroactive: bool
    note: Optional[str]
    created_at: datetime
    href: Optional[str] = None


class MocFmeaOut(BaseModel):
    id: UUID
    fmea_id: UUID
    fmea_title: str
    item: str
    failure_mode: str
    severity: Optional[int]
    occurrence: Optional[int]
    detection: Optional[int]
    rpn: Optional[int]
    ap: Optional[str]


class MocKpiOut(BaseModel):
    label: Literal["improved", "worse", "no_change", "not_enough_data"]
    oee_points: Optional[float]
    before_oee: Optional[float]
    after_oee: Optional[float]
    before_window: dict[str, datetime]
    after_window: dict[str, datetime]
    source: str
    note: str


class MocFmeaOptionOut(MocFmeaOut):
    machine_id: Optional[UUID]


class MocOut(BaseModel):
    id: UUID
    line_id: UUID
    ref: str
    kind: str
    title: str
    reason: str
    machine_ids: list[UUID]
    machine_names: list[str]
    risk_notes: Optional[str]
    fmea_rows: list[MocFmeaOut]
    max_rpn: Optional[int]
    rollback_plan: Optional[str]
    status: str
    safety: bool
    safety_matched: list[str]
    requested_by: Optional[UUID]
    requester_name: str
    mine: bool
    submitted_at: Optional[datetime]
    approved_at: Optional[datetime]
    rejected_reason: Optional[str]
    implemented_at: Optional[datetime]
    verified_at: Optional[datetime]
    verify_note: Optional[str]
    kpi_check: Optional[dict[str, Any]]
    approvals: list[MocApprovalOut]
    links: list[MocLinkOut]
    routing: Optional[MocRoutingOut]
    next_step: str
    created_at: datetime
    updated_at: datetime


class MocPage(BaseModel):
    items: list[MocOut]
    next_cursor: Optional[str] = None


class MocRefOut(BaseModel):
    id: UUID
    ref: str
    title: str


class MocUnapprovedOut(BaseModel):
    change_id: UUID
    machine_id: UUID
    machine_name: str
    detected_at: datetime
    label: str = UNAPPROVED_LABEL
    summary: dict[str, Any]
    candidates: list[MocRefOut]
    pending: list[MocRefOut]
    href: str


class MocUnapprovedList(BaseModel):
    line_id: UUID
    count: int
    items: list[MocUnapprovedOut]
    note: str = READ_ONLY_NOTE


class MocChangeStatusOut(BaseModel):
    change_id: UUID
    approved: bool
    moc: Optional[MocRefOut]
    label: str


# ---- helpers ---------------------------------------------------------------------------------------------

def _me(principal: Any) -> str:
    if not principal.user_id:
        raise HTTPException(403, "A signed-in person is needed for management of change")
    return str(principal.user_id)


def _rr_stewards(stewards: list[Any]) -> list[rr.Steward]:
    return [rr.Steward(user_id=str(x.user_id), role=x.role, display_name=x.display_name, away_from=x.away_from,
                       away_until=x.away_until, safety_reviewer=x.safety_reviewer) for x in stewards]


def _mr_engineers(engineers: list[Any]) -> list[mr.Engineer]:
    return [mr.Engineer(user_id=str(e.user_id), display_name=e.display_name, away_from=e.away_from,
                        away_until=e.away_until) for e in engineers]


def _route(m: Any, stewards: list[Any], engineers: list[Any], today: date, *, safety: Optional[bool] = None
           ) -> mr.MocRouting:
    return mr.route_moc(_rr_stewards(stewards), requester_id=str(m.requested_by or ""), kind=m.kind, title=m.title,
                        reason=m.reason, risk_notes=m.risk_notes or "",
                        safety=m.safety if safety is None else safety, controls_engineers=_mr_engineers(engineers),
                        today=today)


def _evaluate(routing: mr.MocRouting, m: Any) -> mr.Evaluation:
    return mr.evaluate(routing, [mr.Decision(user_id=str(a.approver_id), decision=a.decision)
                                 for a in m.approvals if a.approver_id])


def _names(stewards: list[Any], engineers: list[Any]) -> dict[str, str]:
    out = {str(e.user_id): e.display_name for e in engineers}
    out.update({str(x.user_id): x.display_name for x in stewards})
    return out


def routing_out(r: mr.MocRouting, ev: mr.Evaluation, names: dict[str, str], me: str) -> MocRoutingOut:
    slots = [MocSlotOut(key=s.key, label=s.label, rule=s.rule, source=s.source,
                        candidates=[UUID(c) for c in s.candidates], candidate_names=[names.get(c, c) for c in s.candidates],
                        covering=UUID(s.covering) if s.covering else None,
                        satisfied_by=UUID(ev.satisfied[s.key]) if s.key in ev.satisfied else None,
                        satisfied_by_name=names.get(ev.satisfied[s.key]) if s.key in ev.satisfied else None)
             for s in r.slots]
    return MocRoutingOut(state=r.state, approval=ev.state, safety=r.safety, safety_matched=r.safety_matched,
                         slots=slots, pending=ev.pending, rules=r.rules, reasons=r.reasons, warnings=r.warnings,
                         can_decide=mr.can_decide(r, me), source=r.source)


def _link_href(m: Any, link: Any, machine_id: Optional[UUID]) -> Optional[str]:
    if link.plc_change_id and machine_id:
        return f"/machines/{machine_id}/changes?change={link.plc_change_id}"
    if link.project_id:
        return f"/lines/{m.line_id}/projects"
    return None


def _next_step(m: Any) -> str:
    return {"draft": "Submit it for approval.",
            "review": "Waiting for the approvers below.",
            "approved": "Make the change, then link the detected PLC change or mark it implemented.",
            "rejected": "Rejected. Raise a new request if the change is still needed.",
            "implemented": "The requester verifies the result.",
            "verified": "Verified and recorded."}[m.status]


def moc_out(s: Any, m: Any, stewards: list[Any], engineers: list[Any], today: date, me: str, *,
            machine_names: Optional[dict[UUID, str]] = None) -> MocOut:
    from store._sql import rows
    if machine_names is None:
        machine_names = {r.id: r.name for r in rows(s, "select id, name from machine where id = any(:ids)",
                                                    ids=list(m.machine_ids))}
    names = _names(stewards, engineers)
    routing: Optional[MocRoutingOut] = None
    if m.status in ("review", "approved", "implemented", "verified", "rejected"):
        r = _route(m, stewards, engineers, today)
        routing = routing_out(r, _evaluate(r, m), names, me)
        if m.status != "review":
            routing = routing.model_copy(update={"can_decide": False})
    first_machine = m.machine_ids[0] if m.machine_ids else None
    rpns = [f.rpn for f in m.fmea_rows if f.rpn is not None]
    return MocOut(
        id=m.id, line_id=m.line_id, ref=m.ref, kind=m.kind, title=m.title, reason=m.reason,
        machine_ids=m.machine_ids, machine_names=[machine_names.get(x, str(x)) for x in m.machine_ids],
        risk_notes=m.risk_notes, fmea_rows=[MocFmeaOut(**f.__dict__) for f in m.fmea_rows],
        max_rpn=max(rpns) if rpns else None, rollback_plan=m.rollback_plan, status=m.status, safety=m.safety,
        safety_matched=m.safety_matched, requested_by=m.requested_by, requester_name=m.requester_name,
        mine=str(m.requested_by) == me, submitted_at=m.submitted_at, approved_at=m.approved_at,
        rejected_reason=m.rejected_reason, implemented_at=m.implemented_at, verified_at=m.verified_at,
        verify_note=m.verify_note, kpi_check=m.kpi_check,
        approvals=[MocApprovalOut(**a.__dict__) for a in m.approvals],
        links=[MocLinkOut(id=x.id, plc_change_id=x.plc_change_id, parameter_id=x.parameter_id,
                          project_id=x.project_id, library_revision_id=x.library_revision_id,
                          retroactive=x.retroactive, note=x.note, created_at=x.created_at,
                          href=_link_href(m, x, first_machine)) for x in m.links],
        routing=routing, next_step=_next_step(m), created_at=m.created_at, updated_at=m.updated_at)


def _context(s: Any, line_id: UUID) -> tuple[list[Any], list[Any]]:
    from store import line_hub as hub
    from store import moc as store_moc
    return hub.list_stewards(s, line_id), store_moc.list_controls_engineers(s)


def _name_for(body_name: Optional[str], me: str, stewards: list[Any], engineers: list[Any]) -> str:
    n = (body_name or "").strip() or _names(stewards, engineers).get(me, "")
    if not n:
        raise HTTPException(422, "Your name is required to decide")
    return n


# ---- requests ----------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/moc", response_model=MocPage)
def list_moc(line_id: UUID, status: Optional[Status] = None, kind: Optional[Kind] = None,
             machine_id: Optional[UUID] = None, cursor: Optional[str] = None, limit: int = Query(25, ge=1, le=100),
             principal=Depends(require("plant:read")), today: date = Depends(get_moc_today)) -> MocPage:
    from store import moc as store_moc
    from store._sql import require_visible
    me = _me(principal)
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        page = store_moc.list_requests(s, line_id=line_id, status=status, kind=kind, machine_id=machine_id,
                                       cursor=cursor, limit=limit)
        stewards, engineers = _context(s, line_id)
        from store._sql import rows
        ids = {x for m in page.items for x in m.machine_ids}
        mn = {r.id: r.name for r in rows(s, "select id, name from machine where id = any(:ids)", ids=list(ids))} if ids else {}
        items = [moc_out(s, store_moc.get_request(s, m.id), stewards, engineers, today, me, machine_names=mn)
                 for m in page.items]
    return MocPage(items=items, next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/moc", response_model=MocOut, status_code=201)
def create_moc(line_id: UUID, body: MocCreateIn, principal=Depends(require("plant:write")),
               today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        m = store_moc.create_request(s, store_moc.MocIn(
            line_id=line_id, machine_ids=body.machine_ids, kind=body.kind, title=body.title, reason=body.reason,
            requester_name=body.your_name, risk_notes=body.risk_notes, fmea_row_ids=body.fmea_row_ids,
            rollback_plan=body.rollback_plan))
        stewards, engineers = _context(s, line_id)
        if body.submit:
            m = _submit(s, m, stewards, engineers, today, body.safety)
        elif body.safety:
            m = store_moc.set_safety(s, m.id, True)
        out = moc_out(s, m, stewards, engineers, today, me)
    log.info("moc.create", extra={"event": "moc.create", "moc_id": str(m.id), "kind": m.kind})
    return out


def _submit(s: Any, m: Any, stewards: list[Any], engineers: list[Any], today: date, safety: Optional[bool]) -> Any:
    from store import moc as store_moc
    r = _route(m, stewards, engineers, today, safety=bool(safety) or m.safety)
    return store_moc.submit(s, m.id, routing=r.model_dump(mode="json"), safety=r.safety, safety_matched=r.safety_matched)


@router.get("/lines/{line_id}/moc/fmea-rows", response_model=list[MocFmeaOptionOut])
def fmea_rows(line_id: UUID, machine_id: list[UUID] = Query(default=[], max_length=50),
              principal=Depends(require("plant:read"))) -> list[MocFmeaOptionOut]:
    """PFMEA rows (brief 106) a request can cite so the risk check shows their RPN."""
    from store import moc as store_moc
    with tenant_db(principal) as s:
        got = store_moc.line_fmea_rows(s, line_id, machine_ids=machine_id)
    return [MocFmeaOptionOut(**o.ref.__dict__, machine_id=o.machine_id) for o in got]


@router.get("/moc/controls-engineers", response_model=MocEngineersOut)
def get_engineers(principal=Depends(require("plant:read")), today: date = Depends(get_moc_today)) -> MocEngineersOut:
    from store import moc as store_moc
    with tenant_db(principal) as s:
        return _engineers_out(store_moc.list_controls_engineers(s), today)


@router.put("/moc/controls-engineers", response_model=MocEngineersOut)
def put_engineers(body: MocEngineersIn, principal=Depends(require("plant:write")),
                  today: date = Depends(get_moc_today)) -> MocEngineersOut:
    from store import moc as store_moc
    with tenant_db(principal) as s:
        got = store_moc.set_controls_engineers(s, [store_moc.EngineerIn(**e.model_dump()) for e in body.engineers])
        return _engineers_out(got, today)


def _engineers_out(items: list[Any], today: date) -> MocEngineersOut:
    return MocEngineersOut(engineers=[
        MocEngineerOut(user_id=e.user_id, display_name=e.display_name, away_from=e.away_from, away_until=e.away_until,
                       away_today=mr._away(mr.Engineer(user_id=str(e.user_id), away_from=e.away_from,  # noqa: SLF001
                                                       away_until=e.away_until), today)) for e in items])


@router.get("/moc/plc-change-status", response_model=list[MocChangeStatusOut])
def plc_change_status(change_id: list[UUID] = Query(..., max_length=100), principal=Depends(require("plant:read"))
                      ) -> list[MocChangeStatusOut]:
    """For the PLC change log: which changes have an approved request and which are unapproved."""
    from store import moc as store_moc
    with tenant_db(principal) as s:
        got = store_moc.change_approval(s, change_id)
    return [MocChangeStatusOut(change_id=c, approved=c in got,
                               moc=MocRefOut(id=got[c].id, ref=got[c].ref, title=got[c].title) if c in got else None,
                               label=f"Approved: {got[c].ref}" if c in got else UNAPPROVED_LABEL) for c in change_id]


@router.get("/moc/{moc_id}", response_model=MocOut)
def get_moc(moc_id: UUID, principal=Depends(require("plant:read")), today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        m = store_moc.get_request(s, moc_id)
        stewards, engineers = _context(s, m.line_id)
        return moc_out(s, m, stewards, engineers, today, me)


@router.patch("/moc/{moc_id}", response_model=MocOut)
def patch_moc(moc_id: UUID, body: MocPatchIn, principal=Depends(require("plant:write")),
              today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    sent = body.model_fields_set
    with tenant_db(principal) as s:
        kw: dict[str, Any] = {k: getattr(body, k) for k in ("title", "reason", "kind", "machine_ids", "fmea_row_ids")
                              if k in sent}
        for k in ("risk_notes", "rollback_plan"):
            if k in sent:
                kw[k] = getattr(body, k)
        m = store_moc.update_request(s, moc_id, **kw)
        if "safety" in sent and body.safety is not None:
            m = store_moc.set_safety(s, moc_id, body.safety)
        stewards, engineers = _context(s, m.line_id)
        return moc_out(s, m, stewards, engineers, today, me)


@router.post("/moc/{moc_id}/submit", response_model=MocOut)
def submit_moc(moc_id: UUID, body: Optional[MocSubmitIn] = None, principal=Depends(require("plant:write")),
               today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        m = store_moc.get_request(s, moc_id)
        stewards, engineers = _context(s, m.line_id)
        m = _submit(s, m, stewards, engineers, today, body.safety if body else None)
        out = moc_out(s, m, stewards, engineers, today, me)
    log.info("moc.submit", extra={"event": "moc.submit", "moc_id": str(moc_id), "state": out.routing.state if out.routing else None})
    return out


@router.post("/moc/{moc_id}/decisions", response_model=MocOut)
def decide(moc_id: UUID, body: MocDecisionIn, principal=Depends(require("plant:write")),
           today: date = Depends(get_moc_today)) -> MocOut:
    """Approve, reject or comment. Approving and rejecting need an approver ``rules.moc_routing`` routes to today."""
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        m = store_moc.get_request(s, moc_id)
        stewards, engineers = _context(s, m.line_id)
        r = _route(m, stewards, engineers, today)
        if body.decision != "comment" and not mr.can_decide(r, me):
            why = " ".join(r.reasons) or "The line owner, a safety reviewer or a controls engineer decides it."
            raise HTTPException(403, f"You can't {body.decision} this change. {why}")
        name = _name_for(body.your_name, me, stewards, engineers)
        covering_for = None
        owner_slot = next((x for x in r.slots if x.key == "line_owner"), None)
        if owner_slot is not None and owner_slot.covering == me:
            owner = next((x for x in stewards if x.role == "owner"), None)
            covering_for = owner.display_name if owner else None
        new_status = None
        if body.decision != "comment":
            if body.decision == "reject":
                new_status = "rejected"
            else:
                done = mr.evaluate(r, [*(mr.Decision(user_id=str(a.approver_id), decision=a.decision)
                                         for a in m.approvals if a.approver_id),
                                       mr.Decision(user_id=me, decision="approve")])
                new_status = "approved" if done.state == "approved" else None
        m = store_moc.record_decision(s, moc_id, body.decision, approver_name=name, comment=body.comment,
                                      covering_for=covering_for, new_status=new_status)
        out = moc_out(s, m, stewards, engineers, today, me)
    log.info("moc.decision", extra={"event": "moc.decision", "moc_id": str(moc_id), "decision": body.decision,
                                    "status": out.status})
    return out


@router.post("/moc/{moc_id}/implemented", response_model=MocOut)
def implemented(moc_id: UUID, principal=Depends(require("plant:write")), today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        m = store_moc.mark_implemented(s, moc_id)
        stewards, engineers = _context(s, m.line_id)
        return moc_out(s, m, stewards, engineers, today, me)


@router.post("/moc/{moc_id}/links", response_model=MocOut, status_code=201)
def add_link(moc_id: UUID, body: MocLinkIn, principal=Depends(require("plant:write")),
             today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        store_moc.add_link(s, moc_id, plc_change_id=body.plc_change_id, parameter_id=body.parameter_id,
                           project_id=body.project_id, library_revision_id=body.library_revision_id, note=body.note)
        m = store_moc.get_request(s, moc_id)
        stewards, engineers = _context(s, m.line_id)
        return moc_out(s, m, stewards, engineers, today, me)


def kpi_check(s: Any, m: Any, now: datetime) -> MocKpiOut:
    """OEE in the 14 days before implementation against the 14 days after, from the line's MES data (rules.kpi)."""
    from rules import kpi
    from store import kpis
    if m.implemented_at is None:
        raise HTTPException(409, "The change is not implemented yet, so there is nothing to compare")
    at = m.implemented_at
    b0, a1 = at - timedelta(days=KPI_DAYS), min(at + timedelta(days=KPI_DAYS), now)

    def oee(lo: datetime, hi: datetime):
        runs = kpis.runs_for_line(s, m.line_id, lo, hi)
        evs = kpis.events_for_line(s, m.line_id, lo, hi)
        periods = [kpi.Period(line_id=str(r.line_id) if r.line_id else None,
                              machine_id=str(r.machine_id) if r.machine_id else None, shift=r.shift, start=r.started_at,
                              end=r.ended_at, good=r.good, scrap=r.scrap, ideal_cycle_seconds=r.ideal_cycle_seconds,
                              ref=f"{r.source_file} row {r.source_row}") for r in runs]
        stops = [kpi.Stop(line_id=str(e.line_id) if e.line_id else None,
                          machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at, end=e.ended_at,
                          planned=e.planned, reason_code=e.reason_code, reason_text=e.reason_text,
                          ref=f"{e.source_file} row {e.source_row}") for e in evs]
        return kpi.oee(periods, stops, "line"), len(periods)

    before, nb = oee(b0, at)
    after, na = oee(at, a1)
    ch = kpi.compare(after, before)
    enough = nb > 0 and na > 0 and before.oee is not None and after.oee is not None
    label = ("not_enough_data" if not enough else
             "improved" if ch.direction == "up" else "worse" if ch.direction == "down" else "no_change")
    note = (f"Line OEE, {KPI_DAYS} days before against up to {KPI_DAYS} days after implementation "
            f"({nb} and {na} production rows). A comparison of two windows, not proof of cause.")
    return MocKpiOut(label=label, oee_points=ch.oee_points if enough else None, before_oee=before.oee,
                     after_oee=after.oee, before_window={"start": b0, "end": at}, after_window={"start": at, "end": a1},
                     source=kpi.KPI_SOURCE, note=note)


@router.get("/moc/{moc_id}/kpi-check", response_model=MocKpiOut)
def get_kpi_check(moc_id: UUID, principal=Depends(require("plant:read"))) -> MocKpiOut:
    from store import moc as store_moc
    with tenant_db(principal) as s:
        return kpi_check(s, store_moc.get_request(s, moc_id), datetime.now(timezone.utc))


@router.post("/moc/{moc_id}/verify", response_model=MocOut)
def verify(moc_id: UUID, body: MocVerifyIn, principal=Depends(require("plant:write")),
           today: date = Depends(get_moc_today)) -> MocOut:
    from store import moc as store_moc
    me = _me(principal)
    with tenant_db(principal) as s:
        cur = store_moc.get_request(s, moc_id)
        check = kpi_check(s, cur, datetime.now(timezone.utc)).model_dump(mode="json") if body.kpi_check else None
        m = store_moc.verify(s, moc_id, note=body.note, kpi_check=check)
        stewards, engineers = _context(s, m.line_id)
        return moc_out(s, m, stewards, engineers, today, me)


# ---- unapproved changes and the register -------------------------------------------------------------------

@router.get("/lines/{line_id}/moc/unapproved", response_model=MocUnapprovedList)
def unapproved(line_id: UUID, days: int = Query(90, ge=1, le=365), principal=Depends(require("plant:read"))
               ) -> MocUnapprovedList:
    """PLC changes detected on the line with no approved MOC linked. A flag for the cockpit and the change log."""
    from store import moc as store_moc
    now = datetime.now(timezone.utc)
    with tenant_db(principal) as s:
        got = store_moc.unapproved_plc_changes(s, line_id, since=now - timedelta(days=days), now=now)
    items = [MocUnapprovedOut(
        change_id=c.change_id, machine_id=c.machine_id, machine_name=c.machine_name, detected_at=c.detected_at,
        summary=c.summary.get("counts", c.summary) if isinstance(c.summary, dict) else {},
        candidates=[MocRefOut(id=x.id, ref=x.ref, title=x.title) for x in c.candidates],
        pending=[MocRefOut(id=x.id, ref=x.ref, title=x.title) for x in c.pending],
        href=f"/machines/{c.machine_id}/changes?change={c.change_id}") for c in got]
    return MocUnapprovedList(line_id=line_id, count=len(items), items=items)


def _cell(v: Any) -> str:
    t = "" if v is None else (v.isoformat() if isinstance(v, (date, datetime)) else str(v))
    return "'" + t if t.startswith(FORMULA_GUARD) else t


REGISTER_HEAD = ["Ref", "Kind", "Title", "Reason", "Status", "Safety", "Machines", "Requested by", "Submitted",
                 "Approved by", "Approved", "Implemented", "Verified", "Rollback plan", "Max RPN", "Evidence links",
                 "Evidence before approval"]


def _register_cells(r: Any) -> list[str]:
    return [_cell(x) for x in (r.ref, r.kind.replace("_", " "), r.title, r.reason, r.status,
                               "yes" if r.safety else "no", "; ".join(r.machine_names), r.requester_name,
                               r.submitted_at, "; ".join(r.approvers), r.approved_at, r.implemented_at,
                               r.verified_at, r.rollback_plan, r.max_rpn, r.links, r.retroactive_links)]


def register_csv(rows_: list[Any]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(REGISTER_HEAD)
    for r in rows_:
        w.writerow(_register_cells(r))
    return ("﻿" + buf.getvalue()).encode("utf-8")


def register_pdf(rows_: list[Any], *, line_name: str, today: date) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    from ..reports.pdf import CELL, H1, HEAD, MARGIN, MUTED, _c, _NumberedCanvas, _p
    from ..reports.tokens import LINE, SUNKEN

    buf = io.BytesIO()
    page = landscape(A4)
    w = page[0] - 2 * MARGIN
    pdf = SimpleDocTemplate(buf, pagesize=page, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=14 * mm, title=f"Management of change register - {line_name}")
    cols = [0, 1, 2, 4, 6, 7, 9, 10, 11, 12, 14, 16]
    fracs = [0.06, 0.07, 0.2, 0.07, 0.11, 0.09, 0.1, 0.07, 0.07, 0.07, 0.04, 0.05]
    esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    head = [REGISTER_HEAD[i] for i in cols]
    body = [[_p(esc(_register_cells(r)[i]).lstrip("'")) for i in cols] for r in rows_]
    t = LongTable([[_p(h, HEAD) for h in head]] + body, colWidths=[w * f for f in fracs], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)), ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    story: list[Any] = [Paragraph("Management of change register", MUTED), Paragraph(esc(line_name), H1),
                        _p(f"{len(rows_)} requests. Exported {today.isoformat()}."), Spacer(1, 6), t, Spacer(1, 6),
                        Paragraph(esc(f"Approval rules: {mr.ROUTING_SOURCE}. Evidence before approval counts links "
                                      "dated before the approval."), CELL)]

    class _Canvas(_NumberedCanvas):
        footer_left = f"MOC register · {line_name[:60]}"

    pdf.build(story, canvasmaker=_Canvas)
    return buf.getvalue()


@router.get("/lines/{line_id}/moc/register")
def register(line_id: UUID, format: Literal["csv", "pdf", "json"] = "csv", status: Optional[Status] = None,
             principal=Depends(require("plant:read")), today: date = Depends(get_moc_today)) -> Response:
    """The audit register: every request of the line with who approved it and when, evidence and verification."""
    from store import moc as store_moc
    from store._sql import one_or_none
    with tenant_db(principal) as s:
        got = store_moc.register(s, line_id, status=status)
        ln = one_or_none(s, "select name from line where id = :i", i=line_id)
    name = ln.name if ln else "Line"
    stem = f"moc-register-{today.isoformat()}"
    if format == "json":
        from fastapi.responses import JSONResponse
        return JSONResponse({"line_id": str(line_id), "line_name": name, "count": len(got), "head": REGISTER_HEAD,
                             "rows": [_register_cells(r) for r in got]})
    body, media = (register_csv(got), "text/csv; charset=utf-8") if format == "csv" else \
        (register_pdf(got, line_name=name, today=today), "application/pdf")
    return Response(content=body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{stem}.{format}"', "Cache-Control": "no-store"})
