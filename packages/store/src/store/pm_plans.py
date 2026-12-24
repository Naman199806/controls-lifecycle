"""PM plans and PFMEA repository (brief 94): PM tasks, PM recommendations, PFMEA rows, and the failure data the
rules need (incidents, corrective and preventive work orders, process drift) for one machine or line.

This module stores and reads; it never judges. ``rules.reliability`` decides recommendations and
``rules.pfmea`` scores rows and checks approval; the caller passes the results in. Nothing is applied
automatically: recommendations wait for a person, accepted ones are exported as CSV for the CMMS
(read-only toward the CMMS). Line-first: every list is scoped to a line (or a machine of it).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from . import known_names
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

TASK_KINDS = ("inspection", "lubrication", "cleaning", "adjustment", "calibration", "condition_check",
              "replacement", "overhaul", "other")
TASK_SOURCES = ("cmms", "csv", "manual_ai", "person")
TASK_STATUSES = ("active", "suggested", "rejected", "retired")
ACTIONS = ("keep", "extend", "shorten", "add", "remove")
REC_STATUSES = ("proposed", "accepted", "rejected", "superseded")
PFMEA_STATUSES = ("proposed", "draft", "approved")
PFMEA_TRANSITIONS: dict[str, frozenset[str]] = {
    "proposed": frozenset({"draft"}),
    "draft": frozenset({"approved"}),
    "approved": frozenset({"draft"}),
}
MAX_FAILURES = 2000
MAX_MODES = 500
MAX_EXPORT = 1000
MAX_TASKS_PER_IMPORT = 2000


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _dump(v: Any) -> Optional[str]:
    return None if v is None else json.dumps(v, default=str)


def _text(v: Optional[str], name: str, limit: int, *, required: bool = False) -> Optional[str]:
    t = " ".join((v or "").split())
    if required and not t:
        raise _bad(name, f"{name.replace('_', ' ')} is required")
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t or None


def _codes(v: Sequence[str]) -> list[str]:
    out: list[str] = []
    for c in v or ():
        c = (c or "").strip().upper()[:100]
        if c and c not in out:
            out.append(c)
    return out[:50]


# ---- PM tasks -------------------------------------------------------------------------------

@dataclass(frozen=True)
class TaskIn:
    machine_id: UUID
    title: str
    source: str
    kind: str = "other"
    interval_days: Optional[int] = None
    interval_hours: Optional[int] = None
    failure_mode: Optional[str] = None
    fault_codes: Sequence[str] = ()
    external_id: Optional[str] = None
    status: str = "active"
    citation: Optional[dict[str, Any]] = None
    last_done_at: Optional[datetime] = None


@dataclass(frozen=True)
class PmTask:
    id: UUID
    machine_id: UUID
    machine_name: Optional[str]
    line_id: Optional[UUID]
    title: str
    kind: str
    interval_days: Optional[int]
    interval_hours: Optional[int]
    failure_mode: Optional[str]
    fault_codes: list[str]
    source: str
    external_id: Optional[str]
    status: str
    citation: Optional[dict[str, Any]]
    last_done_at: Optional[datetime]
    review_reason: Optional[str]
    reviewed_by: Optional[UUID]
    reviewed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class TaskImport:
    created: list[PmTask] = field(default_factory=list)
    updated: list[PmTask] = field(default_factory=list)


_TCOLS = ("t.id, t.machine_id, m.name as machine_name, t.line_id, t.title, t.kind, t.interval_days, t.interval_hours, "
          "t.failure_mode, t.fault_codes, t.source, t.external_id, t.status, t.citation, t.last_done_at, "
          "t.review_reason, t.reviewed_by, t.reviewed_at, t.created_at, t.updated_at")
_TFROM = "from pm_task t join machine m on m.id = t.machine_id"


def _task(r: Any) -> PmTask:
    return PmTask(id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id, title=r.title,
                  kind=r.kind, interval_days=r.interval_days, interval_hours=r.interval_hours,
                  failure_mode=r.failure_mode, fault_codes=_json(r.fault_codes, []), source=r.source,
                  external_id=r.external_id, status=r.status, citation=_json(r.citation, None),
                  last_done_at=r.last_done_at, review_reason=r.review_reason, reviewed_by=r.reviewed_by,
                  reviewed_at=r.reviewed_at, created_at=r.created_at, updated_at=r.updated_at)


def _check_task(p: TaskIn) -> None:
    if p.kind not in TASK_KINDS:
        raise _bad("kind", f"kind must be one of {list(TASK_KINDS)}", allowed=list(TASK_KINDS))
    if p.source not in TASK_SOURCES:
        raise _bad("source", f"source must be one of {list(TASK_SOURCES)}", allowed=list(TASK_SOURCES))
    if p.status not in ("active", "suggested"):
        raise _bad("status", "a new task is active or suggested")
    if p.interval_days is not None and not 1 <= p.interval_days <= 3650:
        raise _bad("interval_days", "interval must be 1 to 3650 days")
    if p.interval_hours is not None and not 1 <= p.interval_hours <= 200000:
        raise _bad("interval_hours", "interval must be 1 to 200000 operating hours")
    if p.source == "manual_ai" and not p.citation:
        raise _bad("citation", "a task read from a manual must cite its page")


def _machine_line(s: TenantSession, machine_id: UUID) -> Optional[UUID]:
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return r.line_id


def create_task(s: TenantSession, p: TaskIn) -> PmTask:
    _check_task(p)
    line_id = _machine_line(s, p.machine_id)
    tid = uuid7()
    try:
        with s.conn.begin_nested():   # a duplicate must not abort the caller's transaction
            execute(s, "insert into pm_task (id, tenant_id, machine_id, line_id, title, kind, interval_days, interval_hours, "
                       "failure_mode, fault_codes, source, external_id, status, citation, last_done_at, created_by) values "
                       "(:id, :t, :m, :l, :title, :k, :d, :h, :fm, cast(:fc as jsonb), :src, :ext, :st, "
                       "cast(:cit as jsonb), :last, :u)",
                    id=tid, t=s.tenant_id, m=p.machine_id, l=line_id, title=_text(p.title, "title", 300, required=True),
                    k=p.kind, d=p.interval_days, h=p.interval_hours, fm=_text(p.failure_mode, "failure_mode", 300),
                    fc=json.dumps(_codes(p.fault_codes)), src=p.source, ext=_text(p.external_id, "external_id", 200),
                    st=p.status, cit=_dump(p.citation), last=p.last_done_at, u=s.user_id)
    except IntegrityError as e:
        raise _bad("external_id", "a task with this id already exists for the machine") from e
    return get_task(s, tid)


def import_tasks(s: TenantSession, items: Sequence[TaskIn]) -> TaskImport:
    """Create tasks, or update the ones already imported with the same (machine, source, external id)."""
    if len(items) > MAX_TASKS_PER_IMPORT:
        raise _bad("rows", f"at most {MAX_TASKS_PER_IMPORT} tasks per import")
    out = TaskImport()
    for p in items:
        _check_task(p)
        ext = _text(p.external_id, "external_id", 200)
        cur = None
        if ext:
            cur = one_or_none(s, "select id, status from pm_task where machine_id = :m and source = :src and "
                                 "external_id = :ext", m=p.machine_id, src=p.source, ext=ext)
        if cur is None:
            out.created.append(create_task(s, p))
            continue
        execute(s, "update pm_task set title = :title, kind = :k, interval_days = :d, interval_hours = :h, "
                   "failure_mode = coalesce(:fm, failure_mode), fault_codes = case when :has_fc then "
                   "cast(:fc as jsonb) else fault_codes end, last_done_at = coalesce(:last, last_done_at), "
                   "updated_at = now() where id = :id",
                title=_text(p.title, "title", 300, required=True), k=p.kind, d=p.interval_days, h=p.interval_hours,
                fm=_text(p.failure_mode, "failure_mode", 300), has_fc=bool(p.fault_codes),
                fc=json.dumps(_codes(p.fault_codes)), last=p.last_done_at, id=cur.id)
        out.updated.append(get_task(s, cur.id))
    return out


def get_task(s: TenantSession, task_id: UUID) -> PmTask:
    r = one_or_none(s, f"select {_TCOLS} {_TFROM} where t.id = :id", id=task_id)
    if r is None:
        raise StoreNotFound(f"PM task {task_id} not found", details={"table": "pm_task", "id": str(task_id)})
    return _task(r)


def list_tasks(s: TenantSession, *, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
               status: Optional[Sequence[str] | str] = None, cursor: Optional[str] = None,
               limit: Optional[int] = None) -> Page[PmTask]:
    """Tasks of a line or a machine, oldest first, keyset paged."""
    if line_id is None and machine_id is None:
        raise _bad("line_id", "name a line or a machine")
    where, params = [], {}
    if line_id is not None:
        require_visible(s, "line", line_id)
        where.append("line_id = :l")
        params["l"] = line_id
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
        where.append("machine_id = :m")
        params["m"] = machine_id
    if status is not None:
        sts = [status] if isinstance(status, str) else list(status)
        if any(x not in TASK_STATUSES for x in sts):
            raise _bad("status", f"status must be one of {list(TASK_STATUSES)}", allowed=list(TASK_STATUSES))
        where.append("status = any(:sts)")
        params["sts"] = sts
    ids = paged_by_id(s, "pm_task", "select id from pm_task", where, params, cursor, limit, lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _task(r) for r in rows(s, f"select {_TCOLS} {_TFROM} where t.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def update_task(s: TenantSession, task_id: UUID, *, title: Optional[str] = None, kind: Optional[str] = None,
                interval_days: Optional[int] = None, interval_hours: Optional[int] = None,
                failure_mode: Optional[str] = None, fault_codes: Optional[Sequence[str]] = None) -> PmTask:
    """A person edits a task (in this app only; the CMMS is changed by people using the exported CSV)."""
    cur = get_task(s, task_id)
    p = TaskIn(machine_id=cur.machine_id, title=title if title is not None else cur.title, source=cur.source,
               kind=kind or cur.kind, interval_days=interval_days if interval_days is not None else cur.interval_days,
               interval_hours=interval_hours if interval_hours is not None else cur.interval_hours,
               failure_mode=failure_mode if failure_mode is not None else cur.failure_mode,
               fault_codes=fault_codes if fault_codes is not None else cur.fault_codes,
               status="suggested" if cur.status == "suggested" else "active", citation=cur.citation or {"x": 1})
    _check_task(p)
    execute(s, "update pm_task set title = :title, kind = :k, interval_days = :d, interval_hours = :h, "
               "failure_mode = :fm, fault_codes = cast(:fc as jsonb), updated_at = now() where id = :id",
            title=_text(p.title, "title", 300, required=True), k=p.kind, d=p.interval_days, h=p.interval_hours,
            fm=_text(p.failure_mode, "failure_mode", 300), fc=json.dumps(_codes(p.fault_codes)), id=task_id)
    return get_task(s, task_id)


def review_task(s: TenantSession, task_id: UUID, *, accept: bool, reason: Optional[str] = None) -> PmTask:
    """A person accepts (active) or rejects a suggested task (AI from a manual)."""
    cur = get_task(s, task_id)
    if cur.status != "suggested":
        raise StoreInvalidTransition(f"only suggested tasks are reviewed; this one is {cur.status}",
                                     details={"status": cur.status, "allowed": ["suggested"]})
    if not accept and not (reason or "").strip():
        raise _bad("reason", "say why the suggestion is rejected")
    n = execute(s, "update pm_task set status = :st, review_reason = :why, reviewed_by = :u, reviewed_at = now(), "
                   "updated_at = now() where id = :id and status = 'suggested'",
                st="active" if accept else "rejected", why=_text(reason, "reason", 1000), u=s.user_id, id=task_id)
    if n != 1:
        raise StoreInvalidTransition("the task changed meanwhile; reload it", details={"status": cur.status})
    return get_task(s, task_id)


def retire_task(s: TenantSession, task_id: UUID, *, reason: str) -> PmTask:
    cur = get_task(s, task_id)
    if cur.status != "active":
        raise StoreInvalidTransition("only active tasks are retired", details={"status": cur.status})
    execute(s, "update pm_task set status = 'retired', review_reason = :why, reviewed_by = :u, reviewed_at = now(), "
               "updated_at = now() where id = :id", why=_text(reason, "reason", 1000, required=True), u=s.user_id,
            id=task_id)
    return get_task(s, task_id)


# ---- failure data -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Failure:
    source: str                    # incident | work_order
    id: UUID
    at: datetime
    repair_minutes: Optional[float]
    fault_code: Optional[str]
    label: str
    severity: Optional[int]


@dataclass(frozen=True)
class PreventiveWorkOrder:
    id: UUID
    external_id: Optional[str]
    opened_at: datetime
    closed_at: Optional[datetime]
    description: Optional[str]


def _table(s: TenantSession, name: str) -> bool:
    return one_or_none(s, "select to_regclass(:n) is not null as present", n=f"public.{name}").present


def failures(s: TenantSession, machine_id: UUID, *, since: datetime, until: datetime) -> list[Failure]:
    """Failures of a machine: incidents (repair time = started -> resolved) and corrective work orders from the
    CMMS (repair time = downtime minutes). Work orders this app made from an incident are not counted twice."""
    require_visible(s, "machine", machine_id)
    out: list[Failure] = []
    if _table(s, "incident"):
        for r in rows(s, "select id, started_at, resolved_at, fault_code, title, severity from incident "
                         "where machine_id = :m and started_at between :a and :b order by started_at limit :n",
                      m=machine_id, a=since, b=until, n=MAX_FAILURES):
            rep = (r.resolved_at - r.started_at).total_seconds() / 60 if r.resolved_at else None
            out.append(Failure("incident", r.id, r.started_at, rep, r.fault_code, r.title, r.severity))
    for r in rows(s, "select id, opened_at, downtime_minutes, failure_code, description, external_id from work_order "
                     "where machine_id = :m and wo_type = 'corrective' and opened_at between :a and :b "
                     "and coalesce(source_format, '') <> 'incident' order by opened_at limit :n",
                  m=machine_id, a=since, b=until, n=MAX_FAILURES):
        out.append(Failure("work_order", r.id, r.opened_at,
                           float(r.downtime_minutes) if r.downtime_minutes is not None else None, r.failure_code,
                           f"WO {r.external_id}: {r.description or ''}".strip(), None))
    return sorted(out, key=lambda f: f.at)


def preventive_work_orders(s: TenantSession, machine_id: UUID, *, since: Optional[datetime] = None,
                           until: Optional[datetime] = None) -> list[PreventiveWorkOrder]:
    """Preventive work orders the CMMS ran on a machine (synced read-only, brief 81)."""
    require_visible(s, "machine", machine_id)
    got = rows(s, "select id, external_id, opened_at, closed_at, description from work_order where machine_id = :m "
                  "and wo_type = 'preventive' and opened_at is not null "
                  "and (cast(:a as timestamptz) is null or opened_at >= :a) "
                  "and (cast(:b as timestamptz) is null or opened_at <= :b) order by opened_at limit :n",
               m=machine_id, a=since, b=until, n=MAX_FAILURES)
    return [PreventiveWorkOrder(r.id, r.external_id, r.opened_at, r.closed_at, r.description) for r in got]


def drift_events(s: TenantSession, machine_id: UUID, *, since: datetime, until: datetime) -> int:
    """Process drift events (SPC rules, out of spec; brief 77) on a machine in the window."""
    if not _table(s, "process_event"):
        return 0
    return one_or_none(s, "select count(*) as n from process_event where machine_id = :m and start_ts between :a and :b",
                       m=machine_id, a=since, b=until).n


@dataclass(frozen=True)
class LineMachine:
    id: UUID
    name: str


def known_machine(s: TenantSession, name: str, line_id: UUID) -> str | None:
    """The machine id a person said ``name`` means on this line (brief 329)."""
    return known_names.aliases(s).machine(name, str(line_id))


def line_machines(s: TenantSession, line_id: UUID) -> list[LineMachine]:
    require_visible(s, "line", line_id)
    return [LineMachine(r.id, r.name) for r in rows(s, "select id, name from machine where line_id = :l "
                                                       "order by name, id limit 500", l=line_id)]


# ---- recommendations ------------------------------------------------------------------------

@dataclass(frozen=True)
class RecommendationIn:
    machine_id: UUID
    title: str
    action: str
    data_status: str
    rule_id: str
    policy_version: str
    window_start: datetime
    window_end: datetime
    pm_task_id: Optional[UUID] = None
    fault_code: Optional[str] = None
    current_interval_days: Optional[int] = None
    proposed_interval_days: Optional[int] = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PmRecommendation:
    id: UUID
    machine_id: UUID
    machine_name: Optional[str]
    line_id: Optional[UUID]
    pm_task_id: Optional[UUID]
    task_external_id: Optional[str]
    title: str
    fault_code: Optional[str]
    action: str
    current_interval_days: Optional[int]
    proposed_interval_days: Optional[int]
    data_status: str
    rule_id: str
    policy_version: str
    detail: dict[str, Any]
    window_start: datetime
    window_end: datetime
    status: str
    decision_reason: Optional[str]
    decided_by: Optional[UUID]
    decided_at: Optional[datetime]
    exported_at: Optional[datetime]
    created_at: datetime


_RCOLS = ("r.id, r.machine_id, m.name as machine_name, r.line_id, r.pm_task_id, t.external_id as task_external_id, "
          "r.title, r.fault_code, r.action, r.current_interval_days, r.proposed_interval_days, r.data_status, "
          "r.rule_id, r.policy_version, r.detail, r.window_start, r.window_end, r.status, r.decision_reason, "
          "r.decided_by, r.decided_at, r.exported_at, r.created_at")
_RFROM = "from pm_recommendation r join machine m on m.id = r.machine_id left join pm_task t on t.id = r.pm_task_id"


def _rec(r: Any) -> PmRecommendation:
    return PmRecommendation(
        id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, line_id=r.line_id, pm_task_id=r.pm_task_id,
        task_external_id=r.task_external_id, title=r.title, fault_code=r.fault_code, action=r.action,
        current_interval_days=r.current_interval_days, proposed_interval_days=r.proposed_interval_days,
        data_status=r.data_status, rule_id=r.rule_id, policy_version=r.policy_version, detail=_json(r.detail, {}),
        window_start=r.window_start, window_end=r.window_end, status=r.status, decision_reason=r.decision_reason,
        decided_by=r.decided_by, decided_at=r.decided_at, exported_at=r.exported_at, created_at=r.created_at)


def save_analysis(s: TenantSession, machine_id: UUID, recs: Sequence[RecommendationIn]) -> list[PmRecommendation]:
    """Store a fresh analysis of a machine: open (proposed) recommendations of the machine are superseded."""
    line_id = _machine_line(s, machine_id)
    for p in recs:
        if p.machine_id != machine_id:
            raise _bad("machine_id", "every recommendation must be for the analysed machine")
        if p.action not in ACTIONS:
            raise _bad("action", f"action must be one of {list(ACTIONS)}", allowed=list(ACTIONS))
        if p.action == "add" and p.pm_task_id is not None:
            raise _bad("pm_task_id", "an 'add' recommendation has no task yet")
        if p.pm_task_id is not None:
            if get_task(s, p.pm_task_id).machine_id != machine_id:
                raise _bad("pm_task_id", "the task belongs to another machine")
    execute(s, "update pm_recommendation set status = 'superseded' where machine_id = :m and status = 'proposed'",
            m=machine_id)
    ids = []
    for p in recs:
        rid = uuid7()
        execute(s, "insert into pm_recommendation (id, tenant_id, machine_id, line_id, pm_task_id, title, fault_code, "
                   "action, current_interval_days, proposed_interval_days, data_status, rule_id, policy_version, "
                   "detail, window_start, window_end, created_by) values (:id, :t, :m, :l, :task, :title, :fc, :a, "
                   ":cur, :prop, :ds, :rule, :pv, cast(:detail as jsonb), :ws, :we, :u)",
                id=rid, t=s.tenant_id, m=machine_id, l=line_id, task=p.pm_task_id,
                title=_text(p.title, "title", 300, required=True), fc=_text(p.fault_code, "fault_code", 100),
                a=p.action, cur=p.current_interval_days, prop=p.proposed_interval_days, ds=p.data_status,
                rule=p.rule_id, pv=p.policy_version, detail=json.dumps(p.detail, default=str), ws=p.window_start,
                we=p.window_end, u=s.user_id)
        ids.append(rid)
    return [get_recommendation(s, i) for i in ids]


def get_recommendation(s: TenantSession, rec_id: UUID) -> PmRecommendation:
    r = one_or_none(s, f"select {_RCOLS} {_RFROM} where r.id = :id", id=rec_id)
    if r is None:
        raise StoreNotFound(f"PM recommendation {rec_id} not found",
                            details={"table": "pm_recommendation", "id": str(rec_id)})
    return _rec(r)


def list_recommendations(s: TenantSession, *, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
                         status: Optional[Sequence[str] | str] = None, cursor: Optional[str] = None,
                         limit: Optional[int] = None) -> Page[PmRecommendation]:
    if line_id is None and machine_id is None:
        raise _bad("line_id", "name a line or a machine")
    where, params = [], {}
    if line_id is not None:
        require_visible(s, "line", line_id)
        where.append("line_id = :l")
        params["l"] = line_id
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
        where.append("machine_id = :m")
        params["m"] = machine_id
    if status is not None:
        sts = [status] if isinstance(status, str) else list(status)
        if any(x not in REC_STATUSES for x in sts):
            raise _bad("status", f"status must be one of {list(REC_STATUSES)}", allowed=list(REC_STATUSES))
        where.append("status = any(:sts)")
        params["sts"] = sts
    ids = paged_by_id(s, "pm_recommendation", "select id from pm_recommendation", where, params, cursor, limit,
                      lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _rec(r) for r in rows(s, f"select {_RCOLS} {_RFROM} where r.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def decide(s: TenantSession, rec_id: UUID, *, accept: bool, reason: Optional[str] = None) -> PmRecommendation:
    """A person accepts or rejects a proposed recommendation. Accepting changes nothing in the CMMS or the task:
    the accepted change goes out in the CMMS export, and people apply it there."""
    cur = get_recommendation(s, rec_id)
    if cur.status != "proposed":
        raise StoreInvalidTransition(f"this recommendation is {cur.status}; only proposed ones are decided",
                                     details={"status": cur.status, "allowed": ["proposed"]})
    if not accept and not (reason or "").strip():
        raise _bad("reason", "say why the recommendation is rejected")
    n = execute(s, "update pm_recommendation set status = :st, decision_reason = :why, decided_by = :u, "
                   "decided_at = now() where id = :id and status = 'proposed'",
                st="accepted" if accept else "rejected", why=_text(reason, "reason", 1000), u=s.user_id, id=rec_id)
    if n != 1:
        raise StoreInvalidTransition("the recommendation changed meanwhile; reload it", details={"status": cur.status})
    return get_recommendation(s, rec_id)


def export_accepted(s: TenantSession, line_id: UUID, *, include_exported: bool = False,
                    mark: bool = True) -> list[PmRecommendation]:
    """Accepted recommendations of a line for the CMMS export (oldest first); marks them exported."""
    require_visible(s, "line", line_id)
    got = [_rec(r) for r in rows(
        s, f"select {_RCOLS} {_RFROM} where r.line_id = :l and r.status = 'accepted' and "
           f"(cast(:all as boolean) or r.exported_at is null) order by r.id limit :n",
        l=line_id, all=include_exported, n=MAX_EXPORT)]
    if mark and got:
        execute(s, "update pm_recommendation set exported_at = now() where id = any(:ids) and exported_at is null",
                ids=[r.id for r in got])
    return got


# ---- PFMEA ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Scores:
    severity: Optional[int]
    occurrence: Optional[int]
    detection: Optional[int]
    rpn: Optional[int]
    action_priority: Optional[str]


@dataclass(frozen=True)
class PfmeaIn:
    line_id: UUID
    content: dict[str, Any]
    scores: Scores
    origin: str = "person"
    machine_id: Optional[UUID] = None
    fault_code: Optional[str] = None
    basis: Optional[dict[str, Any]] = None
    incident_id: Optional[UUID] = None
    problem_report_id: Optional[UUID] = None
    incident_ids: Sequence[str] = ()


@dataclass(frozen=True)
class PfmeaItem:
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: Optional[str]
    content: dict[str, Any]
    basis: Optional[dict[str, Any]]
    severity: Optional[int]
    occurrence: Optional[int]
    detection: Optional[int]
    rpn: Optional[int]
    action_priority: Optional[str]
    incident_id: Optional[UUID]
    problem_report_id: Optional[UUID]
    report_incident_id: Optional[UUID]       # the incident the problem report belongs to (for its link)
    incident_ids: list[str]
    origin: str
    status: str
    version: int
    approved_by: Optional[UUID]
    approved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


_PCOLS = ("p.id, p.line_id, p.machine_id, m.name as machine_name, p.fault_code, p.content, p.basis, p.severity, "
          "p.occurrence, p.detection, p.rpn, p.action_priority, p.incident_id, p.problem_report_id, "
          "pr.incident_id as report_incident_id, p.incident_ids, p.origin, p.status, p.version, p.approved_by, "
          "p.approved_at, p.created_at, p.updated_at")
_PFROM = ("from pfmea_item p left join machine m on m.id = p.machine_id "
          "left join problem_report pr on pr.id = p.problem_report_id")


def _item(r: Any) -> PfmeaItem:
    return PfmeaItem(
        id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine_name=r.machine_name, fault_code=r.fault_code,
        content=_json(r.content, {}), basis=_json(r.basis, None), severity=r.severity, occurrence=r.occurrence,
        detection=r.detection, rpn=r.rpn, action_priority=r.action_priority, incident_id=r.incident_id,
        problem_report_id=r.problem_report_id, report_incident_id=r.report_incident_id,
        incident_ids=_json(r.incident_ids, []), origin=r.origin,
        status=r.status, version=r.version, approved_by=r.approved_by, approved_at=r.approved_at,
        created_at=r.created_at, updated_at=r.updated_at)


def _check_scores(sc: Scores) -> None:
    for name in ("severity", "occurrence", "detection"):
        v = getattr(sc, name)
        if v is not None and not 1 <= v <= 10:
            raise _bad(name, f"{name} must be 1 to 10")
    if sc.action_priority is not None and sc.action_priority not in ("H", "M", "L"):
        raise _bad("action_priority", "action priority is H, M or L")


def create_item(s: TenantSession, p: PfmeaIn) -> PfmeaItem:
    """A PFMEA row: 'data' rows are proposed from incidents and approved reports; a person's row starts as a draft."""
    if p.origin not in ("data", "person"):
        raise _bad("origin", "origin is data or person")
    _check_scores(p.scores)
    require_visible(s, "line", p.line_id)
    if p.machine_id is not None:
        require_visible(s, "machine", p.machine_id)
    if p.incident_id is not None:
        require_visible(s, "incident", p.incident_id)
    if p.problem_report_id is not None:
        require_visible(s, "problem_report", p.problem_report_id)
    pid = uuid7()
    sc = p.scores
    try:
        with s.conn.begin_nested():   # a duplicate must not abort the caller's transaction
                execute(s, "insert into pfmea_item (id, tenant_id, line_id, machine_id, fault_code, content, basis, severity, "
                       "occurrence, detection, rpn, action_priority, incident_id, problem_report_id, incident_ids, origin, "
                       "status, created_by) values (:id, :t, :l, :m, :fc, cast(:c as jsonb), cast(:b as jsonb), :s, :o, "
                       ":d, :rpn, :ap, :inc, :rep, cast(:incs as jsonb), :origin, :st, :u)",
                    id=pid, t=s.tenant_id, l=p.line_id, m=p.machine_id, fc=_text(p.fault_code, "fault_code", 100),
                    c=json.dumps(p.content, default=str), b=_dump(p.basis), s=sc.severity, o=sc.occurrence,
                    d=sc.detection, rpn=sc.rpn, ap=sc.action_priority, inc=p.incident_id, rep=p.problem_report_id,
                    incs=json.dumps([str(x) for x in p.incident_ids][:200]), origin=p.origin,
                    st="proposed" if p.origin == "data" else "draft", u=s.user_id)
    except IntegrityError as e:
        raise _bad("fault_code", "this failure mode already has an open PFMEA row") from e
    return get_item(s, pid)


