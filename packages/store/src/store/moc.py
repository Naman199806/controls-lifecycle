"""Management of change (brief 125): every change to a line is requested, risk-checked, approved and recorded.

* ``moc_request``: kind (plc | parameter | mechanical | part_substitution | procedure), reason, risk notes, linked
  PFMEA rows (shown with their RPN), a rollback plan, and a status: draft -> review -> approved | rejected ->
  implemented -> verified. Who must approve is a fixed rule (``rules.moc_routing``) applied by the caller; this
  module stores its result and the decisions.
* ``moc_approval``: append-only record of every approve / reject / comment (the audit trail).
* ``moc_link``: evidence the change happened: a detected PLC change (brief 97), a process parameter (brief 77), an
  engineering project (brief 124) or a released line-main revision (brief 121). Linking a PLC change or a
  parameter to an approved request marks it implemented. Evidence imported before the approval is marked
  ``retroactive``. Only the requester verifies, after implementation.
* ``unapproved_plc_changes``: PLC changes on a line with no approved request linked. They are flagged, never
  blocked: nothing here talks to a PLC.
* ``register``: the rows of the MOC register that auditors ask for (IATF 16949 8.5.6.1, ISO 9001 8.5.6).

Read-only toward PLCs, MES and CMMS. Nothing here decides whether a change is safe.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

KINDS = ("plc", "parameter", "mechanical", "part_substitution", "procedure")
STATUSES = ("draft", "review", "approved", "rejected", "implemented", "verified")
DECISIONS = ("approve", "reject", "comment")
SETTLED = ("approved", "implemented", "verified")
MAX_MACHINES = 50
MAX_FMEA_ROWS = 50
MAX_ENGINEERS = 100
MAX_REGISTER = 5000
MAX_UNAPPROVED = 200
UNAPPROVED_DAYS = 90


class MocForbidden(TenantForbidden):
    """Only the requester verifies; only owners and admins designate controls engineers (STORE_FORBIDDEN, 403)."""


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(v: Optional[str], name: str, limit: int, *, required: bool = True) -> Optional[str]:
    t = " ".join((v or "").split())
    if not t:
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t


def _long(v: Optional[str], name: str, limit: int) -> Optional[str]:
    t = (v or "").replace("\r\n", "\n").strip()
    if not t:
        return None
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MocIn:
    line_id: UUID
    machine_ids: Sequence[UUID]
    kind: str
    title: str
    reason: str
    requester_name: str
    risk_notes: Optional[str] = None
    fmea_row_ids: Sequence[UUID] = ()
    rollback_plan: Optional[str] = None


@dataclass(frozen=True)
class Approval:
    id: UUID
    approver_id: Optional[UUID]
    approver_name: str
    decision: str
    comment: Optional[str]
    covering_for: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class Link:
    id: UUID
    moc_id: UUID
    plc_change_id: Optional[UUID]
    parameter_id: Optional[UUID]
    project_id: Optional[UUID]
    library_revision_id: Optional[UUID]
    retroactive: bool
    note: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class FmeaRef:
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


@dataclass(frozen=True)
class Moc:
    id: UUID
    line_id: UUID
    ref: str
    machine_ids: list[UUID]
    kind: str
    title: str
    reason: str
    risk_notes: Optional[str]
    fmea_row_ids: list[UUID]
    rollback_plan: Optional[str]
    status: str
    safety: bool
    safety_matched: list[str]
    routing: dict[str, Any]
    requested_by: Optional[UUID]
    requester_name: str
    submitted_at: Optional[datetime]
    approved_at: Optional[datetime]
    rejected_reason: Optional[str]
    implemented_at: Optional[datetime]
    verified_at: Optional[datetime]
    verified_by: Optional[UUID]
    verify_note: Optional[str]
    kpi_check: Optional[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    approvals: list[Approval] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    fmea_rows: list[FmeaRef] = field(default_factory=list)


_COLS = ("id, line_id, ref, machine_ids, kind, title, reason, risk_notes, fmea_row_ids, rollback_plan, status, "
         "safety, safety_matched, routing, requested_by, requester_name, submitted_at, approved_at, rejected_reason, "
         "implemented_at, verified_at, verified_by, verify_note, kpi_check, created_at, updated_at")


def _json(v: Any, default: Any) -> Any:
    if v is None:
        return default
    return json.loads(v) if isinstance(v, (str, bytes)) else v


def _map(r: Any, **extra: Any) -> Moc:
    return Moc(id=r.id, line_id=r.line_id, ref=r.ref, machine_ids=list(r.machine_ids), kind=r.kind, title=r.title,
               reason=r.reason, risk_notes=r.risk_notes, fmea_row_ids=list(r.fmea_row_ids),
               rollback_plan=r.rollback_plan, status=r.status, safety=r.safety, safety_matched=list(r.safety_matched),
               routing=_json(r.routing, {}), requested_by=r.requested_by, requester_name=r.requester_name,
               submitted_at=r.submitted_at, approved_at=r.approved_at, rejected_reason=r.rejected_reason,
               implemented_at=r.implemented_at, verified_at=r.verified_at, verified_by=r.verified_by,
               verify_note=r.verify_note, kpi_check=_json(r.kpi_check, None), created_at=r.created_at,
               updated_at=r.updated_at, **extra)


def _approval(r: Any) -> Approval:
    return Approval(id=r.id, approver_id=r.approver_id, approver_name=r.approver_name, decision=r.decision,
                    comment=r.comment, covering_for=r.covering_for, created_at=r.created_at)


_LINK_COLS = "id, moc_id, plc_change_id, parameter_id, project_id, library_revision_id, retroactive, note, created_at"


def _link(r: Any) -> Link:
    return Link(id=r.id, moc_id=r.moc_id, plc_change_id=r.plc_change_id, parameter_id=r.parameter_id,
                project_id=r.project_id, library_revision_id=r.library_revision_id, retroactive=r.retroactive,
                note=r.note, created_at=r.created_at)


# ---- validation of what a request points at --------------------------------------------------------

def _check_machines(s: TenantSession, line_id: UUID, machine_ids: Sequence[UUID]) -> list[UUID]:
    ids = list(dict.fromkeys(UUID(str(m)) for m in machine_ids or ()))
    if len(ids) > MAX_MACHINES:
        raise _bad("machine_ids", f"at most {MAX_MACHINES} machines per request")
    if ids:
        got = {r.id for r in rows(s, "select id from machine where id = any(:ids) and line_id = :l", ids=ids, l=line_id)}
        for m in ids:
            if m not in got:
                raise _bad("machine_ids", "every machine must be on this line", machine_id=str(m))
    return ids


def _check_fmea_rows(s: TenantSession, line_id: UUID, row_ids: Sequence[UUID]) -> list[UUID]:
    ids = list(dict.fromkeys(UUID(str(x)) for x in row_ids or ()))
    if len(ids) > MAX_FMEA_ROWS:
        raise _bad("fmea_row_ids", f"link at most {MAX_FMEA_ROWS} FMEA rows")
    if ids:
        got = {r.id: r.line_id for r in rows(s, "select r.id, f.line_id from fmea_row r join fmea f "
                                                "on f.tenant_id = r.tenant_id and f.id = r.fmea_id "
                                                "where r.id = any(:ids)", ids=ids)}
        for x in ids:
            if x not in got:
                raise StoreNotFound(f"fmea row {x} not found", details={"table": "fmea_row", "id": str(x)})
            if got[x] != line_id:
                raise _bad("fmea_row_ids", "a linked FMEA row must belong to this line", row_id=str(x))
    return ids


def _next_ref(s: TenantSession) -> str:
    execute(s, "select pg_advisory_xact_lock(hashtext('moc_ref:' || cast(:t as text)))", t=s.tenant_id)
    n = one_or_none(s, "select coalesce(max(substring(ref from 5)::int), 0) as n from moc_request "
                       "where tenant_id = :t", t=s.tenant_id).n
    return f"MOC-{n + 1:04d}"


# ---- requests --------------------------------------------------------------------------------------

def create_request(s: TenantSession, p: MocIn) -> Moc:
    """A draft change request. The requester is the caller."""
    if p.kind not in KINDS:
        raise _bad("kind", "kind must be plc, parameter, mechanical, part_substitution or procedure",
                   allowed=list(KINDS))
    require_visible(s, "line", p.line_id)
    machines = _check_machines(s, p.line_id, p.machine_ids)
    fmea = _check_fmea_rows(s, p.line_id, p.fmea_row_ids)
    r = one_or_none(
        s, f"insert into moc_request (id, tenant_id, line_id, ref, machine_ids, kind, title, reason, risk_notes, "
           f"fmea_row_ids, rollback_plan, requested_by, requester_name) values (:id, :t, :l, :ref, :m, :k, :ti, :re, "
           f":rn, :f, :rb, :u, :un) returning {_COLS}",
        id=uuid7(), t=s.tenant_id, l=p.line_id, ref=_next_ref(s), m=machines, k=p.kind,
        ti=_text(p.title, "title", 300), re=_text(p.reason, "reason", 2000),
        rn=_long(p.risk_notes, "risk_notes", 4000), f=fmea, rb=_long(p.rollback_plan, "rollback_plan", 4000),
        u=s.user_id, un=_text(p.requester_name, "requester_name", 120))
    return _map(r)


_UNSET: Any = object()


def update_request(s: TenantSession, moc_id: UUID, *, title: Optional[str] = None, reason: Optional[str] = None,
                   risk_notes: Any = _UNSET, rollback_plan: Any = _UNSET, machine_ids: Optional[Sequence[UUID]] = None,
                   fmea_row_ids: Optional[Sequence[UUID]] = None, kind: Optional[str] = None) -> Moc:
    """Edit a draft (the requester). Once submitted a request is changed only by a new one."""
    cur = get_request(s, moc_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("only a draft can be edited; raise a new request to change a submitted one",
                                     details={"status": cur.status, "allowed": ["draft"]})
    if cur.requested_by != s.user_id:
        raise MocForbidden("Only the requester edits a draft")
    sets: dict[str, Any] = {}
    if title is not None:
        sets["title"] = _text(title, "title", 300)
    if reason is not None:
        sets["reason"] = _text(reason, "reason", 2000)
    if risk_notes is not _UNSET:
        sets["risk_notes"] = _long(risk_notes, "risk_notes", 4000)
    if rollback_plan is not _UNSET:
        sets["rollback_plan"] = _long(rollback_plan, "rollback_plan", 4000)
    if kind is not None:
        if kind not in KINDS:
            raise _bad("kind", "unknown kind", allowed=list(KINDS))
        sets["kind"] = kind
    if machine_ids is not None:
        sets["machine_ids"] = _check_machines(s, cur.line_id, machine_ids)
    if fmea_row_ids is not None:
        sets["fmea_row_ids"] = _check_fmea_rows(s, cur.line_id, fmea_row_ids)
    if sets:
        assign = ", ".join(f"{k} = :{k}" for k in sets)       # keys are the constants above, never input
        execute(s, f"update moc_request set {assign}, updated_at = now() where id = :id", id=moc_id, **sets)
    return get_request(s, moc_id)


def set_safety(s: TenantSession, moc_id: UUID, safety: bool) -> Moc:
    """The requester's own safety flag on a draft (a submitted request keeps the routing it was given)."""
    cur = get_request(s, moc_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("only a draft can be edited", details={"status": cur.status, "allowed": ["draft"]})
    if cur.requested_by != s.user_id:
        raise MocForbidden("Only the requester edits a draft")
    execute(s, "update moc_request set safety = :v, updated_at = now() where id = :id", v=bool(safety), id=moc_id)
    return get_request(s, moc_id)


def get_request(s: TenantSession, moc_id: UUID) -> Moc:
    r = one_or_none(s, f"select {_COLS} from moc_request where id = :id", id=moc_id)
    if r is None:
        raise StoreNotFound(f"moc request {moc_id} not found", details={"table": "moc_request", "id": str(moc_id)})
    approvals = [_approval(a) for a in rows(s, "select id, approver_id, approver_name, decision, comment, covering_for, "
                                               "created_at from moc_approval where moc_id = :id order by created_at, id",
                                            id=moc_id)]
    links = [_link(x) for x in rows(s, f"select {_LINK_COLS} from moc_link where moc_id = :id order by created_at, id",
                                    id=moc_id)]
    return _map(r, approvals=approvals, links=links, fmea_rows=fmea_refs(s, list(r.fmea_row_ids)))


def fmea_refs(s: TenantSession, row_ids: Sequence[UUID]) -> list[FmeaRef]:
    """The linked PFMEA rows with their scores, so the risk check shows each RPN."""
    if not row_ids:
        return []
    got = rows(s, "select r.id, r.fmea_id, f.title, r.data, r.severity, r.occurrence, r.detection, r.rpn, r.ap "
                  "from fmea_row r join fmea f on f.tenant_id = r.tenant_id and f.id = r.fmea_id "
                  "where r.id = any(:ids) order by r.rpn desc nulls last, r.id", ids=list(row_ids))
    out = []
    for r in got:
        d = _json(r.data, {})
        out.append(FmeaRef(id=r.id, fmea_id=r.fmea_id, fmea_title=r.title, item=str(d.get("item", "")),
                           failure_mode=str(d.get("failure_mode", "")), severity=r.severity, occurrence=r.occurrence,
                           detection=r.detection, rpn=r.rpn, ap=r.ap))
    return out


@dataclass(frozen=True)
class FmeaOption:
    ref: FmeaRef
    machine_id: Optional[UUID]


def line_fmea_rows(s: TenantSession, line_id: UUID, *, machine_ids: Sequence[UUID] = (), limit: int = 200
                   ) -> list[FmeaOption]:
    """PFMEA rows (not superseded) a request on this line can cite, highest RPN first. With machines given: rows of
    those machines and line-wide rows."""
    require_visible(s, "line", line_id)
    ids = list(dict.fromkeys(UUID(str(m)) for m in machine_ids))
    got = rows(s, "select r.id, r.fmea_id, f.title, f.machine_id, r.data, r.severity, r.occurrence, r.detection, "
                  "r.rpn, r.ap from fmea_row r join fmea f on f.tenant_id = r.tenant_id and f.id = r.fmea_id "
                  "where f.line_id = :l and f.type = 'pfmea' and f.status <> 'superseded' "
                  "and (cardinality(:ids) = 0 or f.machine_id is null or f.machine_id = any(:ids)) "
                  "order by r.rpn desc nulls last, r.id limit :n", l=line_id, ids=ids, n=max(1, min(limit, 500)))
    out = []
    for r in got:
        d = _json(r.data, {})
        out.append(FmeaOption(FmeaRef(id=r.id, fmea_id=r.fmea_id, fmea_title=r.title, item=str(d.get("item", "")),
                                      failure_mode=str(d.get("failure_mode", "")), severity=r.severity,
                                      occurrence=r.occurrence, detection=r.detection, rpn=r.rpn, ap=r.ap), r.machine_id))
    return out


def list_requests(s: TenantSession, *, line_id: Optional[UUID] = None, status: Optional[str] = None,
                  kind: Optional[str] = None, machine_id: Optional[UUID] = None, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[Moc]:
    where: list[str] = []
    params: dict[str, Any] = {}
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", "unknown status", allowed=list(STATUSES))
        where.append("status = :st")
        params["st"] = status
    if kind is not None:
        if kind not in KINDS:
            raise _bad("kind", "unknown kind", allowed=list(KINDS))
        where.append("kind = :k")
        params["k"] = kind
    if machine_id is not None:
        where.append(":m = any(machine_ids)")
        params["m"] = machine_id
    return paged_by_id(s, "moc", f"select {_COLS} from moc_request", where, params, cursor, limit, _map)


def submit(s: TenantSession, moc_id: UUID, *, routing: dict[str, Any], safety: bool,
           safety_matched: Sequence[str]) -> Moc:
    """Send a draft for approval, with the routing the rules gave (the requester)."""
    cur = get_request(s, moc_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"this request is {cur.status}", details={"status": cur.status,
                                                                               "allowed": ["draft"]})
    if cur.requested_by != s.user_id:
        raise MocForbidden("Only the requester submits a draft")
    if not cur.machine_ids:
        raise _bad("machine_ids", "name at least one affected machine")
    if not cur.rollback_plan:
        raise _bad("rollback_plan", "a rollback plan is required before approval")
    execute(s, "update moc_request set status = 'review', submitted_at = now(), safety = :sf, safety_matched = :sm, "
               "routing = cast(:rt as jsonb), updated_at = now() where id = :id",
            id=moc_id, sf=bool(safety), sm=list(safety_matched)[:20], rt=json.dumps(routing, default=str))
    return get_request(s, moc_id)


def set_routing(s: TenantSession, moc_id: UUID, routing: dict[str, Any]) -> Moc:
    """Re-route a request in review (an owner went away or came back)."""
    execute(s, "update moc_request set routing = cast(:rt as jsonb), updated_at = now() "
               "where id = :id and status = 'review'", id=moc_id, rt=json.dumps(routing, default=str))
    return get_request(s, moc_id)


def record_decision(s: TenantSession, moc_id: UUID, decision: str, *, approver_name: str, comment: Optional[str],
                    covering_for: Optional[str], new_status: Optional[str]) -> Moc:
    """Record an approve / reject / comment. The caller checked the approver and evaluated the slots with
    ``rules.moc_routing``; ``new_status`` is ``approved`` or ``rejected`` when that evaluation settled it."""
    cur = get_request(s, moc_id)
    if decision not in DECISIONS:
        raise _bad("decision", "decision must be approve, reject or comment", allowed=list(DECISIONS))
    if new_status not in (None, "approved", "rejected"):
        raise _bad("new_status", "new status must be approved, rejected or none")
    if cur.status != "review":
        raise StoreInvalidTransition(f"this request is {cur.status}", details={"status": cur.status,
                                                                               "allowed": ["review"]})
    if decision != "comment" and cur.requested_by == s.user_id:
        raise StoreInvalidTransition("you can't approve or reject your own change; a steward does",
                                     details={"status": cur.status})
    note = _text(comment, "comment", 2000, required=decision == "reject")
    execute(s, "insert into moc_approval (id, tenant_id, moc_id, approver_id, approver_name, decision, comment, "
               "covering_for) values (:id, :t, :m, :u, :n, :d, :c, :cv)",
            id=uuid7(), t=s.tenant_id, m=moc_id, u=s.user_id, n=_text(approver_name, "approver_name", 120), d=decision,
            c=note, cv=_text(covering_for, "covering_for", 120, required=False))
    if new_status == "approved":
        execute(s, "update moc_request set status = 'approved', approved_at = now(), updated_at = now() where id = :id",
                id=moc_id)
    elif new_status == "rejected":
        execute(s, "update moc_request set status = 'rejected', rejected_reason = :c, updated_at = now() "
                   "where id = :id", id=moc_id, c=note)
    return get_request(s, moc_id)


def mark_implemented(s: TenantSession, moc_id: UUID) -> Moc:
    """The requester says the change was made (approved -> implemented)."""
    cur = get_request(s, moc_id)
    if cur.status != "approved":
        raise StoreInvalidTransition("only an approved change is implemented",
                                     details={"status": cur.status, "allowed": ["approved"]})
    if cur.requested_by != s.user_id:
        raise MocForbidden("Only the requester marks a change implemented")
    execute(s, "update moc_request set status = 'implemented', implemented_at = now(), updated_at = now() "
               "where id = :id", id=moc_id)
    return get_request(s, moc_id)


def verify(s: TenantSession, moc_id: UUID, *, note: str, kpi_check: Optional[dict[str, Any]] = None) -> Moc:
    """The requester confirms the result after implementation (implemented -> verified)."""
    cur = get_request(s, moc_id)
    if cur.status != "implemented":
        raise StoreInvalidTransition("only an implemented change is verified",
                                     details={"status": cur.status, "allowed": ["implemented"]})
    if cur.requested_by != s.user_id:
        raise MocForbidden("Only the requester verifies the result")
    execute(s, "update moc_request set status = 'verified', verified_at = now(), verified_by = :u, "
               "verify_note = :n, kpi_check = cast(:k as jsonb), updated_at = now() where id = :id",
            id=moc_id, u=s.user_id, n=_text(note, "note", 2000),
            k=None if kpi_check is None else json.dumps(kpi_check, default=str))
    return get_request(s, moc_id)


# ---- links -----------------------------------------------------------------------------------------

def add_link(s: TenantSession, moc_id: UUID, *, plc_change_id: Optional[UUID] = None,
             parameter_id: Optional[UUID] = None, project_id: Optional[UUID] = None,
             library_revision_id: Optional[UUID] = None, note: Optional[str] = None) -> Link:
    """Attach evidence to an approved request. A PLC change or a parameter on an approved request marks it
    implemented. Evidence dated before the approval is kept, marked ``retroactive``."""
    targets = [x for x in (plc_change_id, parameter_id, project_id, library_revision_id) if x is not None]
    if len(targets) != 1:
        raise _bad("target", "link exactly one of a PLC change, a parameter, a project or a line-main revision")
    cur = get_request(s, moc_id)
    if cur.status not in SETTLED:
        raise StoreInvalidTransition("link evidence to an approved change",
                                     details={"status": cur.status, "allowed": list(SETTLED)})
    retro = False
    if plc_change_id is not None:
        r = one_or_none(s, "select c.machine_id, v.imported_at from plc_change c join plc_version v "
                           "on v.id = c.to_version_id where c.id = :id", id=plc_change_id)
        if r is None:
            raise StoreNotFound(f"plc change {plc_change_id} not found",
                                details={"table": "plc_change", "id": str(plc_change_id)})
        if r.machine_id not in cur.machine_ids:
            raise _bad("plc_change_id", "this PLC change is on a machine the request does not cover")
        retro = bool(cur.approved_at and r.imported_at < cur.approved_at)
    elif parameter_id is not None:
        r = one_or_none(s, "select machine_id from process_parameter where id = :id", id=parameter_id)
        if r is None:
            raise StoreNotFound(f"parameter {parameter_id} not found",
                                details={"table": "process_parameter", "id": str(parameter_id)})
        if r.machine_id not in cur.machine_ids:
            raise _bad("parameter_id", "this parameter is on a machine the request does not cover")
    elif library_revision_id is not None:
        r = one_or_none(s, "select i.line_id, v.released_at from library_revision v join library_item i "
                           "on i.id = v.item_id where v.id = :id", id=library_revision_id)
        if r is None:
            raise StoreNotFound(f"revision {library_revision_id} not found",
                                details={"table": "library_revision", "id": str(library_revision_id)})
        if r.line_id != cur.line_id:
            raise _bad("library_revision_id", "this revision belongs to another line")
        retro = bool(cur.approved_at and r.released_at is not None and r.released_at < cur.approved_at)
    clash = one_or_none(s, "select 1 from moc_link where moc_id = :m and (plc_change_id = :a or parameter_id = :b "
                           "or project_id = :c or library_revision_id = :d)",
                        m=moc_id, a=plc_change_id, b=parameter_id, c=project_id, d=library_revision_id)
    if clash is not None:
        raise _bad("target", "this is already linked to the request")
    r = one_or_none(s, f"insert into moc_link (id, tenant_id, moc_id, plc_change_id, parameter_id, project_id, "
                       f"library_revision_id, retroactive, note, created_by) values (:id, :t, :m, :a, :b, :c, :d, "
                       f":re, :n, :u) returning {_LINK_COLS}",
                    id=uuid7(), t=s.tenant_id, m=moc_id, a=plc_change_id, b=parameter_id, c=project_id,
                    d=library_revision_id, re=retro, n=_text(note, "note", 1000, required=False), u=s.user_id)
    if cur.status == "approved" and (plc_change_id is not None or parameter_id is not None):
        execute(s, "update moc_request set status = 'implemented', implemented_at = now(), updated_at = now() "
                   "where id = :id", id=moc_id)
    return _link(r)


# ---- unapproved PLC changes --------------------------------------------------------------------------

@dataclass(frozen=True)
class MocRef:
    id: UUID
    ref: str
    title: str


@dataclass(frozen=True)
class UnapprovedChange:
    change_id: UUID
    machine_id: UUID
    machine_name: str
    from_version_id: UUID
    to_version_id: UUID
    detected_at: datetime
    summary: dict[str, Any]
    candidates: list[MocRef]          # approved, unlinked PLC requests covering this machine
    pending: list[MocRef]             # requests for this machine still in review


def unapproved_plc_changes(s: TenantSession, line_id: UUID, *, since: Optional[datetime] = None,
                           now: Optional[datetime] = None) -> list[UnapprovedChange]:
    """PLC changes on the line's machines (detected in the window, default 90 days) with no approved request
    linked. Flag only: nothing is blocked and nothing touches the PLC."""
    require_visible(s, "line", line_id)
    now = now or datetime.now(timezone.utc)
    start = since if since is not None else now - timedelta(days=UNAPPROVED_DAYS)
    got = rows(s, "select c.id, c.machine_id, m.name as machine_name, c.from_version_id, c.to_version_id, "
                  "v.imported_at as detected_at, c.summary from plc_change c "
                  "join machine m on m.id = c.machine_id join plc_version v on v.id = c.to_version_id "
                  "where m.line_id = :l and v.imported_at >= :a "
                  "and not exists (select 1 from moc_link k join moc_request r on r.id = k.moc_id "
                  "where k.plc_change_id = c.id and r.status in ('approved', 'implemented', 'verified')) "
                  "order by v.imported_at desc, c.id limit :n", l=line_id, a=start, n=MAX_UNAPPROVED)
    out: list[UnapprovedChange] = []
    for r in got:
        cands = rows(s, "select id, ref, title from moc_request where line_id = :l and kind = 'plc' "
                        "and status = 'approved' and :m = any(machine_ids) "
                        "and not exists (select 1 from moc_link k where k.moc_id = moc_request.id "
                        "and k.plc_change_id is not null) order by approved_at, id limit 10", l=line_id, m=r.machine_id)
        pend = rows(s, "select id, ref, title from moc_request where line_id = :l and kind = 'plc' "
                       "and status = 'review' and :m = any(machine_ids) order by submitted_at, id limit 10",
                    l=line_id, m=r.machine_id)
        out.append(UnapprovedChange(
            change_id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, from_version_id=r.from_version_id,
            to_version_id=r.to_version_id, detected_at=r.detected_at, summary=_json(r.summary, {}),
            candidates=[MocRef(x.id, x.ref, x.title) for x in cands],
            pending=[MocRef(x.id, x.ref, x.title) for x in pend]))
    return out


def change_approval(s: TenantSession, change_ids: Sequence[UUID]) -> dict[UUID, MocRef]:
    """For PLC changes: the approved request each is linked to (for the change log's badge)."""
    if not change_ids:
        return {}
    got = rows(s, "select k.plc_change_id, r.id, r.ref, r.title from moc_link k join moc_request r on r.id = k.moc_id "
                  "where k.plc_change_id = any(:ids) and r.status in ('approved', 'implemented', 'verified') "
                  "order by r.approved_at", ids=list(change_ids))
    return {x.plc_change_id: MocRef(x.id, x.ref, x.title) for x in got}


# ---- register ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RegisterRow:
    id: UUID
    ref: str
    kind: str
    title: str
    reason: str
    status: str
    safety: bool
    machine_names: list[str]
    requester_name: str
    submitted_at: Optional[datetime]
    approvers: list[str]
    approved_at: Optional[datetime]
    implemented_at: Optional[datetime]
    verified_at: Optional[datetime]
    rollback_plan: Optional[str]
    max_rpn: Optional[int]
    links: int
    retroactive_links: int


def register(s: TenantSession, line_id: UUID, *, status: Optional[str] = None, start: Optional[datetime] = None,
             end: Optional[datetime] = None) -> list[RegisterRow]:
    """Every request of the line, oldest first (at most 5000), for the audit register."""
    require_visible(s, "line", line_id)
    if status is not None and status not in STATUSES:
        raise _bad("status", "unknown status", allowed=list(STATUSES))
    where, params = ["r.line_id = :l"], {"l": line_id, "n": MAX_REGISTER}
    if status:
        where.append("r.status = :st")
        params["st"] = status
    if start:
        where.append("r.created_at >= :a")
        params["a"] = start
    if end:
        where.append("r.created_at < :b")
        params["b"] = end
    got = rows(s, "select r.id, r.ref, r.kind, r.title, r.reason, r.status, r.safety, r.requester_name, r.submitted_at, "
                  "r.approved_at, r.implemented_at, r.verified_at, r.rollback_plan, "
                  "coalesce((select array_agg(m.name order by m.name) from machine m where m.id = any(r.machine_ids)), "
                  "'{}') as machine_names, "
                  "coalesce((select array_agg(distinct a.approver_name) from moc_approval a "
                  "where a.moc_id = r.id and a.decision = 'approve'), '{}') as approvers, "
                  "(select max(f.rpn) from fmea_row f where f.id = any(r.fmea_row_ids)) as max_rpn, "
                  "(select count(*) from moc_link k where k.moc_id = r.id) as links, "
                  "(select count(*) from moc_link k where k.moc_id = r.id and k.retroactive) as retro "
                  "from moc_request r where " + " and ".join(where) + " order by r.created_at, r.id limit :n", **params)
    return [RegisterRow(id=r.id, ref=r.ref, kind=r.kind, title=r.title, reason=r.reason, status=r.status,
                        safety=r.safety, machine_names=list(r.machine_names), requester_name=r.requester_name,
                        submitted_at=r.submitted_at, approvers=sorted(r.approvers), approved_at=r.approved_at,
                        implemented_at=r.implemented_at, verified_at=r.verified_at, rollback_plan=r.rollback_plan,
                        max_rpn=r.max_rpn, links=int(r.links), retroactive_links=int(r.retro)) for r in got]


# ---- controls engineers ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class EngineerIn:
    user_id: UUID
    display_name: str
    away_from: Optional[date] = None
    away_until: Optional[date] = None


@dataclass(frozen=True)
class Engineer:
    user_id: UUID
    display_name: str
    away_from: Optional[date]
    away_until: Optional[date]


def list_controls_engineers(s: TenantSession) -> list[Engineer]:
    return [Engineer(r.user_id, r.display_name, r.away_from, r.away_until)
            for r in rows(s, "select user_id, display_name, away_from, away_until from moc_controls_engineer "
                             "where tenant_id = :t order by display_name, user_id limit :n",
                          t=s.tenant_id, n=MAX_ENGINEERS)]


def set_controls_engineers(s: TenantSession, items: Sequence[EngineerIn]) -> list[Engineer]:
    """Replace the company's designated controls engineers (owners and admins)."""
    ok = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    if ok is None or not ok.ok:
        raise MocForbidden("Only owners and admins designate controls engineers")
    if len(items) > MAX_ENGINEERS:
        raise _bad("engineers", f"at most {MAX_ENGINEERS} controls engineers")
    seen: set[UUID] = set()
    for i in items:
        uid = UUID(str(i.user_id))
        if uid in seen:
            raise _bad("user_id", "a person is listed once", user_id=str(uid))
        seen.add(uid)
        if one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=uid) is None:
            raise _bad("user_id", "a controls engineer must be a member of this company", user_id=str(uid))
        if i.away_from and i.away_until and i.away_until < i.away_from:
            raise _bad("away_until", "away until is before away from")
    execute(s, "delete from moc_controls_engineer where tenant_id = :t", t=s.tenant_id)
    for i in items:
        execute(s, "insert into moc_controls_engineer (tenant_id, user_id, display_name, away_from, away_until) "
                   "values (:t, :u, :n, :af, :au)", t=s.tenant_id, u=UUID(str(i.user_id)),
                n=_text(i.display_name, "display_name", 120), af=i.away_from, au=i.away_until)
    return list_controls_engineers(s)
