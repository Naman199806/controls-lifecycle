"""Improvement proposal repository (brief 78): options to attack a line's top losses, with payback.

Each proposal keeps the payback inputs a person can edit, the result ``rules.payback`` computed from them
and the calculator version (the caller computes; this module never does money). Status moves
draft -> accepted | rejected, accepted -> done | rejected | draft, rejected -> draft, and every change is
kept in ``improvement_proposal_status``. An accepted proposal can become a work order in this app's own
``work_order`` table (source_format 'proposal'); nothing is written to the plant's CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("draft", "accepted", "rejected", "done")
HORIZONS = ("short", "long")
CATEGORIES = {"fix": "short", "spare": "short", "pm_change": "short", "poka_yoke": "short",
              "retrofit": "long", "automation": "long", "redesign": "long"}
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"accepted", "rejected"}),
    "accepted": frozenset({"done", "rejected", "draft"}),
    "rejected": frozenset({"draft"}),
    "done": frozenset(),
}
EDITABLE = frozenset({"draft", "accepted"})
WORK_ORDER_FORMAT = "proposal"
MAX_RISKS = 10
MAX_SOURCES = 40
MAX_HISTORY = 200
MAX_TOP = 20


@dataclass(frozen=True)
class ProposalIn:
    line_id: UUID
    machine_id: Optional[UUID]
    loss_key: str
    loss_label: str
    loss_minutes: float
    loss_events: int
    loss_window_days: float
    horizon: str
    category: str
    title: str
    what: str
    why: str
    inputs: dict[str, Any]
    result: dict[str, Any]
    calculator_version: str
    risks: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    origin: str = "ai"
    model: Optional[str] = None


@dataclass(frozen=True)
class Proposal:
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    loss_key: str
    loss_label: str
    loss_minutes: float
    loss_events: int
    loss_window_days: float
    horizon: str
    category: str
    title: str
    what: str
    why: str
    risks: list[str]
    sources: list[dict[str, Any]]
    status: str
    origin: str
    model: Optional[str]
    inputs: dict[str, Any]
    result: dict[str, Any]
    calculator_version: str
    work_order_id: Optional[UUID]
    work_order_external_id: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StatusChange:
    id: UUID
    from_status: Optional[str]
    to_status: str
    reason: Optional[str]
    changed_by: Optional[UUID]
    changed_at: datetime


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _low(result: dict[str, Any], key: str) -> Optional[float]:
    v = result.get(key)
    if isinstance(v, dict) and isinstance(v.get("low"), (int, float)):
        return float(v["low"])
    return None


_COLS = ("p.id, p.line_id, p.machine_id, m.name as machine_name, p.loss_key, p.loss_label, p.loss_minutes, "
         "p.loss_events, p.loss_window_days, p.horizon, p.category, p.title, p.what, p.why, p.risks, p.sources, "
         "p.status, p.origin, p.model, p.inputs, p.result, p.calculator_version, p.work_order_id, "
         "w.external_id as work_order_external_id, p.created_by, p.created_at, p.updated_at")
_FROM = ("from improvement_proposal p left join machine m on m.id = p.machine_id "
         "left join work_order w on w.id = p.work_order_id")


def _map(r: Any) -> Proposal:
    return Proposal(
        id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine_name=r.machine_name, loss_key=r.loss_key,
        loss_label=r.loss_label, loss_minutes=float(r.loss_minutes), loss_events=r.loss_events,
        loss_window_days=float(r.loss_window_days), horizon=r.horizon, category=r.category, title=r.title,
        what=r.what, why=r.why, risks=_json(r.risks, []), sources=_json(r.sources, []), status=r.status,
        origin=r.origin, model=r.model, inputs=_json(r.inputs, {}), result=_json(r.result, {}),
        calculator_version=r.calculator_version, work_order_id=r.work_order_id,
        work_order_external_id=r.work_order_external_id, created_by=r.created_by, created_at=r.created_at,
        updated_at=r.updated_at)


def _validate(p: ProposalIn) -> None:
    if p.category not in CATEGORIES:
        raise _bad("category", f"category must be one of {sorted(CATEGORIES)}", allowed=sorted(CATEGORIES))
    if p.horizon != CATEGORIES[p.category]:
        raise _bad("horizon", f"a {p.category} option is {CATEGORIES[p.category]}-term", allowed=list(HORIZONS))
    if p.origin not in ("ai", "manual"):
        raise _bad("origin", "origin must be ai or manual", allowed=["ai", "manual"])
    for name, value, limit in (("title", p.title, 200), ("what", p.what, 2000), ("loss_key", p.loss_key, 300),
                               ("loss_label", p.loss_label, 300)):
        if not value or not value.strip() or len(value) > limit:
            raise _bad(name, f"{name} must be 1 to {limit} characters")
    if len(p.why or "") > 2000:
        raise _bad("why", "why must be at most 2000 characters")
    if p.loss_minutes < 0 or p.loss_events < 0 or p.loss_window_days <= 0:
        raise _bad("loss", "loss minutes and events must be 0 or more and the window positive")
    if not p.calculator_version or len(p.calculator_version) > 40:
        raise _bad("calculator_version", "calculator version is required")
    if len(p.risks) > MAX_RISKS or len(p.sources) > MAX_SOURCES:
        raise _bad("sources", f"at most {MAX_RISKS} risks and {MAX_SOURCES} sources")


def _check_machine(s: TenantSession, line_id: UUID, machine_id: Optional[UUID]) -> None:
    require_visible(s, "line", line_id)
    if machine_id is None:
        return
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    if r.line_id != line_id:
        raise _bad("machine_id", "the machine is not on this line")


def _record(s: TenantSession, proposal_id: UUID, from_status: Optional[str], to_status: str,
            reason: Optional[str]) -> None:
    execute(s, "insert into improvement_proposal_status (id, tenant_id, proposal_id, from_status, to_status, reason, "
               "changed_by) values (:id, :t, :p, :f, :to, :r, :u)",
            id=uuid7(), t=s.tenant_id, p=proposal_id, f=from_status, to=to_status,
            r=(reason or None) and reason[:1000], u=s.user_id)


# ---- write ---------------------------------------------------------------------------------

def create(s: TenantSession, p: ProposalIn) -> Proposal:
    """Store one draft proposal with its payback inputs and result, and its first history row."""
    _validate(p)
    _check_machine(s, p.line_id, p.machine_id)
    pid = uuid7()
    execute(s, "insert into improvement_proposal (id, tenant_id, line_id, machine_id, loss_key, loss_label, "
               "loss_minutes, loss_events, loss_window_days, horizon, category, title, what, why, risks, sources, "
               "origin, model, inputs, result, calculator_version, net_3yr_low, payback_months_low, created_by) "
               "values (:id, :t, :l, :m, :lk, :ll, :lm, :le, :lw, :h, :c, :title, :what, :why, cast(:risks as jsonb), "
               "cast(:sources as jsonb), :origin, :model, cast(:inputs as jsonb), cast(:result as jsonb), :ver, "
               ":net, :pb, :u)",
            id=pid, t=s.tenant_id, l=p.line_id, m=p.machine_id, lk=p.loss_key, ll=p.loss_label, lm=p.loss_minutes,
            le=p.loss_events, lw=p.loss_window_days, h=p.horizon, c=p.category, title=p.title, what=p.what,
            why=p.why or "", risks=json.dumps(list(p.risks)), sources=json.dumps(list(p.sources)), origin=p.origin,
            model=(p.model or None) and p.model[:200], inputs=json.dumps(p.inputs), result=json.dumps(p.result),
            ver=p.calculator_version, net=_low(p.result, "net_3yr"), pb=_low(p.result, "payback_months"),
            u=s.user_id)
    _record(s, pid, None, "draft", None)
    return get(s, pid)


def create_many(s: TenantSession, items: Sequence[ProposalIn]) -> list[Proposal]:
    return [create(s, p) for p in items]


def update_inputs(s: TenantSession, proposal_id: UUID, *, inputs: dict[str, Any], result: dict[str, Any],
                  calculator_version: str) -> Proposal:
    """Replace the payback inputs and the result computed from them (draft or accepted proposals only)."""
    cur = get(s, proposal_id)
    if cur.status not in EDITABLE:
        raise StoreInvalidTransition(f"a {cur.status} proposal's inputs cannot change",
                                     details={"status": cur.status, "allowed": sorted(EDITABLE)})
    if not calculator_version or len(calculator_version) > 40:
        raise _bad("calculator_version", "calculator version is required")
    execute(s, "update improvement_proposal set inputs = cast(:i as jsonb), result = cast(:r as jsonb), "
               "calculator_version = :v, net_3yr_low = :net, payback_months_low = :pb, updated_at = now() "
               "where id = :id",
            i=json.dumps(inputs), r=json.dumps(result), v=calculator_version, net=_low(result, "net_3yr"),
            pb=_low(result, "payback_months"), id=proposal_id)
    return get(s, proposal_id)


def set_status(s: TenantSession, proposal_id: UUID, to_status: str, *, reason: Optional[str] = None) -> Proposal:
    """Move a proposal along draft -> accepted | rejected -> done, keeping the history."""
    if to_status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
    cur = get(s, proposal_id)
    if to_status not in TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move a {cur.status} proposal to {to_status}",
                                     details={"from": cur.status, "to": to_status,
                                              "allowed": sorted(TRANSITIONS[cur.status])})
    n = execute(s, "update improvement_proposal set status = :to, updated_at = now() where id = :id and status = :f",
                to=to_status, id=proposal_id, f=cur.status)
    if n != 1:     # changed by someone else between the read and the write
        raise StoreInvalidTransition("the proposal changed meanwhile; reload it", details={"from": cur.status})
    _record(s, proposal_id, cur.status, to_status, reason)
    return get(s, proposal_id)


def create_work_order(s: TenantSession, proposal_id: UUID) -> Proposal:
    """Open a work order in this app for an accepted proposal (once; a second call returns the same one)."""
    cur = get(s, proposal_id)
    if cur.work_order_id is not None:
        return cur
    if cur.status != "accepted":
        raise StoreInvalidTransition("only an accepted proposal can become a work order",
                                     details={"status": cur.status, "allowed": ["accepted"]})
    now = datetime.now(timezone.utc)
    ext = f"PROP-{proposal_id.hex[-10:].upper()}"
    desc = f"{cur.title}. {cur.what}"[:2000] + f" (improvement proposal {proposal_id}; attacks loss {cur.loss_label})"
    r = one_or_none(
        s, "insert into work_order (tenant_id, machine_id, opened_on, description, source_format, external_id, "
           "opened_at, wo_type, match_status, match_method, match_reason) values (:t, :m, :on, :d, :fmt, :ext, :at, "
           ":typ, :ms, 'proposal', :why) on conflict (tenant_id, source_format, external_id) do update set "
           "description = excluded.description returning id",
        t=s.tenant_id, m=cur.machine_id, on=now.date(), d=desc, fmt=WORK_ORDER_FORMAT, ext=ext, at=now,
        typ="preventive" if cur.category == "pm_change" else "other",
        ms="manual" if cur.machine_id else "unmatched", why=f"created from improvement proposal {proposal_id}")
    execute(s, "update improvement_proposal set work_order_id = :w, updated_at = now() where id = :id",
            w=r.id, id=proposal_id)
    return get(s, proposal_id)


# ---- read ----------------------------------------------------------------------------------

def get(s: TenantSession, proposal_id: UUID) -> Proposal:
    r = one_or_none(s, f"select {_COLS} {_FROM} where p.id = :id", id=proposal_id)
    if r is None:
        raise StoreNotFound(f"improvement proposal {proposal_id} not found",
                            details={"table": "improvement_proposal", "id": str(proposal_id)})
    return _map(r)


def list_for_line(s: TenantSession, line_id: UUID, *, status: Optional[str] = None, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[Proposal]:
    """Proposals of a line, oldest first (UUIDv7 ids sort by creation), keyset paged."""
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id}
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        where.append("status = :st")
        params["st"] = status
    ids = paged_by_id(s, "improvement_proposal", "select id from improvement_proposal", where, params, cursor, limit,
                      lambda r: r.id)
    if not ids.items:
        return Page(items=[], next_cursor=ids.next_cursor)
    got = {r.id: _map(r) for r in rows(s, f"select {_COLS} {_FROM} where p.id = any(:ids)", ids=list(ids.items))}
    return Page(items=[got[i] for i in ids.items if i in got], next_cursor=ids.next_cursor)


def history(s: TenantSession, proposal_id: UUID) -> list[StatusChange]:
    get(s, proposal_id)
    got = rows(s, "select id, from_status, to_status, reason, changed_by, changed_at from improvement_proposal_status "
                  "where proposal_id = :p order by id limit :n", p=proposal_id, n=MAX_HISTORY)
    return [StatusChange(id=r.id, from_status=r.from_status, to_status=r.to_status, reason=r.reason,
                         changed_by=r.changed_by, changed_at=r.changed_at) for r in got]


def top_open(s: TenantSession, *, limit: int = 1) -> list[Proposal]:
    """Draft or accepted proposals with the best worst-case 3-year net first (those without one last)."""
    n = max(1, min(limit, MAX_TOP))
    got = rows(s, f"select {_COLS} {_FROM} where p.status in ('draft', 'accepted') "
                  "order by p.net_3yr_low desc nulls last, p.id limit :n", n=n)
    return [_map(r) for r in got]


__all__ = ["CATEGORIES", "EDITABLE", "STATUSES", "TRANSITIONS", "WORK_ORDER_FORMAT", "Proposal", "ProposalIn",
           "StatusChange", "create", "create_many", "create_work_order", "get", "history", "list_for_line",
           "set_status", "top_open", "update_inputs"]
