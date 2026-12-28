"""Deterministic reliability rules for preventive maintenance (brief 94).

* ``reliability_stats``: MTBF and MTTR of one machine (or one failure mode) over a window, with the
  failure intervals. Zero failures is "not enough data", never an infinite MTBF.
* ``weibull_fit``: Weibull-lite. Median-rank regression (Bernard's approximation, X on Y) of the failure
  intervals gives the shape (beta) and scale (eta). Below ``MIN_INTERVALS_FOR_SHAPE`` intervals there is no
  shape: the answer is "not enough data", with no fake precision.
* ``recommend_for_task`` / ``recommend_for_machine``: keep, extend, shorten, add or remove a PM task, with
  the evidence (failure intervals, the fit, MTBF, drift) and the rule used. Every recommendation states its
  assumptions. Nothing is applied: a person accepts or rejects, and accepted ones are exported for the CMMS.
* ``infer_interval_days``: the interval of a PM the CMMS already runs, from its preventive work orders.

Rules (``rule_id``):
  PM-R0  a task without an interval cannot be tuned: keep, set the interval first.
  PM-R1  fewer than MIN_INTERVALS_FOR_SHAPE failure intervals: keep, not enough data.
  PM-R2  wear-out, the interval for the target reliability is close to the current one: keep.
  PM-R3  wear-out: shorten or extend to the interval at the target reliability (B10 life by default);
         an extension is capped at MAX_EXTEND_FACTOR x the current interval per step.
  PM-R4  random or early-life failures: a time-based replacement or overhaul does not prevent them
         (it can add early-life failures): remove it and use a condition check. Inspections are kept.
  PM-R5  process drift on the machine in the window: no extension (keep).
  PM-R6  failures no PM task covers, at least MIN_FAILURES_FOR_ADD of them: add a task.

Nothing here calls a model, reads the clock or touches I/O.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

POLICY_VERSION = "pm-reliability-1.0"
SOURCE = ("MTBF / MTTR: IEC 60050-192 (2015) dependability vocabulary. Weibull median-rank regression: "
          "R. B. Abernethy, The New Weibull Handbook, 5th ed. (2006), Bernard's approximation. Time-based tasks "
          "only for wear-out (age-related) failures: F. S. Nowlan and H. F. Heap, Reliability-Centered "
          "Maintenance (1978); SAE JA1011 / JA1012.")
MIN_FAILURES_FOR_MTBF = 2
MIN_INTERVALS_FOR_SHAPE = 5
MIN_FAILURES_FOR_ADD = 3
EARLY_LIFE_MAX_BETA = 0.8
WEAR_OUT_MIN_BETA = 1.3
DEFAULT_TARGET_RELIABILITY = 0.9
KEEP_BAND = (0.8, 1.25)          # proposed / current inside this band -> keep
MAX_EXTEND_FACTOR = 2.0
MAX_INTERVAL_DAYS = 3650

TaskKind = Literal["inspection", "lubrication", "cleaning", "adjustment", "calibration", "condition_check",
                   "replacement", "overhaul", "other"]
TASK_KINDS: tuple[str, ...] = ("inspection", "lubrication", "cleaning", "adjustment", "calibration",
                               "condition_check", "replacement", "overhaul", "other")
HARD_TIME_KINDS = frozenset({"replacement", "overhaul"})
Action = Literal["keep", "extend", "shorten", "add", "remove"]
DataStatus = Literal["ok", "not_enough_data"]
Pattern = Literal["early_life", "random", "wear_out", "unknown"]


class ReliabilityInputError(ValueError):
    """An input these rules cannot use (window backwards, target reliability out of range). The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FailureRecord(_M):
    """One failure of a machine: an incident or a corrective work order."""
    at: datetime
    repair_minutes: Optional[float] = Field(default=None, ge=0)
    fault_code: Optional[str] = Field(default=None, max_length=100)
    source: Literal["incident", "work_order"]
    ref: str = Field(max_length=100)
    label: str = Field(default="", max_length=300)


