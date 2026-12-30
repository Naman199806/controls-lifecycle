"""Maintenance by usage (brief 217): meters, daily usage, usage plans, and the one PM ticket each due plan gets.

The maths and the due logic are fixed rules in ``rules.usage_meters``; this module only reads and writes. Every query
runs under the caller's tenant (RLS). Reads are bounded. Read-only toward plant systems: nothing here writes to a PLC,
MES or CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from . import routing, tickets
from ._sql import execute, one_or_none, paged_by_id, rows
from .connections import first_values
from .connections import _json, kept_from
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

KINDS = ("run_hours", "cycles", "parts")
SIGNAL_ROLES = {"run_hours": ("run_state",), "cycles": ("good_count", "reject_count"), "parts": ("good_count",)}
MAX_SAMPLES = 250_000
MAX_MACHINE_PLANS = 100
Person = tuple[UUID, str]


@dataclass(frozen=True)
class Machine:
    id: UUID
    name: str
    line_id: UUID
    plant_id: UUID


@dataclass(frozen=True)
class Signal:
    connection_id: UUID
    address: str
    role: str
    params: dict[str, Any]


@dataclass(frozen=True)
class RawSample:
    address: str
    ts: datetime
    value: Any
    received_at: datetime


@dataclass(frozen=True)
class Meter:
    id: UUID
    machine_id: UUID
    kind: str
    per_cycle: int
    computed_to: Optional[date]
    check_reason: Optional[str]


@dataclass(frozen=True)
class Plan:
    id: UUID
    machine_id: UUID
    machine_name: str
    line_id: UUID
    plant_id: UUID
    title: str
    every_run_hours: Optional[int]
    every_cycles: Optional[int]
    every_parts: Optional[int]
    every_days: Optional[int]
    base_on: date
    base_run_hours: float
    base_cycles: float
    base_parts: float
    status: str
    ticket_id: Optional[UUID]
    ticket_number: Optional[int]
    ticket_status: Optional[str]
    created_by: Optional[UUID]
    created_by_name: str


_PLAN = ("select p.id, p.machine_id, m.name as machine_name, m.line_id, l.plant_id, p.title, p.every_run_hours, "
         "p.every_cycles, p.every_parts, p.every_days, p.base_on, p.base_run_hours, p.base_cycles, p.base_parts, "
         "p.status, p.ticket_id, t.number as ticket_number, t.status as ticket_status, p.created_by, p.created_by_name "
         "from usage_plan p join machine m on m.id = p.machine_id join line l on l.id = m.line_id "
         "left join ticket t on t.id = p.ticket_id")


def _plan(r: Any) -> Plan:
    return Plan(**{k: getattr(r, k) for k in Plan.__dataclass_fields__})


def _bad(message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details=details)


# ---- plant setting ------------------------------------------------------------------------------------

def warn_pct(s: TenantSession, plant_id: UUID) -> int:
    r = one_or_none(s, "select warn_pct from usage_settings where plant_id = :p", p=plant_id)
    return r.warn_pct if r else 90


def set_warn_pct(s: TenantSession, plant_id: UUID, pct: int) -> int:
    if not 1 <= pct <= 100:
        raise _bad("the warning percent is 1 to 100")
    if one_or_none(s, "select 1 as x from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")
    execute(s, "insert into usage_settings (tenant_id, plant_id, warn_pct) values (:t, :p, :w) "
               "on conflict (tenant_id, plant_id) do update set warn_pct = :w", t=s.tenant_id, p=plant_id, w=pct)
    return pct


# ---- machines, signals, meters ------------------------------------------------------------------------

def machine(s: TenantSession, machine_id: UUID) -> Machine:
    r = one_or_none(s, "select m.id, m.name, m.line_id, l.plant_id from machine m join line l on l.id = m.line_id "
                       "where m.id = :m", m=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return Machine(r.id, r.name, r.line_id, r.plant_id)


def signals(s: TenantSession, machine_id: UUID) -> list[Signal]:
    """The machine's mapped signals on connections that are on."""
    got = rows(s, "select m.connection_id, m.address, m.role, m.params from signal_map m "
                  "join connection c on c.id = m.connection_id where m.machine_id = :m and c.status = 'on' "
                  "order by m.connection_id, m.address limit 50", m=machine_id)
    return [Signal(r.connection_id, r.address, r.role, _json(r.params, {})) for r in got]


def signal_for(sigs: Sequence[Signal], kind: str, role: str) -> Optional[Signal]:
    return next((x for x in sigs if x.role == role and role in SIGNAL_ROLES[kind]), None)


