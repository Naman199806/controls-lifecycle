"""Shift windows from a line calendar, SQDC roll-ups and red/green rules (brief 93). Deterministic, no LLM.

A line's calendar names its shifts in local time (``06:00-14:00 Early``; a shift may cross midnight) in one
IANA time zone. ``shift_windows`` turns it into UTC windows; each window belongs to the local production day
it starts on. The roll-up for any window (a shift, the last 24 h, one day) reads only facts we already hold:

    output     = good count of production rows starting in the window (rules.kpi periods)
    plan       = planned output per shift x the share of each shift that falls in the window
    attainment = output / plan
    scrap rate = scrap / (good + scrap)
    unplanned  = time with a machine stopped: the union of unplanned stops across machines, planned stops win.
                 Not the downtime, which adds machine minutes up (rules.downtime, brief 357)
    OEE        = rules.kpi.oee (ISO 22400-2)
    safety     = safety events the shift leads reported on their signed reports (none reported: no data)
    flags      = out-of-spec events and SPC rule flags (rules.spc) that started in the window

SQDC tiles go red against fixed thresholds the line sets (``Thresholds``); a tile with nothing to judge is
"no_data", never green. Every tile carries the rule in words and its source. These are production
indicators; nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Mapping, Optional, Sequence

from .kpi import KPI_SOURCE, ParetoRow, Period, Stop, oee, pareto

UTC = timezone.utc
MAX_WINDOW_DAYS = 35
MIN_SHIFT_MINUTES = 60
MAX_SHIFT_MINUTES = 16 * 60
MAX_SHIFTS = 6
TOP_PROBLEMS = 3

SQDC_SOURCE = ("SQDC tiered daily management board (Safety, Quality, Delivery, Cost): fixed thresholds set by "
               "the line; " + KPI_SOURCE)
Status = Literal["green", "red", "no_data"]
TileKey = Literal["safety", "quality", "delivery", "cost"]
ActionState = Literal["open", "overdue", "done", "cancelled"]


class ShiftCalendarError(ValueError):
    """A calendar or threshold the line set cannot be used; the message says why in plain words."""


# ---- calendar -----------------------------------------------------------------------------

@dataclass(frozen=True)
class ShiftDef:
    name: str
    start: time
    end: time               # end <= start means the shift ends the next day

    @property
    def minutes(self) -> int:
        a = self.start.hour * 60 + self.start.minute
        b = self.end.hour * 60 + self.end.minute
        return (b - a) % (24 * 60)


@dataclass(frozen=True)
class Calendar:
    tz: str
    shifts: tuple[ShiftDef, ...]
    planned_output: Optional[int] = None     # good units planned per shift; None = no plan set


@dataclass(frozen=True)
class ShiftWindow:
    name: str
    day: date                # local production day the shift starts on
    start: datetime          # UTC
    end: datetime            # UTC

    @property
    def key(self) -> str:
        return f"{self.day.isoformat()} {self.name}"

    @property
    def hours(self) -> float:
        h = (self.end - self.start).total_seconds() / 3600
        return int(h) if h == int(h) else round(h, 2)


def _zone(tz: str):
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - unknown key, bad path, missing tzdata
        if tz.upper() in ("UTC", "ETC/UTC", "Z"):
            return UTC
        raise ShiftCalendarError(f"Unknown time zone {tz!r}: use an IANA name like Europe/Berlin") from None


def validate_calendar(cal: Calendar) -> None:
    """Raise ShiftCalendarError unless the calendar is usable: a known zone, 1-6 named shifts of 1-16 h,
    no two shifts overlapping in the day, and a plan that is not negative."""
    _zone(cal.tz)
    if not cal.shifts:
        raise ShiftCalendarError("A calendar needs at least one shift")
    if len(cal.shifts) > MAX_SHIFTS:
        raise ShiftCalendarError(f"At most {MAX_SHIFTS} shifts a day")
    names = [s.name.strip() for s in cal.shifts]
    if any(not n or len(n) > 40 for n in names) or len({n.lower() for n in names}) != len(names):
        raise ShiftCalendarError("Each shift needs a unique name of 1-40 characters")
    for s in cal.shifts:
        if not MIN_SHIFT_MINUTES <= s.minutes <= MAX_SHIFT_MINUTES:
            raise ShiftCalendarError(f"Shift {s.name!r} has a length of {s.minutes} min; allowed 60-960 min")
    spans: list[tuple[int, int, str]] = []
    for s in cal.shifts:
        a = s.start.hour * 60 + s.start.minute
        for off in (0, 24 * 60):          # unroll over two days to catch overlaps across midnight
            spans.append((a + off, a + off + s.minutes, s.name))
    spans.sort()
    for (a1, b1, n1), (a2, _b2, n2) in zip(spans, spans[1:]):
        if a2 < b1 and n1 != n2:
            raise ShiftCalendarError(f"Shifts {n1!r} and {n2!r} overlap")
    if cal.planned_output is not None and cal.planned_output < 0:
        raise ShiftCalendarError("The planned output per shift cannot be negative")


def shift_windows(cal: Calendar, start: datetime, end: datetime) -> list[ShiftWindow]:
    """Every shift window that overlaps [start, end), oldest first, in UTC."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    if end - start > timedelta(days=MAX_WINDOW_DAYS):
        raise ValueError(f"a window is at most {MAX_WINDOW_DAYS} days")
    zone = _zone(cal.tz)
    first = start.astimezone(zone).date() - timedelta(days=1)
    last = end.astimezone(zone).date()
    out: list[ShiftWindow] = []
    d = first
    while d <= last:
        for s in cal.shifts:
            a = datetime.combine(d, s.start, tzinfo=zone)
            # wall-clock length: a shift keeps its local end time across a daylight saving change
            b_local = datetime.combine(d + timedelta(days=1 if s.minutes and s.end <= s.start else 0), s.end,
                                       tzinfo=zone)
            a_utc, b_utc = a.astimezone(UTC), b_local.astimezone(UTC)
            if b_utc > start and a_utc < end:
                out.append(ShiftWindow(name=s.name, day=d, start=a_utc, end=b_utc))
        d += timedelta(days=1)
    out.sort(key=lambda w: (w.start, w.name))
    return out


