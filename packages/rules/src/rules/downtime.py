"""One downtime number (brief 357): which records count a line's downtime for a window, and how. No I/O, no AI.

**The words.**

* **Downtime** is unplanned stop minutes added up over machines. Two records overlapping on one machine count once.
  Two machines stopped in the same ten minutes are twenty minutes of downtime.
* **Time with a machine stopped** is the wall-clock time in which at least one machine was stopped (the union).
  Planned stops win over unplanned ones in the same minutes. It is never called downtime.

**Which source.** A line has two records of its breakdowns: the **stop log** (MES, PLC and live-connection stops)
and its **failure work orders** (the CMMS). One fixed rule picks one for a window; they are never added together.

1. The stop log, when it **covers** the window. "Covers" means the log runs into it: its first record starts before
   the window ends and it was still being kept when the window began (a later stop, production row or live
   connection). A week with no stops inside a kept log is zero stops, not a reason to switch. A log that begins
   inside the window is still used, and ``log_from`` says from when.
2. Otherwise the work orders, when they cover the window by the same test.
3. Otherwise ``none``.

**A work order as a stop.** Failure orders only (corrective, or a failure code on an order that is not preventive or
inspection). It starts when the order was opened and ends after its recorded downtime minutes; with none recorded,
when it was closed, at most one 8-hour shift later (``rules.stops_from_work_orders.CAP_MINUTES``). An order with
neither has no end and no time to count. Many exports give only a date, which is stored as midnight. Several orders
on one machine with the same date and their own downtime minutes did not all happen at midnight: they are laid one
after the other from it, so their minutes add up instead of counting once.

**Which stops.** Planned stops are left out. A stop counts for the part of it inside the window.

**In only one source.** A stop and a work order are the same breakdown when they are on the same machine and their
times overlap, or come within ``MATCH_MINUTES`` of each other (an order is opened after the machine stops).

**Comparing two periods** (a baseline and its results): the second period uses the first one's source when that
source still covers it. When it does not, each keeps its own, ``changed`` is true, and nothing is converted.

These are production indicators; nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Literal, Optional, Sequence

from .stops_from_work_orders import CAP_MINUTES

Source = Literal["stop_log", "work_orders", "none"]
STOP_LOG: Source = "stop_log"
WORK_ORDERS: Source = "work_orders"
NONE: Source = "none"
MATCH_MINUTES = 30
METHOD_DOC = "docs/impact-method.md#which-records-count-as-stops"


@dataclass(frozen=True)
class LineRecords:
    """What the store read holds for one line (``store.downtime``). ``events`` are stop-log stops overlapping what was
    read, an open one already ending now; ``orders`` the failure and other work orders opened near it. The
    ``*_first`` / ``*_until`` pairs are how far each record reaches over the line's whole history."""
    events: Sequence[Any] = ()
    orders: Sequence[Any] = ()
    log_first: Optional[datetime] = None
    log_until: Optional[datetime] = None
    orders_first: Optional[datetime] = None
    orders_until: Optional[datetime] = None


@dataclass(frozen=True)
class Stop:
    """One counted stop. The field names are a stop-log event's, so every KPI rule takes it like one."""
    id: str
    line_id: Optional[str]
    machine_id: Optional[str]
    machine_name: Optional[str]
    started_at: datetime
    ended_at: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]
    source: Source
    source_file: Optional[str] = None
    source_row: Optional[int] = None
    planned: bool = False
    oee_loss: bool = True


@dataclass(frozen=True)
class Totals:
    source: Source
    minutes: float
    stops: int


@dataclass(frozen=True)
class Downtime:
    """One line, one window: the chosen source, its stops (``records``) and their totals."""
    source: Source
    start: datetime
    end: datetime
    minutes: float = 0.0
    stops: int = 0
    stopped_minutes: float = 0.0
    records: tuple[Stop, ...] = ()
    other: Optional[Totals] = None
    only_here: tuple[Stop, ...] = ()
    only_there: tuple[Stop, ...] = ()
    log_from: Optional[datetime] = None

    @property
    def mttr_minutes(self) -> Optional[float]:
        return _round(self.minutes / self.stops) if self.stops else None

    @property
    def difference_minutes(self) -> Optional[float]:
        """The other source's total less this one's; None when there is no other source for the window."""
        return None if self.other is None else _round(self.other.minutes - self.minutes)


def _round(x: float) -> float:
    r = round(x, 1)
    return int(r) if r == int(r) else r


def minutes_in(stop: Any, start: datetime, end: datetime) -> float:
    """Minutes of one stop inside [start, end)."""
    return max((min(stop.ended_at, end) - max(stop.started_at, start)).total_seconds(), 0.0) / 60.0