def has_signal(sigs: Sequence[Signal], kind: str) -> bool:
    """Whether the meter is read from the plant. Without it, a person types the readings."""
    return signal_for(sigs, kind, SIGNAL_ROLES[kind][0]) is not None


def samples(s: TenantSession, sig: Signal, start: datetime, end: datetime) -> list[RawSample]:
    """One signal's raw values in [start, end), plus the last one before start (the state or count at the edge)."""
    p = {"c": sig.connection_id, "ad": sig.address, "a": start, "b": end}
    cols = "select cast(:ad as text) as address, ts, value_num, value_text, received_at from "
    before = rows(s, cols + f"{first_values(':c', ':ad', 'ts < :a')} x", c=p["c"], ad=p["ad"], a=start)
    in_range = first_values(':c', ':ad', 'ts >= :a and ts < :b', newest=False, limit=':n')
    got = rows(s, cols + f"{in_range} x order by ts", n=MAX_SAMPLES, **p)
    return [RawSample(r.address, r.ts, r.value_num if r.value_num is not None else r.value_text, r.received_at)
            for r in [*before, *got]]


def _meter(r: Any) -> Meter:
    return Meter(r.id, r.machine_id, r.kind, r.per_cycle, r.computed_to, r.check_reason)


def meters(s: TenantSession, machine_ids: Sequence[UUID]) -> list[Meter]:
    if not machine_ids:
        return []
    return [_meter(r) for r in rows(s, "select * from usage_meter where machine_id = any(:ids) "
                                       "order by machine_id, kind", ids=list(machine_ids))]


def ensure_meter(s: TenantSession, machine_id: UUID, kind: str, per_cycle: Optional[int] = None) -> Meter:
    if kind not in KINDS:
        raise _bad("unknown meter kind", kind=kind)
    execute(s, "insert into usage_meter (id, tenant_id, machine_id, kind) values (:id, :t, :m, :k) "
               "on conflict (tenant_id, machine_id, kind) do nothing", id=uuid7(), t=s.tenant_id, m=machine_id, k=kind)
    if per_cycle is not None:
        execute(s, "update usage_meter set per_cycle = :p, computed_to = null where machine_id = :m and kind = :k "
                   "and per_cycle <> :p", p=per_cycle, m=machine_id, k=kind)
    return _meter(one_or_none(s, "select * from usage_meter where machine_id = :m and kind = :k", m=machine_id, k=kind))


def set_check(s: TenantSession, meter_id: UUID, reason: Optional[str]) -> None:
    execute(s, "update usage_meter set check_reason = :r where id = :id", r=reason[:500] if reason else None,
            id=meter_id)


def replace_signal_usage(s: TenantSession, meter_id: UUID, first: date, last: date, usage: dict[date, float]) -> None:
    """The worker's recompute of [first, last]: replaces those days, so running it twice changes nothing."""
    execute(s, "delete from usage_reading where meter_id = :m and source = 'signal' and day between :a and :b",
            m=meter_id, a=first, b=last)
    for day, n in sorted(usage.items()):
        if first <= day <= last:
            execute(s, "insert into usage_reading (tenant_id, meter_id, day, source, usage) "
                       "values (:t, :m, :d, 'signal', :u)", t=s.tenant_id, m=meter_id, d=day, u=max(0.0, n))
    execute(s, "update usage_meter set computed_to = :b where id = :m", b=last, m=meter_id)


def last_manual(s: TenantSession, meter_id: UUID) -> Optional[tuple[date, float]]:
    r = one_or_none(s, "select day, reading from usage_reading where meter_id = :m and source = 'manual' "
                       "and reading is not null order by day desc limit 1", m=meter_id)
    return (r.day, r.reading) if r else None


def add_manual(s: TenantSession, meter_id: UUID, day: date, reading: float, spread: dict[date, float],
               by: Person) -> None:
    for d, n in sorted(spread.items()):
        execute(s, "insert into usage_reading (tenant_id, meter_id, day, source, usage, reading, by_user, by_name) "
                   "values (:t, :m, :d, 'manual', :u, :r, :by, :byn) on conflict (meter_id, day, source) do nothing",
                t=s.tenant_id, m=meter_id, d=d, u=n, r=reading if d == day else None, by=by[0], byn=by[1])


def manual_readings(s: TenantSession, meter_id: UUID, limit: int = 10) -> list[Any]:
    return rows(s, "select day, reading, by_name, recorded_at from usage_reading where meter_id = :m "
                   "and source = 'manual' and reading is not null order by day desc limit :n", m=meter_id, n=limit)


