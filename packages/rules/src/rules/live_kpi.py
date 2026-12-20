"""Live KPIs you can act on (brief 284): OEE for the running shift, the one "act now" card, and the daily count check.

Everything here is fixed arithmetic and fixed rules. No model, no clock (``as_of`` is passed in), no I/O, and nothing
writes to a plant system: it only reads machine states and counts the edge already sent (brief 283).

Live OEE is the daily OEE (``rules.kpi.oee``) over the part of the shift that has happened. It builds the same
``Period`` and ``Stop`` rows the daily path uses and calls the same function, so the formulas, the planned-downtime
rule and the explain panel (262) are the same, and once the shift closes (``as_of`` at or after ``shift_end``) the live
figure IS the end-of-shift figure. Machine state to loss:

    running                              -> not a loss
    stopped, starved, blocked            -> unplanned downtime (an OEE loss), unless the span is marked planned
    span marked planned                  -> planned downtime, left out of planned production time
    open span (no end)                   -> counted up to ``as_of``

Act now: one card per line, only when a person has something to do.
1. A machine is stopped (not planned) for longer than the usual fix time of its fault. The usual fix time is the median
   minutes of past fixes of that fault on that machine (at least ``min_history`` of them); with less history the line's
   ``default_stop_minutes`` applies. The worst overrun (stopped minutes / usual minutes) wins.
2. Otherwise the line's output is behind the plan so far by more than ``behind_plan_pct`` percent of what was due.
The card names what is stopped, the newest past fix that matched (``rules.fault_match``, with its source link), who is
on shift, and carries the fields to open a ticket. It never says a cause or a part is right.

Count check: live count against the PLC's own shift counter; a difference over 1 % of the PLC count is a data-health item.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from typing import Literal, Optional, Sequence

from .fault_match import FixRecord, Subject, match_fixes, normalise_code
from .kpi import Oee, Period, Stop, oee

LIVE_SOURCE = ("Same formulas as the daily OEE (rules.kpi): availability x performance x quality over the part of the "
               "shift that has happened. Machine states come from the edge's fixed state rules (brief 283).")
REFRESH_SECONDS = 10
RECONCILE_TOLERANCE_PCT = 1.0
MIN_HISTORY = 3

State = Literal["running", "stopped", "starved", "blocked"]


# ---- inputs -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class StateSpan:
    machine_id: str
    state: str
    start: datetime
    end: Optional[datetime] = None          # None = still in this state
    planned: bool = False
    reason_code: Optional[str] = None


@dataclass(frozen=True)
class MachineLive:
    machine_id: str
    spans: Sequence[StateSpan]
    good: int
    scrap: int
    ideal_cycle_seconds: float
    name: str = ""
    fault_code: Optional[str] = None
    model: Optional[str] = None


@dataclass(frozen=True)
class ActThresholds:
    """Fixed per line; the owner edits them."""
    default_stop_minutes: float = 10.0      # stopped longer than this raises a card when the fault has no history
    behind_plan_pct: float = 10.0           # output this far under what was due raises a card
    min_history: int = MIN_HISTORY          # past fixes needed before "usual fix time" is used


def check_thresholds(t: ActThresholds) -> list[str]:
    errors: list[str] = []
    if not 1 <= t.default_stop_minutes <= 1440:
        errors.append("Stopped-for minutes must be between 1 and 1440.")
    if not 1 <= t.behind_plan_pct <= 100:
        errors.append("Behind-plan percent must be between 1 and 100.")
    if not 2 <= t.min_history <= 20:
        errors.append("Past fixes needed must be between 2 and 20.")
    return errors


# ---- live OEE ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LiveOee:
    oee: Oee
    as_of: datetime
    window_end: datetime
    closed: bool
    source: str = LIVE_SOURCE


def _window_end(shift_end: datetime, as_of: datetime) -> datetime:
    return min(as_of, shift_end)


def _stops(spans: Sequence[StateSpan], line_id: str, as_of: datetime) -> list[Stop]:
    out = []
    for s in sorted(spans, key=lambda x: (x.start, x.machine_id, x.state)):
        if s.state == "running":
            continue
        end = s.end if s.end is not None else as_of
        if end <= s.start:
            continue
        out.append(Stop(line_id=line_id, machine_id=s.machine_id, start=s.start, end=end, planned=s.planned,
                        reason_code=s.reason_code, reason_text=None, ref=f"state:{s.state}"))
    return out


def live_line_oee(line_id: str, machines: Sequence[MachineLive], *, shift_start: datetime, shift_end: datetime,
                  as_of: datetime, good: int, scrap: int, ideal_cycle_seconds: float,
                  key: Optional[str] = None) -> LiveOee:
    """OEE of the line so far. ``good`` / ``scrap`` are the line's own counts (usually its last counting machine)."""
    end = _window_end(shift_end, as_of)
    stops = [s for m in sorted(machines, key=lambda m: m.machine_id) for s in _stops(m.spans, line_id, as_of)]
    p = Period(line_id=line_id, machine_id=None, shift="live", start=shift_start, end=max(end, shift_start),
               good=good, scrap=scrap, ideal_cycle_seconds=ideal_cycle_seconds)
    normal = (shift_end - shift_start).total_seconds() / 60
    return LiveOee(oee=oee([p], stops, key or line_id, normal_period_minutes=normal), as_of=as_of, window_end=end,
                   closed=as_of >= shift_end)


