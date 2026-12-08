"""Problem-solving report repository (brief 89): 3D / 8D reports for an incident, review, approval, versions.

Content (disciplines, root cause work) is JSON shaped by ``rules.problem_solving``; this module stores it and
never judges it: the caller runs ``check_report`` before review and ``confirmed_knowledge`` before approval.
Status moves draft -> in_review -> approved, in_review -> draft (sent back) and approved -> draft (reopened,
version + 1). Every change is kept in ``problem_report_revision`` with a snapshot; the approved snapshot of
each version stays retrievable. Approved reports are the "confirmed knowledge" that troubleshooting and the
line assistant rank first (retrieval of what people confirmed; no model is trained on it).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("3d", "8d")
STATUSES = ("draft", "in_review", "approved")
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"in_review"}),
    "in_review": frozenset({"draft", "approved"}),
    "approved": frozenset({"draft"}),
}
CATEGORIES = ("man", "machine", "method", "material", "measurement", "environment")
MAX_HISTORY = 200
MAX_KNOWLEDGE = 20
MAX_OCCURRENCES = 200


@dataclass(frozen=True)
class ReportIn:
    incident_id: UUID
    kind: str
    title: str
    machine_id: Optional[UUID] = None
    line_id: Optional[UUID] = None
    fault_code: Optional[str] = None
    started_at: Optional[datetime] = None
    disciplines: dict[str, Any] = field(default_factory=dict)
    rca: dict[str, Any] = field(default_factory=dict)
    draft_meta: dict[str, Any] = field(default_factory=dict)
    recurrence: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class ProblemReport:
    id: UUID
    incident_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    line_id: Optional[UUID]
    fault_code: Optional[str]
    started_at: Optional[datetime]
    kind: str
    status: str
    title: str
    disciplines: dict[str, Any]
    rca: dict[str, Any]
    draft_meta: dict[str, Any]
    recurrence: Optional[dict[str, Any]]
    root_cause: Optional[str]
    root_cause_category: Optional[str]
    permanent_fixes: list[str]
    version: int
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Revision:
    id: UUID
    version: int
    from_status: Optional[str]
    to_status: str
    reason: Optional[str]
    snapshot: Optional[dict[str, Any]]
    changed_by: Optional[UUID]
    changed_at: datetime


@dataclass(frozen=True)
class ConfirmedCause:
    """An approved report's root cause, ranked for one machine / fault code."""
    report_id: UUID
    incident_id: UUID
    kind: str
    title: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    root_cause: str
    root_cause_category: Optional[str]
    permanent_fixes: list[str]
    version: int
    approved_at: datetime
    match: str       # machine_and_fault_code | model_and_fault_code | machine | fault_code


@dataclass(frozen=True)
class Occurrence:
    report_id: UUID
    incident_id: UUID
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    root_cause_category: Optional[str]
    started_at: datetime
    title: str


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _code(v: Optional[str]) -> Optional[str]:
    v = (v or "").strip()
    return v[:100] or None


_COLS = ("r.id, r.incident_id, r.machine_id, m.name as machine_name, r.line_id, r.fault_code, r.started_at, r.kind, "
         "r.status, r.title, r.disciplines, r.rca, r.draft_meta, r.recurrence, r.root_cause, r.root_cause_category, "
         "r.permanent_fixes, r.version, r.approved_by, r.approved_at, r.created_by, r.created_at, r.updated_at")
_FROM = "from problem_report r left join machine m on m.id = r.machine_id"


