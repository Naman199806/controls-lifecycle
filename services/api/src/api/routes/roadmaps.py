"""Obsolescence and capex roadmap per line, roll-up to plant (brief 99).

GET    /lines/{id}/roadmap                              migration packages (rules.roadmap) + scenarios
PUT    /lines/{id}/roadmap/packages/{key}/estimate      a person enters cost, extra cost, cutover hours, note
DELETE /lines/{id}/roadmap/packages/{key}/estimate      back to catalog prices and default cutover hours
POST   /lines/{id}/roadmap/scenarios                    budgets per year, must-do, excluded -> a plan
GET    /lines/{id}/roadmap/compare?ids=a,b              scenarios side by side
GET    /roadmap-scenarios/{id}                          one scenario with its plan and approvals
PUT    /roadmap-scenarios/{id}                          change a draft scenario (the plan is recomputed)
DELETE /roadmap-scenarios/{id}                          delete a draft or rejected scenario
POST   /roadmap-scenarios/{id}/decision                 approved | rejected | withdrawn (who, when, why kept)
POST   /roadmap-scenarios/{id}/summary                  AI executive summary paragraph, every number cited
GET    /roadmap-scenarios/{id}/export?format=pdf|xlsx   board-ready one page PDF or workbook for the line
GET    /plants/{id}/roadmap                             roll-up of each line's chosen scenario (approved, else latest)
GET    /plants/{id}/roadmap/export?format=pdf|xlsx      the plant roll-up as a one page PDF or workbook

Packages are computed each time from the line's devices, lifecycle records (store.catalog), catalog successor
links (store.roadmaps.successor_parts, cited), storeroom prices and spares (unit cost, shelf matches) and
failure work orders. rules.roadmap groups, costs, scores (rules.risk) and plans; it states every number. The AI
writes the summary paragraph only (ai.features.roadmap_summary), from the facts listed with the plan, and a
paragraph with an uncited number is dropped. Read-only toward the plant: nothing goes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import io
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from rules.payback import Range
from rules.roadmap import (
    CALCULATOR_VERSION, ROADMAP_SOURCE, CompareRow, PackageEstimate, Packages, PartIn, Plan, PriceFact,
    RoadmapInputError, Rollup, ScenarioIn, SuccessorOption, build_packages, compare, plan, rollup,
)

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["roadmaps"])
log = logging.getLogger("api.roadmaps")

PAGE = 200
MAX_LINE_DEVICES = 5000
MAX_COMPARE = 4
MAX_STOCK_ROWS = 20000
KEY_PATTERN = r"^pkg-[0-9a-f]{12}$"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SUMMARY_LABEL = "AI suggestion · needs review · every number is cited"
MANUAL_LABEL = "Rules and entered numbers · estimates, not guarantees"

Status = Literal["draft", "approved", "rejected"]
Decision = Literal["approved", "rejected", "withdrawn"]
Format = Literal["pdf", "xlsx"]


def _need(principal: Any, *scopes: str) -> None:
    for scope in scopes:
        if not principal.has_scope(scope):
            raise HTTPException(403, f"Missing scope: {scope}")


def _repo():
    from store import roadmaps  # not re-exported by store/__init__ yet (see PR notes)

    return roadmaps


# ---- line facts -----------------------------------------------------------------------------------

@dataclass
class LineFacts:
    line_id: UUID
    line_name: str
    plant_id: Optional[UUID]
    parts: list[PartIn] = field(default_factory=list)


def _drain(fetch: Callable[[Optional[str]], Any], limit: Optional[int] = None) -> list:
    out, cursor = [], None
    for _ in range(10_000):
        page = fetch(cursor)
        out.extend(page.items)
        if limit is not None and len(out) > limit:
            raise HTTPException(422, f"This line has more than {limit} devices; a roadmap covers at most {limit}.")
        cursor = page.next_cursor
        if cursor is None:
            break
    return out


def load_line_parts(s: Any, line_id: UUID, as_of: datetime) -> LineFacts:
    """Every device on the line with its lifecycle, cited successor, successor price, spares and failures."""
    import store
    from parser import match_installed_base, normalize_catalog_number
    from rules import failure_history

    line = store.lines.get(s, line_id)                         # 404 for another tenant's line
    machines = _drain(lambda c: store.machines.list(s, line_id, cursor=c, limit=PAGE))
    stored: list[tuple[Any, Any]] = []
    for m in machines:
        devs = _drain(lambda c, m=m: store.devices.list_by_machine(s, m.id, cursor=c, limit=PAGE), MAX_LINE_DEVICES)
        stored += [(m, d) for d in devs]
        if len(stored) > MAX_LINE_DEVICES:
            raise HTTPException(422, f"This line has more than {MAX_LINE_DEVICES} devices; a roadmap covers at most "
                                     f"{MAX_LINE_DEVICES}.")
    if not stored:
        return LineFacts(line_id=line.id, line_name=line.name, plant_id=line.plant_id)
    devices = [d for _, d in stored]
    part_of = store.risk_scores.resolve_parts(s, devices)
    part_ids = sorted(set(part_of.values()), key=str)
    life = store.catalog.latest_lifecycle(s, part_ids) if part_ids else {}
    succ = _repo().successor_parts(s, part_ids) if part_ids else {}
    succ_ids = sorted({x.to_part_id for links in succ.values() for x in links}, key=str)
    succ_life = store.catalog.latest_lifecycle(s, succ_ids) if succ_ids else {}

    items: Optional[list] = None
    prices: dict[str, PriceFact] = {}
    room_ids = store.risk_scores.plant_storeroom_ids(s, machines[0].id)
    if room_ids:
        items = []
        for sid in room_ids:
            room = store.storeroom.get(s, sid)
            rows = _drain(lambda c, sid=sid: store.storeroom.list(s, sid, cursor=c, limit=500))
            for r in rows:
                it = r.item
                items.append(it)
                base, _ = normalize_catalog_number(it.raw_catalog_number or it.catalog_number)
                if it.unit_cost is not None and base not in prices:
                    prices[base] = PriceFact(amount=float(it.unit_cost),
                                             source=f"Storeroom {room.name} unit cost ({it.raw_catalog_number})")
            if len(items) > MAX_STOCK_ROWS:
                break
    matches = None
    if items is not None:
        found = match_installed_base([d.device for d in devices], items)
        matches = {d.id: mt for d, mt in zip(devices, found)}
    history = store.work_orders.history_for_devices(s, [d.id for d in devices])

    parts: list[PartIn] = []
    for m, d in stored:
        pid = part_of.get(d.id)
        rec = life.get(pid) if pid else None
        option = None
        links = succ.get(pid, []) if pid else []
        if links:
            ln = links[0]
            srec = succ_life.get(ln.to_part_id)
            option = SuccessorOption(catalog_number=ln.catalog_number, vendor=ln.manufacturer, kind=ln.kind,
                                     source=ln.source_url, lifecycle_status=srec.status if srec else None)
        price = prices.get(option.catalog_number) if option else None
        cost = getattr(m, "downtime_cost_per_hour", None)
        parts.append(PartIn(
            device_id=str(d.id), machine_id=str(m.id), machine_name=m.name, device=d.device,
            lifecycle_status=rec.status if rec else None, lifecycle_source=rec.source_url if rec else None,
            spares=matches.get(d.id) if matches is not None else None, successor=option, successor_price=price,
            criticality=getattr(m, "criticality", None) or 3,
            downtime_cost_per_hour=float(cost) if cost is not None else None,
            failure_history=failure_history(history.get(d.id, ()), as_of=as_of)))
    return LineFacts(line_id=line.id, line_name=line.name, plant_id=line.plant_id, parts=parts)


def get_parts_loader() -> Callable[[Any, UUID, datetime], LineFacts]:
    """Overridable in tests. (session, line_id, as_of) -> LineFacts."""
    return load_line_parts


def get_roadmap_clock() -> Callable[[], datetime]:
    return lambda: datetime.now(timezone.utc)


def get_this_year() -> int:
    return datetime.now(timezone.utc).year


def get_roadmap_llm():
    """The provider, or None when none is configured (no summary then; the plan is complete without it)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


