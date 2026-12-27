"""Downtime minutes recovered (brief 140): the ONE rule behind MTTR, repeat stops and recovered minutes.

The pilot results, the pilot report, the case study and project impact all call this module, so a plant manager
or investor who asks "how did you get this number?" gets the same answer everywhere. The plain-English method,
with a worked example a person can check with a calculator, is ``docs/impact-method.md``.

Inputs: the line's stops (start, end, machine, fault code) and its work orders, a baseline window and a pilot
window (whole UTC days, first and last day included).

* **Which records are stops.** The line's stop log (MES / PLC) when it has any stop in either window. Otherwise its
  failure work orders stand in (corrective orders, or orders with a failure code that are not preventive or
  inspection): the stop starts when the order opened and ends ``downtime_minutes`` later when the order recorded
  downtime, else when it closed. Never both sources at once, so nothing is counted twice.
* **Window.** A stop belongs to the window its start falls in.
* **Missing end.** A stop with no end (or an end before its start) is left out of every number and counted.
* **MTTR** = sum of stop minutes / number of stops (mean minutes from stop to running again).
* **Repeat stop**: a stop on the same machine with the same fault code as an earlier stop in the same window that
  started at most ``REPEAT_DAYS`` (14) days before it. Stops without a machine or fault code cannot be repeats.
* **Downtime per month** = stop minutes / days in the window x 30.
* **Downtime minutes recovered per month** = baseline downtime per month - pilot downtime per month, which splits
  exactly into: from faster fixes = pilot stops per month x (MTTR before - MTTR after), and from fewer stops =
  (baseline stops per month - pilot stops per month) x MTTR before.
* **Dollars** = recovered minutes x cost per minute, only from the plant's own cost per hour; without it, the
  public benchmark ``BENCHMARK`` (Siemens TCOD 2024, FMCG/CPG) labelled as a benchmark with its source.

Comparability checks are returned with every result, never hidden: at least ``MIN_STOPS`` stops in each window
(else "too few stops to compare" and no comparison), windows of equal length, run hours or production volume
changing by more than ``MAX_LOAD_CHANGE_PCT`` per day between windows, and stops left out for a missing end.

Rounding: minutes to 0.1, dollars to whole dollars, half away from zero. The web app mirrors this module
(``apps/web/features/impact/logic.ts``); ``golden_vectors`` pins both (``python -m rules.impact`` rewrites the file).
No LLM, no randomness, no I/O. A measured result; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from . import downtime as dt

METHOD_VERSION = "impact-1"
MIN_STOPS = 10
REPEAT_DAYS = 14
DAYS_PER_MONTH = 30
MAX_LOAD_CHANGE_PCT = 20.0
METHOD_DOC = "docs/impact-method.md"
METHOD_SOURCE = (
    f"Racklore impact rule {METHOD_VERSION} ({METHOD_DOC}): MTTR is the mean minutes from stop to running again; a "
    f"repeat stop is the same fault on the same machine within {REPEAT_DAYS} days; downtime minutes recovered per "
    f"month is baseline minus pilot stop minutes, each per {DAYS_PER_MONTH} days. At least {MIN_STOPS} stops in each "
    "window, or there is no comparison.")


class ImpactInputError(ValueError):
    """An input the rule cannot use (window ends before it starts, negative cost)."""


# ---- inputs -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ImpactStop:
    """One unplanned stop. ``end`` None: the record has no end time."""
    start: datetime
    end: Optional[datetime]
    machine: Optional[str]
    fault_code: Optional[str]
    ref: str = ""


@dataclass(frozen=True)
class ImpactWorkOrder:
    id: str
    machine: Optional[str]
    opened_at: datetime
    closed_at: Optional[datetime]
    failure_code: Optional[str]
    downtime_minutes: Optional[float]
    type: str = "corrective"            # corrective | preventive | inspection | other

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective" or (bool(self.failure_code) and self.type not in ("preventive", "inspection"))


@dataclass(frozen=True)
class ImpactWindow:
    """Whole UTC days, first and last included."""
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ImpactInputError("a window ends on or after the day it starts")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def holds(self, t: datetime) -> bool:
        return self.start <= _utc_day(t) <= self.end


@dataclass(frozen=True)
class ImpactBenchmark:
    cost_per_hour: float
    citation: str
    url: str


BENCHMARK = ImpactBenchmark(
    cost_per_hour=36_000.0,
    citation=("Public benchmark, not this plant's figure: Siemens, The True Cost of Downtime 2024 (blog summary, July "
              "2024): FMCG/CPG, about $36,000 per hour of downtime."),
    url="https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/")


# ---- outputs ----------------------------------------------------------------------------------------

class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ImpactSide(_Frozen):
    label: str                          # "Baseline" | "Pilot"
    start: date
    end: date                           # inclusive
    days: int
    records_in: int                     # stops (or failure work orders) that started in the window
    excluded_missing_end: int           # left out: no end time
    stops: int                          # counted: records_in - excluded_missing_end
    downtime_minutes: float
    mttr_minutes: Optional[float]
    repeat_stops: int
    stops_per_month: float
    downtime_minutes_per_month: float


class ImpactFigure(_Frozen):
    key: str
    label: str
    value: Optional[float]
    unit: str                           # minutes | stops | minutes/month | usd/month
    formula: str                        # the arithmetic, with the numbers, a person can redo


class ImpactCheck(_Frozen):
    key: str                            # min_sample | equal_windows | run_hours | volume | missing_end
    ok: bool
    blocking: bool                      # a failed blocking check means no comparison
    message: str


class ImpactCost(_Frozen):
    basis: Literal["plant", "benchmark"]
    cost_per_hour: float
    cost_per_minute: float
    citation: str
    url: Optional[str]


class ImpactResult(_Frozen):
    status: Literal["ok", "too_few_stops"]
    message: str
    source: Literal["stops", "work_orders", "none"]
    baseline: ImpactSide
    pilot: ImpactSide
    mttr_before_minutes: Optional[float]
    mttr_after_minutes: Optional[float]
    repeat_stops_before: int
    repeat_stops_after: int
    recovered_minutes_per_month: Optional[float]
    recovered_from_faster_fixes: Optional[float]
    recovered_from_fewer_stops: Optional[float]
    dollars_per_month: Optional[float]
    cost: ImpactCost
    figures: list[ImpactFigure]
    checks: list[ImpactCheck]
    method_version: str = METHOD_VERSION
    method_source: str = METHOD_SOURCE
    method_doc: str = METHOD_DOC


# ---- helpers ----------------------------------------------------------------------------------------

def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _utc_day(t: datetime) -> date:
    return _utc(t).date()


def round_half(x: float, digits: int = 1) -> float:
    """Half away from zero (the web mirror does the same; Python's round() is half-to-even)."""
    f = 10 ** digits
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x) + 0.0