def usage(s: TenantSession, meter_ids: Sequence[UUID], since: date) -> dict[UUID, dict[date, float]]:
    out: dict[UUID, dict[date, float]] = {m: {} for m in meter_ids}
    if not meter_ids:
        return out
    for r in rows(s, "select meter_id, day, sum(usage) as usage from usage_reading where meter_id = any(:ids) "
                     "and day >= :d group by meter_id, day", ids=list(meter_ids), d=since):
        out[r.meter_id][r.day] = float(r.usage)
    return out


def meter_spans(s: TenantSession, meter_ids: Sequence[UUID]) -> dict[UUID, tuple[date, float]]:
    """meter -> (first day with a reading, total ever counted)."""
    if not meter_ids:
        return {}
    return {r.meter_id: (r.first, float(r.total)) for r in rows(
        s, "select meter_id, min(day) as first, sum(usage) as total from usage_reading where meter_id = any(:ids) "
           "group by meter_id", ids=list(meter_ids))}


# ---- plans --------------------------------------------------------------------------------------------

def get_plan(s: TenantSession, plan_id: UUID, *, lock: bool = False) -> Plan:
    r = one_or_none(s, _PLAN + " where p.id = :id" + (" for update of p" if lock else ""), id=plan_id)
    if r is None:
        raise StoreNotFound(f"usage plan {plan_id} not found", details={"table": "usage_plan", "id": str(plan_id)})
    return _plan(r)


def list_plans(s: TenantSession, *, plant_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
               cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Plan]:
    where, params = ["p.status = 'active'"], {}
    if plant_id is not None:
        where.append("l.plant_id = :pl")
        params["pl"] = plant_id
    if machine_id is not None:
        where.append("p.machine_id = :m")
        params["m"] = machine_id
    return paged_by_id(s, "usage_plan", "select * from (" + _PLAN + " where " + " and ".join(where) + ") q", [], params,
                       cursor, limit, _plan)


def create_plan(s: TenantSession, machine_id: UUID, *, title: str, every: dict[str, Optional[int]], last_done: date,
                offsets: dict[str, float], by: Person) -> Plan:
    title = (title or "").strip()
    if not title or len(title) > 160:
        raise _bad("a plan needs a title of up to 160 characters", field="title")
    if not any(every.get(k) for k in (*KINDS, "days")):
        raise _bad("say every how many run hours, cycles, parts or days", field="every")
    machine(s, machine_id)
    n = one_or_none(s, "select count(*) as n from usage_plan where machine_id = :m and status = 'active'",
                    m=machine_id).n
    if n >= MAX_MACHINE_PLANS:
        raise _bad("this machine already has the most usage plans allowed", limit=MAX_MACHINE_PLANS)
    pid = uuid7()
    execute(s, "insert into usage_plan (id, tenant_id, machine_id, title, every_run_hours, every_cycles, every_parts, "
               "every_days, base_on, base_run_hours, base_cycles, base_parts, created_by, created_by_name) values "
               "(:id, :t, :m, :title, :h, :c, :p, :d, :on, :bh, :bc, :bp, :by, :byn)",
            id=pid, t=s.tenant_id, m=machine_id, title=title, h=every.get("run_hours"), c=every.get("cycles"),
            p=every.get("parts"), d=every.get("days"), on=last_done, bh=offsets.get("run_hours", 0.0),
            bc=offsets.get("cycles", 0.0), bp=offsets.get("parts", 0.0), by=by[0], byn=by[1])
    return get_plan(s, pid)


def retire_plan(s: TenantSession, plan_id: UUID) -> Plan:
    get_plan(s, plan_id, lock=True)
    execute(s, "update usage_plan set status = 'retired' where id = :id", id=plan_id)
    return get_plan(s, plan_id)


def services(s: TenantSession, plan_id: UUID, limit: int = 5) -> list[Any]:
    return rows(s, "select ticket_id, done_on, outcome, used, meters, by_name, at from usage_service "
                   "where plan_id = :p order by at desc limit :n", p=plan_id, n=limit)


# ---- the PM ticket ------------------------------------------------------------------------------------

def open_ticket(s: TenantSession, plan_id: UUID, *, by: Person, why: str) -> Optional[dict[str, Any]]:
    """The plan's one PM ticket: a Work order labelled PM, routed by the plant's rules (200). None when one is already
    open. The plan row is locked, so two workers (or a worker and a person) cannot make two."""
    p = get_plan(s, plan_id, lock=True)
    if p.status != "active":
        raise StoreInvalidTransition("this plan is retired")
    if p.ticket_id is not None and p.ticket_status not in tickets.CLOSED:
        return None
    owner = (p.created_by, p.created_by_name) if p.created_by else by
    t = tickets.create(
        s, p.plant_id, title=f"PM due: {p.title} on {p.machine_name}"[:200], by=by, owner=owner,
        description=why, kind="work_order", labels=["PM"], line_id=p.line_id, machine_id=p.machine_id,
        source={"kind": "machine", "id": str(p.machine_id), "label": "Usage PM",
                "href": f"/machines/{p.machine_id}/pm"},
        source_label="a usage PM plan")
    execute(s, "update usage_plan set ticket_id = :tk where id = :id", tk=t["id"], id=plan_id)
    return routing.route_ticket(s, t["id"], by)


