"""Expected back-up time (brief 152): the moment a stop starts, say when the line usually runs again.

At 2 a.m. the line owner's first question is "how long?". This rule answers it from the line's own history,
with a fixed method a person can check stop by stop:

1. **Which past stops.** Closed stops of the same line that started in the 12 months before the moment asked
   about (``WINDOW_DAYS``), newest first, at most ``MAX_STOPS`` (20). A stop still open, or one that started at
   or after that moment, never counts.
2. **Most specific first, labelled** (``BASES``). Same machine and same fault; when fewer than ``MIN_STOPS`` (3),
   the same fault on any machine of the line; then the same machine with any fault; then "Not enough history
   yet." and no number at all. Fault codes match ignoring case and surrounding spaces.
3. **Stop log, else stops found in work orders.** At each step the plant's stop log is tried first, then the
   stops found in CMMS work orders (corrective orders, or orders with a failure code that are not preventive or
   inspection, timed as brief 149 times them: the downtime field, else opened to completed capped at 8 hours).
   One estimate never mixes the two.
4. **The numbers.** The median minutes from stop to running again, and the range from the 25th to the 75th
   percentile, with the count. Percentiles interpolate linearly between the closest ranks (the common
   "type 7" definition). Stops far from the rest (beyond 1.5 times the interquartile range from the quartiles,
   Tukey's fences) are kept in the numbers, because the median barely moves for them, and marked in the list.

Deterministic: no LLM, no randomness, no network. Read-only: it reads history, it never writes to a PLC, MES or
CMMS. AI may explain the result; it never produces the number.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Iterable, Literal, Optional, Sequence

from .stops_from_work_orders import CAP_MINUTES, METHOD_LABELS as WO_METHOD_LABELS

RULE = "rules.back_up_time"
METHOD_VERSION = "back-up-time-1"
WINDOW_DAYS = 365
MAX_STOPS = 20
MIN_STOPS = 3
OUTLIER_IQR = 1.5
NOT_ENOUGH = "Not enough history yet."

Source = Literal["stop_log", "work_orders"]
Basis = Literal["machine_fault", "line_fault", "machine_any_fault", "none"]
BASES: tuple[Basis, ...] = ("machine_fault", "line_fault", "machine_any_fault")
SOURCES: tuple[Source, ...] = ("stop_log", "work_orders")

BASIS_LABELS: dict[str, str] = {
    "machine_fault": "Same machine, same fault",
    "line_fault": "Same fault on any machine of this line",
    "machine_any_fault": "Same machine, any fault",
    "none": "Not enough history",
}
SOURCE_LABELS: dict[str, str] = {
    "stop_log": "From the stop log",
    "work_orders": "From stops found in work orders",
}
STOP_LOG_TIMING = "stop log start to end"

METHOD = (
    f"Past closed stops of this line from the {WINDOW_DAYS // 365 * 12} months before this stop, newest first, at "
    f"most {MAX_STOPS}: the same machine and fault; when fewer than {MIN_STOPS}, the same fault on any machine of "
    "the line; then the same machine with any fault. The stop log is used first, then stops found in work orders, "
    "never both in one estimate. The number is the median minutes to running again; the range is the 25th to "
    "75th percentile (linear interpolation). Stops far from the rest (1.5 times the interquartile range beyond "
    "the quartiles) are kept and marked.")


# ---- inputs -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PastStop:
    """One past stop of the line. ``minutes`` is None while the stop is open (it never counts then)."""
    ref: str                          # provenance: "downtime_event:<id>" or "work_order:<id>"
    source: Source
    machine_id: Optional[str]
    machine: Optional[str]
    fault_code: Optional[str]
    started_at: datetime
    minutes: Optional[float]
    fixed_by: Optional[str] = None    # what fixed it, as recorded (incident fix, work-order description)
    link: Optional[str] = None        # app path of the record
    timing: str = STOP_LOG_TIMING     # how ``minutes`` was measured
    outlier: bool = False             # set by ``estimate`` on the stops it used


def fault_key(code: Optional[str]) -> Optional[str]:
    k = " ".join((code or "").split()).upper()
    return k or None


def stop_log_stop(*, id: str, machine_id: Optional[str], machine: Optional[str], started_at: datetime,
                  ended_at: Optional[datetime], fault_code: Optional[str], fixed_by: Optional[str],
                  link: Optional[str]) -> PastStop:
    """A stop from the plant's stop log (downtime events): minutes from start to end."""
    minutes = None
    if ended_at is not None and ended_at >= started_at:
        minutes = (ended_at - started_at).total_seconds() / 60.0
    return PastStop(ref=f"downtime_event:{id}", source="stop_log", machine_id=machine_id, machine=machine,
                    fault_code=fault_code, started_at=started_at, minutes=minutes, fixed_by=fixed_by, link=link,
                    timing=STOP_LOG_TIMING)


