"""Roadmap repository (brief 99): one roadmap per line, people's package estimates, scenarios and approvals.

Migration packages are not stored: ``rules.roadmap`` computes them from the line's devices each time. What
people enter is stored here (package cost, extra cost, cutover hours, note; scenario budgets, must-do and
excluded packages), with the plan ``rules.roadmap`` computed from it and the calculator version (the caller
computes; this module never does money). A scenario moves draft -> approved | rejected and back to draft
(withdrawn), and each decision is kept in ``roadmap_approval``. Nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("draft", "approved", "rejected")
DECISIONS = {"approved": ("draft", "approved"), "rejected": ("draft", "rejected"),
             "withdrawn": (("approved", "rejected"), "draft")}
MAX_SCENARIOS = 50
MAX_ESTIMATES = 1000
MAX_HISTORY = 200
MAX_PLANT_LINES = 200

Pair = Optional[tuple[float, float]]


@dataclass(frozen=True)
class Roadmap:
    id: UUID
    line_id: UUID
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Estimate:
    package_key: str
    cost: Pair
    extra_cost: Pair
    downtime_hours: Pair
    note: Optional[str]
    updated_by: Optional[UUID]
    updated_at: datetime


@dataclass(frozen=True)
class Scenario:
    id: UUID
    roadmap_id: UUID
    line_id: UUID
    name: str
    status: str
    inputs: dict[str, Any]
    result: dict[str, Any]
    calculator_version: str
    summary: Optional[str]
    summary_model: Optional[str]
    summary_cites: list[dict[str, Any]]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Approval:
    id: UUID
    decision: str
    note: Optional[str]
    decided_by: Optional[UUID]
    decided_at: datetime


@dataclass(frozen=True)
class PlantLine:
    line_id: UUID
    line_name: str
    roadmap_id: Optional[UUID]
    scenario: Optional[Scenario] = None
    scenarios: int = 0


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _pair(lo: Any, hi: Any) -> Pair:
    return None if lo is None else (float(lo), float(hi))


def _check_pair(name: str, p: Pair) -> None:
    if p is None:
        return
    lo, hi = p
    for v in (lo, hi):
        if v is None or v != v or v in (float("inf"), float("-inf")) or v < 0:
            raise _bad(name, f"{name} must be finite numbers, 0 or more")
    if lo > hi:
        raise _bad(name, f"{name}: low is above high")


def _roadmap(r: Any) -> Roadmap:
    return Roadmap(id=r.id, line_id=r.line_id, created_at=r.created_at, updated_at=r.updated_at)


_SC = ("c.id, c.roadmap_id, r.line_id, c.name, c.status, c.inputs, c.result, c.calculator_version, c.summary, "
       "c.summary_model, c.summary_cites, c.created_by, c.created_at, c.updated_at")
_SC_FROM = "from roadmap_scenario c join roadmap r on r.id = c.roadmap_id"


def _scenario(r: Any) -> Scenario:
    return Scenario(id=r.id, roadmap_id=r.roadmap_id, line_id=r.line_id, name=r.name, status=r.status,
                    inputs=_json(r.inputs, {}), result=_json(r.result, {}), calculator_version=r.calculator_version,
                    summary=r.summary, summary_model=r.summary_model, summary_cites=_json(r.summary_cites, []),
                    created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


# ---- roadmap -------------------------------------------------------------------------------------

def get_for_line(s: TenantSession, line_id: UUID) -> Optional[Roadmap]:
    r = one_or_none(s, "select id, line_id, created_at, updated_at from roadmap where line_id = :l", l=line_id)
    return _roadmap(r) if r else None


def get(s: TenantSession, roadmap_id: UUID) -> Roadmap:
    r = one_or_none(s, "select id, line_id, created_at, updated_at from roadmap where id = :id", id=roadmap_id)
    if r is None:
        raise StoreNotFound(f"roadmap {roadmap_id} not found", details={"table": "roadmap", "id": str(roadmap_id)})
    return _roadmap(r)


def get_or_create(s: TenantSession, line_id: UUID) -> Roadmap:
    """The line's roadmap, made on first use (a visible line only: RLS)."""
    got = get_for_line(s, line_id)
    if got is not None:
        return got
    require_visible(s, "line", line_id)
    execute(s, "insert into roadmap (id, tenant_id, line_id, created_by) values (:id, :t, :l, :u) "
               "on conflict (tenant_id, line_id) do nothing", id=uuid7(), t=s.tenant_id, l=line_id, u=s.user_id)
    got = get_for_line(s, line_id)
    assert got is not None
    return got


