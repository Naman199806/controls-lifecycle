"""The API's one way to a line's downtime (brief 357): ``store.downtime`` reads, ``rules.downtime`` chooses.

Every route that shows downtime, stops or time to repair goes through here, so the same line and window give the
same number on every screen.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

SourceName = Literal["stop_log", "work_orders", "none"]
MAX_ONLY = 100


class DowntimeOtherOut(BaseModel):
    source: SourceName
    minutes: float
    stops: int


class DowntimeStopOut(BaseModel):
    id: str
    source: SourceName
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    start: datetime
    end: datetime
    minutes: float
    reason: Optional[str] = None


class DowntimeOut(BaseModel):
    """A line's downtime in one window, with the source it was counted from."""
    source: SourceName = Field(description="The stop log when it covers the window, else failure work orders")
    start: datetime
    end: datetime
    minutes: float = Field(description="Downtime: unplanned stop minutes added up over machines")
    stops: int
    stopped_minutes: float = Field(description="Time with a machine stopped (wall clock); not the downtime")
    mttr_minutes: Optional[float] = None
    other: Optional[DowntimeOtherOut] = Field(default=None, description="The other source's totals, never added")
    difference_minutes: Optional[float] = Field(default=None, description="The other source's minutes less these")
    log_from: Optional[datetime] = Field(default=None, description="The stop log begins here, inside the window")


class DowntimeDetailOut(DowntimeOut):
    only_here: list[DowntimeStopOut] = Field(description="Stops the chosen source has and the other does not")
    only_there: list[DowntimeStopOut] = Field(description="Stops only the other source has")


def of_lines(s: Any, line_ids: Sequence[UUID], start: datetime, end: datetime,
             *, now: Optional[datetime] = None) -> dict[UUID, Any]:
    from rules import downtime as rule
    from store import downtime as read

    return {line: rule.choose(recs, start, end) for line, recs in read.records(s, line_ids, start, end, now=now).items()}


def of_line(s: Any, line_id: UUID, start: datetime, end: datetime, *, now: Optional[datetime] = None) -> Any:
    """``rules.downtime.Downtime`` of one line; 404 for another tenant's."""
    from rules import downtime as rule
    from store import downtime as read

    return rule.choose(read.line_records(s, line_id, start, end, now=now), start, end)


def _fields(d: Any) -> dict[str, Any]:
    other = None
    if d.other is not None:
        other = DowntimeOtherOut(source=d.other.source, minutes=d.other.minutes, stops=d.other.stops)
    return dict(source=d.source, start=d.start, end=d.end, minutes=d.minutes, stops=d.stops,
                stopped_minutes=d.stopped_minutes, mttr_minutes=d.mttr_minutes, other=other,
                difference_minutes=d.difference_minutes, log_from=d.log_from)


def out(d: Any) -> DowntimeOut:
    return DowntimeOut(**_fields(d))


def _stop(x: Any, start: datetime, end: datetime) -> DowntimeStopOut:
    from rules.downtime import minutes_in

    return DowntimeStopOut(id=x.id, source=x.source, machine_id=x.machine_id, machine_name=x.machine_name,
                           start=x.started_at, end=x.ended_at, minutes=round(minutes_in(x, start, end), 1),
                           reason=x.reason_text or x.reason_code)


def detail(d: Any) -> DowntimeDetailOut:
    return DowntimeDetailOut(**_fields(d), only_here=[_stop(x, d.start, d.end) for x in d.only_here[:MAX_ONLY]],
                             only_there=[_stop(x, d.start, d.end) for x in d.only_there[:MAX_ONLY]])


def kpi_stops(d: Any) -> list[Any]:
    """The counted stops in the shape ``rules.kpi`` takes, for Paretos and MTBF / MTTR that add up to ``d.minutes``."""
    from rules.kpi import Stop

    return [Stop(line_id=x.line_id, machine_id=x.machine_id, start=x.started_at, end=x.ended_at, planned=False,
                 reason_code=x.reason_code, reason_text=x.reason_text,
                 ref=f"{x.source_file} row {x.source_row}" if x.source_file else x.id)
            for x in d.records]


# ---- brief 364: one machine, the plant's stop-log views, and work orders alone --------------------

class MachineDayOut(BaseModel):
    day: str
    stops: int
    minutes: float


class MachineReasonOut(BaseModel):
    reason: Optional[str] = None
    stops: int
    minutes: float
    share: float = Field(description="Of this machine's downtime, 0 to 1")


class MachineDowntimeOut(DowntimeOut):
    """One machine's part of its line's downtime, counted from the line's source."""
    machine_id: str
    line_id: str
    line_minutes: float = Field(description="The whole line's downtime in the same window")
    days: list[MachineDayOut] = Field(description="UTC days in the window, oldest first; a stop counts on the day it starts")
    reasons: list[MachineReasonOut] = Field(description="Most minutes first")


class WorkOrdersAloneOut(BaseModel):
    """Like for like when the two windows would otherwise be counted from different records. Never the headline."""
    this_week: float
    baseline_week: float


def machine_out(records: Any, machine_id: UUID, line_id: UUID, start: datetime, end: datetime) -> MachineDowntimeOut:
    """The line's source, narrowed to one machine: the machines of a line add up to the line."""
    from rules import downtime as rule

    mid = str(machine_id)
    line = rule.choose(records, start, end)
    mine = replace(records, events=[e for e in records.events if str(e.machine_id) == mid],
                   orders=[o for o in records.orders if str(o.machine_id) == mid])
    d = rule.choose(mine, start, end, prefer=line.source if line.source != rule.NONE else None)
    day = start.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    days: list[MachineDayOut] = []
    while day < end:
        a, b = max(day, start), min(day + timedelta(days=1), end)
        days.append(MachineDayOut(day=day.date().isoformat(),
                                  stops=sum(1 for x in d.records if a <= max(x.started_at, start) < b),
                                  minutes=round(sum(rule.minutes_in(x, a, b) for x in d.records), 1)))
        day += timedelta(days=1)
    by_reason: dict[Optional[str], list[float]] = {}
    for x in d.records:
        by_reason.setdefault(x.reason_text or x.reason_code, []).append(rule.minutes_in(x, start, end))
    reasons = [MachineReasonOut(reason=k, stops=len(v), minutes=round(sum(v), 1),
                                share=round(sum(v) / d.minutes, 4) if d.minutes else 0.0)
               for k, v in by_reason.items()]
    reasons.sort(key=lambda r: (-r.minutes, r.reason or ""))
    return MachineDowntimeOut(**_fields(d), machine_id=mid, line_id=str(line_id), line_minutes=line.minutes,
                              days=days, reasons=reasons)


def work_orders_alone(records: Any, week: tuple[datetime, datetime], base: tuple[datetime, datetime],
                      scale: float = 1.0) -> Optional[WorkOrdersAloneOut]:
    """Both windows counted from work orders, when they cover both; ``scale`` puts the baseline in the week's length."""
    from rules import downtime as rule

    now = rule.choose(records, *week, prefer=rule.WORK_ORDERS)
    before = rule.choose(records, *base, prefer=rule.WORK_ORDERS)
    if now.source != rule.WORK_ORDERS or before.source != rule.WORK_ORDERS:
        return None
    return WorkOrdersAloneOut(this_week=now.minutes, baseline_week=round(before.minutes * scale, 1))