def shift_at(cal: Calendar, ts: datetime) -> Optional[ShiftWindow]:
    """The shift running at ts, or None between shifts."""
    for w in shift_windows(cal, ts - timedelta(days=1), ts + timedelta(seconds=1)):
        if w.start <= ts < w.end:
            return w
    return None


def last_ended(cal: Calendar, ts: datetime) -> Optional[ShiftWindow]:
    """The most recent shift that ended at or before ts (looks back up to 7 days)."""
    done = [w for w in shift_windows(cal, ts - timedelta(days=7), ts + timedelta(seconds=1)) if w.end <= ts]
    return max(done, key=lambda w: w.end) if done else None


def planned_for(cal: Calendar, start: datetime, end: datetime) -> Optional[int]:
    """Planned good output in [start, end): each shift's plan times the share of it inside the window."""
    if cal.planned_output is None:
        return None
    total = 0.0
    for w in shift_windows(cal, start, end):
        inside = (min(w.end, end) - max(w.start, start)).total_seconds()
        total += cal.planned_output * inside / (w.end - w.start).total_seconds()
    return int(round(total))


# ---- thresholds and roll-up ---------------------------------------------------------------

@dataclass(frozen=True)
class Thresholds:
    """Fixed red/green limits the line sets. A value past its limit turns the tile red."""
    max_safety_events: int = 0              # safety events (injury, first aid, near miss) per window
    max_scrap_rate: float = 0.02            # scrap / (good + scrap)
    max_spec_flags: int = 0                 # out-of-spec events
    min_attainment: float = 0.95            # output / plan
    max_unplanned_minutes: float = 60.0     # per shift; scaled by the window's shift count


def validate_thresholds(th: Thresholds) -> None:
    if th.max_safety_events < 0 or th.max_spec_flags < 0:
        raise ShiftCalendarError("Event limits cannot be negative")
    if not 0 <= th.max_scrap_rate <= 1:
        raise ShiftCalendarError("The scrap rate limit is a fraction between 0 and 1")
    if not 0 <= th.min_attainment <= 2:
        raise ShiftCalendarError("The plan attainment target is a fraction between 0 and 2")
    if th.max_unplanned_minutes < 0:
        raise ShiftCalendarError("The unplanned downtime limit cannot be negative")


@dataclass(frozen=True)
class Rollup:
    start: datetime
    end: datetime
    good: int
    scrap: int
    planned_output: Optional[int]
    attainment: Optional[float]
    scrap_rate: Optional[float]
    unplanned_minutes: float
    planned_minutes: float
    stops: int
    oee: Optional[float]
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    safety_events: int
    safety_reported: bool
    spec_flags: int
    spc_flags: int
    has_counts: bool
    shifts: float = 1.0                     # how many shifts the window spans (scales the downtime limit)
    # brief 383: rules.signals.parts_not_read of the window. `good`, `scrap`, the rates and OEE are of the time read.
    parts_not_read: Optional[Mapping[str, Any]] = None


def _sec(dt: datetime) -> int:
    return int(dt.timestamp())


