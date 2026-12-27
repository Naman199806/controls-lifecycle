"""Areas everywhere (brief 346): the choices of a line's area filter and numbers per area.

GET  /lines/{id}/area-filter    the areas offered on the line (approved ones, more than 12 machines), and my area
GET  /lines/{id}/area-numbers   downtime, stops, mean time to repair and scrap per area; they add up to the line
"My area" is a person's own setting: routes/personas.py reads it (GET /me/areas) and saves it (PUT /me/profile).

Fixed rules (rules.line_areas); no LLM. Reads only toward the plant.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import downtime as downtime_rule
from rules import line_areas as la
from store import line_areas as repo

from ..area_scope import split_of
from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line areas"])


class AreaChoice(BaseModel):
    id: str = Field(description="'none' is the machines in no approved area")
    name: str
    machine_ids: list[str]


class AreaFilterOut(BaseModel):
    line_id: UUID
    offered: bool = Field(description="False: no approved areas, or 12 machines or fewer. Show nothing.")
    total: int = 0
    areas: list[AreaChoice] = Field(default_factory=list, description="Approved areas in flow order")
    not_in_area: list[str] = Field(default_factory=list)
    since: Optional[datetime] = Field(default=None, description="When these areas were approved; past numbers use them")
    my_area: Optional[str] = None


class MyAreaLine(BaseModel):
    line_id: UUID
    line_name: str
    total: int
    areas: list[AreaChoice]
    my_area: Optional[str] = None


class MyAreasOut(BaseModel):
    lines: list[MyAreaLine]


class AreaNumbersOut(BaseModel):
    area_id: str
    name: str
    machines: int
    stops: int
    downtime_seconds: int
    mttr_minutes: Optional[float] = None
    scrap: int


class LineAreaNumbersOut(BaseModel):
    line_id: UUID
    offered: bool
    days: int
    since: Optional[datetime] = None
    line: Optional[AreaNumbersOut] = None
    areas: list[AreaNumbersOut] = Field(default_factory=list, description="Flow order, 'not in an area' last")
    source: str = la.SOURCE
    line_source: Optional[downtime_api.SourceName] = Field(
        default=None, description="The record the line's downtime comes from; work_orders means the stop columns are empty")


def _choices(split: la.LineSplit) -> list[AreaChoice]:
    return [AreaChoice(id=a.id, name=a.name, machine_ids=list(a.machine_ids)) for a in split.areas]


def _mine(split: la.LineSplit, picked: Optional[str]) -> Optional[str]:
    """A picked area that is no longer approved is no pick at all."""
    return picked if la.area_scope(split, picked) is not None else None


@router.get("/lines/{line_id}/area-filter", response_model=AreaFilterOut)
def area_filter(line_id: UUID, principal=Depends(require("plant:read"))) -> AreaFilterOut:
    with tenant_db(principal) as s:
        split, saved = split_of(s, line_id)
        if split is None:
            return AreaFilterOut(line_id=line_id, offered=False)
        picked = repo.my_area(s, line_id)
    return AreaFilterOut(line_id=line_id, offered=True, total=split.total, areas=_choices(split),
                         not_in_area=list(split.unassigned), since=saved.approved_at, my_area=_mine(split, picked))


def my_line(s, line_id: UUID, name: str) -> Optional[MyAreaLine]:
    split, _ = split_of(s, line_id)
    if split is None:
        return None
    return MyAreaLine(line_id=line_id, line_name=name, total=split.total, areas=_choices(split),
                      my_area=_mine(split, repo.my_area(s, line_id)))


def mine_of_every_line(s) -> MyAreasOut:
    got = [my_line(s, ln.line_id, ln.name) for ln in repo.lines_with_areas(s)[:50]]
    return MyAreasOut(lines=[x for x in got if x])


def pick_my_area(s, line_id: UUID, area_id: Optional[str]) -> MyAreasOut:
    split, _ = split_of(s, line_id)                      # 404 for another company's line
    if area_id is not None and la.area_scope(split, area_id) is None:
        raise HTTPException(422, "that is not an approved area of this line")
    repo.set_my_area(s, line_id, area_id)
    return mine_of_every_line(s)


@router.get("/lines/{line_id}/area-numbers", response_model=LineAreaNumbersOut)
def area_numbers(line_id: UUID, days: int = Query(default=7, ge=1, le=366),
                 principal=Depends(require("plant:read"))) -> LineAreaNumbersOut:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    with tenant_db(principal) as s:
        split, saved = split_of(s, line_id)
        if split is None:
            return LineAreaNumbersOut(line_id=line_id, offered=False, days=days)
        totals = repo.machine_totals(s, line_id, start, end)
        down = downtime_api.of_line(s, line_id, start, end)
    if down.source != "none":
        # stops and time as the line's number counts them (brief 364); scrap stays from the production counts
        totals = {k: (0, 0, v[2]) for k, v in totals.items()}
        if down.source == "stop_log":
            seconds: dict[Optional[str], list[float]] = {}
            for x in down.records:
                seconds.setdefault(x.machine_id, []).append(downtime_rule.minutes_in(x, start, end) * 60)
            for machine_id, got_ in seconds.items():
                scrap = totals.get(machine_id, (0, 0, 0))[2]
                totals[machine_id] = (len(got_), round(sum(got_)), scrap)
    got = la.from_machine_totals(split, totals)
    return LineAreaNumbersOut(line_id=line_id, offered=True, days=days, since=saved.approved_at,
                              line_source=None if down.source == "none" else down.source,
                              line=AreaNumbersOut(**got.line.__dict__),
                              areas=[AreaNumbersOut(**a.__dict__) for a in got.areas])
