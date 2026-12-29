"""Plant and company roll-up (brief 219). Read-only toward plant systems; no model decides anything.

GET    /plants/{plant_id}/overview              every line of one plant, the plant total, where to help
GET    /company/overview                        the same per plant, weighted totals, biggest losses (operations only)
GET    /company/operations                      who holds the operations role (admins)
PUT    /company/operations/{user_id}            give it (admins)
DELETE /company/operations/{user_id}            take it away (admins)

Each line's week is the last finished one in its own time zone, computed with the weekly review's rules (212) so the two
pages agree. Reason coverage (211) has its own column and help rule; like the weekly review page, it does not by itself
make a week untrusted. Plant view: tenant admins, the operations role, or a plant manager on one of that plant's teams.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import rollup_rules as R
from ..core.permissions import require_permission
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["rollup"])


class RollupTotals(BaseModel):
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    trend: list[Optional[float]]                     # OEE of the last 4 weeks, oldest first
    planned_minutes: float
    downtime_minutes: float
    recovered_minutes: float
    coverage_pct: Optional[float]
    open_tickets: int
    overdue_tickets: int
    projects_at_risk: int
    lines_counted: int


class RollupExcludedLine(BaseModel):
    line_id: str
    name: str
    plant_name: str
    reasons: list[str]


class RollupTotalsWithExclusions(RollupTotals):
    excluded: list[RollupExcludedLine]
    no_data: list[str]


class RollupLineRow(BaseModel):
    line_id: str
    line_name: str
    week: str
    status: str                                      # trusted | not_yet_trusted | no_data
    trust_reasons: list[str]
    sample: bool
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    trend: list[Optional[float]]
    planned_minutes: float
    downtime_minutes: float
    recovered_minutes: float
    coverage_pct: Optional[float]
    open_tickets: int
    overdue_tickets: int
    projects_at_risk: int


class RollupFlag(BaseModel):
    kind: str                                        # oee_fall | coverage | overdue
    reason: str


class RollupHelpRow(BaseModel):
    line_id: str
    line_name: str
    plant_id: str
    plant_name: str
    trusted: bool
    flags: list[RollupFlag]


class RollupLossLine(BaseModel):
    line_id: str
    line_name: str
    plant_name: str
    minutes: float


class RollupBigLoss(BaseModel):
    key: str
    label: str
    minutes: float
    lines: list[RollupLossLine]


class RollupReasonLoss(BaseModel):
    label: str
    minutes: float
    lines: list[RollupLossLine]


class RollupLosses(BaseModel):
    big_losses: list[RollupBigLoss]
    reasons: list[RollupReasonLoss]
    total_minutes: float


class PlantOverviewOut(BaseModel):
    plant_id: str
    plant_name: str
    lines: list[RollupLineRow]
    totals: RollupTotalsWithExclusions
    help: list[RollupHelpRow]
    losses: RollupLosses
    truncated: bool


class RollupPlantRow(BaseModel):
    plant_id: str
    plant_name: str
    trusted: bool
    trust_reasons: list[str]
    lines: int
    totals: RollupTotals


class RollupExcludedPlant(BaseModel):
    plant_id: str
    plant_name: str
    reasons: list[str]


class CompanyOverviewOut(BaseModel):
    plants: list[RollupPlantRow]
    totals: RollupTotalsWithExclusions
    excluded_plants: list[RollupExcludedPlant]
    losses: RollupLosses
    help: list[RollupHelpRow]
    truncated: bool


class OperationsPerson(BaseModel):
    user_id: str
    name: Optional[str]
    tenant_role: str
    operations: bool


class OperationsOut(BaseModel):
    people: list[OperationsPerson]


class Source(Protocol):
    def access(self, principal: Any) -> dict[str, Any]: ...
    def facts(self, principal: Any, plant_ids: list[str], now: datetime) -> tuple[list[R.LineFacts], bool]: ...
    def people(self, principal: Any) -> list[dict[str, Any]]: ...
    def set_operations(self, principal: Any, user_id: UUID, on: bool) -> None: ...


def line_facts(s: Any, principal: Any, line: Any, plant_name: str, now: datetime, tree: dict[str, Any]) -> R.LineFacts:
    """One line's last finished week, from the same rows and rules as its weekly review."""
    from rules import data_quality as dq
    from rules import kpi
    from rules import weekly_review as wr
    from store import data_quality as dq_store
    from store import loss_tree_rules as LT
    from store import rollup as st
    from store import weekly_review as sw

    from .. import stop_reasons_rules as sr
    from .stop_reasons import SqlSource as StopSource

    week = wr.snapshot_week(now, line.tz)
    inputs = sw.read_inputs(s, line, start=week.start, end=week.end, due_before=week.monday + timedelta(days=7))

    stops_src = StopSource().stops(s, UUID(principal.tenant_id), machine_id=None, line_id=line.id, start=week.start, end=week.end)
    cov = sr.coverage([sr.Window("week", week.label, week.start, week.end)], [x.stop for x in stops_src],
                      [g for x in stops_src for g in x.reasons], {x.stop.id: x.split_at for x in stops_src if x.split_at})[0]
    rep = wr.from_store(inputs, week, generated_at=now)

    reasons = list(rep["trust"]["reasons"])
    quality = dq_store.line_inputs(s, line.id, week.start, week.end)
    kept = getattr(quality, "kept_from", None)
    if kept is not None and kept > week.start:        # brief 376
        reasons.append(f"Live readings before {kept:%Y-%m-%d} were removed (your raw setting), so data health is "
                       "not checked for that time")
    if quality.connection_ids and (kept is None or kept < week.end):   # imported files only: nothing to check
        checked = dq.assess_inputs(quality, start=week.start, end=week.end, now=now)
        bad = sorted(k for k, t in checked.kpis.items() if t.status == "check")
        if bad:
            reasons.append(f"Data health says check this: {', '.join(bad)}")

    from rules import downtime as downtime_rule

    periods, stops = wr.periods_from(inputs["runs"]), wr.stops_from(inputs["events"])
    def parts_of(o: Any) -> dict[str, float]:
        i = o.inputs if o else None
        return {} if i is None else {"planned_production_minutes": i.planned_production_minutes,
                                     "run_minutes": i.run_minutes, "ideal_minutes": i.ideal_output_minutes,
                                     "good_count": i.good_count, "total_count": i.total_count}

    weeks, week_parts = [], []
    for i in range(4, -1, -1):
        w = wr.shifted(week, -i)
        mine = [p for p in periods if w.start <= p.start < w.end]
        o = kpi.oee(mine, stops) if mine else None
        weeks.append((o.oee if o else None, o.inputs.planned_production_minutes if o else 0.0))
        week_parts.append(parts_of(o))
    mine = [p for p in periods if week.start <= p.start < week.end]
    cur = kpi.oee(mine, stops) if mine else None
    values = {k: (getattr(cur, k) if cur else None) for k in R.KPIS}

    # losses: the week's stops clipped to it, sorted into the six big losses by the plant's own tree (213)
    models = st.machine_models(s, line.id)
    node_ids = {n["id"] for n in tree["nodes"]}
    loss_stops, by_reason = [], {}
    chosen = downtime_rule.choose(inputs["downtime"], week.start, week.end) if "downtime" in inputs else None
    counted = [*chosen.records, *(e for e in inputs["events"] if e.planned)] if chosen else inputs["events"]
    for e in counted:
        if e.ended_at is None:
            continue
        minutes = (min(e.ended_at, week.end) - max(e.started_at, week.start)).total_seconds() / 60
        if minutes <= 0:
            continue
        code, text = (e.reason_code or "").strip() or None, (e.reason_text or "").strip() or None
        machine = str(e.machine_id) if e.machine_id else None
        loss_stops.append(LT.Stop(minutes, code if code in node_ids else text, code, machine, models.get(machine or ""),
                                  bool(e.planned)))
        if not e.planned:
            label = text or code or "No reason recorded"
            by_reason[label] = by_reason.get(label, 0.0) + minutes

    today = now.astimezone(wr.zone(line.tz)).date()
    open_tickets, overdue = st.ticket_counts(s, line.id, today)
    return R.LineFacts(
        line_id=str(line.id), line_name=line.name, plant_id=str(line.plant_id), plant_name=plant_name, week=week.label,
        **values, ppt_minutes=cur.inputs.planned_production_minutes if cur else 0.0, weeks=tuple(weeks),
        downtime_minutes=float(rep.get("downtime_minutes", rep["unplanned_minutes"])), with_reason_minutes=cov.with_reason_minutes,
        coverage_pct=cov.pct, recovered_minutes=float(rep["fixes"]["week_minutes"]), trust_reasons=tuple(reasons),
        has_data=bool(mine) or bool(loss_stops), sample=bool(line.sample), open_tickets=open_tickets,
        overdue_tickets=overdue, projects_at_risk=len(rep["projects"]["at_risk"]),
        losses=LT.minutes_by_loss(loss_stops, tree["nodes"], tree["entries"]), reasons_minutes=by_reason,
        parts=parts_of(cur), week_parts=tuple(week_parts))


