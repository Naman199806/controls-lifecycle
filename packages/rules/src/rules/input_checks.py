"""Input checks (brief 153): catch a wrong entry before it bends the numbers.

One 900-minute stop typed instead of 90, or a reading in the wrong unit, moves MTTR and the impact number
(``rules.impact``, brief 140) more than a month of real work. These fixed rules flag entries that look wrong,
compared with the line's own history. A flag never blocks anything: the person decides (save anyway, fix it,
or after an import keep / fix / exclude). Every flag names its rule, the numbers it compared and the source.

Rules (``RULES``), all deterministic:

* ``stop_too_long``: a stop longer than the line's 99th percentile (nearest rank, the stop itself left out; needs
  ``MIN_STOP_HISTORY`` stops) or longer than ``MAX_STOP_MINUTES`` (8 hours, one shift; applies with no history).
* ``stop_overlap``: a stop that overlaps another stop on the same machine (touching end to start is not overlap).
* ``stop_other_line``: a stop logged on a line with a machine that belongs to another line.
* ``reading_outlier``: a process reading more than ``ROBUST_Z_LIMIT`` (4) robust standard deviations from the
  median of that parameter's last ``READING_WINDOW_DAYS`` (90) days. Robust sd = 1.4826 x MAD (median absolute
  deviation). The window ends at the newest reading being checked. Needs ``MIN_READING_HISTORY`` readings and some
  spread (MAD > 0); otherwise a note says why it was not judged.
* ``reading_physical``: a reading outside its physical limits (the parameter's own limits when given, else the
  unit's: absolute zero, 0-100 %, absolute pressure and durations not below 0).
* ``count_above_rated``: a production count (good + scrap) above what the machine's rated rate allows in the
  interval (interval seconds / ideal cycle seconds, rounded up).
* ``end_before_start``: a stop or count that ends before it starts (the other stop rules are then skipped).

No LLM, no randomness, no I/O. A check on typed numbers; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

METHOD_VERSION = "input-checks-1"
MAX_STOP_MINUTES = 480.0            # 8 hours: one shift
PERCENTILE = 99
MIN_STOP_HISTORY = 20
ROBUST_Z_LIMIT = 4.0
MAD_SCALE = 1.4826
READING_WINDOW_DAYS = 90
MIN_READING_HISTORY = 20

Kind = Literal["stop", "reading", "count"]

RULES: dict[str, str] = {
    "stop_too_long": "Stop longer than this line's stops",
    "stop_overlap": "Stop overlaps another stop on the same machine",
    "stop_other_line": "Machine of another line",
    "reading_outlier": "Reading far from this parameter's last 90 days",
    "reading_physical": "Reading outside physical limits",
    "count_above_rated": "Count above the machine's rated rate",
    "end_before_start": "Ends before it starts",
}

SOURCES: dict[str, str] = {
    "stop_too_long": (f"Racklore input check {METHOD_VERSION}: the line's own stop history, {PERCENTILE}th percentile "
                      f"by nearest rank with the stop itself left out (needs {MIN_STOP_HISTORY} stops), or more than "
                      f"{MAX_STOP_MINUTES:.0f} minutes (one 8-hour shift)."),
    "stop_overlap": ("A machine is stopped or running, never two stops at once: two stops on one machine whose times "
                     "overlap mean one of them is mistyped or entered twice."),
    "stop_other_line": "The machine register: every machine belongs to one line.",
    "reading_outlier": (f"Modified z-score with median and MAD (Iglewicz and Hoaglin, How to Detect and Handle "
                        f"Outliers, ASQC 1993); robust sd = {MAD_SCALE} x MAD; flagged beyond {ROBUST_Z_LIMIT:g} "
                        f"robust sd of the parameter's last {READING_WINDOW_DAYS} days."),
    "reading_physical": "Physical limits of the unit or the parameter's own limits.",
    "count_above_rated": ("The machine's rated rate (ideal cycle time from its production records): parts in an "
                          "interval cannot exceed interval seconds / ideal cycle seconds."),
    "end_before_start": "Time runs forward: an end before the start is a typing or clock error.",
}

_ZERO_SOURCE = "Absolute zero is -273.15 °C, -459.67 °F, 0 K (SI Brochure, 9th edition, BIPM 2019)."
_UNIT_LIMITS: dict[str, tuple[Optional[float], Optional[float], str, str]] = {
    # unit (folded) -> (min, max, why, source)
    "c": (-273.15, None, "absolute zero", _ZERO_SOURCE),
    "degc": (-273.15, None, "absolute zero", _ZERO_SOURCE),
    "f": (-459.67, None, "absolute zero", _ZERO_SOURCE),
    "degf": (-459.67, None, "absolute zero", _ZERO_SOURCE),
    "k": (0.0, None, "absolute zero", _ZERO_SOURCE),
    "%": (0.0, 100.0, "a percentage", "A percentage is between 0 and 100 by definition."),
    "pct": (0.0, 100.0, "a percentage", "A percentage is between 0 and 100 by definition."),
    "percent": (0.0, 100.0, "a percentage", "A percentage is between 0 and 100 by definition."),
    "bara": (0.0, None, "absolute pressure", "Absolute pressure cannot be below 0 (a perfect vacuum)."),
    "psia": (0.0, None, "absolute pressure", "Absolute pressure cannot be below 0 (a perfect vacuum)."),
    "kpaa": (0.0, None, "absolute pressure", "Absolute pressure cannot be below 0 (a perfect vacuum)."),
    "s": (0.0, None, "a duration", "A duration cannot be negative."),
    "sec": (0.0, None, "a duration", "A duration cannot be negative."),
    "ms": (0.0, None, "a duration", "A duration cannot be negative."),
    "min": (0.0, None, "a duration", "A duration cannot be negative."),
    "h": (0.0, None, "a duration", "A duration cannot be negative."),
}


# ---- inputs -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class StopIn:
    """One stop to check. ``machine`` is the key the history uses (an id or a name). ``machine_line_id`` is the
    line the machine belongs to, when known; ``line_id`` given to ``check_stops`` is the line it is logged on."""
    ref: str
    start: Optional[datetime]
    end: Optional[datetime]
    machine: Optional[str] = None
    machine_name: Optional[str] = None
    machine_line_id: Optional[str] = None
    machine_line: Optional[str] = None
    label: Optional[str] = None


@dataclass(frozen=True)
class HistoryStop:
    """One stop already on the line (the entry being checked may be among them: matched by ``ref``)."""
    ref: str
    machine: Optional[str]
    start: datetime
    end: Optional[datetime]
    label: Optional[str] = None


@dataclass(frozen=True)
class ReadingIn:
    ref: str
    parameter: str
    ts: datetime
    value: float
    unit: Optional[str] = None


@dataclass(frozen=True)
class HistoryReading:
    ts: datetime
    value: float


@dataclass(frozen=True)
class ParameterHistory:
    parameter: str
    unit: Optional[str] = None
    values: Sequence[HistoryReading] = ()
    phys_min: Optional[float] = None
    phys_max: Optional[float] = None
    limits_source: Optional[str] = None


@dataclass(frozen=True)
class CountIn:
    ref: str
    machine: Optional[str]
    start: datetime
    end: datetime
    count: float                                  # good + scrap
    ideal_cycle_seconds: Optional[float] = None


# ---- outputs ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class InputFlag:
    ref: str
    kind: Kind
    rule: str
    message: str
    numbers: dict[str, Any]
    source: str

    @property
    def rule_label(self) -> str:
        return RULES[self.rule]


@dataclass(frozen=True)
class CheckReport:
    checked: int
    flags: list[InputFlag] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    method: str = METHOD_VERSION

    @property
    def flagged_refs(self) -> list[str]:
        seen: list[str] = []
        for f in self.flags:
            if f.ref not in seen:
                seen.append(f.ref)
        return seen


def merge(*reports: CheckReport) -> CheckReport:
    notes: list[str] = []
    for r in reports:
        notes += [n for n in r.notes if n not in notes]
    return CheckReport(checked=sum(r.checked for r in reports), flags=[f for r in reports for f in r.flags],
                       notes=notes)


def before_save_text(f: InputFlag) -> str:
    """The sentence a form shows before saving. The person decides; nothing is blocked."""
    msg = "it" + f.message[2:] if f.message.startswith("It ") else f.message
    return f"This looks unusual: {msg} Save anyway or fix it."


# ---- helpers ----------------------------------------------------------------------------------------

def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _n(x: float, digits: int = 1) -> str:
    """900.0 -> '900', 12.25 -> '12.3' (half away from zero), -0.0 -> '0'."""
    q = 10 ** digits
    r = math.floor(abs(x) * q + 0.5) / q * (1 if x >= 0 else -1)
    if r == 0:
        r = 0.0
    return f"{r:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{r:.0f}"


def _num(x: float, digits: int = 1) -> float | int:
    v = float(_n(x, digits))
    return int(v) if v.is_integer() else v


def _minutes(start: datetime, end: datetime) -> float:
    return (_utc(end) - _utc(start)).total_seconds() / 60.0


def _hm(t: datetime) -> str:
    return _utc(t).strftime("%H:%M")


def _flag(ref: str, kind: Kind, rule: str, message: str, numbers: dict[str, Any],
          source: Optional[str] = None) -> InputFlag:
    return InputFlag(ref=ref, kind=kind, rule=rule, message=message, numbers=numbers, source=source or SOURCES[rule])


def _fold_unit(u: Optional[str]) -> str:
    t = (u or "").strip().lower().replace("°", "deg").replace(" ", "").replace("(abs)", "a")
    if t in ("degc", "degreesc", "celsius", "°c"):
        return "degc"
    if t in ("degf", "fahrenheit"):
        return "degf"
    return t


def physical_limits(unit: Optional[str]) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """(min, max, source) from the unit alone; (None, None, None) when the unit says nothing."""
    got = _UNIT_LIMITS.get(_fold_unit(unit))
    if got is None:
        return None, None, None
    lo, hi, _, src = got
    return lo, hi, src


def _why(unit: Optional[str]) -> str:
    got = _UNIT_LIMITS.get(_fold_unit(unit))
    return got[2] if got else "its limits"


# ---- stops ------------------------------------------------------------------------------------------

def _rank(n: int) -> int:
    """Nearest-rank position (1-based) of the PERCENTILE-th percentile in n values."""
    return max(1, math.ceil(PERCENTILE / 100.0 * n))


def check_stops(stops: Sequence[StopIn], *, line_id: Optional[str], history: Iterable[HistoryStop],
                line: Optional[str] = None) -> CheckReport:
    """Stops against the line's stop history (same line, any machine). The entries themselves may be in the
    history (an import): each one is compared with the others, never with itself."""
    stored = {h.ref: h for h in history}
    in_store = {s.ref for s in stops} & set(stored)
    # lengths: the stored stops only (a stop being typed in is not history yet); a stored entry is left out of
    # its own comparison below
    sorted_all = sorted(_minutes(h.start, h.end) for h in stored.values()
                        if h.end is not None and _utc(h.end) >= _utc(h.start))
    hist = dict(stored)
    for s in stops:                                  # overlaps: a form's batch overlaps itself too
        if s.ref not in hist and s.start is not None and s.end is not None and s.end >= s.start:
            hist[s.ref] = HistoryStop(ref=s.ref, machine=s.machine, start=s.start, end=s.end, label=s.label)
    by_machine: dict[str, list[HistoryStop]] = defaultdict(list)
    for h in hist.values():
        if h.machine and h.end is not None and _utc(h.end) >= _utc(h.start):
            by_machine[h.machine].append(h)
    starts: dict[str, list[datetime]] = {}
    longest: dict[str, float] = {}
    for m, xs in by_machine.items():
        xs.sort(key=lambda h: (_utc(h.start), h.ref))
        starts[m] = [_utc(h.start) for h in xs]
        longest[m] = max(_minutes(h.start, h.end) for h in xs)  # type: ignore[arg-type]

    flags: list[InputFlag] = []
    notes: list[str] = []
    for s in stops:
        if s.start is None or s.end is None:
            continue
        mins = _minutes(s.start, s.end)
        if mins < 0:
            flags.append(_flag(s.ref, "stop", "end_before_start",
                               f"It ends {_n(-mins)} min before it starts (start "
                               f"{_utc(s.start).strftime('%Y-%m-%d %H:%M')}, end {_hm(s.end)} UTC).",
                               {"start": _utc(s.start).isoformat(), "end": _utc(s.end).isoformat(),
                                "minutes": _num(mins)}))
            continue
        # length
        others = sorted_all
        if s.ref in in_store:
            i = bisect_left(sorted_all, mins)
            others = sorted_all[:i] + sorted_all[i + 1:] if i < len(sorted_all) and sorted_all[i] == mins \
                else sorted_all
        n = len(others)
        nums: dict[str, Any] = {"minutes": _num(mins), "limit_minutes": int(MAX_STOP_MINUTES), "history_stops": n}
        parts: list[str] = []
        if n >= MIN_STOP_HISTORY:
            p99, mx = others[_rank(n) - 1], others[-1]
            nums.update(p99=_num(p99), history_max=_num(mx))
            if mins > mx:
                parts.append(f"{_n(mins)} min is longer than any stop on this line (max {_n(mx)}).")
            elif mins > p99:
                parts.append(f"{_n(mins)} min is above the {PERCENTILE}th percentile of this line's {n} stops "
                             f"({_n(p99)} min).")
        else:
            note = (f"Only {n} stops in this line's history: the {PERCENTILE}th-percentile check needs "
                    f"{MIN_STOP_HISTORY}; the {MAX_STOP_MINUTES / 60:.0f}-hour check still applies.")
            if note not in notes:
                notes.append(note)
        if mins > MAX_STOP_MINUTES:
            parts.append(("It is also more than" if parts else f"{_n(mins)} min is more than")
                         + f" {MAX_STOP_MINUTES / 60:.0f} hours ({MAX_STOP_MINUTES:.0f} min).")
        if parts:
            flags.append(_flag(s.ref, "stop", "stop_too_long", " ".join(parts), nums))
        # overlap on the same machine
        if s.machine and s.machine in by_machine:
            xs, st = by_machine[s.machine], starts[s.machine]
            a, b = _utc(s.start), _utc(s.end)
            lo = bisect_left(st, a - timedelta(minutes=longest[s.machine]))
            hi = bisect_left(st, b)
            best: Optional[tuple[float, HistoryStop]] = None
            for h in xs[lo:hi]:
                if h.ref == s.ref:
                    continue
                ov = (min(b, _utc(h.end)) - max(a, _utc(h.start))).total_seconds() / 60.0  # type: ignore[arg-type]
                if ov > 0 and (best is None or ov > best[0]):
                    best = (ov, h)
            if best is not None:
                ov, h = best
                flags.append(_flag(s.ref, "stop", "stop_overlap",
                                   f"It overlaps another stop on the same machine ({h.label or h.ref}, "
                                   f"{_hm(h.start)} to {_hm(h.end)} UTC) by {_n(ov)} min.",  # type: ignore[arg-type]
                                   {"overlap_minutes": _num(ov), "other_ref": h.ref,
                                    "other_start": _utc(h.start).isoformat(),
                                    "other_end": _utc(h.end).isoformat()}))  # type: ignore[arg-type]
        # machine of another line
        if s.machine_line_id is not None and line_id is not None and str(s.machine_line_id) != str(line_id):
            mname = s.machine_name or s.machine or "This machine"
            flags.append(_flag(s.ref, "stop", "stop_other_line",
                               f"{mname} is a machine of {s.machine_line or 'another line'}, "
                               f"not {line or 'this line'}.",
                               {"machine": mname, "machine_line": s.machine_line or str(s.machine_line_id),
                                "line": line or str(line_id)}))
    return CheckReport(checked=len(stops), flags=flags, notes=notes)


# ---- readings ---------------------------------------------------------------------------------------

def check_readings(readings: Sequence[ReadingIn], history: Mapping[str, ParameterHistory]) -> CheckReport:
    flags: list[InputFlag] = []
    notes: list[str] = []
    by_param: dict[str, list[ReadingIn]] = defaultdict(list)
    for r in readings:
        by_param[r.parameter].append(r)
    for name, rs in by_param.items():
        p = history.get(name) or ParameterHistory(parameter=name)
        newest = max(_utc(r.ts) for r in rs)
        since = newest - timedelta(days=READING_WINDOW_DAYS)
        vals = [v.value for v in p.values if since <= _utc(v.ts) <= newest and math.isfinite(v.value)]
        med = mad = None
        if len(vals) < MIN_READING_HISTORY:
            notes.append((f"{name}: no history in the last {READING_WINDOW_DAYS} days" if not vals else
                          f"{name}: only {len(vals)} readings in the last {READING_WINDOW_DAYS} days") +
                         f"; the spread check needs {MIN_READING_HISTORY}. Physical limits still apply.")
        else:
            med = statistics.median(vals)
            mad = statistics.median(abs(v - med) for v in vals)
            if mad == 0:
                notes.append(f"{name}: the last {READING_WINDOW_DAYS} days have no spread (every reading "
                             f"{_n(med, 3)}), so a reading far from them cannot be judged; physical limits still "
                             "apply.")
                med = None
        for r in rs:
            unit = r.unit or p.unit or ""
            u = f" {unit}" if unit else ""
            if p.phys_min is not None or p.phys_max is not None:
                lo, hi, src = p.phys_min, p.phys_max, p.limits_source or SOURCES["reading_physical"]
                why = "its limits"
            else:
                lo, hi, src = physical_limits(unit)
                why = _why(unit)
            if not math.isfinite(r.value):
                continue
            if lo is not None and r.value < lo:
                tail = f", which is physically impossible ({why})." if why == "absolute zero" else f" ({why})."
                flags.append(_flag(r.ref, "reading", "reading_physical",
                                   f"{_n(r.value, 2)}{u} is below {_n(lo, 2)}{u}{tail}",
                                   {"value": r.value, "limit": lo, "side": "min", "unit": unit or None}, src))
                continue
            if hi is not None and r.value > hi:
                flags.append(_flag(r.ref, "reading", "reading_physical",
                                   f"{_n(r.value, 2)}{u} is above {_n(hi, 2)}{u} ({why}).",
                                   {"value": r.value, "limit": hi, "side": "max", "unit": unit or None}, src))
                continue
            if med is not None and mad:
                sd = MAD_SCALE * mad
                z = (r.value - med) / sd
                if abs(z) > ROBUST_Z_LIMIT:
                    side = "above" if z > 0 else "below"
                    flags.append(_flag(r.ref, "reading", "reading_outlier",
                                       f"{_n(r.value, 2)}{u} is {_n(abs(z))} robust standard deviations {side} the "
                                       f"median of {name}'s last {READING_WINDOW_DAYS} days ({_n(med, 2)}{u}, "
                                       f"{len(vals)} readings); the limit is {ROBUST_Z_LIMIT:g}.",
                                       {"value": r.value, "median": _num(med, 3), "mad": _num(mad, 3),
                                        "robust_sd": _num(sd, 2), "robust_z": _num(z), "limit": ROBUST_Z_LIMIT,
                                        "samples": len(vals), "window_days": READING_WINDOW_DAYS,
                                        "unit": unit or None}))
    return CheckReport(checked=len(readings), flags=flags, notes=notes)


# ---- production counts ------------------------------------------------------------------------------

def check_counts(counts: Sequence[CountIn], *, rated_cycle_seconds: Mapping[str, float]) -> CheckReport:
    """Counts against the machine's rated rate (its ideal cycle seconds; the count's own wins when given)."""
    flags: list[InputFlag] = []
    notes: list[str] = []
    for c in counts:
        mins = _minutes(c.start, c.end)
        if mins < 0:
            flags.append(_flag(c.ref, "count", "end_before_start",
                               f"It ends {_n(-mins)} min before it starts (start "
                               f"{_utc(c.start).strftime('%Y-%m-%d %H:%M')}, end {_hm(c.end)} UTC).",
                               {"start": _utc(c.start).isoformat(), "end": _utc(c.end).isoformat(),
                                "minutes": _num(mins)}))
            continue
        ideal = c.ideal_cycle_seconds or (rated_cycle_seconds.get(c.machine) if c.machine else None)
        if not ideal or ideal <= 0:
            note = "Some counts have no rated rate for their machine, so they were not checked against it."
            if note not in notes:
                notes.append(note)
            continue
        max_parts = math.ceil(round(mins * 60.0 / ideal, 6))
        if c.count > max_parts:
            per_h = 3600.0 / ideal
            flags.append(_flag(c.ref, "count", "count_above_rated",
                               f"{_n(c.count, 0)} parts in {_n(mins)} min is more than the machine's rated rate "
                               f"allows ({_n(per_h)} per hour: at most {max_parts} in {_n(mins)} min).",
                               {"count": _num(c.count, 0), "minutes": _num(mins), "ideal_cycle_seconds": ideal,
                                "rated_per_hour": _num(per_h), "max_parts": max_parts}))
    return CheckReport(checked=len(counts), flags=flags, notes=notes)


# ---- brief 140: excluded rows in the impact rule's checks ------------------------------------------

def with_exclusions(result: Any, *, excluded_starts: Iterable[datetime]) -> Any:
    """``rules.impact`` result with one more comparability check: how many stops a person excluded after input
    checks, per window. The caller leaves those stops out of ``impact.compute``'s input; this says so, never
    hidden. Stops outside both windows are not counted."""
    from .impact import ImpactCheck

    b = p = 0
    for t in excluded_starts:
        d = _utc(t).date()
        if result.baseline.start <= d <= result.baseline.end:
            b += 1
        elif result.pilot.start <= d <= result.pilot.end:
            p += 1
    chk = ImpactCheck(key="input_checks", ok=b + p == 0, blocking=False,
                      message=(f"{b} stop(s) in the baseline and {p} in the pilot were excluded by a person after "
                               "input checks and are left out of every number."))
    return result.model_copy(update={"checks": [*result.checks, chk]})


__all__ = ["CheckReport", "CountIn", "HistoryReading", "HistoryStop", "InputFlag", "METHOD_VERSION",
           "ParameterHistory", "ReadingIn", "RULES", "SOURCES", "StopIn", "before_save_text", "check_counts",
           "check_readings", "check_stops", "merge", "physical_limits", "with_exclusions"]