def _map(r: Any) -> ProblemReport:
    return ProblemReport(
        id=r.id, incident_id=r.incident_id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id,
        fault_code=r.fault_code, started_at=r.started_at, kind=r.kind, status=r.status, title=r.title,
        disciplines=_json(r.disciplines, {}), rca=_json(r.rca, {}), draft_meta=_json(r.draft_meta, {}),
        recurrence=_json(r.recurrence, None), root_cause=r.root_cause, root_cause_category=r.root_cause_category,
        permanent_fixes=_json(r.permanent_fixes, []), version=r.version, approved_by=r.approved_by,
        approved_at=r.approved_at, created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _title(v: Optional[str]) -> str:
    t = (v or "").strip()
    if not t or len(t) > 300:
        raise _bad("title", "title must be 1 to 300 characters")
    return t


def _incident_table(s: TenantSession) -> bool:
    return one_or_none(s, "select to_regclass('public.incident') is not null as present").present


def _snapshot(r: ProblemReport) -> dict[str, Any]:
    return {"kind": r.kind, "title": r.title, "disciplines": r.disciplines, "rca": r.rca}


def _record(s: TenantSession, r: ProblemReport, from_status: Optional[str], to_status: str,
            reason: Optional[str], version: int) -> None:
    execute(s, "insert into problem_report_revision (id, tenant_id, report_id, version, from_status, to_status, reason, "
               "snapshot, changed_by) values (:id, :t, :r, :v, :f, :to, :why, cast(:snap as jsonb), :u)",
            id=uuid7(), t=s.tenant_id, r=r.id, v=version, f=from_status, to=to_status,
            why=(reason or None) and reason[:1000], snap=json.dumps(_snapshot(r), default=str), u=s.user_id)


# ---- write ---------------------------------------------------------------------------------

def create(s: TenantSession, p: ReportIn) -> ProblemReport:
    """Open a draft report for an incident (one per kind). Machine and line must be visible to the tenant."""
    if p.kind not in KINDS:
        raise _bad("kind", "kind must be 3d or 8d", allowed=list(KINDS))
    title = _title(p.title)
    if _incident_table(s):
        require_visible(s, "incident", p.incident_id)
    if p.machine_id is not None:
        require_visible(s, "machine", p.machine_id)
    if p.line_id is not None:
        require_visible(s, "line", p.line_id)
    if one_or_none(s, "select 1 as x from problem_report where incident_id = :i and kind = :k",
                   i=p.incident_id, k=p.kind) is not None:
        raise _bad("kind", f"this incident already has a {p.kind.upper()}", incident_id=str(p.incident_id))
    rid = uuid7()
    try:
        execute(s, "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, fault_code, started_at, "
                   "kind, title, disciplines, rca, draft_meta, recurrence, created_by) values (:id, :t, :i, :m, :l, :c, "
                   ":st, :k, :title, cast(:d as jsonb), cast(:rca as jsonb), cast(:meta as jsonb), "
                   "cast(:rec as jsonb), :u)",
                id=rid, t=s.tenant_id, i=p.incident_id, m=p.machine_id, l=p.line_id, c=_code(p.fault_code),
                st=p.started_at, k=p.kind, title=title, d=json.dumps(p.disciplines, default=str),
                rca=json.dumps(p.rca, default=str), meta=json.dumps(p.draft_meta, default=str),
                rec=None if p.recurrence is None else json.dumps(p.recurrence, default=str), u=s.user_id)
    except IntegrityError as e:   # a concurrent create of the same kind
        raise _bad("kind", f"this incident already has a {p.kind.upper()}") from e
    r = get(s, rid)
    _record(s, r, None, "draft", None, 1)
    return r


def update_content(s: TenantSession, report_id: UUID, *, disciplines: dict[str, Any], rca: dict[str, Any],
                   title: Optional[str] = None) -> ProblemReport:
    """Replace the content of a draft (in review and approved reports are frozen: send back or reopen first)."""
    cur = get(s, report_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"a report {cur.status.replace('_', ' ')} cannot be edited; reopen it as a draft",
                                     details={"status": cur.status, "allowed": ["draft"]})
    n = execute(s, "update problem_report set disciplines = cast(:d as jsonb), rca = cast(:rca as jsonb), "
                   "title = :title, updated_at = now() where id = :id and status = 'draft'",
                d=json.dumps(disciplines, default=str), rca=json.dumps(rca, default=str),
                title=_title(title) if title is not None else cur.title, id=report_id)
    if n != 1:
        raise StoreInvalidTransition("the report changed meanwhile; reload it", details={"status": cur.status})
    return get(s, report_id)


def update_draft_meta(s: TenantSession, report_id: UUID, draft_meta: dict[str, Any]) -> ProblemReport:
    get(s, report_id)
    execute(s, "update problem_report set draft_meta = cast(:m as jsonb), updated_at = now() where id = :id",
            m=json.dumps(draft_meta, default=str), id=report_id)
    return get(s, report_id)


def set_recurrence(s: TenantSession, report_id: UUID, recurrence: Optional[dict[str, Any]]) -> ProblemReport:
    get(s, report_id)
    execute(s, "update problem_report set recurrence = cast(:r as jsonb) where id = :id",
            r=None if recurrence is None else json.dumps(recurrence, default=str), id=report_id)
    return get(s, report_id)


def set_status(s: TenantSession, report_id: UUID, to_status: str, *, reason: Optional[str] = None,
               knowledge: Optional[dict[str, Any]] = None) -> ProblemReport:
    """Move along draft -> in_review -> approved (approver recorded, version kept); approved -> draft reopens
    as the next version. ``knowledge`` (root_cause, root_cause_category, permanent_fixes) is copied on approval."""
    if to_status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
    cur = get(s, report_id)
    if to_status not in TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move a report {cur.status.replace('_', ' ')} to "
                                     f"{to_status.replace('_', ' ')}",
                                     details={"from": cur.status, "to": to_status,
                                              "allowed": sorted(TRANSITIONS[cur.status])})
    version = cur.version
    if to_status == "approved":
        k = knowledge or {}
        cat = k.get("root_cause_category")
        if cat is not None and cat not in CATEGORIES:
            raise _bad("root_cause_category", "root cause category must be one of the 6M", allowed=list(CATEGORIES))
        n = execute(s, "update problem_report set status = 'approved', approved_by = :u, approved_at = now(), "
                       "root_cause = :rc, root_cause_category = :cat, permanent_fixes = cast(:fx as jsonb), "
                       "updated_at = now() where id = :id and status = :f",
                    u=s.user_id, rc=(k.get("root_cause") or None) and str(k["root_cause"])[:1000], cat=cat,
                    fx=json.dumps([str(x)[:300] for x in (k.get("permanent_fixes") or [])][:50]), id=report_id,
                    f=cur.status)
    elif cur.status == "approved":            # reopen: the approved version stays in the revisions
        version = cur.version + 1
        n = execute(s, "update problem_report set status = 'draft', version = :v, approved_by = null, "
                       "approved_at = null, updated_at = now() where id = :id and status = 'approved'",
                    v=version, id=report_id)
    else:
        n = execute(s, "update problem_report set status = :to, updated_at = now() where id = :id and status = :f",
                    to=to_status, id=report_id, f=cur.status)
    if n != 1:     # changed by someone else between the read and the write
        raise StoreInvalidTransition("the report changed meanwhile; reload it", details={"from": cur.status})
    new = get(s, report_id)
    _record(s, new, cur.status, to_status, reason, version)
    return new