def _union(iv: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(x for x in iv if x[1] > x[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _minus(iv: list[tuple[int, int]], cut: list[tuple[int, int]]) -> int:
    total = 0
    for a, b in iv:
        pieces = [(a, b)]
        for c, d in cut:
            nxt: list[tuple[int, int]] = []
            for x, y in pieces:
                if d <= x or c >= y:
                    nxt.append((x, y))
                    continue
                if c > x:
                    nxt.append((x, c))
                if d < y:
                    nxt.append((d, y))
            pieces = nxt
        total += sum(y - x for x, y in pieces)
    return total


def _mins(seconds: float) -> float:
    m = seconds / 60
    return int(m) if m == int(m) else round(m, 1)


def rollup(periods: Sequence[Period], stops: Sequence[Stop], *, start: datetime, end: datetime,
           planned_output: Optional[int], safety_events: int, safety_reported: bool, spec_flags: int,
           spc_flags: int, shifts: float = 1.0, parts_not_read: Optional[Mapping[str, Any]] = None) -> Rollup:
    """Roll the facts of [start, end) up into the numbers the SQDC tiles judge."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    lo, hi = _sec(start), _sec(end)
    cur = [p for p in periods if start <= p.start < end]
    good = sum(p.good for p in cur)
    scrap = sum(p.scrap for p in cur)
    clipped = [(s, max(_sec(s.start), lo), min(_sec(s.end), hi)) for s in stops]
    clipped = [(s, a, b) for s, a, b in clipped if b > a]
    planned_iv = _union([(a, b) for s, a, b in clipped if s.planned])
    unplanned_iv = _union([(a, b) for s, a, b in clipped if not s.planned])
    unplanned_s = _minus(unplanned_iv, planned_iv)
    planned_s = sum(b - a for a, b in planned_iv)
    o = oee(cur, stops, key="window") if cur else None
    unread = parts_not_read["good"] if parts_not_read else 0      # made all the same: the plan counts them
    counted = bool(cur) or bool(parts_not_read and parts_not_read["stretches"])
    return Rollup(
        start=start, end=end, good=good, scrap=scrap, planned_output=planned_output, parts_not_read=parts_not_read,
        attainment=((good + unread) / planned_output) if planned_output and counted else None,
        scrap_rate=(scrap / (good + scrap)) if (good + scrap) else None,
        unplanned_minutes=_mins(unplanned_s), planned_minutes=_mins(planned_s),
        stops=sum(1 for s, _, _ in clipped if not s.planned),
        oee=o.oee if o else None, availability=o.availability if o else None,
        performance=o.performance if o else None, quality=o.quality if o else None,
        safety_events=safety_events, safety_reported=safety_reported, spec_flags=spec_flags, spc_flags=spc_flags,
        has_counts=counted, shifts=shifts)


# ---- tiles --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tile:
    key: TileKey
    label: str
    status: Status
    value: Optional[float]
    unit: str
    display: str
    reasons: tuple[str, ...]          # why it is red (or why there is no data); empty when green
    rule: str                         # the fixed rule, in words
    source: str = SQDC_SOURCE


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def sqdc_tiles(r: Rollup, th: Thresholds) -> list[Tile]:
    """Safety, Quality, Delivery, Cost, each red / green / no data from the line's fixed thresholds."""
    tiles: list[Tile] = []

    # Safety
    safety_rule = f"Red when more than {th.max_safety_events} safety events are reported"
    if not r.safety_reported:
        tiles.append(Tile("safety", "Safety", "no_data", None, "events", "—",
                          ("No shift lead has reported safety for this period yet",), safety_rule))
    else:
        red = r.safety_events > th.max_safety_events
        tiles.append(Tile("safety", "Safety", "red" if red else "green", r.safety_events, "events",
                          str(r.safety_events),
                          (f"{r.safety_events} safety events reported, limit {th.max_safety_events}",) if red else (),
                          safety_rule))

    # Quality
    q_rule = (f"Red when scrap is above {_pct(th.max_scrap_rate)} or more than {th.max_spec_flags} "
              "out-of-spec events")
    if r.scrap_rate is None and not r.spec_flags:
        tiles.append(Tile("quality", "Quality", "no_data", None, "scrap rate", "—",
                          ("No production counts for this period",), q_rule))
    else:
        why: list[str] = []
        if r.scrap_rate is not None and r.scrap_rate > th.max_scrap_rate:
            why.append(f"{_pct(r.scrap_rate)} scrap ({r.scrap} units), limit {_pct(th.max_scrap_rate)}")
        if r.spec_flags > th.max_spec_flags:
            why.append(f"{r.spec_flags} process values out of spec, limit {th.max_spec_flags}")
        tiles.append(Tile("quality", "Quality", "red" if why else "green", r.scrap_rate, "scrap rate",
                          _pct(r.scrap_rate) if r.scrap_rate is not None else f"{r.spec_flags} out of spec",
                          tuple(why), q_rule))

    # Delivery
    d_rule = f"Red when output is below {_pct(th.min_attainment)} of plan"
    if r.attainment is None:
        why_none = ("No plan set for this line" if r.planned_output is None and r.has_counts
                    else "No production counts for this period")
        tiles.append(Tile("delivery", "Delivery", "no_data", None, "of plan", "—", (why_none,), d_rule))
    else:
        red = r.attainment < th.min_attainment
        tiles.append(Tile("delivery", "Delivery", "red" if red else "green", r.attainment, "of plan",
                          _pct(r.attainment),
                          (f"{_pct(r.attainment)} of plan ({r.good} of {r.planned_output}), target "
                           f"{_pct(th.min_attainment)}",) if red else (), d_rule))

    # Cost
    limit = th.max_unplanned_minutes * r.shifts
    limit_txt = f"{limit:g} min"
    c_rule = (f"Red when the time with a machine stopped is above {th.max_unplanned_minutes:g} min per shift"
              + (f" ({limit_txt} for this period)" if r.shifts != 1 else ""))
    if not r.has_counts and not r.stops:
        tiles.append(Tile("cost", "Cost", "no_data", None, "min stopped", "—",
                          ("No production or downtime data for this period",), c_rule))
    else:
        red = r.unplanned_minutes > limit
        tiles.append(Tile("cost", "Cost", "red" if red else "green", r.unplanned_minutes, "min stopped",
                          f"{r.unplanned_minutes:g} min",
                          (f"A machine was stopped for {r.unplanned_minutes:g} min, limit {limit_txt}",) if red else (),
                          c_rule))
    return tiles


# ---- trend, problems, actions -------------------------------------------------------------

@dataclass(frozen=True)
class DayStatus:
    day: date
    start: datetime
    end: datetime
    statuses: dict[str, Status] = field(default_factory=dict)


def daily_trend(cal: Calendar, periods: Sequence[Period], stops: Sequence[Stop], th: Thresholds, *, end: datetime,
                days: int = 7, safety_by_day: Optional[Mapping[date, int]] = None,
                spec_by_day: Optional[Mapping[date, int]] = None, unread: Sequence[Any] = ()) -> list[DayStatus]:
    """One SQDC status set per local production day, the last ``days`` days before ``end``."""
    from .signals import parts_not_read      # signals imports this module: import here, not at the top

    zone = _zone(cal.tz)
    last_day = (end - timedelta(microseconds=1)).astimezone(zone).date()
    out: list[DayStatus] = []
    for i in range(days - 1, -1, -1):
        d = last_day - timedelta(days=i)
        a = datetime.combine(d, time(0), tzinfo=zone).astimezone(UTC)
        b = datetime.combine(d + timedelta(days=1), time(0), tzinfo=zone).astimezone(UTC)
        n_shifts = max(len([w for w in shift_windows(cal, a, b) if w.day == d]), 1)
        safety = (safety_by_day or {}).get(d)
        r = rollup(periods, stops, start=a, end=b, planned_output=planned_for(cal, a, b),
                   safety_events=safety or 0, safety_reported=safety is not None,
                   spec_flags=(spec_by_day or {}).get(d, 0), spc_flags=0, shifts=n_shifts,
                   parts_not_read=parts_not_read(unread, [(a, b)]))
        out.append(DayStatus(day=d, start=a, end=b, statuses={t.key: t.status for t in sqdc_tiles(r, th)}))
    return out


def top_problems(stops: Sequence[Stop], *, start: datetime, end: datetime, n: int = TOP_PROBLEMS) -> list[ParetoRow]:
    """The biggest unplanned losses (machine, reason) in the window, most minutes first."""
    return pareto(stops, "machine_reason", start=start, end=end)[:n]


def action_state(status: str, due_on: Optional[date], today: date) -> ActionState:
    """An open action past its due day is overdue (red on the board)."""
    if status in ("done", "cancelled"):
        return status  # type: ignore[return-value]
    return "overdue" if due_on is not None and due_on < today else "open"


__all__ = [
    "ActionState", "Calendar", "DayStatus", "MAX_WINDOW_DAYS", "Rollup", "SQDC_SOURCE", "ShiftCalendarError",
    "ShiftDef", "ShiftWindow", "Status", "Thresholds", "Tile", "TOP_PROBLEMS", "action_state", "daily_trend",
    "last_ended", "planned_for", "rollup", "shift_at", "shift_windows", "sqdc_tiles", "top_problems",
    "validate_calendar", "validate_thresholds",
]