def source_words(sources: Iterable[str]) -> str:
    """The number's source in a few words, for one line or for several lines added up (never one line twice)."""
    got = set(sources) - {NONE}
    if not got:
        return "no stop log or work orders for this period"
    if got == {STOP_LOG}:
        return "from the stop log"
    if got == {WORK_ORDERS}:
        return "from work orders"
    return "from the stop log or work orders, line by line"


def repeats(stops: Sequence[Stop], start: datetime, end: datetime, days: int) -> int:
    """Stops in [start, end) with the same reason on the same machine as one that began ``days`` or less before."""
    last: dict[tuple, datetime] = {}
    n = 0
    for x in sorted(stops, key=lambda s: (s.started_at, s.id)):
        key = (x.machine_id, " ".join((x.reason_code or x.reason_text or "").split()).upper())
        if not all(key):
            continue
        if start <= x.started_at < end and key in last and x.started_at - last[key] <= timedelta(days=days):
            n += 1
        last[key] = x.started_at
    return n


def summary(d: Downtime) -> dict[str, Any]:
    """A choice as plain values, for a report that is stored (and keeps them) or served."""
    return {"source": d.source, "words": source_words([d.source]), "minutes": d.minutes, "stops": d.stops,
            "stopped_minutes": d.stopped_minutes, "start": d.start.isoformat(), "end": d.end.isoformat(),
            "other": None if d.other is None else
            {"source": d.other.source, "minutes": d.other.minutes, "stops": d.other.stops},
            "difference_minutes": d.difference_minutes,
            "log_from": d.log_from.isoformat() if d.log_from else None}


def from_log(events: Sequence[Any]) -> LineRecords:
    """Records holding only these stop-log stops, for a caller that has no work orders to offer."""
    return LineRecords(events=events, log_first=min((e.started_at for e in events), default=None),
                       log_until=max((e.ended_at for e in events), default=None))


def covers(first: Optional[datetime], until: Optional[datetime], start: datetime, end: datetime) -> bool:
    return first is not None and until is not None and first < end and until >= start


def _str(x: Any) -> Optional[str]:
    return None if x is None else str(x)


def log_stops(events: Iterable[Any]) -> list[Stop]:
    """Unplanned stop-log stops, with time counted twice on one machine taken out of the later record."""
    key = lambda e: str(getattr(e, "id", None) or f"{e.started_at.isoformat()} {e.machine_id}")  # noqa: E731
    got = sorted((e for e in events if not e.planned), key=lambda e: (e.started_at, key(e)))
    return _once_per_machine(Stop(
        id=key(e), line_id=_str(e.line_id), machine_id=_str(e.machine_id),
        machine_name=getattr(e, "machine_name", None), started_at=e.started_at, ended_at=e.ended_at,
        reason_code=e.reason_code, reason_text=e.reason_text, source=STOP_LOG,
        source_file=getattr(e, "source_file", None), source_row=getattr(e, "source_row", None)) for e in got)


def is_failure(order: Any) -> bool:
    kind = (getattr(order, "type", None) or "other").lower()
    return kind == "corrective" or (kind not in ("preventive", "inspection") and bool(order.failure_code))


def order_end(order: Any) -> Optional[datetime]:
    if order.downtime_minutes is not None and order.downtime_minutes >= 0:
        return order.opened_at + timedelta(minutes=float(order.downtime_minutes))
    if order.closed_at is None:
        return None
    return min(order.closed_at, order.opened_at + timedelta(minutes=CAP_MINUTES))


def _date_only(opened_at: datetime) -> bool:
    """A date without a time is stored as midnight UTC (``parser.workorders``)."""
    t = opened_at.astimezone(timezone.utc) if opened_at.tzinfo else opened_at
    return (t.hour, t.minute, t.second, t.microsecond) == (0, 0, 0, 0)


def order_times(orders: Iterable[Any]) -> list[tuple[Any, datetime, Optional[datetime]]]:
    """Each order with when its stop starts and ends, in order of opening. Date-only orders of one machine and day follow
    one another; the end is None when nothing says it. Every rule that turns orders into stops starts here."""
    day_filled: dict[tuple[Optional[str], datetime], datetime] = {}
    out = []
    for o in sorted((o for o in orders if o.opened_at is not None), key=lambda o: (o.opened_at, str(getattr(o, "id", "")))):
        start, end = o.opened_at, order_end(o)
        if end is not None and _date_only(start) and o.downtime_minutes:
            key = (_str(getattr(o, "machine_id", None) or getattr(o, "machine", None)), start)
            start = day_filled.get(key, start)
            end = day_filled[key] = start + (end - o.opened_at)
        out.append((o, start, end))
    return out


def order_stops(orders: Iterable[Any], line_id: Optional[str] = None) -> list[Stop]:
    """Failure work orders as stops, overlaps on one machine counted once (date-only orders one after the other)."""
    out = [Stop(id=str(o.id), line_id=line_id, machine_id=_str(o.machine_id), machine_name=getattr(o, "machine", None),
                started_at=start, ended_at=end, reason_code=o.failure_code, reason_text=o.failure_code or "Work order",
                source=WORK_ORDERS)
           for o, start, end in order_times(o for o in orders if is_failure(o)) if end is not None]
    return _once_per_machine(sorted(out, key=lambda x: x.started_at))