def ticket_closed(s: TenantSession, ticket_id: UUID, by: Person, *, outcome: str,
                  duplicate_of: Optional[UUID] = None, today: Optional[date] = None) -> int:
    """A PM ticket closed: record what was used and what the meters read, and start counting again. Closed as a
    duplicate: the plan waits on the original instead. Called by ``tickets.set_status`` in the same transaction."""
    plans = rows(s, "select id, machine_id, base_on, base_run_hours, base_cycles, base_parts from usage_plan "
                    "where ticket_id = :tk for update", tk=ticket_id)
    for p in plans:
        if outcome == "duplicate" and duplicate_of is not None:
            orig = one_or_none(s, "select status from ticket where id = :d", d=duplicate_of)
            if orig is not None and orig.status not in tickets.CLOSED:
                execute(s, "update usage_plan set ticket_id = :d where id = :id", d=duplicate_of, id=p.id)
                continue
        on = today or one_or_none(s, "select (now() at time zone 'utc')::date as d").d
        used: dict[str, float] = {"days": (on - p.base_on).days}
        totals: dict[str, float] = {}
        offsets = {k: 0.0 for k in KINDS}
        for r in rows(s, "select m.kind, coalesce(sum(u.usage), 0) as total, "
                         "coalesce(sum(u.usage) filter (where u.day >= :base), 0) as since, "
                         "coalesce(sum(u.usage) filter (where u.day = :on), 0) as today "
                         "from usage_meter m left join usage_reading u on u.meter_id = m.id "
                         "where m.machine_id = :m group by m.kind", base=p.base_on, on=on, m=p.machine_id):
            used[r.kind] = round(max(0.0, float(r.since) - getattr(p, f"base_{r.kind}")), 2)
            totals[r.kind] = round(float(r.total), 2)
            offsets[r.kind] = float(r.today)
        execute(s, "insert into usage_service (id, tenant_id, plan_id, ticket_id, done_on, outcome, used, meters, "
                   "by_name) values (:id, :t, :p, :tk, :on, :o, cast(:u as jsonb), cast(:m as jsonb), :byn) "
                   "on conflict (plan_id, ticket_id) do nothing", id=uuid7(), t=s.tenant_id, p=p.id, tk=ticket_id,
                on=on, o=outcome, u=json.dumps(used), m=json.dumps(totals), byn=by[1])
        execute(s, "update usage_plan set ticket_id = null, base_on = :on, base_run_hours = :h, base_cycles = :c, "
                   "base_parts = :pt where id = :id", on=on, h=offsets["run_hours"], c=offsets["cycles"],
                pt=offsets["parts"], id=p.id)
    return len(plans)


# ---- the worker ---------------------------------------------------------------------------------------

def targets(ss: ServiceSession, limit: int = 5000) -> list[tuple[UUID, UUID, UUID]]:
    """(tenant, machine, a tenant admin to act as) for every machine with an active usage plan or a meter."""
    return [(r.tenant_id, r.machine_id, r.admin_id) for r in rows(
        ss, "select x.tenant_id, x.machine_id, (select m.user_id from tenant_member m where m.tenant_id = x.tenant_id "
            "and m.role in ('owner', 'admin') order by (m.role = 'owner') desc, m.user_id limit 1) as admin_id "
            "from (select tenant_id, machine_id from usage_plan where status = 'active' "
            "union select tenant_id, machine_id from usage_meter) x "
            "where exists (select 1 from tenant_member m where m.tenant_id = x.tenant_id "
            "and m.role in ('owner', 'admin')) order by x.tenant_id, x.machine_id limit :n",
        n=max(1, min(int(limit), 5000)))]


__all__ = ["KINDS", "Machine", "Meter", "Plan", "RawSample", "SIGNAL_ROLES", "Signal", "add_manual", "create_plan",
           "ensure_meter", "get_plan", "has_signal", "kept_from", "last_manual", "list_plans", "machine", "manual_readings",
           "meter_spans", "meters", "open_ticket", "replace_signal_usage", "retire_plan", "samples", "services",
           "set_check", "set_warn_pct", "signal_for", "signals", "targets", "ticket_closed", "usage", "warn_pct"]
