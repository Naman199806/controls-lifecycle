"""Downtime cost and ROI calculator (brief 134). Deterministic: the one place this estimate is computed.

A plant manager sees what unplanned downtime costs today and what Racklore could save, with every assumption
on screen and editable. All inputs are per line, then multiplied by the number of lines:

    stops a year           = stops per month x 12 x lines
    downtime hours today   = stops a year x minutes to fix / 60
    downtime cost today    = downtime hours today x cost per hour
    stops after            = stops a year x (1 - repeat share x repeat stop reduction)
    minutes to fix after   = minutes to fix x (1 - fix time reduction)
    downtime hours after   = stops after x minutes to fix after / 60
    saving a year          = (downtime hours today - downtime hours after) x cost per hour
    payback weeks          = Racklore price a year / (saving a year / 52), rounded to the next tenth of a week

The Racklore effects (fix time -20%, repeat stops -25%) are ASSUMPTIONS with conservative defaults, labelled
"assumption, adjust to your plant"; they are never measured results. The price is the per-line price from
``rules.pricing`` (plant pricing is offered after a pilot). The cost per hour is either the plant's own figure or
a public benchmark for its industry, quoted with its source and never rounded up; an industry figure is used only
for that industry. Sources are listed in data/benchmarks/sources.yml (the tests check they agree).

Money is rounded to whole dollars (half up). The landing page (apps/landing/roi.js) and the app's offline mode
(apps/web/features/roi/logic.ts) mirror this module; ``golden_vectors`` pins them (``python -m rules.roi``
rewrites the vector files). No LLM, no randomness, no I/O. An estimate for planning, not a guarantee.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from . import pricing

CALCULATOR_VERSION = "roi-1.0"
ASSUMPTION_LABEL = "assumption, adjust to your plant"
DEFAULT_FIX_TIME_REDUCTION_PCT = 20.0
DEFAULT_REPEAT_REDUCTION_PCT = 25.0
WEEKS_PER_YEAR = 52
MAX_STOPS_PER_MONTH = 10_000
MAX_MINUTES_TO_FIX = 10_080           # a week
MAX_COST_PER_HOUR = 100_000_000
NOTES = (
    "An estimate for planning, not a guarantee. Every input and assumption above is editable.",
    "The Racklore effects are assumptions with conservative defaults, not measured results.",
    "Benchmark costs come from surveys of large manufacturers; your own cost per hour may be far lower. "
    "Enter your own figure when you have it.",
    "Read-only: Racklore reads your files and systems and never writes to a PLC, MES or CMMS.",
)


class RoiInputError(ValueError):
    """An input the calculator cannot use. The API answers 422 with the message and field."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---- public benchmarks (quoted as published; see data/benchmarks/sources.yml) -----------------------

class RoiSource(_Frozen):
    source_id: str
    publisher: str
    title: str
    year: Optional[int]
    url: str


SOURCES: dict[str, RoiSource] = {s.source_id: s for s in (
    RoiSource(source_id="siemens-tcod-2024", publisher="Siemens", title="The True Cost of Downtime 2024", year=2024,
              url="https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf"),  # noqa: E501
    RoiSource(source_id="siemens-tcod-2024-fmcg", publisher="Siemens",
              title="The true cost of an hour's downtime: an industry analysis (blog summary of TCOD 2024, July 2024)",
              year=2024,
              url="https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/"),
    RoiSource(source_id="abb-value-of-reliability", publisher="ABB", title="ABB news release on the cost of unplanned downtime",
              year=None, url="https://new.abb.com/news/detail/129763"),
)}


class RoiCostSource(_Frozen):
    source_id: str              # a SOURCES key, or "plant" for the plant's own figure
    citation: str
    url: Optional[str]


@dataclass(frozen=True)
class Industry:
    key: str
    label: str
    cost_per_hour: Optional[int]
    source_id: Optional[str]
    citation: str


INDUSTRIES: tuple[Industry, ...] = (
    Industry("industrial", "Other industrial", 10_000, "abb-value-of-reliability",
             "ABB news release: most industrial respondents put sudden downtime at $10,000 to $500,000 per hour. "
             "The default is the low end of that range."),
    Industry("fmcg", "FMCG / consumer packaged goods", 36_000, "siemens-tcod-2024-fmcg",
             "Siemens, The True Cost of Downtime 2024 (blog summary, July 2024): FMCG/CPG, about $36,000 per hour "
             "of downtime."),
    Industry("automotive", "Automotive", 2_300_000, "siemens-tcod-2024",
             "Siemens, The True Cost of Downtime 2024: Automotive, $2.3 million per hour of downtime."),
    Industry("custom", "Your own figure", None, None, "Your own cost per downtime hour."),
)
INDUSTRY_BY_KEY: dict[str, Industry] = {i.key: i for i in INDUSTRIES}
OWN_FIGURE = RoiCostSource(source_id="plant", citation="Your plant's own cost per downtime hour.", url=None)