def _once_per_machine(stops: Iterable[Stop]) -> list[Stop]:
    """``stops`` in start order. Each machine's time counts once; a record inside an earlier one drops out."""
    busy_until: dict[Optional[str], datetime] = {}
    out: list[Stop] = []
    for s in stops:
        seen = busy_until.get(s.machine_id)
        if seen is not None and s.started_at < seen:
            s = replace(s, started_at=seen)
        if s.ended_at <= s.started_at:
            continue
        busy_until[s.machine_id] = s.ended_at
        out.append(s)
    return out


def _merged(spans: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(x for x in spans if x[1] > x[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def stopped_minutes(stops: Iterable[Any], planned: Iterable[Any], start: datetime, end: datetime) -> float:
    """Time with a machine stopped: the union of ``stops`` in the window, less the planned time."""
    clip = lambda xs: _merged((max(x.started_at, start), min(x.ended_at, end)) for x in xs)  # noqa: E731
    cut = clip(planned)
    total = 0.0
    for a, b in clip(stops):
        total += (b - a).total_seconds() - sum(max((min(b, d) - max(a, c)).total_seconds(), 0.0) for c, d in cut)
    return total / 60.0


def _count(source: Source, stops: Sequence[Stop], start: datetime, end: datetime) -> tuple[tuple[Stop, ...], Totals]:
    mine = tuple(s for s in stops if minutes_in(s, start, end) > 0)
    return mine, Totals(source, _round(sum(minutes_in(s, start, end) for s in mine)), len(mine))


def _only(a: Sequence[Stop], b: Sequence[Stop]) -> tuple[Stop, ...]:
    slack = timedelta(minutes=MATCH_MINUTES)
    by_machine: dict[Optional[str], list[Stop]] = {}
    for s in b:
        by_machine.setdefault(s.machine_id, []).append(s)
    return tuple(x for x in a if not any(y.started_at <= x.ended_at + slack and x.started_at <= y.ended_at + slack
                                         for y in by_machine.get(x.machine_id, ())))


def choose(records: LineRecords, start: datetime, end: datetime, *, prefer: Optional[Source] = None) -> Downtime:
    """The line's downtime in [start, end). ``prefer`` keeps a baseline's source when it still covers the window."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    has = {STOP_LOG: covers(records.log_first, records.log_until, start, end),
           WORK_ORDERS: covers(records.orders_first, records.orders_until, start, end)}
    source: Source = (prefer if prefer in has and has[prefer] else
                      STOP_LOG if has[STOP_LOG] else WORK_ORDERS if has[WORK_ORDERS] else NONE)
    if source == NONE:
        return Downtime(source=NONE, start=start, end=end)
    # only what touches the window can count in it, or take time from something that does
    built = {STOP_LOG: lambda: log_stops(e for e in records.events if e.ended_at > start and e.started_at < end),
             WORK_ORDERS: lambda: order_stops(o for o in records.orders
                                              if o.opened_at is not None and o.opened_at < end)}
    mine, totals = _count(source, built[source](), start, end)
    other_source = WORK_ORDERS if source == STOP_LOG else STOP_LOG
    other = theirs = None
    if has[other_source]:
        theirs, other = _count(other_source, built[other_source](), start, end)
    planned = [e for e in records.events if e.planned] if source == STOP_LOG else []
    return Downtime(
        source=source, start=start, end=end, minutes=totals.minutes, stops=totals.stops,
        stopped_minutes=_round(stopped_minutes(mine, planned, start, end)), records=mine, other=other,
        only_here=_only(mine, theirs) if theirs is not None else (),
        only_there=_only(theirs, mine) if theirs is not None else (),
        log_from=records.log_first if source == STOP_LOG and records.log_first > start else None)


def choose_pair(records: LineRecords, before: tuple[datetime, datetime],
                after: tuple[datetime, datetime]) -> tuple[Downtime, Downtime, bool]:
    """A baseline and its results (module docstring). The third value says the source changed."""
    b = choose(records, *before)
    a = choose(records, *after, prefer=b.source if b.source != NONE else None)
    return b, a, NONE not in (b.source, a.source) and a.source != b.source


__all__ = [
    "Downtime", "LineRecords", "MATCH_MINUTES", "METHOD_DOC", "NONE", "STOP_LOG", "Source", "Stop", "Totals",
    "WORK_ORDERS", "choose", "choose_pair", "covers", "from_log", "is_failure", "log_stops", "minutes_in", "order_end",
    "order_stops", "order_times", "repeats", "source_words", "stopped_minutes", "summary",
]
