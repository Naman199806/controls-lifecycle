"""Weekly pilot check-in (brief 147): one page for the founder's weekly call with each pilot plant.

For one live pilot and one pilot week it states, from records only:

* **Success criteria** (the pilot plan's, brief 115/116): this week's value (the latest evidence value up to the end of
  the week, or up to today in the running week), last week's value, the trend, and a state:
  ``met`` (``rules.pricing.suggest_met`` says the value meets the target), ``moving`` (not met, but closer to the
  target than last week, or a first value in weeks 1 to ``FIRST_VALUE_GRACE_WEEKS``), ``off_track`` (not met and not
  moving closer, a person confirmed it not met, or no value at all from week 2 on), ``not_started`` (week 1, no value).
* **Impact so far**: what ``rules.impact`` (brief 140) computed, with its comparability notes, passed in by the caller
  (``PilotWeekImpact``). This module never computes MTTR or recovered minutes itself.
* **Stops** that started in the week, and how many were handled with Racklore: the stop's timeline has an AI
  suggestion, or an answer was shown for the same machine between the stop's start and its end (or
  ``HANDLED_WINDOW_HOURS`` after its start when it has no end).
* **Answers** shown in the week by the latest verdict on each: confirmed (right), partly, rejected (wrong), unanswered.
* **Data still missing**: no stop logged for ``STOP_GAP_DAYS`` days or more ("no stop log since Tuesday"), a criterion
  with no new evidence for ``EVIDENCE_STALE_DAYS`` days, an impact with too few stops to compare.
* **Things to raise** on the call: at most ``MAX_RAISE``, from fixed rules only, each pointing at the record behind it
  (``criterion:<key>``, ``incident:<id>``, ``answer:<id>``, ``line:<id>``, ``plan:<id>``). Rules, in order:
  ``criterion_off_track`` (red), ``data_gap`` (red when ``STOP_GAP_RED_DAYS`` or more, else amber),
  ``rejected_answers`` (amber: at least ``REJECTED_MIN`` rejected and at least ``REJECTED_SHARE`` of the answers
  with a verdict), ``usage_dropped`` (amber: answers below ``USAGE_DROP_SHARE`` of last week's, pro rata in the running
  week, when last week had at least ``USAGE_MIN_PRIOR``; or ``STOPS_UNHANDLED_MIN`` or more stops and none handled
  with Racklore). AI may phrase these later; it never decides them.
* **Status**: red when any red flag, amber when any flag, green otherwise.

Pilot weeks are 7 days from the pilot's day 1 (day 1 to 7 is week 1); the last week may be shorter. Whole UTC days,
first and last included. No LLM, no randomness, no I/O. Never says a part is compatible or safe to install.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from .pricing import CRITERIA_BY_KEY, suggest_met

METHOD_VERSION = "pilot-week-1"
WEEK_DAYS = 7
FIRST_VALUE_GRACE_WEEKS = 3
STOP_GAP_DAYS = 2
STOP_GAP_RED_DAYS = 7
EVIDENCE_STALE_DAYS = 7
HANDLED_WINDOW_HOURS = 24
REJECTED_MIN = 2
REJECTED_SHARE = 0.25
USAGE_DROP_SHARE = 0.5
USAGE_MIN_PRIOR = 4
STOPS_UNHANDLED_MIN = 3
MAX_RAISE = 3

Verdict = Literal["right", "wrong", "partly"]
Trend = Literal["up", "down", "flat", "new", "none"]
CriterionStateName = Literal["met", "moving", "off_track", "not_started"]
Severity = Literal["red", "amber"]
Rag = Literal["green", "amber", "red"]
RuleKey = Literal["criterion_off_track", "data_gap", "rejected_answers", "usage_dropped"]
RULE_ORDER: tuple[str, ...] = ("criterion_off_track", "data_gap", "rejected_answers", "usage_dropped")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class PilotWeekInputError(ValueError):
    """An input this rule cannot use (a week outside the pilot, a pilot that ends before it starts)."""


# ---- inputs -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class EvidencePoint:
    at: datetime
    value: Optional[float]
    ref: Optional[str] = None


@dataclass(frozen=True)
class WeekCriterion:
    key: str
    target: float
    evidence: Sequence[EvidencePoint] = ()
    confirmed_met: Optional[bool] = None          # a person's confirmation, when given


@dataclass(frozen=True)
class WeekStop:
    id: str
    start: datetime
    end: Optional[datetime]
    machine: Optional[str] = None
    fault_code: Optional[str] = None
    ai_events: int = 0                            # AI suggestions on the stop's timeline
    ref: Optional[str] = None                     # the record behind the stop; "incident:<id>" when not given


@dataclass(frozen=True)
class WeekAnswer:
    id: str
    shown_at: datetime
    machine: Optional[str] = None
    verdict: Optional[Verdict] = None             # the latest verdict on the answer, None when nobody answered


def _ref(s: WeekStop) -> str:
    return s.ref or f"incident:{s.id}"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PilotWeekImpact(_Frozen):
    """What ``rules.impact`` computed for the pilot so far, as the caller passes it in."""
    status: str                                   # rules.impact: ok | too_few_stops
    headline: str
    recovered_minutes_per_month: Optional[float] = None
    mttr_before_minutes: Optional[float] = None
    mttr_after_minutes: Optional[float] = None
    repeat_stops_before: Optional[int] = None
    repeat_stops_after: Optional[int] = None
    notes: list[str] = []                         # comparability checks that did not pass, as rules.impact words them
    method_version: Optional[str] = None


@dataclass(frozen=True)
class PilotWeekInput:
    plan_id: str
    line_id: str
    start: date                                   # pilot day 1
    end: date                                     # pilot last day
    today: date
    criteria: Sequence[WeekCriterion] = ()
    stops: Sequence[WeekStop] = ()
    answers: Sequence[WeekAnswer] = ()
    impact: Optional[PilotWeekImpact] = None
    tenant: str = ""
    plant: str = ""
    line: str = ""


# ---- outputs ----------------------------------------------------------------------------------------------------

class PilotWeekWindow(_Frozen):
    week: int
    start: date
    end: date                                     # inclusive


class PilotWeekCriterion(_Frozen):
    key: str
    label: str
    unit: str
    direction: str
    target: float
    value: Optional[float]
    previous: Optional[float]
    trend: Trend
    state: CriterionStateName
    confirmed_met: Optional[bool]
    last_evidence_at: Optional[datetime]
    ref: str
    reason: str


class PilotWeekStops(_Frozen):
    logged: int
    handled_with_racklore: int
    open_at_end: int                              # no end time by the end of the week
    last_stop_at: Optional[datetime]              # the latest stop logged in the pilot up to the as-of day
    handled_refs: list[str]
    not_handled_refs: list[str]


class PilotWeekAnswers(_Frozen):
    shown: int
    confirmed: int
    partly: int
    rejected: int
    unanswered: int
    previous_week_shown: Optional[int]


class PilotWeekGap(_Frozen):
    key: str                                      # stop_log | criterion_evidence | impact_sample
    message: str
    ref: str
    days: Optional[int] = None


class PilotWeekFlag(_Frozen):
    rule: RuleKey
    severity: Severity
    message: str
    ref: str


class PilotWeek(_Frozen):
    plan_id: str
    line_id: str
    tenant: str
    plant: str
    line: str
    week: int
    weeks_total: int
    window: PilotWeekWindow
    as_of: date
    is_current: bool
    pilot_day: int
    pilot_days: int
    criteria: list[PilotWeekCriterion]
    impact: Optional[PilotWeekImpact]
    stops: PilotWeekStops
    answers: PilotWeekAnswers
    gaps: list[PilotWeekGap]
    flags: list[PilotWeekFlag]                        # every rule that fired, ranked
    to_raise: list[PilotWeekFlag]                     # the first MAX_RAISE of flags
    status: Rag
    status_reason: str
    method_version: str = METHOD_VERSION


# ---- weeks ------------------------------------------------------------------------------------------------------

def _utc_day(t: datetime) -> date:
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).date()


def pilot_weeks(start: date, end: date) -> list[PilotWeekWindow]:
    """Week 1 is days 1 to 7 from the pilot's day 1; the last week ends on the pilot's last day."""
    if end < start:
        raise PilotWeekInputError("a pilot ends on or after its first day")
    n = math.ceil(((end - start).days + 1) / WEEK_DAYS)
    return [PilotWeekWindow(week=i + 1, start=start + timedelta(days=WEEK_DAYS * i),
                       end=min(start + timedelta(days=WEEK_DAYS * (i + 1) - 1), end)) for i in range(n)]


def week_of(start: date, end: date, day: date) -> int:
    """The pilot week ``day`` falls in, held to week 1 before the start and the last week after the end."""
    weeks = pilot_weeks(start, end)
    if day <= start:
        return 1
    return min((day - start).days // WEEK_DAYS + 1, len(weeks))


# ---- the rules --------------------------------------------------------------------------------------------------

def _fmt(v: Optional[float]) -> str:
    return "none" if v is None else f"{v:g}"


def _value_at(points: Sequence[EvidencePoint], last_day: date) -> tuple[Optional[float], Optional[datetime]]:
    best: Optional[EvidencePoint] = None
    for p in points:
        if p.value is None or _utc_day(p.at) > last_day:
            continue
        if best is None or p.at >= best.at:
            best = p
    return (best.value, best.at) if best else (None, None)


def _last_evidence(points: Sequence[EvidencePoint], last_day: date) -> Optional[datetime]:
    seen = [p.at for p in points if _utc_day(p.at) <= last_day]
    return max(seen) if seen else None


def _criterion(c: WeekCriterion, w: PilotWeekWindow, as_of: date) -> PilotWeekCriterion:
    meta = CRITERIA_BY_KEY.get(c.key)
    label = meta.label(c.target) if meta else c.key
    unit = meta.unit if meta else ""
    direction = meta.direction if meta else "at_least"
    value, _ = _value_at(c.evidence, as_of)
    previous, _ = _value_at(c.evidence, w.start - timedelta(days=1))
    last = _last_evidence(c.evidence, as_of)
    if value is None:
        trend: Trend = "none"
    elif previous is None:
        trend = "new"
    else:
        trend = "up" if value > previous else "down" if value < previous else "flat"
    met = suggest_met(c.key, c.target, value) if meta else (None if value is None else
                                                               (value >= c.target if direction == "at_least" else value <= c.target))
    closer = None if value is None or previous is None else (value > previous if direction == "at_least" else value < previous)
    if c.confirmed_met is False:
        state: CriterionStateName = "off_track"
        reason = "Confirmed not met by the plant."
    elif met:
        state, reason = "met", f"{_fmt(value)} meets the target of {_fmt(c.target)}."
    elif value is None:
        if w.week >= 2:
            state, reason = "off_track", f"No value yet in week {w.week}."
        else:
            state, reason = "not_started", "No value yet; week 1."
    elif closer:
        state, reason = "moving", f"{_fmt(previous)} to {_fmt(value)}, toward {_fmt(c.target)}."
    elif closer is None and w.week <= FIRST_VALUE_GRACE_WEEKS:
        state, reason = "moving", f"First value {_fmt(value)}; target {_fmt(c.target)}."
    elif closer is None:
        state, reason = "off_track", f"First value {_fmt(value)} only in week {w.week}; target {_fmt(c.target)}."
    else:
        state, reason = "off_track", f"{_fmt(previous)} to {_fmt(value)}, not closer to {_fmt(c.target)}."
    return PilotWeekCriterion(key=c.key, label=label, unit=unit, direction=direction, target=c.target, value=value,
                             previous=previous, trend=trend, state=state, confirmed_met=c.confirmed_met,
                             last_evidence_at=last, ref=f"criterion:{c.key}", reason=reason)


def handled_with_racklore(stop: WeekStop, answers: Sequence[WeekAnswer]) -> bool:
    """An AI suggestion on the stop's timeline, or an answer for the same machine while the stop was open."""
    if stop.ai_events > 0:
        return True
    if not stop.machine:
        return False
    until = stop.end if stop.end is not None else stop.start + timedelta(hours=HANDLED_WINDOW_HOURS)
    return any(a.machine == stop.machine and stop.start <= a.shown_at <= until for a in answers)