# ---- inputs and results ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RoiInputs:
    """Per line: stops per month, minutes to fix, the share of stops that repeat. ``cost_per_hour`` None uses the
    industry's cited benchmark. The two reduction percentages are the Racklore assumptions."""
    stops_per_month: float
    minutes_to_fix: float
    repeat_share_pct: float
    lines: int = 1
    industry: str = "industrial"
    cost_per_hour: Optional[float] = None
    fix_time_reduction_pct: float = DEFAULT_FIX_TIME_REDUCTION_PCT
    repeat_reduction_pct: float = DEFAULT_REPEAT_REDUCTION_PCT


class RoiAssumption(_Frozen):
    key: str
    name: str
    value: float
    unit: Literal["percent"] = "percent"
    label: str = ASSUMPTION_LABEL


class RoiFormula(_Frozen):
    key: str
    label: str
    formula: str
    filled: str


class RoiSensitivity(_Frozen):
    fix_time_reduction_pct: float
    repeat_reduction_pct: float
    saving_per_year: int
    payback_weeks: Optional[float]
    text: str


class RoiResult(_Frozen):
    industry: str
    cost_per_hour: float
    cost_source: RoiCostSource
    lines: int
    stops_per_year: float
    downtime_hours_today: float
    downtime_cost_today: int
    stops_after: float
    minutes_to_fix_after: float
    downtime_hours_after: float
    hours_saved: float
    saving_per_year: int
    price_plan: Literal["line"] = "line"
    price_per_year: int
    price_note: str
    payback_weeks: Optional[float]
    payback_text: str
    sensitivity: RoiSensitivity
    assumptions: list[RoiAssumption]
    formulas: list[RoiFormula]
    notes: list[str]
    sources: list[RoiSource]
    calculator_version: str = CALCULATOR_VERSION


# ---- helpers (mirrored in JS/TS: keep the operation order) ----------------------------------------

def _round_money(v: float) -> int:
    return int(math.floor(v + 0.5))


def _round2(v: float) -> float:
    return math.floor(v * 100 + 0.5) / 100


def money(v: float) -> str:
    return pricing.money(_round_money(v))


def _num(v: float) -> str:
    """12.5 -> "12.5", 20.0 -> "20": shortest round-trip, the same as JS String(number) below 1e15."""
    v = float(v)
    return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)


def _check_number(name: str, v: object, lo: float, hi: float) -> float:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v or v in (math.inf, -math.inf):
        raise RoiInputError(f"{name.replace('_', ' ')} must be a number", field=name)
    if not lo <= v <= hi:
        raise RoiInputError(f"{name.replace('_', ' ')} must be {_num(lo)} to {_num(hi)}", field=name)
    return float(v)


def payback_weeks(price: int, saving: int) -> Optional[float]:
    """Weeks for the yearly saving to cover the yearly price, rounded to the next tenth of a week. None with no saving."""
    if saving <= 0:
        return None
    return math.ceil(price * WEEKS_PER_YEAR * 10 / saving - 1e-9) / 10


def _payback_text(weeks: Optional[float]) -> str:
    if weeks is None:
        return "No payback: these assumptions give no saving."
    return f"Payback in {_num(weeks)} week{'' if weeks == 1 else 's'}."


def _hours_after(stops_year: float, minutes: float, repeat_share_pct: float, fix_pct: float, repeat_pct: float):
    stops_after = stops_year * (1 - (repeat_share_pct / 100) * (repeat_pct / 100))
    minutes_after = minutes * (1 - fix_pct / 100)
    return stops_after, minutes_after, stops_after * minutes_after / 60


def _resolve_cost(inp: RoiInputs) -> tuple[float, RoiCostSource]:
    ind = INDUSTRY_BY_KEY.get(inp.industry) if isinstance(inp.industry, str) else None
    if ind is None:
        raise RoiInputError(f"industry must be one of {', '.join(INDUSTRY_BY_KEY)}", field="industry")
    if inp.cost_per_hour is not None:
        return _check_number("cost_per_hour", inp.cost_per_hour, 0, MAX_COST_PER_HOUR), OWN_FIGURE
    if ind.cost_per_hour is None:
        raise RoiInputError("enter your cost per hour of downtime", field="cost_per_hour")
    src = SOURCES[ind.source_id or ""]
    return float(ind.cost_per_hour), RoiCostSource(source_id=src.source_id, citation=ind.citation, url=src.url)