# ---- schemas --------------------------------------------------------------------------------------

class EstimateIn(BaseModel):
    cost: Optional[Range] = Field(default=None, description="Whole package cost; replaces the catalog sum")
    extra_cost: Optional[Range] = Field(default=None, description="Labour, engineering, panels: added to prices")
    downtime_hours: Optional[Range] = Field(default=None, description="Hours the line is down to cut over")
    note: Optional[str] = Field(default=None, max_length=500, description="Where the number came from")


class EstimateOut(EstimateIn):
    package_key: str
    updated_at: datetime


class ApprovalOut(BaseModel):
    decision: Decision
    note: Optional[str]
    decided_by: Optional[UUID]
    decided_at: datetime


class RoadmapFactOut(BaseModel):
    id: str
    label: str
    value: str


class ScenarioOut(BaseModel):
    id: UUID
    line_id: UUID
    name: str
    status: Status
    inputs: ScenarioIn
    plan: Plan
    calculator_version: str
    stale: bool = Field(default=False, description="A draft whose stored plan no longer matches the line's data")
    warnings: list[str] = Field(default_factory=list)
    summary: Optional[str]
    summary_model: Optional[str]
    summary_cites: list[RoadmapFactOut]
    summary_label: str = SUMMARY_LABEL
    approvals: Optional[list[ApprovalOut]] = None
    created_at: datetime
    updated_at: datetime