def _n(x: Optional[float], digits: int = 1) -> str:
    if x is None:
        return "n/a"
    v = round_half(x, digits)
    return f"{v:,.{digits}f}" if digits else f"{v:,.0f}"


def _key(s: Optional[str]) -> str:
    return " ".join((s or "").split()).upper()


def stops_from_work_orders(orders: Sequence[ImpactWorkOrder]) -> list[ImpactStop]:
    """Failure work orders as stops: start = opened; end = opened + recorded downtime, else closed."""
    out = []
    for o in orders:
        if not o.is_failure:
            continue
        out.append(ImpactStop(start=o.opened_at, end=dt.order_end(o), machine=o.machine, fault_code=o.failure_code,
                              ref=f"work_order:{o.id}"))
    return out


def _minutes(s: ImpactStop) -> Optional[float]:
    if s.end is None:
        return None
    m = (_utc(s.end) - _utc(s.start)).total_seconds() / 60.0
    return m if m >= 0 else None


def _repeats(stops: Sequence[ImpactStop]) -> int:
    last: dict[tuple[str, str], datetime] = {}
    n = 0
    for s in sorted(stops, key=lambda x: (_utc(x.start), x.ref)):
        m, f = _key(s.machine), _key(s.fault_code)
        if not m or not f:
            continue
        t = _utc(s.start)
        prev = last.get((m, f))
        if prev is not None and t - prev <= timedelta(days=REPEAT_DAYS):
            n += 1
        last[(m, f)] = t
    return n


