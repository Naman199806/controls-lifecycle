"""Obsolescence and capex roadmap (brief 99): migration packages, cost, risk before/after, a budget plan.

Deterministic. No LLM, no clock, no I/O beyond the cached rule and weight files. Every number comes from an
input a person can see (a catalog or storeroom price, an entered estimate, a lifecycle record, a work order)
or from a fixed rule named here; the output lists the assumptions it used.

    package        = the at-risk parts (end of life, discontinued) of one machine that share a rack (parent
                     chassis) and a product family (catalog prefix): they are migrated in one outage
    successor      = the successor given by the caller (catalog link with its source), else a cited
                     ``successor_link`` rule; its verdict is ``rules.evaluate_replacement`` (never assumed)
    cost           = entered package cost (low, high), else the sum of successor prices + entered extra
                     cost (labour, engineering); a package with an unpriced part and no entered cost has no
                     cost and is listed as "needs an estimate", never given a made-up number
    cutover hours  = entered, else the worst part's default from CUTOVER_HOURS (by successor kind)
    risk before    = rules.score_device for each part as installed (lifecycle, spares, failures, cost of
                     downtime, criticality); package risk = the sum of its parts' points
    risk after     = rules.score_device for the successor (its lifecycle status, active when not known),
                     one spare bought with the package, no failure history yet, same criticality and cost
    plan           = must-do packages first (in their earliest year, even over budget, flagged), then the rest
                     by risk reduction per unit of high-end cost (ties: key), each in the earliest year whose
                     cap still fits its high-end cost; optional carry-over of unspent budget

These are planning estimates; they never say a part is compatible or safe to install.
"""
from __future__ import annotations

import hashlib
from typing import Iterable, Literal, Optional, Sequence

from parser import Device, Match
from pydantic import BaseModel, ConfigDict, Field, computed_field

from .engine import evaluate_replacement
from .loader import RuleSet, default_rules
from .models import CandidatePart, Context, SuccessorLinkRule, Verdict
from .payback import Range
from .risk import FailureHistory, RiskWeights, default_risk_weights, score_device

CALCULATOR_VERSION = "roadmap-1.0"
ROADMAP_SOURCE = ("Risk points from rules.risk (data/risk_weights.yml); successor verdicts from rules.evaluate_replacement "
                  "with cited rules; costs from catalog/storeroom prices or entered estimates; ordering by risk "
                  "reduction per unit of cost under yearly budget caps (greedy benefit/cost ranking, as in standard "
                  "capital rationing). Planning estimates, not guarantees.")
AT_RISK: frozenset[str] = frozenset({"end_of_life", "discontinued"})
SuccessorKind = Literal["drop_in", "needs_program_change", "needs_rewire", "needs_migration", "unknown"]
CUTOVER_SOURCE = "Racklore planning default by successor kind (brief 99); enter your own estimate to replace it"
CUTOVER_HOURS: dict[str, Range] = {
    "drop_in": Range(low=1, high=2),
    "needs_program_change": Range(low=4, high=8),
    "needs_rewire": Range(low=8, high=16),
    "needs_migration": Range(low=16, high=40),
    "unknown": Range(low=16, high=40),
}
_KIND_ORDER = ("drop_in", "needs_program_change", "needs_rewire", "needs_migration", "unknown")
MAX_YEARS = 10
MAX_PARTS = 5000
MAX_PREVENTS = 10
TOP_PACKAGES = 10


class RoadmapInputError(ValueError):
    """An input the planner cannot use (unknown package key, budget list of the wrong length, negative money).
    The API answers 422 with the message."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---- inputs ---------------------------------------------------------------------------------------

class SuccessorOption(_Frozen):
    catalog_number: str = Field(min_length=1)
    vendor: Optional[str] = None
    kind: SuccessorKind = "unknown"
    source: str = Field(min_length=1, description="Where the successor link comes from (URL or rule)")
    lifecycle_status: Optional[str] = None


class PriceFact(_Frozen):
    amount: float = Field(ge=0)
    source: str = Field(min_length=1, description="e.g. 'Storeroom unit cost (MAIN, row 12)'")


class PartIn(BaseModel):
    """One installed part with the facts the roadmap needs. ``device`` is the parser's Device."""
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    device_id: Optional[str] = None
    machine_id: str
    machine_name: str
    device: Device
    lifecycle_status: Optional[str] = None
    lifecycle_source: Optional[str] = None
    spares: Optional[Match] = None
    successor: Optional[SuccessorOption] = None
    successor_price: Optional[PriceFact] = None
    criticality: int = 3
    downtime_cost_per_hour: Optional[float] = None
    failure_history: Optional[FailureHistory] = None


