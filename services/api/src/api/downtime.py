"""The API's one way to a line's downtime (brief 357): ``store.downtime`` reads, ``rules.downtime`` chooses.

Every route that shows downtime, stops or time to repair goes through here, so the same line and window give the
same number on every screen.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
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