def calculate(inp: RoiInputs) -> RoiResult:
    """Downtime cost today, the estimated saving, the price, payback and the half-effect sensitivity."""
    stops = _check_number("stops_per_month", inp.stops_per_month, 0, MAX_STOPS_PER_MONTH)
    minutes = _check_number("minutes_to_fix", inp.minutes_to_fix, 0, MAX_MINUTES_TO_FIX)
    repeat = _check_number("repeat_share_pct", inp.repeat_share_pct, 0, 100)
    fix_pct = _check_number("fix_time_reduction_pct", inp.fix_time_reduction_pct, 0, 100)
    rep_pct = _check_number("repeat_reduction_pct", inp.repeat_reduction_pct, 0, 100)
    lines = inp.lines
    if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= pricing.MAX_LINES:
        raise RoiInputError(f"lines must be 1 to {pricing.MAX_LINES}", field="lines")
    cph, cost_source = _resolve_cost(inp)

    stops_year = stops * 12 * lines
    hours_today = stops_year * minutes / 60
    cost_today = _round_money(hours_today * cph)
    stops_after, minutes_after, hours_after = _hours_after(stops_year, minutes, repeat, fix_pct, rep_pct)
    hours_saved = hours_today - hours_after
    saving = _round_money(hours_saved * cph)
    price = pricing.line_price(lines)
    weeks = payback_weeks(price, saving)

    half_fix, half_rep = fix_pct / 2, rep_pct / 2
    _, _, half_hours_after = _hours_after(stops_year, minutes, repeat, half_fix, half_rep)
    half_saving = _round_money((hours_today - half_hours_after) * cph)
    half_weeks = payback_weeks(price, half_saving)
    half_payback = ("no payback" if half_weeks is None
                    else f"payback in {_num(half_weeks)} week{'' if half_weeks == 1 else 's'}")
    sensitivity = RoiSensitivity(
        fix_time_reduction_pct=half_fix, repeat_reduction_pct=half_rep, saving_per_year=half_saving,
        payback_weeks=half_weeks,
        text=f"At half these effects ({_num(half_fix)}% shorter fixes, {_num(half_rep)}% fewer repeat stops): "
             f"saving {money(half_saving)} a year, {half_payback}.")

    s = "" if lines == 1 else "s"
    formulas = [
        RoiFormula(key="downtime_cost_today", label="Downtime cost a year today",
                   formula="stops per month x 12 x lines x minutes to fix / 60 x cost per hour",
                   filled=f"{_num(stops)} x 12 x {lines} x {_num(minutes)} / 60 x {money(cph)} = "
                          f"{_num(_round2(hours_today))} h x {money(cph)} = {money(cost_today)}"),
        RoiFormula(key="downtime_after", label="Downtime hours a year with the assumed effects",
                   formula="stops a year x (1 - repeat share x repeat stop reduction) x minutes to fix x "
                           "(1 - fix time reduction) / 60",
                   filled=f"{_num(_round2(stops_year))} x (1 - {_num(repeat)}% x {_num(rep_pct)}%) x {_num(minutes)} x "
                          f"(1 - {_num(fix_pct)}%) / 60 = {_num(_round2(hours_after))} h"),
        RoiFormula(key="saving_per_year", label="Estimated saving a year",
                   formula="(downtime hours today - downtime hours after) x cost per hour",
                   filled=f"({_num(_round2(hours_today))} - {_num(_round2(hours_after))}) h x {money(cph)} = "
                          f"{money(saving)}"),
        RoiFormula(key="price_per_year", label="Racklore price a year",
                   formula="first line + (lines - 1) x each extra line",
                   filled=f"{money(pricing.PRICE_BOOK.first_line)} + {lines - 1} x "
                          f"{money(pricing.PRICE_BOOK.extra_line)} = {money(price)} for {lines} line{s}"),
        RoiFormula(key="payback_weeks", label="Payback",
                   formula="price a year / (saving a year / 52), rounded to the next tenth of a week",
                   filled=(f"{money(price)} / ({money(saving)} / 52) = {_num(weeks)} week{'' if weeks == 1 else 's'}" if weeks is not None
                           else "no saving, so no payback")),
    ]
    assumptions = [
        RoiAssumption(key="fix_time_reduction_pct", name="Minutes to fix reduced by", value=fix_pct),
        RoiAssumption(key="repeat_reduction_pct", name="Repeat stops reduced by", value=rep_pct),
    ]
    used = [SOURCES[cost_source.source_id]] if cost_source.source_id in SOURCES else []
    return RoiResult(
        industry=inp.industry, cost_per_hour=cph, cost_source=cost_source, lines=lines, stops_per_year=stops_year,
        downtime_hours_today=_round2(hours_today), downtime_cost_today=cost_today, stops_after=_round2(stops_after),
        minutes_to_fix_after=_round2(minutes_after), downtime_hours_after=_round2(hours_after),
        hours_saved=_round2(hours_saved), saving_per_year=saving, price_per_year=price,
        price_note=f"{pricing.messaging()[0]} Then the per-line price from the Racklore price book; plant pricing "
                   "after your pilot.",
        payback_weeks=weeks, payback_text=_payback_text(weeks), sensitivity=sensitivity, assumptions=assumptions,
        formulas=formulas, notes=list(NOTES), sources=used)