class PackageEstimate(_Frozen):
    """What a person entered for one package. ``cost`` replaces the catalog sum; ``extra_cost`` adds to it."""
    key: str
    cost: Optional[Range] = None
    extra_cost: Optional[Range] = None
    downtime_hours: Optional[Range] = None
    note: Optional[str] = Field(default=None, max_length=500)


class ScenarioIn(_Frozen):
    name: str = Field(min_length=1, max_length=120)
    start_year: int = Field(ge=2000, le=2100)
    years: int = Field(ge=1, le=MAX_YEARS)
    budgets: list[float] = Field(description="Budget cap per year, one per year from start_year")
    must_do: list[str] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    carry_over: bool = False


# ---- outputs --------------------------------------------------------------------------------------

class RoadmapRuleVerdictOut(_Frozen):
    result: str
    reasons: list[str]
    rule_ids: list[str]
    citations: list[dict]
    label: str = "Rule verdict"


class PartPlan(_Frozen):
    device_id: Optional[str]
    device_name: str
    catalog_number: str
    vendor: str
    slot: Optional[int]
    is_controller: bool
    lifecycle_status: str
    lifecycle_source: Optional[str]
    successor: Optional[SuccessorOption]
    verdict: Optional[RoadmapRuleVerdictOut]
    price: Optional[PriceFact]
    risk_before: int
    risk_after: int


class Package(_Frozen):
    model_config = ConfigDict(frozen=True, extra="ignore")     # "value" is computed, ignored on the way in

    key: str
    label: str
    machine_id: str
    machine_name: str
    family: str
    rack: str
    parts: list[PartPlan]
    cost: Optional[Range]
    cost_basis: Literal["entered", "catalog", "missing"]
    cost_sources: list[str]
    cost_missing: list[str]
    downtime_hours: Range
    downtime_basis: Literal["entered", "default"]
    risk_before: int
    risk_after: int
    risk_reduction: int
    failures: int
    failure_downtime_minutes: int
    prevents: list[str] = Field(description="Failure work orders on these parts that the package would retire")
    note: Optional[str] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def value(self) -> Optional[float]:
        """Risk points removed per 1,000 of high-end cost (None without a cost)."""
        if self.cost is None or self.cost.high is None:
            return None
        return self.risk_reduction / max(self.cost.high, 1.0) * 1000


class Packages(_Frozen):
    packages: list[Package]
    other_risk: int = Field(description="Risk points of scored parts that are not in any package")
    risk_now: int
    weights_version: str
    assumptions: list[str]
    calculator_version: str = CALCULATOR_VERSION


class Scheduled(_Frozen):
    key: str
    label: str
    year: int
    cost: Range
    risk_reduction: int
    reason: str


class Unscheduled(_Frozen):
    key: str
    label: str
    reason: str


class YearPlan(_Frozen):
    year: int
    budget: float
    available: float
    spend: Range
    packages: list[str]
    over_budget: bool
    risk_end: int


class RiskPoint(_Frozen):
    label: str
    year: Optional[int]
    risk: int


class Plan(_Frozen):
    name: str
    start_year: int
    years: list[YearPlan]
    scheduled: list[Scheduled]
    unfunded: list[Unscheduled]
    needs_estimate: list[Unscheduled]
    excluded: list[str]
    risk_curve: list[RiskPoint]
    risk_now: int
    risk_end: int
    total_spend: Range
    assumptions: list[str]
    calculator_version: str = CALCULATOR_VERSION
    source: str = ROADMAP_SOURCE


class CompareRow(_Frozen):
    name: str
    total_spend: Range
    risk_now: int
    risk_end: int
    risk_reduction: int
    funded: int
    unfunded: int
    needs_estimate: int
    first_year: int
    last_year: int


class RollupLine(_Frozen):
    line_id: str
    line_name: str
    scenario: str
    risk_now: int
    risk_end: int
    total_spend: Range


class RollupYear(_Frozen):
    year: int
    spend: Range
    risk_end: int


class RollupPackage(_Frozen):
    line_id: str
    line_name: str
    key: str
    label: str
    year: int
    cost: Range
    risk_reduction: int


