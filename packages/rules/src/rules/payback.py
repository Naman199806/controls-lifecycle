"""Deterministic cost and payback for an improvement proposal (brief 78).

AI proposes what to do; this module alone states the money. Every number is computed from inputs a
person can see and edit, and the formulas come back with the numbers filled in:

    value per minute       = contribution margin per unit x units per minute   (method "margin")
                           | flat rate per minute                               (method "flat")
    one-time cost          = parts + labour hours x labour rate + install downtime minutes x value per minute
    recovered min / week   = loss minutes per week (from the loss Pareto) x expected reduction
    weekly benefit         = recovered min / week x value per minute + labour hours freed / week x labour rate
    annual benefit         = weekly benefit x weeks per year - recurring cost per year
    simple payback months  = one-time cost / annual benefit x 12        (none when annual benefit <= 0)
    net over the horizon   = annual benefit x horizon years - one-time cost   (undiscounted, 3 years default)

Estimates are ranges (low, high). Results pair them as worst / best case: the low payback uses the lowest
cost and the highest benefit, the high payback the highest cost and the lowest benefit; the same for
net. A point estimate is a range with low == high. Missing cost or value inputs give no payback and a
warning, never a made-up number. Money is in the plant's own currency (whatever it entered).

No LLM, no randomness, no I/O. These are estimates for planning; they never say a part is compatible
or safe to install, and nothing here is a guarantee.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

CALCULATOR_VERSION = "payback-1.0"
PAYBACK_SOURCE = ("Simple payback period (one-time cost / annual net benefit) and undiscounted net benefit over the "
                  "horizon, as in standard capital budgeting texts (e.g. Brealey, Myers & Allen, Principles of "
                  "Corporate Finance, ch. 5). Recovered minutes come from the loss Pareto (rules.kpi). "
                  "Estimates for planning, not guarantees.")
DEFAULT_WEEKS_PER_YEAR = 50
DEFAULT_HORIZON_YEARS = 3
DEFAULT_LABOUR_RATE = 0.0     # no rate entered: labour hours cost nothing until a person sets one

Category = Literal["fix", "spare", "pm_change", "poka_yoke", "retrofit", "automation", "redesign"]
SHORT_TERM: frozenset[str] = frozenset({"fix", "spare", "pm_change", "poka_yoke"})
LONG_TERM: frozenset[str] = frozenset({"retrofit", "automation", "redesign"})
CATEGORIES: tuple[str, ...] = ("fix", "spare", "pm_change", "poka_yoke", "retrofit", "automation", "redesign")


class PaybackInputError(ValueError):
    """An input the calculator cannot use (negative cost, reduction above 100%, low above high).
    A plain ValueError like rules.spc's input errors; the API answers 422 with the message."""

    def __init__(self, message: str, *, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.field = (details or {}).get("field")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Range(_Frozen):
    """An estimate from low to high. Results may carry None on a side that has no answer."""
    low: Optional[float]
    high: Optional[float]

    @classmethod
    def point(cls, v: float) -> "Range":
        return cls(low=v, high=v)

    def check(self, name: str, *, upper: Optional[float] = None) -> None:
        if self.low is None or self.high is None:
            raise PaybackInputError(f"{name}: give both low and high", details={"field": name})
        for v in (self.low, self.high):
            if v != v or v in (float("inf"), float("-inf")):
                raise PaybackInputError(f"{name} must be a finite number", details={"field": name})
            if v < 0:
                raise PaybackInputError(f"{name} cannot be negative", details={"field": name})
            if upper is not None and v > upper:
                raise PaybackInputError(f"{name} cannot be above {upper:g}", details={"field": name})
        if self.low > self.high:
            raise PaybackInputError(f"{name}: low is above high", details={"field": name})


class ValuePerMinute(_Frozen):
    """What one minute of recovered production is worth, as the plant enters it."""
    method: Literal["margin", "flat"]
    margin_per_unit: Optional[float] = None
    units_per_minute: Optional[float] = None
    rate_per_minute: Optional[float] = None
    note: Optional[str] = None       # where the number came from, e.g. "Finance FY26 margin"

    def per_minute(self) -> float:
        if self.method == "margin":
            if self.margin_per_unit is None or self.units_per_minute is None:
                raise PaybackInputError("margin value: give the margin per unit and the units per minute",
                                        details={"field": "value"})
            _nonneg(self.margin_per_unit, "margin per unit")
            _nonneg(self.units_per_minute, "units per minute")
            return self.margin_per_unit * self.units_per_minute
        if self.rate_per_minute is None:
            raise PaybackInputError("flat value: give the rate per minute", details={"field": "value"})
        _nonneg(self.rate_per_minute, "rate per minute")
        return self.rate_per_minute


class PaybackInputs(_Frozen):
    parts_cost: Optional[Range] = None
    labour_hours: Optional[Range] = None
    labour_rate_per_hour: float = DEFAULT_LABOUR_RATE
    install_downtime_minutes: Optional[Range] = None
    loss_minutes_per_week: float
    expected_reduction: Range                       # share of the loss recovered, 0..1
    value: Optional[ValuePerMinute] = None
    labour_hours_freed_per_week: Range = Range(low=0, high=0)
    recurring_cost_per_year: Range = Range(low=0, high=0)
    weeks_per_year: float = DEFAULT_WEEKS_PER_YEAR
    horizon_years: int = DEFAULT_HORIZON_YEARS


class PaybackResult(_Frozen):
    inputs: PaybackInputs
    value_per_minute: Optional[float]
    one_time_cost: Optional[Range]
    recovered_minutes_per_week: Range
    labour_hours_freed_per_year: Range
    weekly_benefit: Optional[Range]
    annual_benefit: Optional[Range]
    payback_months: Optional[Range]   # low = best case; high None = does not pay back in the worst case
    net_3yr: Optional[Range]          # net over horizon_years (named for the usual 3-year horizon)
    is_estimate: bool
    formula: dict[str, str]
    warnings: list[str]
    calculator_version: str = CALCULATOR_VERSION
    source: str = PAYBACK_SOURCE


# ---- defaults ------------------------------------------------------------------------------

# Planning defaults for the share of a loss an option of each kind usually removes. A starting point
# for the person to edit, not a measurement: the UI shows them as "default, edit to your estimate".
DEFAULT_REDUCTION: dict[str, Range] = {
    "fix": Range(low=0.3, high=0.6),
    "spare": Range(low=0.2, high=0.5),
    "pm_change": Range(low=0.2, high=0.5),
    "poka_yoke": Range(low=0.4, high=0.8),
    "retrofit": Range(low=0.5, high=0.8),
    "automation": Range(low=0.6, high=0.9),
    "redesign": Range(low=0.6, high=0.9),
}


def default_inputs(category: str, *, loss_minutes_per_week: float, value: Optional[ValuePerMinute],
                   labour_hours: Optional[Range] = None, install_downtime_minutes: Optional[Range] = None,
                   labour_rate_per_hour: float = DEFAULT_LABOUR_RATE) -> PaybackInputs:
    """Starting inputs for a new proposal: the loss from the data, the category's default reduction,
    costs left empty for the plant to enter."""
    if category not in DEFAULT_REDUCTION:
        raise PaybackInputError(f"unknown category {category!r}", details={"field": "category"})
    return PaybackInputs(loss_minutes_per_week=loss_minutes_per_week, expected_reduction=DEFAULT_REDUCTION[category],
                         value=value, labour_hours=labour_hours, install_downtime_minutes=install_downtime_minutes,
                         labour_rate_per_hour=labour_rate_per_hour)


def weekly_minutes(minutes: float, window_days: float) -> float:
    """Loss minutes in a KPI window scaled to one week."""
    if window_days <= 0:
        raise PaybackInputError("the loss window must be at least one day", details={"field": "window_days"})
    _nonneg(minutes, "loss minutes")
    v = minutes * 7 / window_days
    return _num(round(v, 3))


# ---- calculation ----------------------------------------------------------------------------

def _nonneg(v: float, name: str) -> None:
    if v != v or v in (float("inf"), float("-inf")) or v < 0:
        raise PaybackInputError(f"{name} must be a number of 0 or more", details={"field": name})


def _num(v: float) -> float:
    return int(v) if float(v).is_integer() else v


def _money(v: float) -> float:
    return _num(round(v, 2))


def _r(lo: float, hi: float, fmt=_money) -> Range:
    return Range(low=fmt(lo), high=fmt(hi))


def _fmt(x: Optional[Range], unit: str = "") -> str:
    if x is None:
        return "n/a"
    lo = "n/a" if x.low is None else f"{x.low:g}"
    hi = "n/a" if x.high is None else f"{x.high:g}"
    return (lo if lo == hi else f"{lo} to {hi}") + unit


def _validate(i: PaybackInputs) -> None:
    for name, r in (("parts cost", i.parts_cost), ("labour hours", i.labour_hours),
                    ("install downtime minutes", i.install_downtime_minutes)):
        if r is not None:
            r.check(name)
    i.expected_reduction.check("expected reduction", upper=1)
    i.labour_hours_freed_per_week.check("labour hours freed per week", upper=168)
    i.recurring_cost_per_year.check("recurring cost per year")
    _nonneg(i.labour_rate_per_hour, "labour rate per hour")
    _nonneg(i.loss_minutes_per_week, "loss minutes per week")
    if i.loss_minutes_per_week > 10080:
        raise PaybackInputError("loss minutes per week cannot exceed the minutes in a week",
                                details={"field": "loss minutes per week"})
    if not 1 <= i.weeks_per_year <= 52.2:
        raise PaybackInputError("weeks per year must be between 1 and 52", details={"field": "weeks per year"})
    if not 1 <= i.horizon_years <= 10:
        raise PaybackInputError("horizon must be 1 to 10 years", details={"field": "horizon years"})


def calculate(i: PaybackInputs) -> PaybackResult:
    """One-time cost, recovered minutes, benefit, simple payback and net over the horizon, with formulas."""
    _validate(i)
    warnings: list[str] = []
    formula: dict[str, str] = {}
    vpm = i.value.per_minute() if i.value is not None else None
    if vpm is None:
        warnings.append("Enter a value per minute (margin x units per minute, or a flat rate) to get the money.")
        formula["value_per_minute"] = "Value per minute: not entered"
    elif i.value.method == "margin":
        formula["value_per_minute"] = (f"Value per minute = margin per unit x units per minute = "
                                       f"{i.value.margin_per_unit:g} x {i.value.units_per_minute:g} = {_money(vpm):g}")
    else:
        formula["value_per_minute"] = f"Value per minute = flat rate = {_money(vpm):g}"

    red = i.expected_reduction
    rec = _r(i.loss_minutes_per_week * red.low, i.loss_minutes_per_week * red.high, lambda v: _num(round(v, 2)))
    formula["recovered_minutes_per_week"] = (
        f"Recovered = loss per week x expected reduction = {i.loss_minutes_per_week:g} min x "
        f"{_fmt(red)} = {_fmt(rec, ' min/week')}")
    freed = i.labour_hours_freed_per_week
    freed_year = _r(freed.low * i.weeks_per_year, freed.high * i.weeks_per_year, lambda v: _num(round(v, 1)))

    # one-time cost
    one_time: Optional[Range] = None
    missing = [n for n, r in (("parts cost", i.parts_cost), ("labour hours", i.labour_hours)) if r is None]
    if missing:
        warnings.append(f"Enter the {' and '.join(missing)} to get the one-time cost and payback.")
        formula["one_time_cost"] = "One-time cost: " + " and ".join(missing) + " not entered"
    elif i.install_downtime_minutes is not None and i.install_downtime_minutes.high and vpm is None:
        formula["one_time_cost"] = "One-time cost: install downtime needs a value per minute"
    else:
        dt = i.install_downtime_minutes or Range(low=0, high=0)
        v = vpm or 0.0
        lo = i.parts_cost.low + i.labour_hours.low * i.labour_rate_per_hour + dt.low * v
        hi = i.parts_cost.high + i.labour_hours.high * i.labour_rate_per_hour + dt.high * v
        one_time = _r(lo, hi)
        formula["one_time_cost"] = (
            f"One-time cost = parts + labour hours x rate + install downtime x value per minute = "
            f"{_fmt(i.parts_cost)} + {_fmt(i.labour_hours)} h x {i.labour_rate_per_hour:g} + "
            f"{_fmt(dt)} min x {(_money(v)):g} = {_fmt(one_time)}")
        if i.labour_rate_per_hour == 0 and i.labour_hours.high > 0:
            warnings.append("No labour rate entered: labour hours are not costed.")

    weekly = annual = None
    if vpm is not None:
        wl = rec.low * vpm + freed.low * i.labour_rate_per_hour
        wh = rec.high * vpm + freed.high * i.labour_rate_per_hour
        weekly = _r(wl, wh)
        formula["weekly_benefit"] = (
            f"Weekly benefit = recovered min x value per minute + labour hours freed x rate = "
            f"{_fmt(rec)} x {_money(vpm):g} + {_fmt(freed)} h x {i.labour_rate_per_hour:g} = {_fmt(weekly)}")
        rc = i.recurring_cost_per_year
        annual = _r(wl * i.weeks_per_year - rc.high, wh * i.weeks_per_year - rc.low)
        formula["annual_benefit"] = (f"Annual benefit = weekly benefit x {i.weeks_per_year:g} weeks - recurring cost = "
                                     f"{_fmt(weekly)} x {i.weeks_per_year:g} - {_fmt(rc)} = {_fmt(annual)}")
    else:
        formula["weekly_benefit"] = "Weekly benefit: needs a value per minute"
        formula["annual_benefit"] = "Annual benefit: needs a value per minute"

    payback = net = None
    if one_time is not None and annual is not None:
        def months(cost: float, benefit: float) -> Optional[float]:
            if benefit <= 0:
                return None
            return _num(round(cost / benefit * 12, 1))
        payback = Range(low=months(one_time.low, annual.high), high=months(one_time.high, annual.low))
        if payback.high is None:
            warnings.append("At the low end of the estimate this does not pay back: the annual benefit is zero "
                            "or less." if payback.low is not None else
                            "This does not pay back: the annual benefit is zero or less.")
        formula["payback_months"] = (f"Simple payback = one-time cost / annual benefit x 12 = {_fmt(one_time)} / "
                                     f"{_fmt(annual)} x 12 = {_fmt(payback, ' months')} (best to worst case)")
        h = i.horizon_years
        net = _r(annual.low * h - one_time.high, annual.high * h - one_time.low)
        formula["net_3yr"] = (f"Net over {h} years = annual benefit x {h} - one-time cost = {_fmt(annual)} x {h} - "
                              f"{_fmt(one_time)} = {_fmt(net)} (worst to best case, undiscounted)")
    else:
        formula["payback_months"] = "Simple payback: needs the one-time cost and a value per minute"
        formula["net_3yr"] = f"Net over {i.horizon_years} years: needs the one-time cost and a value per minute"

    ranges = [i.parts_cost, i.labour_hours, i.install_downtime_minutes, i.expected_reduction,
              i.labour_hours_freed_per_week, i.recurring_cost_per_year]
    is_estimate = any(r is not None and r.low != r.high for r in ranges)
    return PaybackResult(inputs=i, value_per_minute=_money(vpm) if vpm is not None else None, one_time_cost=one_time,
                         recovered_minutes_per_week=rec, labour_hours_freed_per_year=freed_year,
                         weekly_benefit=weekly, annual_benefit=annual, payback_months=payback, net_3yr=net,
                         is_estimate=is_estimate, formula=formula, warnings=warnings)


def horizon_for(category: str) -> Literal["short", "long"]:
    """Short-term (fix, spare, PM change, poka-yoke) or long-term (retrofit, automation, redesign)."""
    if category in SHORT_TERM:
        return "short"
    if category in LONG_TERM:
        return "long"
    raise PaybackInputError(f"unknown category {category!r}", details={"field": "category"})


__all__ = [
    "CALCULATOR_VERSION", "CATEGORIES", "Category", "DEFAULT_HORIZON_YEARS", "DEFAULT_REDUCTION",
    "DEFAULT_WEEKS_PER_YEAR", "LONG_TERM", "PAYBACK_SOURCE", "PaybackInputError", "PaybackInputs", "PaybackResult",
    "Range", "SHORT_TERM", "ValuePerMinute", "calculate", "default_inputs", "horizon_for", "weekly_minutes",
]