def is_breakdown_order(wo_type: str, failure_code: Optional[str]) -> bool:
    """Same test as ``rules.line_health.WorkOrderIn.is_failure``: a corrective order, or one with a failure code
    that is not preventive or inspection work."""
    return wo_type == "corrective" or (bool((failure_code or "").strip()) and wo_type not in ("preventive", "inspection"))


def work_order_stop(*, id: str, machine_id: Optional[str], machine: Optional[str], opened_at: datetime,
                    closed_at: Optional[datetime], downtime_minutes: Optional[float], wo_type: str,
                    failure_code: Optional[str], description: Optional[str], link: Optional[str]) -> Optional[PastStop]:
    """A stop found in a CMMS work order, or None when the order is not a breakdown. Timed like brief 149: the
    downtime field (a 0 reads as "not filled in"), else opened to completed capped at ``CAP_MINUTES``."""
    if not is_breakdown_order(wo_type, failure_code):
        return None
    minutes: Optional[float] = None
    timing = WO_METHOD_LABELS["no_end"]
    if downtime_minutes is not None and downtime_minutes > 0:
        minutes, timing = float(downtime_minutes), WO_METHOD_LABELS["downtime_field"]
    elif closed_at is not None and closed_at >= opened_at:
        minutes = min((closed_at - opened_at).total_seconds() / 60.0, float(CAP_MINUTES))
        timing = WO_METHOD_LABELS["opened_completed_capped"]
    return PastStop(ref=f"work_order:{id}", source="work_orders", machine_id=machine_id, machine=machine,
                    fault_code=failure_code, started_at=opened_at, minutes=minutes,
                    fixed_by=(description or "").strip() or None, link=link, timing=timing)


# ---- the numbers ------------------------------------------------------------------------------------