class SqlSource:
    def access(self, principal: Any) -> dict[str, Any]:
        from store import permissions, rollup as st

        from ..core.auth import DEV_USER_ID
        from ..core.settings import get_settings

        if principal.kind != "user":                  # these views are for people, not API keys
            return {"is_admin": False, "is_operations": False, "role": None, "team_plants": set(), "plants": []}
        with tenant_db(principal) as s:
            ctx = permissions.context(s)
            dev = principal.user_id == DEV_USER_ID and get_settings().APP_ENV == "dev"
            return {"is_admin": ctx.tenant_admin or dev, "is_operations": st.is_operations(s), "role": ctx.role,
                    "team_plants": st.team_plants(s), "plants": st.plants(s)}

    def facts(self, principal: Any, plant_ids: list[str], now: datetime) -> tuple[list[R.LineFacts], bool]:
        from store import loss_tree as lt
        from store import rollup as st
        from store import weekly_review as sw

        with tenant_db(principal) as s:
            names = dict(st.plants(s))
            lines = [x for x in sw.lines_with_tz(s) if str(x.plant_id) in set(plant_ids)]
            truncated = len(lines) > st.MAX_LINES
            trees: dict[UUID, dict[str, Any]] = {}
            out = []
            for line in lines[:st.MAX_LINES]:
                if line.plant_id not in trees:
                    trees[line.plant_id] = {"nodes": lt.read_tree(s, line.plant_id)["nodes"],
                                            "entries": lt.read_fault_map(s, line.plant_id)}
                out.append(line_facts(s, principal, line, names[str(line.plant_id)], now, trees[line.plant_id]))
            return out, truncated

    def people(self, principal: Any) -> list[dict[str, Any]]:
        from store import rollup as st

        with tenant_db(principal) as s:
            return st.operations_people(s)

    def set_operations(self, principal: Any, user_id: UUID, on: bool) -> None:
        from store import rollup as st

        with tenant_db(principal) as s:
            st.set_operations(s, user_id, on)