def _in(w: PilotWeekWindow, as_of: date, t: datetime) -> bool:
    return w.start <= _utc_day(t) <= min(w.end, as_of)


def _stops(inp: PilotWeekInput, w: PilotWeekWindow, as_of: date) -> PilotWeekStops:
    week = sorted((s for s in inp.stops if _in(w, as_of, s.start)), key=lambda s: (s.start, s.id))
    handled = [s.id for s in week if handled_with_racklore(s, inp.answers)]
    cut = datetime.combine(min(w.end, as_of) + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    open_at_end = sum(1 for s in week if s.end is None or s.end >= cut)
    seen = [s.start for s in inp.stops if inp.start <= _utc_day(s.start) <= as_of]
    return PilotWeekStops(logged=len(week), handled_with_racklore=len(handled), open_at_end=open_at_end,
                     last_stop_at=max(seen) if seen else None, handled_refs=[_ref(s) for s in week if s.id in set(handled)],
                     not_handled_refs=[_ref(s) for s in week if s.id not in set(handled)])


def _answers_in(inp: PilotWeekInput, w: PilotWeekWindow, as_of: date) -> list[WeekAnswer]:
    return sorted((a for a in inp.answers if _in(w, as_of, a.shown_at)), key=lambda a: (a.shown_at, a.id))


def _answers(inp: PilotWeekInput, w: PilotWeekWindow, as_of: date, prev: Optional[PilotWeekWindow]) -> PilotWeekAnswers:
    week = _answers_in(inp, w, as_of)
    by = {v: sum(1 for a in week if a.verdict == v) for v in ("right", "partly", "wrong")}
    previous = len(_answers_in(inp, prev, prev.end)) if prev else None
    return PilotWeekAnswers(shown=len(week), confirmed=by["right"], partly=by["partly"], rejected=by["wrong"],
                       unanswered=sum(1 for a in week if a.verdict is None), previous_week_shown=previous)


def _day_name(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} {d:%b}"


def _gaps(inp: PilotWeekInput, as_of: date, crits: Sequence[PilotWeekCriterion], stops: PilotWeekStops) -> list[PilotWeekGap]:
    gaps: list[PilotWeekGap] = []
    if stops.last_stop_at is None:
        days = (as_of - inp.start).days
        if days >= STOP_GAP_DAYS:
            gaps.append(PilotWeekGap(key="stop_log", ref=f"line:{inp.line_id}", days=days,
                                message=f"No stop logged since the pilot started ({_day_name(inp.start)}, {days} days)."))
    else:
        last = _utc_day(stops.last_stop_at)
        days = (as_of - last).days
        if days >= STOP_GAP_DAYS:
            ref = next((_ref(s) for s in inp.stops if s.start == stops.last_stop_at), f"line:{inp.line_id}")
            gaps.append(PilotWeekGap(key="stop_log", ref=ref, days=days,
                                message=f"No stop log since {_day_name(last)} ({days} days)."))
    for c in crits:
        if c.state == "met" or c.last_evidence_at is None:
            continue
        days = (as_of - _utc_day(c.last_evidence_at)).days
        if days >= EVIDENCE_STALE_DAYS:
            gaps.append(PilotWeekGap(key="criterion_evidence", ref=c.ref, days=days,
                                message=f"No new evidence for \"{c.label}\" for {days} days."))
    if inp.impact is not None and inp.impact.status != "ok":
        gaps.append(PilotWeekGap(key="impact_sample", ref=f"plan:{inp.plan_id}", message=inp.impact.headline))
    return gaps


def _flags(inp: PilotWeekInput, w: PilotWeekWindow, as_of: date, crits: Sequence[PilotWeekCriterion],
           stops: PilotWeekStops, answers: PilotWeekAnswers, gaps: Sequence[PilotWeekGap]) -> list[PilotWeekFlag]:
    out: list[PilotWeekFlag] = []
    for c in crits:
        if c.state == "off_track":
            out.append(PilotWeekFlag(rule="criterion_off_track", severity="red", ref=c.ref,
                                 message=f"Off track: {c.label}. {c.reason}"))
    for g in gaps:
        if g.key in ("stop_log", "criterion_evidence"):
            red = g.key == "stop_log" and (g.days or 0) >= STOP_GAP_RED_DAYS
            out.append(PilotWeekFlag(rule="data_gap", severity="red" if red else "amber", ref=g.ref, message=g.message))
    with_verdict = answers.confirmed + answers.partly + answers.rejected
    if answers.rejected >= REJECTED_MIN and with_verdict and answers.rejected / with_verdict >= REJECTED_SHARE:
        last = [a for a in _answers_in(inp, w, as_of) if a.verdict == "wrong"][-1]
        out.append(PilotWeekFlag(rule="rejected_answers", severity="amber", ref=f"answer:{last.id}",
                             message=f"{answers.rejected} of {with_verdict} answers with a verdict were marked wrong "
                                     f"this week. Ask what was wrong."))
    prev = answers.previous_week_shown
    if prev is not None and prev >= USAGE_MIN_PRIOR:
        elapsed = (min(w.end, as_of) - w.start).days + 1
        expected = prev * elapsed / WEEK_DAYS
        if answers.shown < expected * USAGE_DROP_SHARE:
            out.append(PilotWeekFlag(rule="usage_dropped", severity="amber", ref=f"line:{inp.line_id}",
                                 message=f"Use dropped: {answers.shown} answers this week against {prev} last week."))
    if stops.logged >= STOPS_UNHANDLED_MIN and stops.handled_with_racklore == 0:
        out.append(PilotWeekFlag(rule="usage_dropped", severity="amber",
                             ref=stops.not_handled_refs[0] if stops.not_handled_refs else f"line:{inp.line_id}",
                             message=f"{stops.logged} stops this week, none handled with Racklore."))
    rank = {r: i for i, r in enumerate(RULE_ORDER)}
    return sorted(out, key=lambda f: (f.severity != "red", rank[f.rule]))


def check_in(inp: PilotWeekInput, week: Optional[int] = None) -> PilotWeek:
    """The one-page check-in for pilot week ``week`` (default: the week ``inp.today`` falls in)."""
    weeks = pilot_weeks(inp.start, inp.end)
    n = week_of(inp.start, inp.end, inp.today) if week is None else week
    if not 1 <= n <= len(weeks):
        raise PilotWeekInputError(f"week must be 1 to {len(weeks)}")
    w = weeks[n - 1]
    as_of = max(min(w.end, inp.today), w.start)
    crits = [_criterion(c, w, as_of) for c in inp.criteria]
    stops = _stops(inp, w, as_of)
    answers = _answers(inp, w, as_of, weeks[n - 2] if n >= 2 else None)
    gaps = _gaps(inp, as_of, crits, stops)
    flags = _flags(inp, w, as_of, crits, stops, answers, gaps)
    if any(f.severity == "red" for f in flags):
        status: Rag = "red"
    else:
        status = "amber" if flags else "green"
    reason = flags[0].message if flags else "Criteria moving or met, stops logged, answers used."
    return PilotWeek(plan_id=inp.plan_id, line_id=inp.line_id, tenant=inp.tenant, plant=inp.plant, line=inp.line,
                     week=n, weeks_total=len(weeks), window=w, as_of=as_of,
                     is_current=w.start <= inp.today <= w.end, pilot_day=(as_of - inp.start).days + 1,
                     pilot_days=(inp.end - inp.start).days + 1, criteria=crits, impact=inp.impact, stops=stops,
                     answers=answers, gaps=gaps, flags=flags, to_raise=flags[:MAX_RAISE], status=status,
                     status_reason=reason)


# ---- the plain-text version -------------------------------------------------------------------------------------

STATE_WORDS = {"met": "met", "moving": "moving", "off_track": "off track", "not_started": "not started"}


def plain_text(p: PilotWeek) -> str:
    """A short plain-text version to paste into an email. Racklore never sends it."""
    where = " - ".join(x for x in (p.plant, p.line) if x) or "Pilot"
    lines = [f"{where}: pilot week {p.week} of {p.weeks_total} ({p.window.start:%d %b} to {p.window.end:%d %b %Y}), "
             f"status {p.status.upper()}", ""]
    lines.append("Success criteria")
    for c in p.criteria or []:
        prev = "" if c.previous is None else f" (last week {_fmt(c.previous)})"
        lines.append(f"- {c.label}: {_fmt(c.value)}{prev}, {STATE_WORDS[c.state]}")
    if not p.criteria:
        lines.append("- none agreed yet")
    lines.append("")
    if p.impact is not None:
        lines.append(f"Impact so far: {p.impact.headline}")
        lines.extend(f"  Note: {n}" for n in p.impact.notes)
    else:
        lines.append("Impact so far: not computed yet")
    lines.append(f"Stops this week: {p.stops.logged} logged, {p.stops.handled_with_racklore} handled with Racklore")
    a = p.answers
    lines.append(f"Answers this week: {a.shown} shown, {a.confirmed} confirmed, {a.partly} partly right, "
                 f"{a.rejected} rejected, {a.unanswered} unanswered")
    gaps = [g for g in p.gaps if g.key != "impact_sample"]        # already on the impact line
    if gaps:
        lines.append("Data still missing:")
        lines.extend(f"- {g.message}" for g in gaps)
    lines.append("")
    lines.append("To raise on the call:")
    lines.extend(f"{i}. {f.message}" for i, f in enumerate(p.to_raise, 1))
    if not p.to_raise:
        lines.append("- Nothing flagged. Ask what would make next week better.")
    return "\n".join(lines) + "\n"


__all__ = ["PilotWeekAnswers", "PilotWeekCriterion", "PilotWeekGap", "EvidencePoint", "METHOD_VERSION", "PilotWeek",
           "PilotWeekInput", "PilotWeekInputError", "PilotWeekFlag", "PilotWeekStops", "WeekAnswer", "WeekCriterion",
           "PilotWeekImpact", "WeekStop", "PilotWeekWindow", "check_in", "handled_with_racklore", "pilot_weeks", "plain_text",
           "week_of"]