# ---- read ----------------------------------------------------------------------------------

def get(s: TenantSession, report_id: UUID) -> ProblemReport:
    r = one_or_none(s, f"select {_COLS} {_FROM} where r.id = :id", id=report_id)
    if r is None:
        raise StoreNotFound(f"problem report {report_id} not found",
                            details={"table": "problem_report", "id": str(report_id)})
    return _map(r)


def list_for_incident(s: TenantSession, incident_id: UUID) -> list[ProblemReport]:
    return [_map(r) for r in rows(s, f"select {_COLS} {_FROM} where r.incident_id = :i order by r.id limit 10",
                                  i=incident_id)]


def list_for_line(s: TenantSession, line_id: UUID, *, status: Optional[str] = None, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[ProblemReport]:
    """Reports of a line, oldest first (UUIDv7 ids sort by creation), keyset paged."""
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id}
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        where.append("status = :st")
        params["st"] = status
    ids = paged_by_id(s, "problem_report", "select id from problem_report", where, params, cursor, limit,
                      lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _map(r) for r in rows(s, f"select {_COLS} {_FROM} where r.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def history(s: TenantSession, report_id: UUID) -> list[Revision]:
    get(s, report_id)
    got = rows(s, "select id, version, from_status, to_status, reason, snapshot, changed_by, changed_at "
                  "from problem_report_revision where report_id = :r order by id limit :n", r=report_id, n=MAX_HISTORY)
    return [Revision(id=r.id, version=r.version, from_status=r.from_status, to_status=r.to_status, reason=r.reason,
                     snapshot=_json(r.snapshot, None), changed_by=r.changed_by, changed_at=r.changed_at) for r in got]


def approved_version(s: TenantSession, report_id: UUID, version: int) -> Revision:
    """The snapshot approved as ``version`` (kept after a reopen)."""
    for r in history(s, report_id):
        if r.to_status == "approved" and r.version == version:
            return r
    raise StoreNotFound(f"problem report {report_id} has no approved version {version}",
                        details={"table": "problem_report_revision", "id": str(report_id), "version": version})


def confirmed_knowledge(s: TenantSession, *, machine_id: Optional[UUID] = None, fault_code: Optional[str] = None,
                        limit: int = 10) -> list[ConfirmedCause]:
    """Approved root causes for a machine and / or fault code, best match first: same machine and code, same
    model (OEM + model) and code, same machine any code. Without a machine: any machine with the code (fault
    codes are model-specific, so other machines' codes are not mixed in when a machine is given). Newest first."""
    code = (_code(fault_code) or "").casefold() or None
    if machine_id is None and code is None:
        return []
    n = max(1, min(limit, MAX_KNOWLEDGE))
    ref = None
    if machine_id is not None:
        ref = one_or_none(s, "select id, oem, model from machine where id = :id", id=machine_id)
        if ref is None:
            raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    same_model = bool(ref is not None and ref.oem and ref.model)
    mid, cd = "cast(:mid as uuid)", "cast(:code as text)"
    rank = (f"case when r.machine_id = {mid} and lower(r.fault_code) = {cd} then 0 "
            f"when cast(:same_model as boolean) and m.oem = cast(:oem as text) and m.model = cast(:model as text) "
            f"and lower(r.fault_code) = {cd} then 1 when r.machine_id = {mid} then 2 "
            f"when lower(r.fault_code) = {cd} then 3 else 9 end")
    got = rows(s, f"select * from (select r.id, r.incident_id, r.kind, r.title, r.machine_id, m.name as machine_name, "
                  f"r.fault_code, r.root_cause, r.root_cause_category, r.permanent_fixes, r.version, r.approved_at, "
                  f"{rank} as rank from problem_report r left join machine m on m.id = r.machine_id "
                  f"where r.status = 'approved' and r.root_cause is not null) x where rank < 9 "
                  f"and ({mid} is null or rank <> 3) order by rank, approved_at desc, id limit :n",
               mid=machine_id, code=code, same_model=same_model, oem=getattr(ref, "oem", None),
               model=getattr(ref, "model", None), n=n)
    names = {0: "machine_and_fault_code", 1: "model_and_fault_code", 2: "machine", 3: "fault_code"}
    return [ConfirmedCause(report_id=r.id, incident_id=r.incident_id, kind=r.kind, title=r.title,
                           machine_id=r.machine_id, machine_name=r.machine_name, fault_code=r.fault_code,
                           root_cause=r.root_cause, root_cause_category=r.root_cause_category,
                           permanent_fixes=_json(r.permanent_fixes, []), version=r.version, approved_at=r.approved_at,
                           match=names[r.rank]) for r in got]


def occurrences(s: TenantSession, machine_id: UUID, *, since: datetime) -> list[Occurrence]:
    """Reported incidents on a machine since ``since`` (for the recurrence rule), newest first."""
    got = rows(s, "select id, incident_id, machine_id, fault_code, root_cause_category, started_at, title "
                  "from problem_report where machine_id = :m and started_at >= :since order by started_at desc "
                  "limit :n", m=machine_id, since=since, n=MAX_OCCURRENCES)
    return [Occurrence(report_id=r.id, incident_id=r.incident_id, machine_id=r.machine_id, fault_code=r.fault_code,
                       root_cause_category=r.root_cause_category, started_at=r.started_at, title=r.title) for r in got]


__all__ = ["CATEGORIES", "KINDS", "STATUSES", "TRANSITIONS", "ConfirmedCause", "Occurrence", "ProblemReport",
           "ReportIn", "Revision", "approved_version", "confirmed_knowledge", "create", "get", "history",
           "list_for_incident", "list_for_line", "occurrences", "set_recurrence", "set_status", "update_content",
           "update_draft_meta"]