class Rollup(_Frozen):
    lines: list[RollupLine]
    years: list[RollupYear]
    risk_now: int
    risk_end: int
    total_spend: Range
    top_packages: list[RollupPackage]
    calculator_version: str = CALCULATOR_VERSION


# ---- packages -------------------------------------------------------------------------------------

def _status(value: Optional[str]) -> str:
    s = (value or "unknown").strip().lower().replace(" ", "_")
    return s if s in ("active", "active_mature", "end_of_life", "discontinued") else "unknown"


def _family(catalog: str) -> str:
    return catalog.split("-", 1)[0] if "-" in catalog else catalog


def _rack(d: Device) -> str:
    """The chassis a part sits in: its parent module; a controller with no parent sits in its local chassis
    (L5X exports name it "Local"); any other part with no parent is its own rack."""
    parent = (d.parent or "").strip()
    if parent:
        return parent
    return "Local" if d.is_controller else d.name


def _key(machine_id: str, rack: str, family: str) -> str:
    return "pkg-" + hashlib.sha1(f"{machine_id}|{rack}|{family}".encode()).hexdigest()[:12]


def _rule_successor(d: Device, rules: RuleSet) -> Optional[SuccessorOption]:
    for loaded in rules.rules:
        r = loaded.rule
        if isinstance(r, SuccessorLinkRule) and r.catalog == d.catalog_number and \
                r.vendor.strip().casefold() == (d.vendor or "").strip().casefold():
            return SuccessorOption(catalog_number=r.successor_catalog, vendor=r.vendor, kind="unknown",
                                   source=str(r.source_url))
    return None


def _verdict(d: Device, succ: SuccessorOption, ctx: Context, rules: RuleSet) -> RoadmapRuleVerdictOut:
    v: Verdict = evaluate_replacement(
        d, CandidatePart(catalog_number=succ.catalog_number, vendor=succ.vendor or d.vendor), ctx, rules=rules)
    return RoadmapRuleVerdictOut(result=v.result, reasons=list(v.reasons), rule_ids=list(v.rule_ids),
                      citations=[c.model_dump() for c in v.citations])


def _score(p: PartIn, w: RiskWeights) -> int:
    return score_device(p.device, _status(p.lifecycle_status), p.spares, p.criticality, p.downtime_cost_per_hour,
                        failure_history=p.failure_history, weights=w).score


def _score_after(p: PartIn, succ: Optional[SuccessorOption], w: RiskWeights, spares_included: bool) -> int:
    cat = succ.catalog_number if succ else p.device.catalog_number
    new = Device(name=p.device.name, catalog_number=cat, series=None, raw_catalog_number=cat,
                 vendor=(succ.vendor if succ and succ.vendor else p.device.vendor), firmware=None,
                 parent=p.device.parent, slot=p.device.slot, address=None, keying=None,
                 is_controller=p.device.is_controller)
    status = _status(succ.lifecycle_status) if succ and succ.lifecycle_status else "active"
    if status == "unknown":
        status = "active"
    spare = Match(device_name=new.name, catalog_number=cat, series=None, match_type="exact",
                  qty_available=1) if spares_included else None
    return score_device(new, status, spare, p.criticality, p.downtime_cost_per_hour, weights=w).score


def _sum(ranges: Iterable[Range]) -> Range:
    lo = hi = 0.0
    for r in ranges:
        lo += r.low or 0.0
        hi += r.high or 0.0
    return Range(low=round(lo, 2), high=round(hi, 2))


def _check(r: Optional[Range], name: str) -> None:
    if r is None:
        return
    try:
        r.check(name)
    except ValueError as e:
        raise RoadmapInputError(str(e), field=name) from None