def _bounds(w: ImpactWindow) -> tuple[datetime, datetime]:
    a = datetime.combine(w.start, datetime.min.time(), tzinfo=timezone.utc)
    return a, a + timedelta(days=w.days)


def _side(label: str, w: ImpactWindow, stops: Sequence[ImpactStop]) -> ImpactSide:
    """Counted as every screen counts (``rules.downtime``): each machine's time once, cut to the window."""
    lo, hi = _bounds(w)
    timed = sorted((s for s in stops if _minutes(s) is not None), key=lambda x: (_utc(x.start), x.ref))
    once = dt._once_per_machine(dt.Stop(
        id=str(i), line_id=None, machine_id=_key(s.machine), machine_name=s.machine, started_at=_utc(s.start),
        ended_at=_utc(s.end), reason_code=s.fault_code, reason_text=None, source=dt.STOP_LOG)
        for i, s in enumerate(timed))
    counted = [(timed[int(x.id)], m) for x in once if (m := dt.minutes_in(x, lo, hi)) > 0]
    open_ = [s for s in stops if _minutes(s) is None and w.holds(s.start)]
    mine = [s for s, _ in counted] + open_
    total = 0.0
    for _, m in counted:
        total += m
    total = round_half(total)            # every later number starts from the minutes a person sees
    n = len(counted)
    return ImpactSide(label=label, start=w.start, end=w.end, days=w.days, records_in=len(mine),
                      excluded_missing_end=len(mine) - n, stops=n, downtime_minutes=total,
                      mttr_minutes=round_half(total / n) if n else None,
                      repeat_stops=_repeats([s for s, _ in counted]),
                      stops_per_month=round_half(n / w.days * DAYS_PER_MONTH),
                      downtime_minutes_per_month=round_half(total / w.days * DAYS_PER_MONTH))


def _load_check(key: str, what: str, unit: str, before: Optional[float], after: Optional[float],
                b: ImpactWindow, p: ImpactWindow) -> ImpactCheck:
    if before is None or after is None:
        return ImpactCheck(key=key, ok=True, blocking=False, message=f"{what} not given for both windows: not checked.")
    if before < 0 or after < 0:
        raise ImpactInputError(f"{what} must be 0 or more")
    bd, ad = before / b.days, after / p.days
    if bd == 0:
        ok = ad == 0
        pct = 0.0 if ok else math.inf
    else:
        pct = (ad - bd) / bd * 100.0
        ok = abs(pct) <= MAX_LOAD_CHANGE_PCT
    change = "no change" if pct == 0 else ("from none" if math.isinf(pct) else f"{pct:+.0f}%")
    text = (f"{what}: {_n(bd)} {unit}/day in the baseline, {_n(ad)} {unit}/day in the pilot ({change}).")
    if not ok:
        text += (f" More than {MAX_LOAD_CHANGE_PCT:.0f}% apart: part of the change may come from running the line "
                 "differently, not from faster fixes.")
    return ImpactCheck(key=key, ok=ok, blocking=False, message=text)


# ---- the rule ---------------------------------------------------------------------------------------

def _extent(stops: Sequence[ImpactStop]) -> tuple[Optional[datetime], Optional[datetime]]:
    return (min((_utc(s.start) for s in stops), default=None),
            max((_utc(s.end or s.start) for s in stops), default=None))