def quantile(values: Iterable[float], q: float) -> float:
    """Linear interpolation between closest ranks ("type 7"): h = (n - 1) * q."""
    xs = sorted(values)
    if not xs:
        raise ValueError("quantile of no values")
    h = (len(xs) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def _whole(minutes: float) -> int:
    return int(math.floor(minutes + 0.5))   # half up, so 32.5 reads 33 on every platform


def format_minutes(minutes: float) -> str:
    m = _whole(minutes)
    if m < 60:
        return f"{m} min"
    h, rest = divmod(m, 60)
    return f"{h} h" if rest == 0 else f"{h} h {rest} min"


@dataclass(frozen=True)
class Tried:
    basis: Basis
    source: Source
    count: int


@dataclass(frozen=True)
class Estimate:
    basis: Basis
    source: Optional[Source]
    count: int
    median_minutes: Optional[float]
    p25_minutes: Optional[float]
    p75_minutes: Optional[float]
    sentence: str
    used: tuple[PastStop, ...] = ()
    tried: tuple[Tried, ...] = ()
    notes: tuple[str, ...] = ()
    outliers: int = 0
    rule: str = RULE
    method_version: str = METHOD_VERSION
    method: str = METHOD
    window_days: int = WINDOW_DAYS
    min_stops: int = MIN_STOPS
    max_stops: int = MAX_STOPS

    @property
    def basis_label(self) -> str:
        return BASIS_LABELS[self.basis]

    @property
    def source_label(self) -> Optional[str]:
        return SOURCE_LABELS[self.source] if self.source else None


def format_range(low: float, high: float) -> str:
    """"25 to 55 min"; "50 min to 1 h 20 min" once either end reaches an hour."""
    if _whole(high) < 60:
        return f"{_whole(low)} to {_whole(high)} min"
    return f"{format_minutes(low)} to {format_minutes(high)}"


def sentence(median: float, low: float, high: float, count: int) -> str:
    stops = "past stop" if count == 1 else "past stops"
    return f"Usually running again in about {format_minutes(median)} ({count} {stops}, {format_range(low, high)})."


def _matches(s: PastStop, basis: Basis, machine_id: Optional[str], fault: Optional[str]) -> bool:
    if basis == "machine_fault":
        return s.machine_id == machine_id and fault_key(s.fault_code) == fault
    if basis == "line_fault":
        return fault_key(s.fault_code) == fault
    return s.machine_id == machine_id


def _candidates(stops: Sequence[PastStop], at: datetime) -> list[PastStop]:
    since = at - timedelta(days=WINDOW_DAYS)
    got = [s for s in stops if s.minutes is not None and s.minutes >= 0 and since <= s.started_at < at]
    return sorted(got, key=lambda s: (s.started_at, s.ref), reverse=True)


def estimate(*, machine_id: Optional[str], fault_code: Optional[str], at: datetime,
             stop_log: Sequence[PastStop] = (), work_order_stops: Sequence[PastStop] = ()) -> Estimate:
    """The expected back-up time for a stop on ``machine_id`` with ``fault_code`` that started at ``at``."""
    fault = fault_key(fault_code)
    pools = {"stop_log": _candidates(stop_log, at), "work_orders": _candidates(work_order_stops, at)}
    tried: list[Tried] = []
    notes: list[str] = []
    for basis in BASES:
        if basis in ("machine_fault", "machine_any_fault") and machine_id is None:
            continue
        if basis in ("machine_fault", "line_fault") and fault is None:
            continue
        for source in SOURCES:
            hits = [s for s in pools[source] if _matches(s, basis, machine_id, fault)]
            tried.append(Tried(basis, source, len(hits)))
            if len(hits) < MIN_STOPS:
                continue
            used = hits[:MAX_STOPS]
            minutes = [s.minutes for s in used if s.minutes is not None]
            med, q1, q3 = quantile(minutes, 0.5), quantile(minutes, 0.25), quantile(minutes, 0.75)
            spread = q3 - q1
            low, high = q1 - OUTLIER_IQR * spread, q3 + OUTLIER_IQR * spread
            marked = tuple(replace(s, outlier=not (low <= (s.minutes or 0.0) <= high)) for s in used)
            n_out = sum(s.outlier for s in marked)
            if basis != BASES[0] and machine_id is not None and fault is not None:
                notes.append(f"Fewer than {MIN_STOPS} past stops with the same machine and fault, so this uses: "
                             f"{BASIS_LABELS[basis].lower()}.")
            if source == "work_orders":
                notes.append("The stop log has too few stops for this, so these are stops found in work orders: "
                             "their times come from work-order fields and are less exact.")
            if n_out:
                notes.append(f"{n_out} past {'stop is' if n_out == 1 else 'stops are'} far from the rest: kept in "
                             "the numbers and marked in the list.")
            return Estimate(basis=basis, source=source, count=len(used), median_minutes=med, p25_minutes=q1,
                            p75_minutes=q3, sentence=sentence(med, q1, q3, len(used)), used=marked,
                            tried=tuple(tried), notes=tuple(notes), outliers=n_out)
    notes.append(f"Fewer than {MIN_STOPS} past closed stops on this line in the last 12 months for the same machine "
                 "and fault, the same fault or the same machine.")
    return Estimate(basis="none", source=None, count=0, median_minutes=None, p25_minutes=None, p75_minutes=None,
                    sentence=NOT_ENOUGH, tried=tuple(tried), notes=tuple(notes))


__all__ = [
    "BASES", "BASIS_LABELS", "Estimate", "MAX_STOPS", "METHOD", "METHOD_VERSION", "MIN_STOPS", "NOT_ENOUGH",
    "PastStop", "RULE", "SOURCE_LABELS", "SOURCES", "Tried", "WINDOW_DAYS", "estimate", "fault_key",
    "format_minutes", "format_range", "is_breakdown_order", "quantile", "sentence", "stop_log_stop", "work_order_stop",
]