def _touch(s: TenantSession, roadmap_id: UUID) -> None:
    execute(s, "update roadmap set updated_at = now() where id = :id", id=roadmap_id)


# ---- estimates -----------------------------------------------------------------------------------

def _estimate(r: Any) -> Estimate:
    return Estimate(package_key=r.package_key, cost=_pair(r.cost_low, r.cost_high),
                    extra_cost=_pair(r.extra_low, r.extra_high), downtime_hours=_pair(r.downtime_low, r.downtime_high),
                    note=r.note, updated_by=r.updated_by, updated_at=r.updated_at)


def set_estimate(s: TenantSession, roadmap_id: UUID, package_key: str, *, cost: Pair = None, extra_cost: Pair = None,
                 downtime_hours: Pair = None, note: Optional[str] = None) -> Estimate:
    """Replace what a person entered for one package (every field; None clears it)."""
    if not package_key or not package_key.strip() or len(package_key) > 64:
        raise _bad("package_key", "package key must be 1 to 64 characters")
    for name, p in (("cost", cost), ("extra_cost", extra_cost), ("downtime_hours", downtime_hours)):
        _check_pair(name, p)
    if note is not None and len(note) > 500:
        raise _bad("note", "note must be at most 500 characters")
    get(s, roadmap_id)
    c, x, d = cost or (None, None), extra_cost or (None, None), downtime_hours or (None, None)
    r = one_or_none(
        s, "insert into roadmap_package (id, tenant_id, roadmap_id, package_key, cost_low, cost_high, extra_low, "
           "extra_high, downtime_low, downtime_high, note, updated_by) values (:id, :t, :r, :k, :cl, :ch, :xl, :xh, "
           ":dl, :dh, :n, :u) on conflict (roadmap_id, package_key) do update set cost_low = excluded.cost_low, "
           "cost_high = excluded.cost_high, extra_low = excluded.extra_low, extra_high = excluded.extra_high, "
           "downtime_low = excluded.downtime_low, downtime_high = excluded.downtime_high, note = excluded.note, "
           "updated_by = excluded.updated_by, updated_at = now() returning package_key, cost_low, cost_high, "
           "extra_low, extra_high, downtime_low, downtime_high, note, updated_by, updated_at",
        id=uuid7(), t=s.tenant_id, r=roadmap_id, k=package_key, cl=c[0], ch=c[1], xl=x[0], xh=x[1], dl=d[0], dh=d[1],
        n=(note or None), u=s.user_id)
    _touch(s, roadmap_id)
    return _estimate(r)


def clear_estimate(s: TenantSession, roadmap_id: UUID, package_key: str) -> bool:
    get(s, roadmap_id)
    n = execute(s, "delete from roadmap_package where roadmap_id = :r and package_key = :k", r=roadmap_id, k=package_key)
    if n:
        _touch(s, roadmap_id)
    return n > 0


def estimates(s: TenantSession, roadmap_id: UUID) -> list[Estimate]:
    got = rows(s, "select package_key, cost_low, cost_high, extra_low, extra_high, downtime_low, downtime_high, note, "
                  "updated_by, updated_at from roadmap_package where roadmap_id = :r order by package_key limit :n",
               r=roadmap_id, n=MAX_ESTIMATES)
    return [_estimate(r) for r in got]


# ---- scenarios -----------------------------------------------------------------------------------

def _check_scenario(name: str, calculator_version: str) -> None:
    if not name or not name.strip() or len(name) > 120:
        raise _bad("name", "name must be 1 to 120 characters")
    if not calculator_version or len(calculator_version) > 40:
        raise _bad("calculator_version", "calculator version is required")


def create_scenario(s: TenantSession, roadmap_id: UUID, *, name: str, inputs: dict[str, Any], result: dict[str, Any],
                    calculator_version: str) -> Scenario:
    _check_scenario(name, calculator_version)
    get(s, roadmap_id)
    n = one_or_none(s, "select count(*) as n from roadmap_scenario where roadmap_id = :r", r=roadmap_id).n
    if n >= MAX_SCENARIOS:
        raise _bad("scenarios", f"at most {MAX_SCENARIOS} scenarios per roadmap")
    sid = uuid7()
    execute(s, "insert into roadmap_scenario (id, tenant_id, roadmap_id, name, inputs, result, calculator_version, "
               "created_by) values (:id, :t, :r, :n, cast(:i as jsonb), cast(:res as jsonb), :v, :u)",
            id=sid, t=s.tenant_id, r=roadmap_id, n=name.strip(), i=json.dumps(inputs), res=json.dumps(result),
            v=calculator_version, u=s.user_id)
    _touch(s, roadmap_id)
    return get_scenario(s, sid)