def compute(*, baseline: ImpactWindow, pilot: ImpactWindow, stops: Sequence[ImpactStop] = (),
            work_orders: Sequence[ImpactWorkOrder] = (), plant_cost_per_hour: Optional[float] = None,
            plant_cost_source: Optional[str] = None, baseline_run_hours: Optional[float] = None,
            pilot_run_hours: Optional[float] = None, baseline_volume: Optional[float] = None,
            pilot_volume: Optional[float] = None, log_extent: Optional[tuple[datetime, datetime]] = None,
            orders_extent: Optional[tuple[datetime, datetime]] = None) -> ImpactResult:
    """MTTR, repeat stops, downtime minutes recovered per month and dollars, baseline window against pilot window."""
    if plant_cost_per_hour is not None and not (math.isfinite(plant_cost_per_hour) and plant_cost_per_hour > 0):
        raise ImpactInputError("the plant's cost per hour must be a number above 0")
    if not (baseline.end < pilot.start or pilot.end < baseline.start):
        raise ImpactInputError("the baseline and pilot windows overlap")

    from_orders = stops_from_work_orders(work_orders)
    used = {"stops": list(stops), "work_orders": from_orders}
    extents = {"stops": log_extent or _extent(stops), "work_orders": orders_extent or _extent(from_orders)}

    def covering(w: ImpactWindow) -> list[str]:
        return [k for k, (first, until) in extents.items() if dt.covers(first, until, *_bounds(w))]

    before, during = covering(baseline), covering(pilot)
    source: Literal["stops", "work_orders", "none"] = before[0] if before else "none"
    pilot_source = source if source in during else during[0] if during else "none"
    changed = "none" not in (source, pilot_source) and source != pilot_source
    if source == "none":
        source = pilot_source
    b = _side("Baseline", baseline, used.get(before[0] if before else "none", []))
    p = _side("Pilot", pilot, used.get(pilot_source, []))

    if plant_cost_per_hour is not None:
        cost = ImpactCost(basis="plant", cost_per_hour=float(plant_cost_per_hour),
                          cost_per_minute=float(plant_cost_per_hour) / 60.0,
                          citation=(plant_cost_source or "The plant's own cost per downtime hour.")[:500], url=None)
    else:
        cost = ImpactCost(basis="benchmark", cost_per_hour=BENCHMARK.cost_per_hour,
                          cost_per_minute=BENCHMARK.cost_per_hour / 60.0, citation=BENCHMARK.citation,
                          url=BENCHMARK.url)

    names = {"stops": "stops from the line's stop log", "work_orders": "failure work orders (no stop log)",
             "none": "no records"}
    what = names[source]
    checks = [
        ImpactCheck(key="min_sample", ok=b.stops >= MIN_STOPS and p.stops >= MIN_STOPS, blocking=True,
                    message=(f"{b.stops} stops in the baseline and {p.stops} in the pilot ({what}); "
                             f"at least {MIN_STOPS} needed in each."
                             + ("" if b.stops >= MIN_STOPS and p.stops >= MIN_STOPS else
                                " Too few stops to compare."))),
        ImpactCheck(key="equal_windows", ok=b.days == p.days, blocking=False,
                    message=(f"Baseline {b.days} days, pilot {p.days} days."
                             + (" Same length." if b.days == p.days else
                                f" Not the same length: totals are compared per {DAYS_PER_MONTH} days, "
                                "repeat-stop counts are raw counts."))),
        *([ImpactCheck(key="same_source", ok=False, blocking=True,
                       message=(f"The source changed: the baseline is counted from {names[source]}, the pilot from "
                                f"{names[pilot_source]}. Nothing is converted, so there is no recovered number."))]
          if changed else []),
        _load_check("run_hours", "Run hours", "h", baseline_run_hours, pilot_run_hours, baseline, pilot),
        _load_check("volume", "Production volume", "units", baseline_volume, pilot_volume, baseline, pilot),
        ImpactCheck(key="missing_end", ok=b.excluded_missing_end + p.excluded_missing_end == 0, blocking=False,
                    message=(f"{b.excluded_missing_end} stop(s) in the baseline and {p.excluded_missing_end} in the "
                             "pilot had no end time and are left out of every number.")),
    ]
    ok = all(c.ok for c in checks if c.blocking)

    win = (f"baseline {b.start.isoformat()} to {b.end.isoformat()} ({b.days} days), "
           f"pilot {p.start.isoformat()} to {p.end.isoformat()} ({p.days} days)")
    figures = [
        ImpactFigure(key="mttr_before", label="MTTR before", value=b.mttr_minutes, unit="minutes",
                     formula=f"{_n(b.downtime_minutes)} stop minutes / {b.stops} stops = {_n(b.mttr_minutes)} min "
                             f"({b.start.isoformat()} to {b.end.isoformat()})"),
        ImpactFigure(key="mttr_after", label="MTTR during the pilot", value=p.mttr_minutes, unit="minutes",
                     formula=f"{_n(p.downtime_minutes)} stop minutes / {p.stops} stops = {_n(p.mttr_minutes)} min "
                             f"({p.start.isoformat()} to {p.end.isoformat()})"),
        ImpactFigure(key="repeat_before", label="Repeat stops before", value=float(b.repeat_stops), unit="stops",
                     formula=f"{b.repeat_stops} of {b.stops} stops repeated the same fault on the same machine "
                             f"within {REPEAT_DAYS} days"),
        ImpactFigure(key="repeat_after", label="Repeat stops during the pilot", value=float(p.repeat_stops),
                     unit="stops", formula=f"{p.repeat_stops} of {p.stops} stops repeated the same fault on the "
                                           f"same machine within {REPEAT_DAYS} days"),
    ]
    recovered = faster = fewer = dollars = None
    if ok:
        bt, pt = b.downtime_minutes, p.downtime_minutes
        bm, pm = bt / b.days * DAYS_PER_MONTH, pt / p.days * DAYS_PER_MONTH
        bn, pn = b.stops / b.days * DAYS_PER_MONTH, p.stops / p.days * DAYS_PER_MONTH
        mb, ma = bt / b.stops, pt / p.stops
        recovered, faster, fewer = round_half(bm - pm), round_half(pn * (mb - ma)), round_half((bn - pn) * mb)
        dollars = float(round_half(recovered * cost.cost_per_minute, 0))
        figures += [
            ImpactFigure(key="recovered", label="Downtime minutes recovered per month", value=recovered,
                         unit="minutes/month",
                         formula=f"{_n(bt)} min / {b.days} days x {DAYS_PER_MONTH} = {_n(bm)} min/month before; "
                                 f"{_n(pt)} min / {p.days} days x {DAYS_PER_MONTH} = {_n(pm)} min/month during; "
                                 f"{_n(bm)} - {_n(pm)} = {_n(recovered)} min/month"),
            ImpactFigure(key="from_faster_fixes", label="of which from faster fixes", value=faster,
                         unit="minutes/month",
                         formula=f"{_n(pn)} pilot stops/month x ({_n(mb)} - {_n(ma)}) min = {_n(faster)} min/month"),
            ImpactFigure(key="from_fewer_stops", label="of which from fewer stops", value=fewer, unit="minutes/month",
                         formula=f"({_n(bn)} - {_n(pn)}) stops/month x {_n(mb)} min = {_n(fewer)} min/month"),
            ImpactFigure(key="dollars", label=("Value per month" if cost.basis == "plant"
                                               else "Value per month (public benchmark)"),
                         value=dollars, unit="usd/month",
                         formula=f"{_n(recovered)} min/month x ${cost.cost_per_hour:,.0f}/h / 60 = "
                                 f"${_n(dollars, 0)}/month ({'plant figure' if cost.basis == 'plant' else 'benchmark'})"),
        ]
        message = (f"{_n(recovered)} downtime minutes recovered per month ({win}).")
    else:
        message = f"Too few stops to compare: {b.stops} in the baseline and {p.stops} in the pilot, need {MIN_STOPS} in each."
    return ImpactResult(status="ok" if ok else "too_few_stops", message=message, source=source, baseline=b, pilot=p,
                        mttr_before_minutes=b.mttr_minutes, mttr_after_minutes=p.mttr_minutes,
                        repeat_stops_before=b.repeat_stops, repeat_stops_after=p.repeat_stops,
                        recovered_minutes_per_month=recovered, recovered_from_faster_fixes=faster,
                        recovered_from_fewer_stops=fewer, dollars_per_month=dollars, cost=cost, figures=figures,
                        checks=checks)