def get_item(s: TenantSession, item_id: UUID) -> PfmeaItem:
    r = one_or_none(s, f"select {_PCOLS} {_PFROM} where p.id = :id", id=item_id)
    if r is None:
        raise StoreNotFound(f"PFMEA row {item_id} not found", details={"table": "pfmea_item", "id": str(item_id)})
    return _item(r)


def find_data_item(s: TenantSession, line_id: UUID, machine_id: Optional[UUID],
                   fault_code: Optional[str]) -> Optional[PfmeaItem]:
    """The newest row proposed from data for this failure mode (any status)."""
    r = one_or_none(s, f"select {_PCOLS} {_PFROM} where p.line_id = :l and p.origin = 'data' and "
                       f"p.machine_id is not distinct from cast(:m as uuid) and "
                       f"lower(p.fault_code) is not distinct from lower(cast(:fc as text)) order by p.id desc limit 1",
                    l=line_id, m=machine_id, fc=fault_code)
    return _item(r) if r else None


def list_items(s: TenantSession, line_id: UUID, *, status: Optional[str] = None, cursor: Optional[str] = None,
               limit: Optional[int] = None) -> Page[PfmeaItem]:
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id}
    if status is not None:
        if status not in PFMEA_STATUSES:
            raise _bad("status", f"status must be one of {list(PFMEA_STATUSES)}", allowed=list(PFMEA_STATUSES))
        where.append("status = :st")
        params["st"] = status
    ids = paged_by_id(s, "pfmea_item", "select id from pfmea_item", where, params, cursor, limit, lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _item(r) for r in rows(s, f"select {_PCOLS} {_PFROM} where p.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def update_item(s: TenantSession, item_id: UUID, *, content: dict[str, Any], scores: Scores) -> PfmeaItem:
    """An engineer edits a row. A proposed row becomes a draft; an approved row reopens as the next version."""
    _check_scores(scores)
    cur = get_item(s, item_id)
    version = cur.version + 1 if cur.status == "approved" else cur.version
    n = execute(s, "update pfmea_item set content = cast(:c as jsonb), severity = :s, occurrence = :o, detection = :d, "
                   "rpn = :rpn, action_priority = :ap, status = 'draft', version = :v, approved_by = null, "
                   "approved_at = null, updated_at = now() where id = :id and status = :st",
                c=json.dumps(content, default=str), s=scores.severity, o=scores.occurrence, d=scores.detection,
                rpn=scores.rpn, ap=scores.action_priority, v=version, id=item_id, st=cur.status)
    if n != 1:
        raise StoreInvalidTransition("the row changed meanwhile; reload it", details={"status": cur.status})
    return get_item(s, item_id)


def set_item_status(s: TenantSession, item_id: UUID, to_status: str) -> PfmeaItem:
    """proposed -> draft (taken on), draft -> approved (approver recorded), approved -> draft (next version).
    The caller runs rules.pfmea.check_row before approving."""
    if to_status not in PFMEA_STATUSES:
        raise _bad("status", f"status must be one of {list(PFMEA_STATUSES)}", allowed=list(PFMEA_STATUSES))
    cur = get_item(s, item_id)
    if to_status not in PFMEA_TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move a PFMEA row {cur.status} to {to_status}",
                                     details={"from": cur.status, "to": to_status,
                                              "allowed": sorted(PFMEA_TRANSITIONS[cur.status])})
    if to_status == "approved":
        sql = ("update pfmea_item set status = 'approved', approved_by = :u, approved_at = now(), updated_at = now() "
               "where id = :id and status = :f")
    elif cur.status == "approved":
        sql = ("update pfmea_item set status = 'draft', version = version + 1, approved_by = null, approved_at = null, "
               "updated_at = now() where id = :id and status = :f")
    else:
        sql = "update pfmea_item set status = 'draft', updated_at = now() where id = :id and status = :f"
    if execute(s, sql, u=s.user_id, id=item_id, f=cur.status) != 1:
        raise StoreInvalidTransition("the row changed meanwhile; reload it", details={"from": cur.status})
    return get_item(s, item_id)


def refresh_basis(s: TenantSession, item_id: UUID, basis: dict[str, Any], *, incident_ids: Sequence[str] = (),
                  incident_id: Optional[UUID] = None) -> PfmeaItem:
    """New data for an existing row: the basis (what the data says) changes, the engineer's ratings do not."""
    get_item(s, item_id)
    execute(s, "update pfmea_item set basis = cast(:b as jsonb), incident_ids = case when :has then "
               "cast(:incs as jsonb) else incident_ids end, incident_id = coalesce(:inc, incident_id), "
               "updated_at = now() where id = :id",
            b=json.dumps(basis, default=str), has=bool(incident_ids),
            incs=json.dumps([str(x) for x in incident_ids][:200]), inc=incident_id, id=item_id)
    return get_item(s, item_id)


def discard_item(s: TenantSession, item_id: UUID) -> None:
    """Drop a proposed row nobody took on (drafts and approved rows are kept)."""
    cur = get_item(s, item_id)
    if cur.status != "proposed":
        raise StoreInvalidTransition("only proposed rows are discarded", details={"status": cur.status})
    execute(s, "delete from pfmea_item where id = :id and status = 'proposed'", id=item_id)


@dataclass(frozen=True)
class FailureMode:
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    fault_code: str
    title: str
    failures: int
    worst_severity: Optional[int]
    incident_ids: list[UUID]
    latest_incident_id: UUID
    first_at: datetime
    last_at: datetime


@dataclass(frozen=True)
class ApprovedCause:
    report_id: UUID
    incident_id: UUID
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    root_cause: str
    root_cause_category: Optional[str]
    permanent_fixes: list[str]
    approved_at: datetime


def failure_modes(s: TenantSession, line_id: UUID, *, since: datetime, until: datetime) -> list[FailureMode]:
    """Incidents of a line grouped by machine and fault code (the failure modes seen), most frequent first."""
    require_visible(s, "line", line_id)
    if not _table(s, "incident"):
        return []
    got = rows(s, "select i.machine_id, max(m.name) as machine_name, upper(i.fault_code) as code, "
                  "(array_agg(i.title order by i.started_at desc))[1] as title, count(*) as n, "
                  "min(i.severity) as worst, array_agg(i.id order by i.started_at desc) as ids, "
                  "min(i.started_at) as first_at, max(i.started_at) as last_at "
                  "from incident i left join machine m on m.id = i.machine_id "
                  "where i.line_id = :l and i.fault_code is not null and i.started_at between :a and :b "
                  "group by i.machine_id, upper(i.fault_code) order by n desc, code limit :n",
               l=line_id, a=since, b=until, n=MAX_MODES)
    return [FailureMode(machine_id=r.machine_id, machine_name=r.machine_name, fault_code=r.code, title=r.title,
                        failures=r.n, worst_severity=r.worst, incident_ids=list(r.ids)[:200],
                        latest_incident_id=r.ids[0], first_at=r.first_at, last_at=r.last_at) for r in got]


def approved_causes(s: TenantSession, line_id: UUID) -> list[ApprovedCause]:
    """Approved 3D / 8D root causes on a line (brief 89), newest first."""
    require_visible(s, "line", line_id)
    if not _table(s, "problem_report"):
        return []
    got = rows(s, "select id, incident_id, machine_id, fault_code, root_cause, root_cause_category, permanent_fixes, "
                  "approved_at from problem_report where line_id = :l and status = 'approved' and root_cause is not null "
                  "order by approved_at desc limit :n", l=line_id, n=MAX_MODES)
    return [ApprovedCause(report_id=r.id, incident_id=r.incident_id, machine_id=r.machine_id, fault_code=r.fault_code,
                          root_cause=r.root_cause, root_cause_category=r.root_cause_category,
                          permanent_fixes=_json(r.permanent_fixes, []), approved_at=r.approved_at) for r in got]


__all__ = [
    "ACTIONS", "PFMEA_STATUSES", "PFMEA_TRANSITIONS", "REC_STATUSES", "TASK_KINDS", "TASK_SOURCES", "TASK_STATUSES",
    "ApprovedCause", "Failure", "FailureMode", "LineMachine", "PfmeaIn", "PfmeaItem", "PmRecommendation", "PmTask",
    "PreventiveWorkOrder", "RecommendationIn", "Scores", "TaskImport", "TaskIn", "approved_causes", "create_item",
    "create_task", "decide", "discard_item", "drift_events", "export_accepted", "failure_modes", "failures",
    "find_data_item", "get_item", "get_recommendation", "get_task", "import_tasks", "line_machines", "list_items",
    "list_recommendations", "list_tasks", "preventive_work_orders", "refresh_basis", "retire_task", "review_task",
    "save_analysis", "set_item_status", "update_item", "update_task",
]