def get_scenario(s: TenantSession, scenario_id: UUID) -> Scenario:
    r = one_or_none(s, f"select {_SC} {_SC_FROM} where c.id = :id", id=scenario_id)
    if r is None:
        raise StoreNotFound(f"roadmap scenario {scenario_id} not found",
                            details={"table": "roadmap_scenario", "id": str(scenario_id)})
    return _scenario(r)


def list_scenarios(s: TenantSession, roadmap_id: UUID) -> list[Scenario]:
    """A roadmap's scenarios, oldest first (bounded: at most MAX_SCENARIOS exist)."""
    return [_scenario(r) for r in rows(s, f"select {_SC} {_SC_FROM} where c.roadmap_id = :r order by c.id limit :n",
                                       r=roadmap_id, n=MAX_SCENARIOS)]


def update_scenario(s: TenantSession, scenario_id: UUID, *, name: str, inputs: dict[str, Any], result: dict[str, Any],
                    calculator_version: str) -> Scenario:
    """Replace a draft scenario's inputs and plan. An approved or rejected one is withdrawn to draft first."""
    _check_scenario(name, calculator_version)
    cur = get_scenario(s, scenario_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"a {cur.status} scenario cannot change; withdraw it to draft first",
                                     details={"status": cur.status, "allowed": ["draft"]})
    execute(s, "update roadmap_scenario set name = :n, inputs = cast(:i as jsonb), result = cast(:r as jsonb), "
               "calculator_version = :v, summary = null, summary_model = null, summary_cites = '[]'::jsonb, "
               "updated_at = now() where id = :id",
            n=name.strip(), i=json.dumps(inputs), r=json.dumps(result), v=calculator_version, id=scenario_id)
    _touch(s, cur.roadmap_id)
    return get_scenario(s, scenario_id)


def set_result(s: TenantSession, scenario_id: UUID, *, result: dict[str, Any], calculator_version: str) -> Scenario:
    """Store a recomputed plan for a draft (packages or estimates changed); the summary no longer matches it."""
    cur = get_scenario(s, scenario_id)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"a {cur.status} scenario keeps the plan that was decided",
                                     details={"status": cur.status})
    execute(s, "update roadmap_scenario set result = cast(:r as jsonb), calculator_version = :v, summary = null, "
               "summary_model = null, summary_cites = '[]'::jsonb, updated_at = now() where id = :id",
            r=json.dumps(result), v=calculator_version, id=scenario_id)
    return get_scenario(s, scenario_id)


def set_summary(s: TenantSession, scenario_id: UUID, *, text: Optional[str], model: Optional[str],
                cites: list[dict[str, Any]]) -> Scenario:
    if text is not None and len(text) > 4000:
        raise _bad("summary", "summary must be at most 4000 characters")
    get_scenario(s, scenario_id)
    execute(s, "update roadmap_scenario set summary = :t, summary_model = :m, summary_cites = cast(:c as jsonb), "
               "updated_at = now() where id = :id",
            t=text, m=(model or None) and model[:200], c=json.dumps(list(cites)), id=scenario_id)
    return get_scenario(s, scenario_id)


def delete_scenario(s: TenantSession, scenario_id: UUID) -> bool:
    cur = get_scenario(s, scenario_id)
    if cur.status == "approved":
        raise StoreInvalidTransition("an approved scenario cannot be deleted; withdraw it first",
                                     details={"status": cur.status})
    return execute(s, "delete from roadmap_scenario where id = :id", id=scenario_id) > 0