class PmTaskRef(_M):
    """What the rules need of a PM task."""
    id: str
    title: str = Field(max_length=300)
    kind: TaskKind = "other"
    interval_days: Optional[int] = Field(default=None, ge=1, le=MAX_INTERVAL_DAYS)
    failure_mode: Optional[str] = Field(default=None, max_length=300)
    fault_codes: list[str] = Field(default_factory=list)


class ReliabilityStats(_M):
    failures: int
    window_days: float
    operating_hours: float
    mtbf_hours: Optional[float]
    mttr_minutes: Optional[float]
    intervals_days: list[float]
    data_status: DataStatus
    message: str


class WeibullFit(_M):
    status: Literal["ok", "not_enough_data", "invalid"]
    n: int
    beta: Optional[float] = None
    eta_days: Optional[float] = None
    r_squared: Optional[float] = None
    pattern: Pattern = "unknown"
    message: str


class ReliabilityEvidence(_M):
    kind: Literal["failure_interval", "failure", "weibull", "mtbf", "drift", "pm_done", "task"]
    ref: str = Field(default="", max_length=100)
    label: str = Field(max_length=300)


class Recommendation(_M):
    task_id: Optional[str]
    title: str
    fault_code: Optional[str] = None
    action: Action
    current_interval_days: Optional[int]
    proposed_interval_days: Optional[int]
    data_status: DataStatus
    rule_id: str
    rule: str
    reasons: list[str]
    assumptions: list[str]
    evidence: list[ReliabilityEvidence]
    stats: ReliabilityStats
    fit: WeibullFit
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


RULES = {
    "PM-R0": "A task without an interval cannot be tuned",
    "PM-R1": f"Fewer than {MIN_INTERVALS_FOR_SHAPE} failure intervals: not enough data to change the interval",
    "PM-R2": "Wear-out failures; the interval at the target reliability is close to the current one",
    "PM-R3": "Wear-out failures: move the interval to the target reliability (Weibull B-life)",
    "PM-R4": "Random or early-life failures: a time-based replacement does not prevent them",
    "PM-R5": "Process drift on the machine: do not extend",
    "PM-R6": f"At least {MIN_FAILURES_FOR_ADD} failures that no PM task covers",
}


def _norm(code: Optional[str]) -> Optional[str]:
    c = (code or "").strip().upper()
    return c or None