def live_machine_oee(line_id: str, m: MachineLive, *, shift_start: datetime, shift_end: datetime,
                     as_of: datetime) -> LiveOee:
    end = _window_end(shift_end, as_of)
    p = Period(line_id=line_id, machine_id=m.machine_id, shift="live", start=shift_start, end=max(end, shift_start),
               good=m.good, scrap=m.scrap, ideal_cycle_seconds=m.ideal_cycle_seconds)
    normal = (shift_end - shift_start).total_seconds() / 60
    return LiveOee(oee=oee([p], _stops(m.spans, line_id, as_of), m.machine_id, normal_period_minutes=normal),
                   as_of=as_of, window_end=end, closed=as_of >= shift_end)


# ---- act now ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LastFix:
    what: str
    cause: str
    minutes: Optional[int]
    fixed_by: str
    fixed_at: datetime
    href: str
    why: str                # why it matched (fault_match)


@dataclass(frozen=True)
class ActNowCard:
    kind: Literal["machine_stopped", "line_behind"]
    line_id: str
    title: str
    why: str
    machine_id: Optional[str] = None
    stopped_minutes: Optional[int] = None
    usual_minutes: Optional[float] = None
    behind_pct: Optional[int] = None
    last_fix: Optional[LastFix] = None
    on_shift: tuple[str, ...] = ()
    ticket: dict = field(default_factory=dict)


def usual_fix_minutes(minutes: Sequence[Optional[float]], *, min_history: int = MIN_HISTORY) -> Optional[float]:
    """Median of the known, positive fix times; None when there are fewer than ``min_history`` of them."""
    known = [m for m in minutes if m and m > 0]
    return float(median(known)) if len(known) >= min_history else None


def _open_stop(m: MachineLive, as_of: datetime) -> Optional[StateSpan]:
    for s in m.spans:
        if s.end is None and s.state == "stopped" and not s.planned and s.start <= as_of:
            return s
    return None


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}"