def pilot_windows(start: date, as_of: date, days: int = DAYS_PER_MONTH) -> tuple[ImpactWindow, ImpactWindow]:
    """The goal's windows: the ``days`` before the pilot start against the pilot's first ``days`` (to ``as_of``)."""
    baseline = ImpactWindow(start=start - timedelta(days=days), end=start - timedelta(days=1))
    end = min(start + timedelta(days=days - 1), max(as_of, start))
    return baseline, ImpactWindow(start=start, end=end)


def headline(r: ImpactResult) -> str:
    """One line for a card or a report: the recovered minutes, or why there is no number."""
    if r.status != "ok" or r.recovered_minutes_per_month is None:
        return r.message
    return (f"{_n(r.recovered_minutes_per_month)} downtime minutes recovered per month "
            f"(MTTR {_n(r.mttr_before_minutes)} -> {_n(r.mttr_after_minutes)} min, repeat stops "
            f"{r.repeat_stops_before} -> {r.repeat_stops_after})")


# ---- golden vectors (the web mirror checks these) ---------------------------------------------------

def _gen_stops(first: str, n: int, minutes: float, *, every_hours: int = 50, machines: int = 4,
               faults: int = 3, missing_end_every: int = 0) -> list[dict[str, Any]]:
    t0 = datetime.fromisoformat(first).replace(tzinfo=timezone.utc)
    out = []
    for i in range(n):
        st = t0 + timedelta(hours=every_hours * i)
        end = None if missing_end_every and (i + 1) % missing_end_every == 0 else st + timedelta(
            minutes=minutes + (i % 5) * 3)
        out.append({"start": st.isoformat(), "end": None if end is None else end.isoformat(),
                    "machine": f"M{i % machines + 1}", "fault_code": f"F{(i // machines) % faults + 1}"})
    return out