def build_packages(parts: Sequence[PartIn], *, estimates: Sequence[PackageEstimate] = (),
                   rules: Optional[RuleSet] = None, weights: Optional[RiskWeights] = None,
                   spares_included: bool = True) -> Packages:
    """Group the line's at-risk parts into migration packages with cost, cutover time and risk before/after."""
    if len(parts) > MAX_PARTS:
        raise RoadmapInputError(f"at most {MAX_PARTS} parts per roadmap", field="parts")
    rules = default_rules() if rules is None else rules
    w = weights or default_risk_weights()
    groups: dict[str, list[PartIn]] = {}
    meta: dict[str, tuple[str, str, str, str]] = {}
    other = 0
    controllers: dict[str, Device] = {}
    for p in parts:
        if p.device.is_controller:
            prev = controllers.get(p.machine_id)
            if prev is None or (p.device.name, p.device.catalog_number) < (prev.name, prev.catalog_number):
                controllers[p.machine_id] = p.device
    for p in parts:
        if _status(p.lifecycle_status) not in AT_RISK:
            other += _score(p, w)
            continue
        rack = _rack(p.device)
        fam = _family(p.device.catalog_number)
        key = _key(p.machine_id, rack, fam)
        groups.setdefault(key, []).append(p)
        meta[key] = (p.machine_id, p.machine_name, rack, fam)

    by_key = {e.key: e for e in estimates}
    unknown = sorted(set(by_key) - set(groups))
    if unknown:
        raise RoadmapInputError(f"no package with key {unknown[0]} on this line", field="key")
    for e in estimates:
        _check(e.cost, "cost")
        _check(e.extra_cost, "extra_cost")
        _check(e.downtime_hours, "downtime_hours")

    out: list[Package] = []
    for key, members in groups.items():
        machine_id, machine_name, rack, fam = meta[key]
        ctrl = controllers.get(machine_id)
        ctx = Context(controller_firmware=ctrl.firmware, controller_catalog=ctrl.catalog_number) if ctrl else Context()
        plans: list[PartPlan] = []
        prevents: list[str] = []
        failures = minutes = 0
        for p in sorted(members, key=lambda x: (not x.device.is_controller, x.device.slot if x.device.slot is not None
                                                 else 10_000, x.device.name, x.device_id or "")):
            succ = p.successor or _rule_successor(p.device, rules)
            plans.append(PartPlan(
                device_id=p.device_id, device_name=p.device.name, catalog_number=p.device.catalog_number,
                vendor=p.device.vendor, slot=p.device.slot, is_controller=p.device.is_controller,
                lifecycle_status=_status(p.lifecycle_status), lifecycle_source=p.lifecycle_source, successor=succ,
                verdict=_verdict(p.device, succ, ctx, rules) if succ else None, price=p.successor_price,
                risk_before=_score(p, w), risk_after=_score_after(p, succ, w, spares_included)))
            if p.failure_history:
                failures += p.failure_history.failures
                minutes += p.failure_history.downtime_minutes
                prevents += [c for c in p.failure_history.citations if c not in prevents]
        est = by_key.get(key)
        missing = [x.catalog_number for x in plans if x.price is None]
        if est and est.cost is not None:
            cost, basis = est.cost, "entered"
            sources = [f"Entered estimate{': ' + est.note if est.note else ''}"]
        elif not missing:
            prices = [Range.point(x.price.amount) for x in plans if x.price]
            extra = est.extra_cost if est and est.extra_cost else None
            cost = _sum(prices + ([extra] if extra else []))
            basis = "catalog"
            sources = [f"{x.successor.catalog_number if x.successor else x.catalog_number}: {x.price.source}"
                       for x in plans if x.price]
            if extra:
                sources.append(f"Entered extra cost (labour, engineering){': ' + est.note if est and est.note else ''}")
        else:
            cost, basis, sources = None, "missing", []
        if est and est.downtime_hours is not None:
            hours, hbasis = est.downtime_hours, "entered"
        else:
            kinds = [x.successor.kind if x.successor else "unknown" for x in plans]
            worst = max(kinds, key=_KIND_ORDER.index)
            hours, hbasis = CUTOVER_HOURS[worst], "default"
        lead = next((x for x in plans if x.is_controller), plans[0])
        target = lead.successor.catalog_number if lead.successor else "successor to choose"
        label = f"{machine_name}: {lead.catalog_number} → {target} ({fam} rack {rack}" + \
                (f", {len(plans)} parts)" if len(plans) > 1 else ")")
        before = sum(x.risk_before for x in plans)
        after = sum(x.risk_after for x in plans)
        out.append(Package(
            key=key, label=label, machine_id=machine_id, machine_name=machine_name, family=fam, rack=rack,
            parts=plans, cost=cost, cost_basis=basis, cost_sources=sources, cost_missing=missing,
            downtime_hours=hours, downtime_basis=hbasis, risk_before=before, risk_after=after,
            risk_reduction=before - after, failures=failures, failure_downtime_minutes=minutes,
            prevents=prevents[:MAX_PREVENTS], note=est.note if est else None))
    out.sort(key=lambda p: (-p.risk_reduction, p.machine_name, p.key))
    risk_now = sum(p.risk_before for p in out) + other
    assumptions = [
        "Risk points come from rules.risk; a package's risk is the sum of its parts' points.",
        "After migration a part is scored with its successor's lifecycle status (active when not recorded), "
        "no failure history yet and the same criticality and downtime cost.",
        "Each package buys one spare per new catalog number." if spares_included
        else "Packages buy no spares; the successor counts as having no spare on the shelf.",
        f"Cutover hours default by successor kind ({CUTOVER_SOURCE}) unless entered.",
        "A part without a cited successor still needs one chosen; it is scored as a current, active product.",
        "Costs are the plant's own currency, from catalog or storeroom prices or entered estimates.",
    ]
    return Packages(packages=out, other_risk=other, risk_now=risk_now, weights_version=w.version,
                    assumptions=assumptions)