def decide(s: TenantSession, scenario_id: UUID, decision: str, *, note: Optional[str] = None) -> Scenario:
    """approved / rejected (from draft) or withdrawn (back to draft), with who, when and why kept."""
    if decision not in DECISIONS:
        raise _bad("decision", f"decision must be one of {sorted(DECISIONS)}", allowed=sorted(DECISIONS))
    if note is not None and len(note) > 1000:
        raise _bad("note", "note must be at most 1000 characters")
    cur = get_scenario(s, scenario_id)
    frm, to = DECISIONS[decision]
    allowed = (frm,) if isinstance(frm, str) else frm
    if cur.status not in allowed:
        raise StoreInvalidTransition(f"a {cur.status} scenario cannot be {decision}",
                                     details={"from": cur.status, "decision": decision})
    n = execute(s, "update roadmap_scenario set status = :to, updated_at = now() where id = :id and status = :f",
                to=to, id=scenario_id, f=cur.status)
    if n != 1:
        raise StoreInvalidTransition("the scenario changed meanwhile; reload it", details={"from": cur.status})
    execute(s, "insert into roadmap_approval (id, tenant_id, scenario_id, decision, note, decided_by) "
               "values (:id, :t, :sc, :d, :n, :u)",
            id=uuid7(), t=s.tenant_id, sc=scenario_id, d=decision, n=(note or None), u=s.user_id)
    return get_scenario(s, scenario_id)


def approvals(s: TenantSession, scenario_id: UUID) -> list[Approval]:
    get_scenario(s, scenario_id)
    got = rows(s, "select id, decision, note, decided_by, decided_at from roadmap_approval where scenario_id = :sc "
                  "order by id limit :n", sc=scenario_id, n=MAX_HISTORY)
    return [Approval(id=r.id, decision=r.decision, note=r.note, decided_by=r.decided_by, decided_at=r.decided_at)
            for r in got]


# ---- catalog successors (read-only) --------------------------------------------------------------

@dataclass(frozen=True)
class SuccessorPart:
    from_part_id: UUID
    to_part_id: UUID
    manufacturer: str
    catalog_number: str
    series: Optional[str]
    kind: str
    source_url: str


MAX_SUCCESSOR_PARTS = 5000


def successor_parts(s: TenantSession, part_ids: list[UUID]) -> dict[UUID, list[SuccessorPart]]:
    """Successor links from each catalog part, with the successor's manufacturer and catalog number (cited)."""
    ids = list(dict.fromkeys(part_ids))[:MAX_SUCCESSOR_PARTS]
    if not ids:
        return {}
    got = rows(s, "select sl.from_part_id, sl.to_part_id, sl.kind, sl.source_url, p.catalog_number, p.series, "
                  "m.name as manufacturer from successor_link sl join catalog_part p on p.id = sl.to_part_id "
                  "join manufacturer m on m.id = p.manufacturer_id where sl.from_part_id = any(:ids) "
                  "order by sl.from_part_id, sl.id", ids=ids)
    out: dict[UUID, list[SuccessorPart]] = {}
    for r in got:
        out.setdefault(r.from_part_id, []).append(SuccessorPart(
            from_part_id=r.from_part_id, to_part_id=r.to_part_id, manufacturer=r.manufacturer,
            catalog_number=r.catalog_number, series=r.series, kind=r.kind, source_url=r.source_url))
    return out


# ---- plant roll-up -------------------------------------------------------------------------------

def plant_lines(s: TenantSession, plant_id: UUID) -> list[PlantLine]:
    """Every line of a plant (by name) with its chosen scenario: the newest approved one, else the newest."""
    require_visible(s, "plant", plant_id)
    got = rows(s, "select l.id as line_id, l.name as line_name, r.id as roadmap_id, "
                  "(select count(*) from roadmap_scenario c where c.roadmap_id = r.id) as n "
                  "from line l left join roadmap r on r.line_id = l.id where l.plant_id = :p order by l.name, l.id limit :lim",
               p=plant_id, lim=MAX_PLANT_LINES)
    out: list[PlantLine] = []
    for r in got:
        chosen = None
        if r.roadmap_id is not None:
            c = one_or_none(s, f"select {_SC} {_SC_FROM} where c.roadmap_id = :r and c.status <> 'rejected' "
                               "order by (c.status = 'approved') desc, c.id desc limit 1", r=r.roadmap_id)
            chosen = _scenario(c) if c else None
        out.append(PlantLine(line_id=r.line_id, line_name=r.line_name, roadmap_id=r.roadmap_id, scenario=chosen,
                             scenarios=int(r.n or 0)))
    return out


__all__ = ["DECISIONS", "STATUSES", "Approval", "Estimate", "PlantLine", "Roadmap", "Scenario", "approvals",
           "clear_estimate", "create_scenario", "decide", "delete_scenario", "estimates", "get", "get_for_line",
           "get_or_create", "get_scenario", "list_scenarios", "plant_lines", "set_estimate", "set_result", "SuccessorPart",
           "successor_parts",
           "set_summary", "update_scenario"]