_VECTOR_CASES: list[dict[str, Any]] = [
    {"name": "pilot cut MTTR and stops, plant cost",
     "baseline": ["2026-10-01", "2026-10-30"], "pilot": ["2026-10-31", "2026-11-29"],
     "stops": _gen_stops("2026-10-01T06:00:00", 14, 42.0, every_hours=20) + _gen_stops("2026-10-31T06:00:00", 11, 30.0),
     "plant_cost_per_hour": 12000, "plant_cost_source": "Plant finance, 2026 budget"},
    {"name": "benchmark cost, one missing end",
     "baseline": ["2026-09-01", "2026-09-30"], "pilot": ["2026-10-01", "2026-10-30"],
     "stops": _gen_stops("2026-09-01T00:00:00", 13, 25.0, every_hours=40, missing_end_every=7)
     + _gen_stops("2026-10-01T00:00:00", 12, 21.0, every_hours=40)},
    {"name": "too few stops",
     "baseline": ["2026-09-01", "2026-09-30"], "pilot": ["2026-10-01", "2026-10-30"],
     "stops": _gen_stops("2026-09-01T00:00:00", 12, 20.0) + _gen_stops("2026-10-01T00:00:00", 6, 20.0)},
    {"name": "unequal windows, volume moved, worse",
     "baseline": ["2026-08-01", "2026-08-30"], "pilot": ["2026-08-31", "2026-09-19"],
     "stops": _gen_stops("2026-08-01T08:00:00", 10, 30.0, every_hours=70)
     + _gen_stops("2026-08-31T08:00:00", 10, 33.0, every_hours=45, machines=2, faults=1),
     "baseline_volume": 300000, "pilot_volume": 260000, "baseline_run_hours": 600, "pilot_run_hours": 400},
    {"name": "work orders only",
     "baseline": ["2026-10-01", "2026-10-30"], "pilot": ["2026-10-31", "2026-11-29"],
     "work_orders": [
         {"id": f"b{i}", "machine": f"M{i % 3}", "opened_at": f"2026-10-{i + 1:02d}T07:00:00+00:00",
          "closed_at": f"2026-10-{i + 1:02d}T09:{i % 6}0:00+00:00",
          "failure_code": f"E{i % 2}", "downtime_minutes": None if i % 2 else 50 + i, "type": "corrective"}
         for i in range(12)]
     + [{"id": f"p{i}", "machine": f"M{i % 3}", "opened_at": f"2026-11-{i + 1:02d}T07:00:00+00:00",
         "closed_at": f"2026-11-{i + 1:02d}T08:{i % 6}0:00+00:00",
         "failure_code": f"E{i % 4}", "downtime_minutes": None if i % 2 else 35 + i, "type": "corrective"}
        for i in range(11)]
     + [{"id": "pm1", "machine": "M1", "opened_at": "2026-11-05T07:00:00+00:00", "closed_at": None,
         "failure_code": None, "downtime_minutes": 240, "type": "preventive"}]},
]