def _days(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 86400


# ---- MTBF / MTTR ------------------------------------------------------------------------------

def reliability_stats(failures: Sequence[FailureRecord], window_start: datetime, window_end: datetime
                      ) -> ReliabilityStats:
    """MTBF = operating time (window minus repair time) / failures; MTTR = mean of the known repair times."""
    if window_end <= window_start:
        raise ReliabilityInputError("the window must end after it starts", field="window")
    inside = sorted((f for f in failures if window_start <= f.at <= window_end), key=lambda f: f.at)
    window_h = (window_end - window_start).total_seconds() / 3600
    repairs = [f.repair_minutes for f in inside if f.repair_minutes is not None]
    operating_h = max(0.0, window_h - sum(repairs) / 60)
    intervals = [round(_days(a.at, b.at), 3) for a, b in zip(inside, inside[1:])]
    n = len(inside)
    ok = n >= MIN_FAILURES_FOR_MTBF
    if n == 0:
        msg = "Not enough data: no failures recorded in this window, so there is no MTBF to show."
    elif not ok:
        msg = f"Not enough data: {n} failure in this window; MTBF needs at least {MIN_FAILURES_FOR_MTBF}."
    else:
        msg = f"{n} failures in {window_h / 24:.0f} days."
    return ReliabilityStats(
        failures=n, window_days=round(window_h / 24, 3), operating_hours=round(operating_h, 3),
        mtbf_hours=round(operating_h / n, 3) if ok else None,
        mttr_minutes=round(statistics.fmean(repairs), 3) if repairs else None,
        intervals_days=intervals, data_status="ok" if ok else "not_enough_data", message=msg)


# ---- Weibull-lite -----------------------------------------------------------------------------

def weibull_fit(intervals_days: Sequence[float]) -> WeibullFit:
    """Median-rank regression (X on Y) of complete failure intervals. Needs MIN_INTERVALS_FOR_SHAPE of them."""
    xs = sorted(float(x) for x in intervals_days)
    n = len(xs)
    if n < MIN_INTERVALS_FOR_SHAPE:
        return WeibullFit(status="not_enough_data", n=n,
                          message=f"Not enough data: {n} failure intervals; the failure pattern needs at least "
                                  f"{MIN_INTERVALS_FOR_SHAPE}.")
    if any(x <= 0 or not math.isfinite(x) for x in xs):
        return WeibullFit(status="invalid", n=n, message="Failure intervals must be positive (two failures at "
                                                         "the same time are one failure).")
    ln_t = [math.log(x) for x in xs]
    y = [math.log(-math.log(1 - (i - 0.3) / (n + 0.4))) for i in range(1, n + 1)]
    my, mx = statistics.fmean(y), statistics.fmean(ln_t)
    syy = sum((v - my) ** 2 for v in y)
    sxx = sum((v - mx) ** 2 for v in ln_t)
    sxy = sum((a - my) * (b - mx) for a, b in zip(y, ln_t))
    if sxx == 0 or sxy <= 0:
        return WeibullFit(status="invalid", n=n, message="All failure intervals are equal; no shape can be fitted.")
    b = sxy / syy                        # ln t = a + b * y  ->  beta = 1 / b, eta = exp(a)
    a = mx - b * my
    beta, eta = 1 / b, math.exp(a)
    r2 = (sxy * sxy) / (sxx * syy)
    pattern: Pattern = ("early_life" if beta < EARLY_LIFE_MAX_BETA
                        else "wear_out" if beta > WEAR_OUT_MIN_BETA else "random")
    words = {"early_life": "early-life failures (rate falls with age)",
             "random": "random failures (rate does not depend on age)",
             "wear_out": "wear-out failures (rate rises with age)"}[pattern]
    return WeibullFit(status="ok", n=n, beta=round(beta, 3), eta_days=round(eta, 3), r_squared=round(r2, 3),
                      pattern=pattern, message=f"Shape {beta:.2f} from {n} intervals: {words}.")


def interval_at_reliability(fit: WeibullFit, reliability: float) -> Optional[float]:
    """Age (days) by which a fraction 1 - reliability has failed: eta * (-ln R)^(1 / beta)."""
    if fit.status != "ok" or fit.beta is None or fit.eta_days is None:
        return None
    return fit.eta_days * (-math.log(reliability)) ** (1 / fit.beta)


# ---- recommendations --------------------------------------------------------------------------

def task_covers(task: PmTaskRef, failure: FailureRecord) -> bool:
    """A task with fault codes covers failures with one of them; a task without codes covers the machine."""
    if not task.fault_codes:
        return True
    return _norm(failure.fault_code) in {_norm(c) for c in task.fault_codes}


def _assumptions(target: float) -> list[str]:
    return [
        "Failure intervals are calendar days between failures; the machine is assumed to run a steady schedule.",
        f"Target reliability {target:.0%} between PMs (the interval by which {1 - target:.0%} would have failed).",
        f"The failure pattern needs at least {MIN_INTERVALS_FOR_SHAPE} failure intervals; below that nothing changes.",
        "A PM is assumed to restore the part to as-good-as-new.",
        f"An extension is at most {MAX_EXTEND_FACTOR:g}x the current interval per review.",
    ]


def _evidence(failures: Sequence[FailureRecord], st: ReliabilityStats, fit: WeibullFit,
              drift_events: int, pm_done: int) -> list[ReliabilityEvidence]:
    ev: list[ReliabilityEvidence] = []
    inside = sorted(failures, key=lambda f: f.at)
    for f in inside[-20:]:
        ev.append(ReliabilityEvidence(kind="failure", ref=f"{f.source}:{f.ref}",
                           label=(f"{f.at:%Y-%m-%d} {f.label}".strip())[:300]))
    for a, b in list(zip(inside, inside[1:]))[-20:]:
        ev.append(ReliabilityEvidence(kind="failure_interval", ref=f"{a.source}:{a.ref}",
                           label=f"{_days(a.at, b.at):.1f} days between {a.at:%Y-%m-%d} and {b.at:%Y-%m-%d}"))
    if st.mtbf_hours is not None:
        mttr = f", mean work-order repair time {st.mttr_minutes:.0f} min" if st.mttr_minutes is not None else ""
        ev.append(ReliabilityEvidence(kind="mtbf", label=f"MTBF {st.mtbf_hours:.0f} h over {st.window_days:.0f} days{mttr}"))
    if fit.status == "ok":
        ev.append(ReliabilityEvidence(kind="weibull", label=f"Weibull shape {fit.beta:.2f}, scale {fit.eta_days:.1f} days "
                                                 f"(R² {fit.r_squared:.2f}, n={fit.n})"))
    if drift_events:
        ev.append(ReliabilityEvidence(kind="drift", label=f"{drift_events} process drift event(s) on this machine in the window"))
    if pm_done:
        ev.append(ReliabilityEvidence(kind="pm_done", label=f"{pm_done} preventive work order(s) done in the window"))
    return ev


def _check_target(target: float) -> None:
    if not 0.5 <= target < 1.0:
        raise ReliabilityInputError("target reliability must be at least 0.5 and below 1", field="target_reliability")


def recommend_for_task(task: PmTaskRef, failures: Sequence[FailureRecord], *, window_start: datetime,
                       window_end: datetime, drift_events: int = 0, pm_done: int = 0,
                       target_reliability: float = DEFAULT_TARGET_RELIABILITY) -> Recommendation:
    """One recommendation for one PM task from the failures it covers."""
    _check_target(target_reliability)
    mine = [f for f in failures if task_covers(task, f) and window_start <= f.at <= window_end]
    st = reliability_stats(mine, window_start, window_end)
    fit = weibull_fit(st.intervals_days)
    ev = [ReliabilityEvidence(kind="task", ref=task.id, label=f"{task.title} ({task.kind}, every "
                                                   f"{task.interval_days or '?'} days)")]
    ev += _evidence(mine, st, fit, drift_events, pm_done)
    cur = task.interval_days

    def rec(action: Action, rule_id: str, reasons: list[str], proposed: Optional[int] = None,
            status: DataStatus = "ok") -> Recommendation:
        return Recommendation(task_id=task.id, title=task.title, action=action, current_interval_days=cur,
                              proposed_interval_days=proposed, data_status=status, rule_id=rule_id,
                              rule=RULES[rule_id], reasons=reasons, assumptions=_assumptions(target_reliability),
                              evidence=ev, stats=st, fit=fit)

    if cur is None:
        return rec("keep", "PM-R0", ["This task has no interval; set one before it can be tuned."],
                   status="not_enough_data")
    if fit.status != "ok":
        return rec("keep", "PM-R1", [f"{fit.message} Keep the current interval of {cur} days."],
                   status="not_enough_data")
    if fit.pattern in ("random", "early_life"):
        if task.kind in HARD_TIME_KINDS:
            return rec("remove", "PM-R4", [fit.message, "A time-based replacement does not prevent these failures "
                                           "and can add early-life failures. Replace it with a condition check "
                                           "(inspect, measure, then replace on condition)."])
        return rec("keep", "PM-R4", [fit.message, "An inspection or condition check still finds these failures "
                                     "early; keep it."])
    t_r = interval_at_reliability(fit, target_reliability)
    assert t_r is not None
    target = max(1, min(MAX_INTERVAL_DAYS, int(math.floor(t_r))))
    ratio = target / cur
    if KEEP_BAND[0] < ratio < KEEP_BAND[1]:
        return rec("keep", "PM-R2", [fit.message, f"At {target_reliability:.0%} reliability the interval would be "
                                     f"{target} days, close to the current {cur} days."])
    if ratio >= KEEP_BAND[1]:
        if drift_events:
            return rec("keep", "PM-R5", [fit.message, f"The failure data would allow {target} days, but the machine "
                                         f"shows {drift_events} process drift event(s): do not extend until the "
                                         "drift is explained."])
        capped = min(target, int(cur * MAX_EXTEND_FACTOR))
        why = [fit.message, f"At {target_reliability:.0%} reliability the interval is {target} days; the PM runs "
               f"every {cur} days, more often than the failures need."]
        if capped < target:
            why.append(f"Extended to {capped} days this time (at most {MAX_EXTEND_FACTOR:g}x per review).")
        return rec("extend", "PM-R3", why, proposed=capped)
    return rec("shorten", "PM-R3", [fit.message, f"Failures come before the PM: at {target_reliability:.0%} "
                                    f"reliability the interval is {target} days, not {cur}."], proposed=target)


def recommend_for_machine(tasks: Sequence[PmTaskRef], failures: Sequence[FailureRecord], *, window_start: datetime,
                          window_end: datetime, drift_events: int = 0, pm_done: int = 0,
                          target_reliability: float = DEFAULT_TARGET_RELIABILITY) -> list[Recommendation]:
    """One recommendation per task, then an "add" per failure mode (fault code) no task covers."""
    _check_target(target_reliability)
    out = [recommend_for_task(t, failures, window_start=window_start, window_end=window_end,
                              drift_events=drift_events, pm_done=pm_done, target_reliability=target_reliability)
           for t in tasks]
    inside = [f for f in failures if window_start <= f.at <= window_end]
    uncovered: dict[Optional[str], list[FailureRecord]] = {}
    for f in inside:
        if not any(task_covers(t, f) for t in tasks):
            uncovered.setdefault(_norm(f.fault_code), []).append(f)
    for code in sorted(uncovered, key=lambda c: (c is None, c or "")):
        group = uncovered[code]
        if len(group) < MIN_FAILURES_FOR_ADD:
            continue
        st = reliability_stats(group, window_start, window_end)
        fit = weibull_fit(st.intervals_days)
        t_r = interval_at_reliability(fit, target_reliability) if fit.pattern == "wear_out" else None
        proposed = max(1, min(MAX_INTERVAL_DAYS, int(math.floor(t_r)))) if t_r else None
        name = code or "failures without a fault code"
        reasons = [f"{len(group)} failures ({name}) in the window and no PM task covers them."]
        if proposed:
            reasons.append(f"{fit.message} At {target_reliability:.0%} reliability: every {proposed} days.")
        elif fit.status == "ok":
            reasons.append(f"{fit.message} Add a condition check rather than a time-based replacement.")
        else:
            reasons.append(f"{fit.message} Take the interval from the OEM manual.")
        out.append(Recommendation(
            task_id=None, title=f"New PM for {name}", fault_code=code, action="add",
            current_interval_days=None, proposed_interval_days=proposed,
            data_status="ok" if fit.status == "ok" else "not_enough_data", rule_id="PM-R6", rule=RULES["PM-R6"],
            reasons=reasons, assumptions=_assumptions(target_reliability),
            evidence=_evidence(group, st, fit, drift_events, pm_done), stats=st, fit=fit))
    return out


def infer_interval_days(done_at: Sequence[datetime], *, min_points: int = 3) -> Optional[int]:
    """The interval of a PM the CMMS runs: the median gap between its preventive work orders (whole days)."""
    ds = sorted(done_at)
    if len(ds) < min_points:
        return None
    gaps = [_days(a, b) for a, b in zip(ds, ds[1:]) if _days(a, b) >= 0.5]
    if not gaps:
        return None
    return max(1, min(MAX_INTERVAL_DAYS, int(round(statistics.median(gaps)))))


__all__ = [
    "DEFAULT_TARGET_RELIABILITY", "EARLY_LIFE_MAX_BETA", "HARD_TIME_KINDS", "MAX_EXTEND_FACTOR", "MIN_FAILURES_FOR_ADD",
    "MIN_FAILURES_FOR_MTBF", "MIN_INTERVALS_FOR_SHAPE", "POLICY_VERSION", "RULES", "SOURCE", "TASK_KINDS",
    "WEAR_OUT_MIN_BETA", "ReliabilityEvidence", "FailureRecord", "PmTaskRef", "Recommendation", "ReliabilityInputError",
    "ReliabilityStats", "WeibullFit", "infer_interval_days", "interval_at_reliability", "recommend_for_machine",
    "recommend_for_task", "reliability_stats", "task_covers", "weibull_fit",
]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
Evidence = ReliabilityEvidence