# ---- plan ------------------------------------------------------------------------------------------

def _validate(pk: Packages, sc: ScenarioIn) -> None:
    if len(sc.budgets) != sc.years:
        raise RoadmapInputError(f"give one budget per year: {sc.years} expected, {len(sc.budgets)} given",
                                field="budgets")
    for b in sc.budgets:
        if b != b or b in (float("inf"), float("-inf")) or b < 0:
            raise RoadmapInputError("budgets must be finite numbers, 0 or more", field="budgets")
    keys = {p.key for p in pk.packages}
    for name, ks in (("must_do", sc.must_do), ("excluded", sc.excluded)):
        bad = [k for k in ks if k not in keys]
        if bad:
            raise RoadmapInputError(f"{name}: no package with key {bad[0]}", field=name)
    both = set(sc.must_do) & set(sc.excluded)
    if both:
        raise RoadmapInputError(f"package {sorted(both)[0]} is both must-do and excluded", field="must_do")


def plan(pk: Packages, sc: ScenarioIn) -> Plan:
    """Schedule packages into years under the caps. Same input, same plan."""
    _validate(pk, sc)
    years = [sc.start_year + i for i in range(sc.years)]
    budget = [float(b) for b in sc.budgets]
    spent = [0.0] * sc.years
    placed: dict[str, int] = {}
    scheduled: list[Scheduled] = []
    by_key = {p.key: p for p in pk.packages}
    excluded = [k for k in (p.key for p in pk.packages) if k in set(sc.excluded)]
    needs = [Unscheduled(key=p.key, label=p.label, reason="No cost: enter an estimate or a catalog price for "
                         + ", ".join(p.cost_missing))
             for p in pk.packages if p.cost is None and p.key not in sc.excluded]

    def fits(i: int, cost: float) -> bool:
        if not sc.carry_over:
            return spent[i] + cost <= budget[i] + 1e-9
        # cumulative: spend through every year k >= i stays within budget through k
        for k in range(i, sc.years):
            if sum(spent[: k + 1]) + cost > sum(budget[: k + 1]) + 1e-9:
                return False
        return True

    def put(p: Package, i: int, reason: str) -> None:
        spent[i] += p.cost.high or 0.0
        placed[p.key] = i
        scheduled.append(Scheduled(key=p.key, label=p.label, year=years[i], cost=p.cost,
                                   risk_reduction=p.risk_reduction, reason=reason))

    for k in sc.must_do:
        p = by_key[k]
        if p.cost is None:
            continue                                   # listed under needs_estimate
        i = next((i for i in range(sc.years) if fits(i, p.cost.high or 0.0)), 0)
        put(p, i, "Must do")

    ranked = sorted((p for p in pk.packages if p.cost is not None and p.key not in placed and p.key not in sc.excluded),
                    key=lambda p: (-(p.value or 0.0), p.key))
    unfunded: list[Unscheduled] = []
    for n, p in enumerate(ranked, start=1):
        i = next((i for i in range(sc.years) if fits(i, p.cost.high or 0.0)), None)
        if i is None:
            unfunded.append(Unscheduled(key=p.key, label=p.label,
                                        reason=f"Does not fit the remaining budget (high-end cost {p.cost.high:,.0f})"))
            continue
        put(p, i, f"Ranked {n} by risk reduction per 1,000 ({p.value:.2f} points)")

    scheduled.sort(key=lambda s: (s.year, s.reason != "Must do", -(by_key[s.key].value or 0.0), s.key))
    risk = pk.risk_now
    curve = [RiskPoint(label="Now", year=None, risk=risk)]
    out_years: list[YearPlan] = []
    carried = 0.0
    for i, y in enumerate(years):
        in_year = [s for s in scheduled if s.year == y]
        risk -= sum(s.risk_reduction for s in in_year)
        available = budget[i] + (carried if sc.carry_over else 0.0)
        spend = _sum(s.cost for s in in_year)
        out_years.append(YearPlan(year=y, budget=budget[i], available=round(available, 2), spend=spend,
                                  packages=[s.key for s in in_year], over_budget=(spend.high or 0) > available + 1e-9,
                                  risk_end=risk))
        carried = max(available - (spend.high or 0.0), 0.0)
        curve.append(RiskPoint(label=str(y), year=y, risk=risk))
    assumptions = list(pk.assumptions) + [
        "A package fits a year when its high end cost fits what is left of that year's cap.",
        "Must-do packages go first, in their earliest year that fits, else the first year (flagged over budget).",
        "Unspent budget carries to the next year." if sc.carry_over else "Unspent budget does not carry over.",
        "Packages without a cost are not scheduled until a person enters one.",
    ]
    return Plan(name=sc.name, start_year=sc.start_year, years=out_years, scheduled=scheduled, unfunded=unfunded,
                needs_estimate=needs, excluded=excluded, risk_curve=curve, risk_now=pk.risk_now, risk_end=risk,
                total_spend=_sum(s.cost for s in scheduled), assumptions=assumptions)