class LineRoadmapOut(BaseModel):
    line_id: UUID
    line_name: str
    plant_id: Optional[UUID]
    roadmap_id: Optional[UUID]
    as_of: datetime
    default_start_year: int
    packages: Packages
    estimates: list[EstimateOut]
    scenarios: list[ScenarioOut]
    calculator_version: str = CALCULATOR_VERSION
    source: str = ROADMAP_SOURCE
    label: str = MANUAL_LABEL


class CompareOut(BaseModel):
    rows: list[CompareRow]
    scenarios: list[ScenarioOut]


class RoadmapDecisionIn(BaseModel):
    decision: Decision
    note: Optional[str] = Field(default=None, max_length=1000)


class RoadmapSummaryOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed"]
    message: Optional[str]
    facts: list[RoadmapFactOut]
    scenario: ScenarioOut


class PlantLineOut(BaseModel):
    line_id: UUID
    line_name: str
    href: str
    scenario_id: Optional[UUID]
    scenario_name: Optional[str]
    status: Optional[Status]
    scenarios: int


class PlantRoadmapOut(BaseModel):
    plant_id: UUID
    plant_name: str
    lines: list[PlantLineOut]
    rollup: Rollup
    calculator_version: str = CALCULATOR_VERSION
    source: str = ROADMAP_SOURCE


# ---- helpers --------------------------------------------------------------------------------------

def _rng(p: Optional[tuple[float, float]]) -> Optional[Range]:
    return None if p is None else Range(low=p[0], high=p[1])


def _pair(r: Optional[Range]) -> Optional[tuple[float, float]]:
    if r is None:
        return None
    if r.low is None or r.high is None:
        raise HTTPException(422, "Give both low and high")
    return (float(r.low), float(r.high))


def _estimates(rows: Sequence[Any]) -> list[PackageEstimate]:
    return [PackageEstimate(key=e.package_key, cost=_rng(e.cost), extra_cost=_rng(e.extra_cost),
                            downtime_hours=_rng(e.downtime_hours), note=e.note) for e in rows]


def _packages(facts: LineFacts, est: Sequence[Any]) -> Packages:
    """Packages with the stored estimates; an estimate for a package that no longer exists is ignored."""
    keys = {p.key for p in build_packages(facts.parts).packages} if est else set()
    try:
        return build_packages(facts.parts, estimates=[e for e in _estimates(est) if e.key in keys])
    except RoadmapInputError as e:
        raise HTTPException(422, e.message) from None


def _plan(pk: Packages, inputs: ScenarioIn) -> tuple[Plan, list[str]]:
    """Plan a scenario; must-do / excluded packages that left the line are dropped with a warning."""
    keys = {p.key for p in pk.packages}
    gone = [k for k in (*inputs.must_do, *inputs.excluded) if k not in keys]
    if gone:
        inputs = inputs.model_copy(update={"must_do": [k for k in inputs.must_do if k in keys],
                                           "excluded": [k for k in inputs.excluded if k in keys]})
    try:
        return plan(pk, inputs), [f"Package {k} is no longer on this line and was left out" for k in gone]
    except RoadmapInputError as e:
        raise HTTPException(422, e.message) from None


def scenario_out(sc: Any, *, plan_: Optional[Plan] = None, warnings: Sequence[str] = (),
                 approvals: Optional[Sequence[Any]] = None) -> ScenarioOut:
    stored = Plan.model_validate(sc.result)
    shown = plan_ if plan_ is not None and sc.status == "draft" else stored
    return ScenarioOut(
        id=sc.id, line_id=sc.line_id, name=sc.name, status=sc.status, inputs=ScenarioIn.model_validate(sc.inputs),
        plan=shown, calculator_version=sc.calculator_version, stale=shown != stored, warnings=list(warnings),
        summary=sc.summary, summary_model=sc.summary_model,
        summary_cites=[RoadmapFactOut(**c) for c in sc.summary_cites], created_at=sc.created_at, updated_at=sc.updated_at,
        approvals=None if approvals is None else [ApprovalOut(decision=a.decision, note=a.note, decided_by=a.decided_by,
                                                              decided_at=a.decided_at) for a in approvals])


def _line_state(s: Any, line_id: UUID, loader: Callable, as_of: datetime) -> tuple[LineFacts, Any, Packages]:
    facts = loader(s, line_id, as_of)
    rm = _repo().get_for_line(s, line_id)
    est = _repo().estimates(s, rm.id) if rm else []
    return facts, rm, _packages(facts, est)