def _source() -> Source:
    return SqlSource()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row(f: R.LineFacts) -> RollupLineRow:
    return RollupLineRow(line_id=f.line_id, line_name=f.line_name, week=f.week, status=R.line_status(f),
                   trust_reasons=list(f.trust_reasons), sample=f.sample, availability=f.availability,
                   performance=f.performance, quality=f.quality, oee=f.oee, trend=[v for v, _ in f.weeks[-4:]],
                   planned_minutes=f.ppt_minutes, downtime_minutes=f.downtime_minutes,
                   recovered_minutes=f.recovered_minutes, coverage_pct=f.coverage_pct, open_tickets=f.open_tickets,
                   overdue_tickets=f.overdue_tickets, projects_at_risk=f.projects_at_risk)


@router.get("/plants/{plant_id}/overview", response_model=PlantOverviewOut)
def plant_overview(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantOverviewOut:
    src = _source()
    who = src.access(principal)
    names = dict(who["plants"])
    pid = str(plant_id)
    visible = R.visible_plants(list(names), is_admin=who["is_admin"], is_operations=who["is_operations"],
                               role=who["role"], team_plants=who["team_plants"])
    if pid not in visible:
        # a plant of another company looks the same as one that does not exist
        if who["plants"] and pid not in names:
            raise HTTPException(404, "Plant not found")
        raise HTTPException(403, "The plant view is for this plant's managers, operations and admins. "
                                 "Ask a plant admin to add you to one of its teams.")
    lines, truncated = src.facts(principal, [pid], _now())
    return PlantOverviewOut(plant_id=pid, plant_name=names[pid], lines=[_row(f) for f in lines], totals=R.totals(lines),
                            help=R.where_to_help(lines), losses=R.biggest_losses([f for f in lines if R.line_status(f) == "trusted"]),
                            truncated=truncated)


@router.get("/company/overview", response_model=CompanyOverviewOut)
def company_overview(principal=Depends(require("plant:read"))) -> CompanyOverviewOut:
    src = _source()
    who = src.access(principal)
    if not R.company_allowed(is_admin=who["is_admin"], is_operations=who["is_operations"]):
        raise HTTPException(403, "The company view is for the operations role and admins. Ask a plant admin for it.")
    lines, truncated = src.facts(principal, [p for p, _ in who["plants"]], _now())
    out = R.company(lines)
    have = {p["plant_id"] for p in out["plants"]}
    empty = R.totals([])
    for pid, name in who["plants"]:                  # a plant with no lines is still a plant of the company
        if pid not in have:
            why = ["No lines yet"]
            out["plants"].append({"plant_id": pid, "plant_name": name, "trusted": False, "trust_reasons": why,
                                  "lines": 0, "totals": empty})
            out["excluded_plants"].append({"plant_id": pid, "plant_name": name, "reasons": why})
    out["plants"].sort(key=lambda p: p["plant_name"])
    return CompanyOverviewOut(**out, truncated=truncated)


@router.get("/company/operations", response_model=OperationsOut)
def operations(principal=Depends(require("plant:read"))) -> OperationsOut:
    return OperationsOut(people=_source().people(principal))


@router.put("/company/operations/{user_id}", response_model=OperationsOut)
def give_operations(user_id: UUID, principal=Depends(require_permission("permissions.edit"))) -> OperationsOut:
    src = _source()
    src.set_operations(principal, user_id, True)
    return OperationsOut(people=src.people(principal))


@router.delete("/company/operations/{user_id}", response_model=OperationsOut)
def take_operations(user_id: UUID, principal=Depends(require_permission("permissions.edit"))) -> OperationsOut:
    src = _source()
    src.set_operations(principal, user_id, False)
    return OperationsOut(people=src.people(principal))


__all__ = ["router"]
