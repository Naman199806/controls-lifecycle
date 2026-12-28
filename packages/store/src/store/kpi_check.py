"""Our live number next to the plant's (brief 369): the two sides read apart, and what a person added.

The live side is only rows a live connection wrote; the plant's side is only rows from a file they exported (or the
numbers a named person typed). No read here returns both, so one can never stand in for the other. Typed numbers,
limits, methods and notes are appended, never overwritten. ``rules.kpi_check`` compares; nothing is computed here.
Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple, Optional
from uuid import UUID

from ._sql import execute, require_visible, rows
from .session import TenantSession
from .walkdowns import uuid7

MAX_ROWS = 100_000          # production rows or stops read for one window
MAX_HISTORY = 20            # older limits / methods shown
MAX_NOTES = 2_000


class CountRead(NamedTuple):
    machine_id: Optional[str]
    machine_name: Optional[str]
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_file: Optional[str]
    source_row: Optional[int]
    plant_availability: Optional[float]
    plant_oee: Optional[float]


class StopRead(NamedTuple):
    machine_id: Optional[str]
    started_at: datetime
    ended_at: datetime
    planned: bool
    reason: Optional[str]
    source_file: Optional[str]


@dataclass(frozen=True)
class Typed:
    shift_start: datetime
    typed: dict[str, Any]
    typed_by: str
    created_at: datetime


@dataclass(frozen=True)
class Terms:
    kind: str
    body: dict[str, Any]
    agreed_by: str
    created_at: datetime


@dataclass(frozen=True)
class Note:
    id: UUID
    shift_start: datetime
    metric: str
    stance: str
    reason: str
    noted_by: str
    created_at: datetime


def _json(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else json.loads(v or "{}")


def _counts(s: TenantSession, line_id: UUID, start: datetime, end: datetime, side: str) -> list[CountRead]:
    require_visible(s, "line", line_id)
    return list(map(CountRead._make, rows(
        s, "select r.machine_id::text, m.name, r.started_at, r.ended_at, r.good_count, r.scrap_count, "
           "r.ideal_cycle_seconds::float8, i.filename, r.source_row, r.plant_availability, r.plant_oee "
           "from production_run r left join machine m on m.id = r.machine_id "
           "left join mes_import i on i.id = r.import_id "
           f"where r.line_id = :l and r.{side} is not null and r.started_at < :b and r.ended_at > :a "
           "order by r.started_at, r.id limit :n", l=line_id, a=start, b=end, n=MAX_ROWS)))


def live_counts(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[CountRead]:
    """Production rows a live connection wrote that overlap [start, end)."""
    return _counts(s, line_id, start, end, "connection_id")


def export_counts(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[CountRead]:
    """Production rows from the plant's own exports that overlap [start, end)."""
    return _counts(s, line_id, start, end, "import_id")


def _stops(s: TenantSession, line_id: UUID, start: datetime, end: datetime, where: str) -> list[StopRead]:
    require_visible(s, "line", line_id)
    return list(map(StopRead._make, rows(
        s, "select e.machine_id::text, e.started_at, e.ended_at, e.planned, "
           "coalesce(e.reason_text, e.reason_code), i.filename "
           "from downtime_event e left join mes_import i on i.id = e.import_id "
           f"where e.line_id = :l and e.ended_at > :a and e.started_at < :b and {where} "
           "order by e.started_at, e.id limit :n", l=line_id, a=start, b=end, n=MAX_ROWS)))


def live_stops(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[StopRead]:
    return _stops(s, line_id, start, end, "e.source <> 'file'")


def export_stops(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[StopRead]:
    return _stops(s, line_id, start, end, "e.source = 'file' and e.import_id is not null")


def add_typed(s: TenantSession, line_id: UUID, shift_start: datetime, typed: dict[str, Any], typed_by: str) -> None:
    require_visible(s, "line", line_id)
    execute(s, "insert into kpi_check_typed (id, tenant_id, line_id, shift_start, typed, typed_by, created_by) "
               "values (:id, :t, :l, :s, cast(:v as jsonb), :by, :u)",
            id=uuid7(), t=s.tenant_id, l=line_id, s=shift_start, v=json.dumps(typed), by=typed_by, u=s.user_id)


def typed_between(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[Typed]:
    """The newest typed numbers of each shift starting in [start, end)."""
    require_visible(s, "line", line_id)
    got = rows(s, "select distinct on (shift_start) shift_start, typed, typed_by, created_at from kpi_check_typed "
                  "where line_id = :l and shift_start >= :a and shift_start < :b order by shift_start, id desc",
               l=line_id, a=start, b=end)
    return [Typed(r.shift_start, _json(r.typed), r.typed_by, r.created_at) for r in got]


def add_terms(s: TenantSession, line_id: UUID, kind: str, body: dict[str, Any], agreed_by: str,
              pilot_id: Optional[UUID] = None) -> None:
    require_visible(s, "line", line_id)
    execute(s, "insert into kpi_check_terms (id, tenant_id, line_id, pilot_id, kind, body, agreed_by, created_by) "
               "values (:id, :t, :l, :p, :k, cast(:b as jsonb), :by, :u)",
            id=uuid7(), t=s.tenant_id, l=line_id, p=pilot_id, k=kind, b=json.dumps(body), by=agreed_by, u=s.user_id)


def terms(s: TenantSession, line_id: UUID, kind: str) -> list[Terms]:
    """Newest first: the first one applies, the rest are what it replaced."""
    require_visible(s, "line", line_id)
    got = rows(s, "select kind, body, agreed_by, created_at from kpi_check_terms where line_id = :l and kind = :k "
                  "order by id desc limit :n", l=line_id, k=kind, n=MAX_HISTORY)
    return [Terms(r.kind, _json(r.body), r.agreed_by, r.created_at) for r in got]


def add_note(s: TenantSession, line_id: UUID, *, shift_start: datetime, metric: str, stance: str, reason: str,
             noted_by: str) -> None:
    require_visible(s, "line", line_id)
    execute(s, "insert into kpi_check_note (id, tenant_id, line_id, shift_start, metric, stance, reason, noted_by, "
               "created_by) values (:id, :t, :l, :s, :m, :st, :r, :by, :u)",
            id=uuid7(), t=s.tenant_id, l=line_id, s=shift_start, m=metric, st=stance, r=reason, by=noted_by,
            u=s.user_id)


def notes_between(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[Note]:
    require_visible(s, "line", line_id)
    got = rows(s, "select id, shift_start, metric, stance, reason, noted_by, created_at from kpi_check_note "
                  "where line_id = :l and shift_start >= :a and shift_start < :b order by id limit :n",
               l=line_id, a=start, b=end, n=MAX_NOTES)
    return [Note(r.id, r.shift_start, r.metric, r.stance, r.reason, r.noted_by, r.created_at) for r in got]


__all__ = ["CountRead", "MAX_HISTORY", "Note", "StopRead", "Terms", "Typed", "add_note", "add_terms", "add_typed",
           "export_counts", "export_stops", "live_counts", "live_stops", "notes_between", "terms", "typed_between"]