def _recompute_drafts(s: Any, roadmap_id: UUID, pk: Packages) -> None:
    for sc in _repo().list_scenarios(s, roadmap_id):
        if sc.status != "draft":
            continue
        p, _ = _plan(pk, ScenarioIn.model_validate(sc.inputs))
        if p != Plan.model_validate(sc.result):
            _repo().set_result(s, sc.id, result=p.model_dump(mode="json"), calculator_version=p.calculator_version)


def _line_out(s: Any, line_id: UUID, loader: Callable, as_of: datetime, year: int) -> LineRoadmapOut:
    facts, rm, pk = _line_state(s, line_id, loader, as_of)
    scenarios = []
    if rm:
        for sc in _repo().list_scenarios(s, rm.id):
            p, warn = _plan(pk, ScenarioIn.model_validate(sc.inputs)) if sc.status == "draft" else (None, [])
            scenarios.append(scenario_out(sc, plan_=p, warnings=warn))
    est = _repo().estimates(s, rm.id) if rm else []
    return LineRoadmapOut(
        line_id=facts.line_id, line_name=facts.line_name, plant_id=facts.plant_id, roadmap_id=rm.id if rm else None,
        as_of=as_of, default_start_year=year, packages=pk,
        estimates=[EstimateOut(package_key=e.package_key, cost=_rng(e.cost), extra_cost=_rng(e.extra_cost),
                               downtime_hours=_rng(e.downtime_hours), note=e.note, updated_at=e.updated_at) for e in est],
        scenarios=scenarios)


def _scenario_line(s: Any, scenario_id: UUID, loader: Callable, as_of: datetime) -> tuple[Any, Packages]:
    sc = _repo().get_scenario(s, scenario_id)
    _, _, pk = _line_state(s, sc.line_id, loader, as_of)
    return sc, pk


# ---- routes: line ---------------------------------------------------------------------------------

@router.get("/lines/{line_id}/roadmap", response_model=LineRoadmapOut)
def get_line_roadmap(line_id: UUID, principal=Depends(require("plant:read")), loader=Depends(get_parts_loader),
                     clock=Depends(get_roadmap_clock), year: int = Depends(get_this_year)) -> LineRoadmapOut:
    with tenant_db(principal) as s:
        return _line_out(s, line_id, loader, clock(), year)


def _set_estimate(principal: Any, line_id: UUID, key: str, body: Optional[EstimateIn], loader: Callable,
                  as_of: datetime, year: int) -> LineRoadmapOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        facts = loader(s, line_id, as_of)
        if key not in {p.key for p in build_packages(facts.parts).packages}:
            raise HTTPException(422, f"No package {key} on this line")
        rm = _repo().get_or_create(s, line_id)
        if body is None:
            _repo().clear_estimate(s, rm.id, key)
        else:
            if body.cost is not None and body.extra_cost is not None:
                raise HTTPException(422, "Give a whole package cost or an extra cost on top of prices, not both")
            for name, r in (("cost", body.cost), ("extra cost", body.extra_cost), ("cutover hours", body.downtime_hours)):
                if r is not None:
                    try:
                        r.check(name)
                    except ValueError as e:
                        raise HTTPException(422, str(e)) from None
            _repo().set_estimate(s, rm.id, key, cost=_pair(body.cost), extra_cost=_pair(body.extra_cost),
                                 downtime_hours=_pair(body.downtime_hours), note=(body.note or "").strip() or None)
        _recompute_drafts(s, rm.id, _packages(facts, _repo().estimates(s, rm.id)))
        return _line_out(s, line_id, lambda *_: facts, as_of, year)


@router.put("/lines/{line_id}/roadmap/packages/{key}/estimate", response_model=LineRoadmapOut)
def put_package_estimate(line_id: UUID, body: EstimateIn, key: str = Path(pattern=KEY_PATTERN),
                         principal=Depends(require("plant:write")), loader=Depends(get_parts_loader),
                         clock=Depends(get_roadmap_clock), year: int = Depends(get_this_year)) -> LineRoadmapOut:
    return _set_estimate(principal, line_id, key, body, loader, clock(), year)


@router.delete("/lines/{line_id}/roadmap/packages/{key}/estimate", response_model=LineRoadmapOut)
def delete_package_estimate(line_id: UUID, key: str = Path(pattern=KEY_PATTERN),
                            principal=Depends(require("plant:write")), loader=Depends(get_parts_loader),
                            clock=Depends(get_roadmap_clock), year: int = Depends(get_this_year)) -> LineRoadmapOut:
    return _set_estimate(principal, line_id, key, None, loader, clock(), year)