def compare(plans: Sequence[Plan]) -> list[CompareRow]:
    """One row per scenario, in the order given, for a side-by-side table."""
    return [CompareRow(name=p.name, total_spend=p.total_spend, risk_now=p.risk_now, risk_end=p.risk_end,
                       risk_reduction=p.risk_now - p.risk_end, funded=len(p.scheduled), unfunded=len(p.unfunded),
                       needs_estimate=len(p.needs_estimate), first_year=p.start_year,
                       last_year=p.start_year + len(p.years) - 1) for p in plans]


def rollup(lines: Sequence[tuple[str, str, Plan]]) -> Rollup:
    """Plant view: each line's chosen plan summed per year. Years run from the earliest to the latest plan year;
    a line before its first plan year (or after its last) holds its risk."""
    if not lines:
        return Rollup(lines=[], years=[], risk_now=0, risk_end=0, total_spend=Range(low=0, high=0), top_packages=[])
    first = min(p.start_year for _, _, p in lines)
    last = max(p.start_year + len(p.years) - 1 for _, _, p in lines)
    years: list[RollupYear] = []
    for y in range(first, last + 1):
        spend: list[Range] = []
        risk = 0
        for _, _, p in lines:
            yp = next((x for x in p.years if x.year == y), None)
            if yp is not None:
                spend.append(yp.spend)
                risk += yp.risk_end
            else:
                risk += p.risk_now if y < p.start_year else p.risk_end
        years.append(RollupYear(year=y, spend=_sum(spend), risk_end=risk))
    tops = [RollupPackage(line_id=lid, line_name=name, key=s.key, label=s.label, year=s.year, cost=s.cost,
                          risk_reduction=s.risk_reduction) for lid, name, p in lines for s in p.scheduled]
    tops.sort(key=lambda t: (-t.risk_reduction, t.year, t.line_name, t.key))
    return Rollup(
        lines=[RollupLine(line_id=lid, line_name=name, scenario=p.name, risk_now=p.risk_now, risk_end=p.risk_end,
                          total_spend=p.total_spend) for lid, name, p in lines],
        years=years, risk_now=sum(p.risk_now for _, _, p in lines), risk_end=sum(p.risk_end for _, _, p in lines),
        total_spend=_sum(p.total_spend for _, _, p in lines), top_packages=tops[:TOP_PACKAGES])


__all__ = ["AT_RISK", "CALCULATOR_VERSION", "CUTOVER_HOURS", "CUTOVER_SOURCE", "ROADMAP_SOURCE", "CompareRow",
           "Package", "PackageEstimate", "Packages", "PartIn", "PartPlan", "Plan", "PriceFact", "RiskPoint",
           "RoadmapInputError", "Rollup", "RollupLine", "RollupPackage", "RollupYear", "ScenarioIn", "Scheduled",
           "SuccessorOption", "Unscheduled", "RoadmapRuleVerdictOut", "YearPlan", "build_packages", "compare", "plan", "rollup"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
VerdictOut = RoadmapRuleVerdictOut