def _dt(s: Optional[str]) -> Optional[datetime]:
    return None if s is None else datetime.fromisoformat(s)


def compute_from_json(case: dict[str, Any]) -> ImpactResult:
    """The vector input format (ISO strings), shared with the web mirror."""
    stops = [ImpactStop(start=_dt(s["start"]), end=_dt(s.get("end")), machine=s.get("machine"),  # type: ignore[arg-type]
                        fault_code=s.get("fault_code"), ref=s.get("ref", "")) for s in case.get("stops", [])]
    orders = [ImpactWorkOrder(id=o["id"], machine=o.get("machine"), opened_at=_dt(o["opened_at"]),  # type: ignore[arg-type]
                              closed_at=_dt(o.get("closed_at")), failure_code=o.get("failure_code"),
                              downtime_minutes=o.get("downtime_minutes"), type=o.get("type", "corrective"))
              for o in case.get("work_orders", [])]
    b, p = case["baseline"], case["pilot"]
    return compute(baseline=ImpactWindow(date.fromisoformat(b[0]), date.fromisoformat(b[1])),
                   pilot=ImpactWindow(date.fromisoformat(p[0]), date.fromisoformat(p[1])), stops=stops,
                   work_orders=orders, plant_cost_per_hour=case.get("plant_cost_per_hour"),
                   plant_cost_source=case.get("plant_cost_source"),
                   baseline_run_hours=case.get("baseline_run_hours"), pilot_run_hours=case.get("pilot_run_hours"),
                   baseline_volume=case.get("baseline_volume"), pilot_volume=case.get("pilot_volume"))


def golden_vectors() -> list[dict[str, Any]]:
    out = []
    for case in _VECTOR_CASES:
        out.append({"inputs": case, "expected": compute_from_json(case).model_dump(mode="json")})
    return out


__all__ = ["BENCHMARK", "DAYS_PER_MONTH", "ImpactBenchmark", "ImpactCheck", "ImpactCost", "ImpactFigure",
           "ImpactInputError", "ImpactResult", "ImpactSide", "ImpactStop", "ImpactWindow", "ImpactWorkOrder",
           "MAX_LOAD_CHANGE_PCT", "METHOD_DOC", "METHOD_SOURCE", "METHOD_VERSION", "MIN_STOPS", "REPEAT_DAYS",
           "compute", "compute_from_json", "golden_vectors", "headline", "pilot_windows", "round_half",
           "stops_from_work_orders"]


if __name__ == "__main__":   # python -m rules.impact : rewrite the web mirror's vector file
    from pathlib import Path

    target = Path(__file__).resolve().parents[4] / "apps/web/features/impact/impact-vectors.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(golden_vectors(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {target}")