@router.post("/lines/{line_id}/roadmap/scenarios", response_model=ScenarioOut, status_code=201)
def create_scenario(line_id: UUID, body: ScenarioIn, principal=Depends(require("plant:write")),
                    loader=Depends(get_parts_loader), clock=Depends(get_roadmap_clock)) -> ScenarioOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        _, _, pk = _line_state(s, line_id, loader, clock())
        p, warn = _plan(pk, body)
        rm = _repo().get_or_create(s, line_id)
        sc = _repo().create_scenario(s, rm.id, name=body.name, inputs=body.model_dump(mode="json"),
                                     result=p.model_dump(mode="json"), calculator_version=p.calculator_version)
        return scenario_out(sc, warnings=warn, approvals=[])


@router.get("/lines/{line_id}/roadmap/compare", response_model=CompareOut)
def compare_scenarios(line_id: UUID, ids: str = Query(description="Comma separated scenario ids (2 to 4)"),
                      principal=Depends(require("plant:read")), loader=Depends(get_parts_loader),
                      clock=Depends(get_roadmap_clock)) -> CompareOut:
    try:
        wanted = list(dict.fromkeys(UUID(x.strip()) for x in ids.split(",") if x.strip()))
    except ValueError:
        raise HTTPException(422, "ids must be scenario ids separated by commas") from None
    if not 1 <= len(wanted) <= MAX_COMPARE:
        raise HTTPException(422, f"Compare 1 to {MAX_COMPARE} scenarios")
    with tenant_db(principal) as s:
        _, _, pk = _line_state(s, line_id, loader, clock())
        outs = []
        for sid in wanted:
            sc = _repo().get_scenario(s, sid)
            if str(sc.line_id) != str(line_id):
                raise HTTPException(422, "Every scenario must belong to this line")
            p, warn = _plan(pk, ScenarioIn.model_validate(sc.inputs)) if sc.status == "draft" else (None, [])
            outs.append(scenario_out(sc, plan_=p, warnings=warn))
    return CompareOut(rows=compare([o.plan for o in outs]), scenarios=outs)


# ---- routes: scenario -----------------------------------------------------------------------------

@router.get("/roadmap-scenarios/{scenario_id}", response_model=ScenarioOut)
def get_scenario(scenario_id: UUID, principal=Depends(require("plant:read"))) -> ScenarioOut:
    with tenant_db(principal) as s:
        sc = _repo().get_scenario(s, scenario_id)
        return scenario_out(sc, approvals=_repo().approvals(s, scenario_id))


@router.put("/roadmap-scenarios/{scenario_id}", response_model=ScenarioOut)
def update_scenario(scenario_id: UUID, body: ScenarioIn, principal=Depends(require("plant:write")),
                    loader=Depends(get_parts_loader), clock=Depends(get_roadmap_clock)) -> ScenarioOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        cur, pk = _scenario_line(s, scenario_id, loader, clock())
        if cur.status != "draft":
            _repo().update_scenario(s, scenario_id, name=body.name, inputs={}, result={},
                                    calculator_version=CALCULATOR_VERSION)       # raises the 409 transition error
        p, warn = _plan(pk, body)
        sc = _repo().update_scenario(s, scenario_id, name=body.name, inputs=body.model_dump(mode="json"),
                                     result=p.model_dump(mode="json"), calculator_version=p.calculator_version)
        return scenario_out(sc, warnings=warn, approvals=_repo().approvals(s, scenario_id))