def act_now(line_id: str, machines: Sequence[MachineLive], *, as_of: datetime, thresholds: ActThresholds,
            fixes: Sequence[FixRecord], on_shift: Sequence[str], plan_expected: float,
            plan_actual: float) -> Optional[ActNowCard]:
    crew = tuple(on_shift)
    best: Optional[tuple[float, MachineLive, StateSpan, float, list]] = None
    for m in sorted(machines, key=lambda m: m.machine_id):
        span = _open_stop(m, as_of)
        if span is None:
            continue
        code = m.fault_code or span.reason_code
        subject = Subject(machine_id=m.machine_id, model=m.model, fault_code=code, alarm_text=None)
        matches = match_fixes(subject, fixes, limit=3)
        want = normalise_code(code)
        history = [f.minutes for f in fixes if want and f.machine_id == m.machine_id
                   and normalise_code(f.fault_code) == want]
        usual = usual_fix_minutes(history, min_history=thresholds.min_history) or thresholds.default_stop_minutes
        minutes = (as_of - span.start).total_seconds() / 60
        if minutes > usual:
            ratio = minutes / usual
            if best is None or ratio > best[0]:
                best = (ratio, m, span, usual, matches)
    if best is not None:
        _, m, span, usual, matches = best
        minutes = int((as_of - span.start).total_seconds() // 60)
        code = m.fault_code or span.reason_code
        last = None
        if matches:
            f = matches[0].fix
            last = LastFix(what=f.fix_text, cause=f.cause, minutes=f.minutes, fixed_by=f.fixed_by, fixed_at=f.fixed_at,
                           href=f.href, why=matches[0].why)
        name = m.name or m.machine_id
        return ActNowCard(
            kind="machine_stopped", line_id=line_id, machine_id=m.machine_id, stopped_minutes=minutes,
            usual_minutes=usual, last_fix=last, on_shift=crew,
            title=f"{name} has been stopped {minutes} min" + (f" ({code})" if code else ""),
            why=f"Stopped {minutes} min; the usual fix time is {_num(usual)} min.",
            ticket={"line_id": line_id, "machine_id": m.machine_id, "fault_code": code,
                    "title": f"{name} stopped {minutes} min" + (f": {code}" if code else "")})
    if plan_expected > 0:
        behind = (plan_expected - plan_actual) / plan_expected * 100
        if behind > thresholds.behind_plan_pct:
            pct = int(round(behind))
            return ActNowCard(
                kind="line_behind", line_id=line_id, behind_pct=pct, on_shift=crew,
                title=f"Line is {pct}% behind plan",
                why=(f"Output {_num(plan_actual)} against {_num(plan_expected)} due so far; the line's limit is "
                     f"{_num(thresholds.behind_plan_pct)}%."),
                ticket={"line_id": line_id, "machine_id": None, "fault_code": None,
                        "title": f"Line {pct}% behind plan"})
    return None


# ---- count check ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Reconciliation:
    checked: bool
    ok: bool
    live_count: int
    plc_count: Optional[int]
    difference: int = 0
    difference_pct: Optional[float] = None
    health_item: Optional[dict] = None


def reconcile_counts(*, live_count: int, plc_count: Optional[int], machine: str = "", day: str = "") -> Reconciliation:
    """Live count against the PLC's own shift counter. None means no counter is mapped: not checked, no item."""
    if plc_count is None:
        return Reconciliation(checked=False, ok=True, live_count=live_count, plc_count=None)
    diff = live_count - plc_count
    pct = abs(diff) / plc_count * 100 if plc_count > 0 else (0.0 if diff == 0 else 100.0)
    ok = pct <= RECONCILE_TOLERANCE_PCT
    item = None
    if not ok:
        who = machine or "a machine"
        item = {"kind": "count_mismatch", "severity": "warning",
                "title": f"Live count for {who} differs from the PLC's shift counter",
                "detail": (f"{day + ': ' if day else ''}live {live_count}, PLC {plc_count}: {abs(diff)} "
                           f"{'fewer' if diff < 0 else 'more'} ({pct:.1f}% of the PLC count; the limit is "
                           f"{RECONCILE_TOLERANCE_PCT:.0f}%). Check the part-count mapping and any dropped data."),
                "machine": machine, "day": day}
    return Reconciliation(checked=True, ok=ok, live_count=live_count, plc_count=plc_count, difference=diff,
                          difference_pct=round(pct, 4), health_item=item)


# ---- payload for the API / web ----------------------------------------------------------------------------------

def _oee_block(o: Oee) -> dict:
    return {"availability": o.availability, "performance": o.performance, "quality": o.quality, "oee": o.oee,
            "formula": dict(o.formula), "warnings": list(o.warnings), "source": o.source,
            "inputs": o.inputs.model_dump()}


def _iso(d: datetime) -> str:
    return d.isoformat().replace("+00:00", "Z")


def _card_dict(c: Optional[ActNowCard]) -> Optional[dict]:
    if c is None:
        return None
    last = None
    if c.last_fix:
        f = c.last_fix
        last = {"what": f.what, "cause": f.cause, "minutes": f.minutes, "fixed_by": f.fixed_by,
                "fixed_at": _iso(f.fixed_at), "href": f.href, "why": f.why}
    return {"kind": c.kind, "title": c.title, "why": c.why, "machine_id": c.machine_id,
            "stopped_minutes": c.stopped_minutes, "usual_minutes": c.usual_minutes, "behind_pct": c.behind_pct,
            "last_fix": last, "on_shift": list(c.on_shift), "ticket": dict(c.ticket)}


def live_numbers(line_id: str, line_name: str, machines: Sequence[MachineLive], *, shift_start: datetime,
                 shift_end: datetime, as_of: datetime, good: int, scrap: int, ideal_cycle_seconds: float,
                 thresholds: ActThresholds, fixes: Sequence[FixRecord], on_shift: Sequence[str], plan_total: float,
                 plc_count: Optional[int] = None) -> dict:
    """Everything the live screens show, JSON-ready. One place, so the line screen and the phone cannot disagree."""
    line = live_line_oee(line_id, machines, shift_start=shift_start, shift_end=shift_end, as_of=as_of, good=good,
                         scrap=scrap, ideal_cycle_seconds=ideal_cycle_seconds)
    span_s = (shift_end - shift_start).total_seconds()
    done = max(0.0, min(1.0, (line.window_end - shift_start).total_seconds() / span_s)) if span_s > 0 else 0.0
    expected = plan_total * done
    out_machines = []
    for m in sorted(machines, key=lambda m: m.machine_id):
        cur = next((s for s in m.spans if s.end is None), None)
        mo = live_machine_oee(line_id, m, shift_start=shift_start, shift_end=shift_end, as_of=as_of)
        out_machines.append({"id": m.machine_id, "name": m.name or m.machine_id, "state": cur.state if cur else "unknown",
                             "since": _iso(cur.start) if cur else None, "oee": _oee_block(mo.oee)})
    rec = reconcile_counts(live_count=good + scrap, plc_count=plc_count, machine=line_name,
                           day=shift_start.date().isoformat())
    card = act_now(line_id, machines, as_of=as_of, thresholds=thresholds, fixes=fixes, on_shift=on_shift,
                   plan_expected=expected, plan_actual=good + scrap) if not line.closed else None
    return {"line": {"id": line_id, "name": line_name}, "as_of": _iso(as_of), "shift_start": _iso(shift_start),
            "shift_end": _iso(shift_end), "closed": line.closed, "refresh_seconds": REFRESH_SECONDS,
            "oee": _oee_block(line.oee), "machines": out_machines, "act_now": _card_dict(card),
            "plan": {"total": plan_total, "expected_now": round(expected, 1), "actual": good + scrap},
            "thresholds": {"default_stop_minutes": thresholds.default_stop_minutes,
                           "behind_plan_pct": thresholds.behind_plan_pct, "min_history": thresholds.min_history},
            "reconciliation": {"checked": rec.checked, "ok": rec.ok, "difference": rec.difference,
                               "difference_pct": rec.difference_pct, "health_item": rec.health_item},
            "source": line.source}
