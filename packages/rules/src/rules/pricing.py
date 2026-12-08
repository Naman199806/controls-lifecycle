"""Plans, quotes and pilot success criteria (brief 115). Deterministic: the only code that states a price.

Three plans:

    pilot   one line, 30 days, free; 2 to 3 success criteria agreed up front
    line    price per line per year: the first line at ``first_line``, each extra line at ``extra_line``
    plant   every line of the plant, priced like ``line`` but never above ``plant_cap`` a year

    line price(n)   = first_line + (n - 1) x extra_line
    plant price(n)  = min(line price(n), plant_cap)

A quote is for one year. Its default start is the first day of the plant's next budget year (strictly after
the issue date, so it can sit in next year's budget), it ends a year less a day later, and it is valid for
``quote_valid_days`` from the issue date. No payment is taken anywhere: a quote and an order form are documents
a person signs.

Pilot success criteria come from a fixed list. Evidence fills in an observed value; ``suggest_met`` compares it
with the target (a fixed comparison, never an LLM) and a person confirms each criterion. Only confirmed
criteria count in the pilot results.

THE PRICE BOOK BELOW IS THE ONE PLACE PRICES LIVE. Change ``PRICE_BOOK`` to change every price the API, the
PDFs and the tests use (the landing pages are checked against it by apps/landing/tests). No I/O, no randomness.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Iterable, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, ConfigDict

CALCULATOR_VERSION = "pricing-1.0"
PRICING_SOURCE = ("Racklore price book (rules.pricing.PRICE_BOOK), set from the December 2026 buyer panel: "
                  "$5,000 a year read as a bargain, $9,000 as getting expensive, about $12,000 as the ceiling.")

PlanKind = Literal["pilot", "line", "plant"]
PLAN_KINDS: tuple[str, ...] = ("pilot", "line", "plant")
MAX_LINES = 200
MAX_START_MONTHS = 18


class PricingInputError(ValueError):
    """An input the calculator cannot use. A plain ValueError like the other rules calculators; the API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


# ==== THE PRICE BOOK (edit here) ===================================================================

@dataclass(frozen=True)
class PriceBook:
    first_line: int = 6000          # a year, the first line
    extra_line: int = 3000          # a year, each extra line
    plant_cap: int = 12000          # a year, a whole plant never costs more
    pilot_days: int = 30
    pilot_results_day: int = 25     # the one-page results PDF is due on this day of the pilot
    quote_valid_days: int = 60
    currency: str = "USD"
    status_note: str = "Prices to test with design partners."

    def __post_init__(self) -> None:
        for name in ("first_line", "extra_line", "plant_cap"):
            v = getattr(self, name)
            if not isinstance(v, int) or v < 0:
                raise PricingInputError(f"{name} must be a whole amount, 0 or more", field=name)
        if self.extra_line > self.first_line:
            raise PricingInputError("an extra line cannot cost more than the first line", field="extra_line")
        if self.plant_cap < self.first_line:
            raise PricingInputError("the plant cap must be at least the price of one line", field="plant_cap")
        if not 1 <= self.pilot_days <= 90:
            raise PricingInputError("a pilot runs 1 to 90 days", field="pilot_days")
        if not 1 <= self.pilot_results_day <= self.pilot_days:
            raise PricingInputError("the results day falls inside the pilot", field="pilot_results_day")
        if not 1 <= self.quote_valid_days <= 365:
            raise PricingInputError("a quote is valid 1 to 365 days", field="quote_valid_days")


PRICE_BOOK = PriceBook()

# ===================================================================================================


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class LineItem(_Frozen):
    label: str
    quantity: int
    unit_price: int
    amount: int


class PlanPrice(_Frozen):
    kind: PlanKind
    lines: int
    items: list[LineItem]
    list_amount: int          # before the plant cap
    amount: int               # a year
    cap_applied: bool
    currency: str


def money(v: int, currency: str = "USD") -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,}" if currency == "USD" else f"{sign}{abs(v):,} {currency}"


def _lines(n: int) -> int:
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= MAX_LINES:
        raise PricingInputError(f"lines must be 1 to {MAX_LINES}", field="lines")
    return n


def line_price(lines: int, *, book: PriceBook = PRICE_BOOK) -> int:
    n = _lines(lines)
    return book.first_line + (n - 1) * book.extra_line


def plan_price(kind: PlanKind, lines: int, *, book: PriceBook = PRICE_BOOK) -> PlanPrice:
    """The yearly price of a plan with its line items (pilot: one line, free)."""
    n = _lines(lines)
    if kind == "pilot":
        if n != 1:
            raise PricingInputError("a pilot covers one line", field="lines")
        items = [LineItem(label=f"Pilot: one line for {book.pilot_days} days", quantity=1, unit_price=0, amount=0)]
        return PlanPrice(kind=kind, lines=1, items=items, list_amount=0, amount=0, cap_applied=False,
                         currency=book.currency)
    if kind not in ("line", "plant"):
        raise PricingInputError(f"plan must be one of {', '.join(PLAN_KINDS)}", field="kind")
    items = [LineItem(label="First line", quantity=1, unit_price=book.first_line, amount=book.first_line)]
    if n > 1:
        items.append(LineItem(label="Extra lines", quantity=n - 1, unit_price=book.extra_line,
                              amount=(n - 1) * book.extra_line))
    listed = line_price(n, book=book)
    capped = kind == "plant" and listed > book.plant_cap
    if capped:
        items.append(LineItem(label=f"Plant cap ({money(book.plant_cap, book.currency)} a year)", quantity=1,
                              unit_price=book.plant_cap - listed, amount=book.plant_cap - listed))
    return PlanPrice(kind=kind, lines=n, items=items, list_amount=listed, amount=min(listed, book.plant_cap)
                     if kind == "plant" else listed, cap_applied=capped, currency=book.currency)