@router.delete("/roadmap-scenarios/{scenario_id}", status_code=204)
def delete_scenario(scenario_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        _repo().delete_scenario(s, scenario_id)
    return Response(status_code=204)


@router.post("/roadmap-scenarios/{scenario_id}/decision", response_model=ScenarioOut)
def decide_scenario(scenario_id: UUID, body: RoadmapDecisionIn, principal=Depends(require("plant:write"))) -> ScenarioOut:
    _need(principal, "plant:write")
    note = (body.note or "").strip() or None
    if body.decision in ("rejected", "withdrawn") and not note:
        raise HTTPException(422, f"Say why the scenario is {body.decision}")
    with tenant_db(principal) as s:
        sc = _repo().decide(s, scenario_id, body.decision, note=note)
        return scenario_out(sc, approvals=_repo().approvals(s, scenario_id))


def _money(v: Optional[float]) -> str:
    return "not known" if v is None else f"{v:,.0f}"


def summary_facts(p: Plan, scope: str) -> list[RoadmapFactOut]:
    """The numbers the AI may cite, straight from the plan. Pure."""
    out: list[tuple[str, str]] = [
        ("Scope", scope),
        ("Line risk now (points)" if scope != "plant" else "Plant risk now (points)", str(p.risk_now)),
        (f"Risk at the end of {p.years[-1].year} (points)", str(p.risk_end)),
        ("Total spend, low end", _money(p.total_spend.low)),
        ("Total spend, high end", _money(p.total_spend.high)),
        ("Years", f"{p.years[0].year} to {p.years[-1].year}"),
        ("Packages funded", str(len(p.scheduled))),
        ("Packages not funded within the caps", str(len(p.unfunded))),
        ("Packages still needing a cost estimate", str(len(p.needs_estimate))),
    ]
    out += [(f"Spend in {y.year}, high end", _money(y.spend.high)) for y in p.years]
    out += [(f"Budget cap {y.year}", _money(y.budget)) for y in p.years]
    for s in p.scheduled[:5]:
        out.append((f"Package in {s.year}: {s.label}", f"up to {_money(s.cost.high)}, removes {s.risk_reduction} risk points"))
    return [RoadmapFactOut(id=f"F{i}", label=label, value=value) for i, (label, value) in enumerate(out, start=1)]


@router.post("/roadmap-scenarios/{scenario_id}/summary", response_model=RoadmapSummaryOut)
def summarize_scenario(scenario_id: UUID, principal=Depends(require("ai:use")), llm=Depends(get_roadmap_llm)) -> RoadmapSummaryOut:
    from ai.features.roadmap_summary import Fact, summarize

    _need(principal, "ai:use", "plant:write")
    with tenant_db(principal) as s:
        sc = _repo().get_scenario(s, scenario_id)
        line = _line_name(s, sc.line_id)
    p = Plan.model_validate(sc.result)
    facts = summary_facts(p, line)
    started = time.monotonic()
    res = summarize(llm, [Fact(f.id, f.label, f.value) for f in facts], scope=line)
    _log_usage(principal, res.model, res.usage, int((time.monotonic() - started) * 1000))
    with tenant_db(principal) as s:
        if res.ai_status == "ok":
            sc = _repo().set_summary(s, scenario_id, text=res.text, model=res.model,
                                     cites=[{"id": c.id, "label": c.label, "value": c.value} for c in res.cites])
        else:
            sc = _repo().get_scenario(s, scenario_id)
        out = scenario_out(sc, approvals=_repo().approvals(s, scenario_id))
    return RoadmapSummaryOut(ai_status=res.ai_status, message=res.message, facts=facts, scenario=out)


def _line_name(s: Any, line_id: UUID) -> str:
    import store

    return store.lines.get(s, line_id).name


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.roadmap_summary import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


# ---- routes: plant roll-up ------------------------------------------------------------------------

def _plant(s: Any, plant_id: UUID) -> PlantRoadmapOut:
    import store

    plant = store.plants.get(s, plant_id)                       # 404 for another tenant's plant
    rows = _repo().plant_lines(s, plant_id)
    picked: list[tuple[str, str, Plan]] = []
    lines: list[PlantLineOut] = []
    for r in rows:
        sc = r.scenario
        lines.append(PlantLineOut(line_id=r.line_id, line_name=r.line_name, href=f"/lines/{r.line_id}/roadmap",
                                  scenario_id=sc.id if sc else None, scenario_name=sc.name if sc else None,
                                  status=sc.status if sc else None, scenarios=r.scenarios))
        if sc is not None:
            picked.append((str(r.line_id), r.line_name, Plan.model_validate(sc.result)))
    return PlantRoadmapOut(plant_id=plant.id, plant_name=plant.name, lines=lines, rollup=rollup(picked))


@router.get("/plants/{plant_id}/roadmap", response_model=PlantRoadmapOut)
def get_plant_roadmap(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantRoadmapOut:
    with tenant_db(principal) as s:
        return _plant(s, plant_id)


# ---- export: one page PDF and a workbook ----------------------------------------------------------

@dataclass
class ExportModel:
    title: str
    subtitle: str
    status: str
    years: list[tuple[int, Optional[float], Optional[float], float, int]]   # year, spend low, high, budget, risk end
    risk_now: int
    risk_end: int
    total_spend: Range
    packages: list[tuple[str, str, int, Optional[float], Optional[float], int]]  # where, label, year, low, high, pts
    unfunded: list[tuple[str, str]]
    assumptions: list[str]
    summary: Optional[str]
    approvals: list[str]
    lines: list[tuple[str, str, int, int, Optional[float]]] = field(default_factory=list)


def _line_export(sc: Any, line: str, approvals: Sequence[Any]) -> ExportModel:
    p = Plan.model_validate(sc.result)
    return ExportModel(
        title=f"{line}: controls obsolescence and capex roadmap", subtitle=f"Scenario {sc.name} · {p.calculator_version}",
        status=sc.status,
        years=[(y.year, y.spend.low, y.spend.high, y.budget, y.risk_end) for y in p.years],
        risk_now=p.risk_now, risk_end=p.risk_end, total_spend=p.total_spend,
        packages=[(line, s.label, s.year, s.cost.low, s.cost.high, s.risk_reduction)
                  for s in sorted(p.scheduled, key=lambda s: (-s.risk_reduction, s.year, s.key))],
        unfunded=[(u.label, u.reason) for u in (*p.unfunded, *p.needs_estimate)],
        assumptions=list(p.assumptions), summary=sc.summary,
        approvals=[f"{a.decision} {a.decided_at:%Y-%m-%d}" + (f": {a.note}" if a.note else "") for a in approvals])


def _plant_export(out: PlantRoadmapOut) -> ExportModel:
    r = out.rollup
    return ExportModel(
        title=f"{out.plant_name}: controls obsolescence and capex roadmap (plant roll-up)",
        subtitle=f"{len(r.lines)} of {len(out.lines)} lines with a scenario · {r.calculator_version}", status="roll-up",
        years=[(y.year, y.spend.low, y.spend.high, 0.0, y.risk_end) for y in r.years],
        risk_now=r.risk_now, risk_end=r.risk_end, total_spend=r.total_spend,
        packages=[(t.line_name, t.label, t.year, t.cost.low, t.cost.high, t.risk_reduction) for t in r.top_packages],
        unfunded=[(x.line_name, "No scenario yet") for x in out.lines if x.scenario_id is None],
        assumptions=["Each line contributes its approved scenario, else its newest draft; rejected ones are left out.",
                     "A line holds its risk before its first plan year and after its last.",
                     "Risk points from rules.risk; spend from catalog or storeroom prices and entered estimates.",
                     "Planning estimates in the plant's own currency, not guarantees."],
        summary=None, approvals=[],
        lines=[(x.line_name, x.scenario, x.risk_now, x.risk_end, x.total_spend.high) for x in r.lines])


def render_xlsx(m: ExportModel) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    bold = Font(bold=True)
    rows: list[tuple[Any, Any]] = [
        (m.title, None), (m.subtitle, None), ("Status", m.status), ("Risk now (points)", m.risk_now),
        ("Risk at the end (points)", m.risk_end), ("Total spend, low", m.total_spend.low),
        ("Total spend, high", m.total_spend.high),
    ]
    if m.summary:
        rows += [("Executive summary (AI suggestion, needs review)", m.summary)]
    rows += [("Decision", a) for a in m.approvals]
    for r in rows:
        ws.append(list(r))
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 80
    if m.lines:
        ws.append([])
        ws.append(["Line", "Scenario", "Risk now", "Risk end", "Spend high"])
        for ln in m.lines:
            ws.append(list(ln))
    y = wb.create_sheet("Years")
    y.append(["Year", "Spend low", "Spend high", "Budget cap", "Risk at year end"])
    for row in m.years:
        y.append(list(row))
    pk = wb.create_sheet("Packages")
    pk.append(["Line", "Package", "Year", "Cost low", "Cost high", "Risk points removed"])
    for row in m.packages:
        pk.append(list(row))
    for label, why in m.unfunded:
        pk.append([label, why])
    a = wb.create_sheet("Assumptions")
    a.append(["Assumption"])
    for x in m.assumptions:
        a.append([x])
    a.column_dimensions["A"].width = 120
    for sheet in (y, pk, a):
        for c in sheet[1]:
            c.font = bold
        sheet.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _chart(m: ExportModel, width: float, height: float, kind: str):
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.linecharts import HorizontalLineChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors

    d = Drawing(width, height)
    if kind == "risk":
        c = HorizontalLineChart()
        c.data = [[m.risk_now] + [y[4] for y in m.years]]
        c.categoryAxis.categoryNames = ["Now"] + [str(y[0]) for y in m.years]
        c.lines[0].strokeColor = colors.HexColor("#b45309")
        c.lines[0].strokeWidth = 2
        title = "Risk points at year end"
    else:
        c = VerticalBarChart()
        c.data = [[y[2] or 0 for y in m.years]]
        c.categoryAxis.categoryNames = [str(y[0]) for y in m.years]
        c.bars[0].fillColor = colors.HexColor("#475569")
        title = "Spend by year (high end)"
    c.x, c.y, c.width, c.height = 40, 20, width - 55, height - 45
    c.valueAxis.valueMin = 0
    c.valueAxis.labels.fontSize = 7
    c.categoryAxis.labels.fontSize = 7
    d.add(c)
    d.add(String(40, height - 12, title, fontSize=9, fontName="Helvetica-Bold"))
    return d


def render_pdf(m: ExportModel) -> bytes:
    """One landscape A4 page: headline numbers, two charts, top packages, assumptions."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from xml.sax.saxutils import escape

    page = landscape(A4)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm,
                            bottomMargin=10 * mm, title=m.title, author="Racklore")
    h = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=14, leading=17)
    small = ParagraphStyle("s", fontName="Helvetica", fontSize=7.5, leading=9.5)
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=8.5, leading=11)
    width = page[0] - 24 * mm
    story: list[Any] = [Paragraph(escape(m.title), h),
                        Paragraph(escape(f"{m.subtitle} · status: {m.status}"), small), Spacer(1, 4)]
    tiles = Table([[f"Risk now: {m.risk_now} points", f"Risk at the end: {m.risk_end} points",
                    f"Total spend: {_money(m.total_spend.low)} to {_money(m.total_spend.high)}",
                    f"Packages funded: {len(m.packages)}"]], colWidths=[width / 4] * 4)
    tiles.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 9),
                               ("BOX", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.lightgrey),
                               ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f5f5f4"))]))
    story += [tiles, Spacer(1, 4)]
    if m.summary:
        story.append(Paragraph("<b>Executive summary</b> (AI suggestion · needs review · every number cited): "
                               + escape(m.summary[:900]), body))
        story.append(Spacer(1, 3))
    charts = Table([[_chart(m, width / 2 - 6, 66 * mm, "risk"), _chart(m, width / 2 - 6, 66 * mm, "spend")]],
                   colWidths=[width / 2] * 2)
    story += [charts, Spacer(1, 3)]
    rows = [["Where", "Package", "Year", "Cost (low to high)", "Risk points removed"]]
    rows += [[escape(w)[:30], Paragraph(escape(label)[:140], small), str(y), f"{_money(lo)} to {_money(hi)}", str(pts)]
             for w, label, y, lo, hi, pts in m.packages[:7]]
    more = len(m.packages) - 7
    if more > 0:
        rows.append(["", f"and {more} more (see the workbook)", "", "", ""])
    t = Table(rows, colWidths=[width * 0.16, width * 0.5, width * 0.07, width * 0.15, width * 0.12], repeatRows=1)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("FONT", (0, 1), (-1, -1), "Helvetica", 7.5),
                           ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 3)]
    tail = [f"Not funded or no cost yet: {len(m.unfunded)}" + (" (" + "; ".join(escape(a) for a, _ in m.unfunded[:3]) + ")"
                                                              if m.unfunded else "")]
    tail += [f"Decision: {escape(a)}" for a in m.approvals[-2:]]
    tail.append("Assumptions: " + " ".join(escape(a) for a in m.assumptions))
    tail.append("Read-only planning output: estimates from fixed rules and entered numbers, not guarantees; no part is "
                "declared compatible or safe to install here.")
    story += [Paragraph(x, small) for x in tail]
    doc.build([KeepInFrame(width, page[1] - 20 * mm, story, mode="shrink")])
    return buf.getvalue()


def _file(m: ExportModel, fmt: Format, stem: str) -> Response:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in stem).strip("-")[:60] or "roadmap"
    if fmt == "pdf":
        data, media = render_pdf(m), "application/pdf"
    else:
        data, media = render_xlsx(m), XLSX_TYPE
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{safe}-roadmap.{fmt}"'})


_EXPORT = {200: {"description": "The roadmap", "content": {"application/pdf": {}, XLSX_TYPE: {}}}}


@router.get("/roadmap-scenarios/{scenario_id}/export", response_class=Response, responses=_EXPORT)
def export_scenario(scenario_id: UUID, format: Format = Query(default="pdf"),  # noqa: A002
                    principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        sc = _repo().get_scenario(s, scenario_id)
        line = _line_name(s, sc.line_id)
        approvals = _repo().approvals(s, scenario_id)
    return _file(_line_export(sc, line, approvals), format, line)


@router.get("/plants/{plant_id}/roadmap/export", response_class=Response, responses=_EXPORT)
def export_plant_roadmap(plant_id: UUID, format: Format = Query(default="pdf"),  # noqa: A002
                         principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        out = _plant(s, plant_id)
    return _file(_plant_export(out), format, out.plant_name)


__all__ = ["LineFacts", "get_parts_loader", "get_roadmap_clock", "get_roadmap_llm", "get_this_year",
           "load_line_parts", "render_pdf", "render_xlsx", "router", "scenario_out", "summary_facts"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
DecisionIn = RoadmapDecisionIn
FactOut = RoadmapFactOut
SummaryOut = RoadmapSummaryOut