# ---- what a form needs to start -------------------------------------------------------------------

class RoiIndustryOut(_Frozen):
    key: str
    label: str
    cost_per_hour: Optional[int]
    source: Optional[RoiCostSource]


class RoiDefaults(_Frozen):
    industry: str = "industrial"
    stops_per_month: float = 20
    minutes_to_fix: float = 30
    repeat_share_pct: float = 30
    lines: int = 1
    fix_time_reduction_pct: float = DEFAULT_FIX_TIME_REDUCTION_PCT
    repeat_reduction_pct: float = DEFAULT_REPEAT_REDUCTION_PCT
    note: str = "Example plant figures: replace them with your own. The two reductions are assumptions."


class RoiBenchmarks(_Frozen):
    industries: list[RoiIndustryOut]
    defaults: RoiDefaults
    sources: list[RoiSource]
    assumption_label: str = ASSUMPTION_LABEL
    notes: list[str]
    calculator_version: str = CALCULATOR_VERSION


def benchmarks() -> RoiBenchmarks:
    out = []
    for i in INDUSTRIES:
        src = None if i.source_id is None else RoiCostSource(source_id=i.source_id, citation=i.citation,
                                                              url=SOURCES[i.source_id].url)
        out.append(RoiIndustryOut(key=i.key, label=i.label, cost_per_hour=i.cost_per_hour, source=src))
    return RoiBenchmarks(industries=out, defaults=RoiDefaults(), sources=list(SOURCES.values()), notes=list(NOTES))


# ---- golden vectors for the JS/TS mirrors -------------------------------------------------------

_VECTOR_CASES: tuple[dict, ...] = (
    dict(industry="custom", cost_per_hour=10_000, stops_per_month=20, minutes_to_fix=30, repeat_share_pct=40, lines=2),
    dict(industry="industrial", stops_per_month=20, minutes_to_fix=30, repeat_share_pct=30, lines=1),
    dict(industry="fmcg", stops_per_month=12, minutes_to_fix=45, repeat_share_pct=35, lines=3),
    dict(industry="automotive", stops_per_month=8, minutes_to_fix=22, repeat_share_pct=20, lines=5),
    dict(industry="custom", cost_per_hour=1_250.5, stops_per_month=3.5, minutes_to_fix=17, repeat_share_pct=12.5,
         lines=1, fix_time_reduction_pct=7, repeat_reduction_pct=33),
    dict(industry="custom", cost_per_hour=900, stops_per_month=1, minutes_to_fix=5, repeat_share_pct=0, lines=12),
    dict(industry="fmcg", stops_per_month=0, minutes_to_fix=30, repeat_share_pct=50, lines=1),
    dict(industry="industrial", cost_per_hour=4_000, stops_per_month=40, minutes_to_fix=60, repeat_share_pct=100,
         lines=200, fix_time_reduction_pct=0, repeat_reduction_pct=0),
)


def golden_vectors() -> list[dict]:
    out = []
    for case in _VECTOR_CASES:
        r = calculate(RoiInputs(**case))
        out.append({"inputs": case, "expected": {
            "cost_per_hour": r.cost_per_hour, "downtime_hours_today": r.downtime_hours_today,
            "downtime_cost_today": r.downtime_cost_today, "downtime_hours_after": r.downtime_hours_after,
            "saving_per_year": r.saving_per_year, "price_per_year": r.price_per_year,
            "payback_weeks": r.payback_weeks, "half_saving_per_year": r.sensitivity.saving_per_year,
            "half_payback_weeks": r.sensitivity.payback_weeks, "sensitivity_text": r.sensitivity.text,
            "payback_text": r.payback_text}})
    return out


__all__ = ["ASSUMPTION_LABEL", "CALCULATOR_VERSION", "INDUSTRIES", "INDUSTRY_BY_KEY", "NOTES", "SOURCES",
           "RoiAssumption", "RoiBenchmarks", "RoiCostSource", "RoiDefaults", "RoiFormula", "RoiIndustryOut",
           "RoiInputError", "RoiInputs", "RoiResult", "RoiSensitivity", "RoiSource", "benchmarks", "calculate",
           "golden_vectors", "money", "payback_weeks"]


if __name__ == "__main__":   # python -m rules.roi : rewrite the mirrors' vector files
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    text = json.dumps(golden_vectors(), indent=2) + "\n"
    for p in (root / "apps/landing/tests/fixtures/roi_vectors.json", root / "apps/web/features/roi/roi-vectors.json"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"wrote {p}")