def recommend_plan(lines: int, *, book: PriceBook = PRICE_BOOK) -> PlanKind:
    """The cheaper paid plan for this many lines; per line when they cost the same (it is the simpler one)."""
    return "plant" if line_price(lines, book=book) > book.plant_cap else "line"


# ---- dates ---------------------------------------------------------------------------------------

def _one_year_on(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                       # 29 February
        return date(d.year + 1, 3, 1)


def term_end(start: date) -> date:
    """A one-year term's last day."""
    return _one_year_on(start) - timedelta(days=1)


def budget_year_start(today: date, fiscal_year_start_month: int = 1) -> date:
    """The first day of the plant's next budget year, strictly after ``today``."""
    m = fiscal_year_start_month
    if not isinstance(m, int) or not 1 <= m <= 12:
        raise PricingInputError("budget year start month must be 1 to 12", field="fiscal_year_start_month")
    this = date(today.year, m, 1)
    return this if this > today else date(today.year + 1, m, 1)


@dataclass(frozen=True)
class PilotDates:
    start: date
    end: date
    results_due: date


def pilot_dates(start: date, *, book: PriceBook = PRICE_BOOK) -> PilotDates:
    """Day 1 is the start; the pilot ends on day ``pilot_days``; results are due on day ``pilot_results_day``."""
    return PilotDates(start=start, end=start + timedelta(days=book.pilot_days - 1),
                      results_due=start + timedelta(days=book.pilot_results_day - 1))


# ---- pilot success criteria ----------------------------------------------------------------------

@dataclass(frozen=True)
class Criterion:
    key: str
    template: str
    unit: str
    direction: Literal["at_least", "at_most"]
    default_target: float
    max_target: float
    evidence_hint: str

    def label(self, target: Optional[float] = None) -> str:
        t = self.default_target if target is None else target
        return self.template.format(t=f"{t:g}")


CRITERIA: tuple[Criterion, ...] = (
    Criterion("discontinued_no_spare", "Flags at least {t} discontinued or end-of-life parts with no spare on the shelf",
              "parts", "at_least", 5, 10_000, "Line health report: discontinued parts with no spare"),
    Criterion("mttr_repeat_faults", "Cuts mean time to repair on repeat faults by at least {t}%",
              "percent", "at_least", 20, 100, "Pilot tracker: MTTR baseline against now"),
    Criterion("cited_rungs_check_out", "Every cited rung checks out: at least {t}% of cited rungs confirmed by an engineer",
              "percent", "at_least", 100, 100, "Engineer's check of the rungs the fault traces cited"),
    Criterion("line_live_hours", "Line live, files in to first report, within {t} hours",
              "hours", "at_most", 8, 720, "Onboarding checklist: time from first file to first report"),
    Criterion("stop_hours_avoided", "Avoids at least {t} hours of unplanned stop, confirmed by the plant",
              "hours", "at_least", 4, 10_000, "Pilot tracker: a confirmed avoided stop"),
)
CRITERIA_BY_KEY: dict[str, Criterion] = {c.key: c for c in CRITERIA}
MIN_CRITERIA, MAX_CRITERIA = 2, 3


class PickedCriterion(_Frozen):
    key: str
    target: float
    label: str
    unit: str
    direction: str


def _criterion(key: str) -> Criterion:
    c = CRITERIA_BY_KEY.get(key)
    if c is None:
        raise PricingInputError(f"unknown criterion {key!r}; pick from {', '.join(CRITERIA_BY_KEY)}", field="criteria")
    return c


def _target(c: Criterion, target: Optional[float]) -> float:
    t = c.default_target if target is None else target
    if not isinstance(t, (int, float)) or isinstance(t, bool) or t != t or t in (float("inf"), float("-inf")):
        raise PricingInputError(f"{c.key}: target must be a number", field="target")
    if not 0 < t <= c.max_target:
        raise PricingInputError(f"{c.key}: target must be above 0 and at most {c.max_target:g}", field="target")
    return float(t)


def check_criteria(picked: Iterable[tuple[str, Optional[float]]]) -> list[PickedCriterion]:
    """2 to 3 criteria from the fixed list, each once, with a target (the default when None)."""
    picked = list(picked)
    if not MIN_CRITERIA <= len(picked) <= MAX_CRITERIA:
        raise PricingInputError(f"pick {MIN_CRITERIA} to {MAX_CRITERIA} success criteria", field="criteria")
    seen: set[str] = set()
    out = []
    for key, target in picked:
        c = _criterion(key)
        if key in seen:
            raise PricingInputError(f"{key} is picked twice", field="criteria")
        seen.add(key)
        t = _target(c, target)
        out.append(PickedCriterion(key=key, target=t, label=c.label(t), unit=c.unit, direction=c.direction))
    return out


def suggest_met(key: str, target: float, observed: Optional[float]) -> Optional[bool]:
    """Does the observed value meet the target? None with no observation. A suggestion: a person confirms."""
    c = _criterion(key)
    if observed is None:
        return None
    return observed >= target if c.direction == "at_least" else observed <= target


class CriterionState(_Frozen):
    criterion: str
    target: float
    observed: Optional[float] = None
    met: Optional[bool] = None
    confirmed: bool = False


class PilotSummary(_Frozen):
    total: int
    confirmed: int
    met: int
    all_confirmed: bool
    all_met: bool
    headline: str


def pilot_summary(states: Sequence[CriterionState | Mapping[str, Any]]) -> PilotSummary:
    """Counts from the criteria; only confirmed ones count. The headline comes from fixed templates."""
    st = [s if isinstance(s, CriterionState) else CriterionState.model_validate(s) for s in states]
    total = len(st)
    confirmed = sum(1 for s in st if s.confirmed)
    met = sum(1 for s in st if s.confirmed and s.met)
    open_ = total - confirmed
    if total and met == total:
        headline = f"All {total} success criteria met and confirmed."
    else:
        headline = f"{met} of {total} success criteria met and confirmed"
        headline += f"; {open_} still to confirm." if open_ else "."
    return PilotSummary(total=total, confirmed=confirmed, met=met, all_confirmed=total > 0 and open_ == 0,
                        all_met=total > 0 and met == total, headline=headline)


# ---- quote ---------------------------------------------------------------------------------------

class Quote(_Frozen):
    kind: PlanKind
    lines: int
    items: list[LineItem]
    list_amount: int
    amount: int
    cap_applied: bool
    currency: str
    issued_on: date
    start: date
    end: date
    valid_until: date
    notes: list[str]
    price_note: str
    calculator_version: str = CALCULATOR_VERSION
    source: str = PRICING_SOURCE


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def build_quote(kind: PlanKind, lines: int, *, issued_on: date, start: Optional[date] = None,
                fiscal_year_start_month: int = 1, book: PriceBook = PRICE_BOOK) -> Quote:
    """A one-year quote for a paid plan. Start defaults to the next budget year; never before the issue date."""
    if kind == "pilot":
        raise PricingInputError("a pilot is free and needs no quote; quote a line or plant plan", field="kind")
    price = plan_price(kind, lines, book=book)
    start = start or budget_year_start(issued_on, fiscal_year_start_month)
    if start < issued_on:
        raise PricingInputError("the start date cannot be before the quote date", field="start")
    if _months_between(issued_on, start) > MAX_START_MONTHS:
        raise PricingInputError(f"the start date must be within {MAX_START_MONTHS} months of the quote", field="start")
    notes = messaging(book=book)[:1] + [
        "Annual subscription, invoiced at the start date. No payment is taken by this quote or in the app.",
        "Read-only: we read your files and systems and never write to a PLC, MES or CMMS.",
        "Works alongside your CMMS; it does not replace it.",
        "Data export at any time in documented formats (CSV, JSON, PDF).",
    ]
    return Quote(kind=kind, lines=price.lines, items=price.items, list_amount=price.list_amount, amount=price.amount,
                 cap_applied=price.cap_applied, currency=book.currency, issued_on=issued_on, start=start,
                 end=term_end(start), valid_until=issued_on + timedelta(days=book.quote_valid_days), notes=notes,
                 price_note=book.status_note)


# ---- messaging -----------------------------------------------------------------------------------

def messaging(*, book: PriceBook = PRICE_BOOK) -> list[str]:
    """What every price shows, in this order: the free pilot first, then the per-line price, then the CMMS."""
    c: Callable[[int], str] = lambda v: money(v, book.currency)  # noqa: E731
    return [
        f"First line free for {book.pilot_days} days.",
        f"Then {c(book.first_line)} a year for the first line, {c(book.extra_line)} a year for each extra line; "
        f"a whole plant is capped at {c(book.plant_cap)} a year.",
        "Works alongside your CMMS: we read from it and never write back.",
    ]


__all__ = ["CALCULATOR_VERSION", "CRITERIA", "CRITERIA_BY_KEY", "MAX_CRITERIA", "MAX_LINES", "MIN_CRITERIA",
           "PLAN_KINDS", "PRICE_BOOK", "PRICING_SOURCE", "Criterion", "CriterionState", "LineItem", "PickedCriterion",
           "PilotDates", "PilotSummary", "PlanKind", "PlanPrice", "PriceBook", "PricingInputError", "Quote",
           "budget_year_start", "build_quote", "check_criteria", "line_price", "messaging", "money", "pilot_dates",
           "pilot_summary", "plan_price", "recommend_plan", "suggest_met", "term_end"]
