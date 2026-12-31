"""MES import repository: downtime events and production counts, read-only copies of MES exports.

Rows are matched to the tenant's machines (name or external id) and lines (name) with the
deterministic `parser.mes.MesMatcher`. Each row keeps its provenance (import -> file name; row in
that file). A re-import of the same export updates rows by their natural key (refs + start) instead
of duplicating them. Each stop keeps its class: `planned`, and `oee_loss` (brief 163: whether OEE counts it as
lost time; "Planned - Included in OEE" is both). KPIs themselves are computed by `rules.kpi` from what this module reads.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NamedTuple, Optional
from uuid import UUID

from parser.mes import LineRef, MachineRef, MesMatch, MesMatcher, MesResult, import_mes

from . import known_names, parts_not_read
from ._sql import execute, one_or_none, require_visible, rows
from .connections import line_gaps, unread_machines, unread_now     # noqa: F401  the KPI routes read gaps with the rest (336, 345)
from .errors import StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_CANDIDATES = 20_000      # machines / lines loaded for matching in one import
MAX_REJECTED_STORED = 500    # rejected rows kept on the import record
MAX_UNMATCHED_STORED = 200   # unmatched references kept on the import record
MAX_WARNINGS_STORED = 500    # row warnings kept on the import record (brief 161)
MAX_READ = 50_000            # rows read for one KPI window


@dataclass(frozen=True)
class MesImport:
    id: UUID
    filename: str
    kind: str
    file_type: str
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    rejected: list[dict[str, Any]] = field(default_factory=list)
    unmatched: list[dict[str, Any]] = field(default_factory=list)
    column_map: dict[str, str] = field(default_factory=dict)
    created_at: datetime | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)     # [{row, message}] (brief 161)
    waiting_rows: int = 0         # rows whose machine name is still a question for a person (brief 358)


@dataclass(frozen=True)
class StoredRun:
    id: UUID
    line_id: UUID | None
    machine_id: UUID | None
    line_ref: str | None
    machine_ref: str | None
    shift: str | None
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_file: str | None
    source_row: int | None
    # What the plant's own system reported for the period (brief 161, migration 0072); None when not imported.
    plant_availability: float | None = None
    plant_performance: float | None = None
    plant_quality: float | None = None
    plant_oee: float | None = None
    ideal_cycle_basis: str | None = None


@dataclass(frozen=True)
class StoredEvent:
    id: UUID
    line_id: UUID | None
    machine_id: UUID | None
    machine_name: str | None
    line_ref: str | None
    machine_ref: str | None
    started_at: datetime
    ended_at: datetime
    reason_code: str | None
    reason_text: str | None
    planned: bool
    source_file: str | None
    source_row: int | None
    match_method: str | None
    # Does OEE count the stop as lost time (brief 163, migration 0073)? None -> not planned.
    oee_loss: bool | None = None

    def __post_init__(self) -> None:
        if self.oee_loss is None:
            object.__setattr__(self, "oee_loss", not self.planned)


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _map_import(r) -> MesImport:
    return MesImport(id=r.id, filename=r.filename, kind=r.kind, file_type=r.file_type, total_rows=r.total_rows,
                     imported_rows=r.imported_rows, rejected_rows=r.rejected_rows, matched_rows=r.matched_rows,
                     rejected=_json(r.rejected, []), unmatched=_json(r.unmatched, []),
                     column_map=_json(r.column_map, {}), created_at=r.created_at,
                     warnings=_json(getattr(r, "warnings", None), []), waiting_rows=r.waiting_rows)


# ---- import -------------------------------------------------------------------------------

def match_candidates(s: TenantSession) -> tuple[list[MachineRef], list[LineRef]]:
    """Every machine and line of the tenant (RLS), bounded, for the matcher."""
    ms = rows(s, "select id, name, external_id, line_id from machine order by id limit :n", n=MAX_CANDIDATES)
    ls = rows(s, "select id, name from line order by id limit :n", n=MAX_CANDIDATES)
    return ([MachineRef(id=str(r.id), name=r.name, external_id=r.external_id, line_id=str(r.line_id)) for r in ms],
            [LineRef(id=str(r.id), name=r.name) for r in ls])


_UPSERT_EVENT = """
insert into downtime_event (id, tenant_id, import_id, line_id, machine_id, line_ref, machine_ref, natural_key,
                            started_at, ended_at, reason_code, reason_text, planned, source_row, match_method,
                            match_reason)
values (:id, :t, :imp, :l, :m, :lref, :mref, :key, :start, :end, :code, :text, :planned, :row, :method, :reason)
on conflict (tenant_id, natural_key) do update set
  import_id = excluded.import_id, line_id = excluded.line_id, machine_id = excluded.machine_id,
  ended_at = excluded.ended_at, reason_code = excluded.reason_code, reason_text = excluded.reason_text,
  planned = excluded.planned, oee_loss = excluded.oee_loss, source_row = excluded.source_row,
  match_method = excluded.match_method, match_reason = excluded.match_reason
"""
# Brief 163 (0073): the same, with the stop class given. Without it (brief 145's table import still uses
# _UPSERT_EVENT) the insert trigger sets oee_loss = not planned, and excluded.oee_loss carries that on update.
_UPSERT_EVENT_CLASS = """
insert into downtime_event (id, tenant_id, import_id, line_id, machine_id, line_ref, machine_ref, natural_key,
                            started_at, ended_at, reason_code, reason_text, planned, oee_loss, source_row,
                            match_method, match_reason)
values (:id, :t, :imp, :l, :m, :lref, :mref, :key, :start, :end, :code, :text, :planned, :oee_loss, :row, :method,
        :reason)
on conflict (tenant_id, natural_key) do update set
  import_id = excluded.import_id, line_id = excluded.line_id, machine_id = excluded.machine_id,
  ended_at = excluded.ended_at, reason_code = excluded.reason_code, reason_text = excluded.reason_text,
  planned = excluded.planned, oee_loss = excluded.oee_loss, source_row = excluded.source_row,
  match_method = excluded.match_method, match_reason = excluded.match_reason
"""

_UPSERT_RUN = """
insert into production_run (id, tenant_id, import_id, line_id, machine_id, line_ref, machine_ref, natural_key,
                            shift, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds, source_row,
                            match_method, match_reason)
values (:id, :t, :imp, :l, :m, :lref, :mref, :key, :shift, :start, :end, :good, :scrap, :ideal, :row, :method,
        :reason)
on conflict (tenant_id, natural_key) do update set
  import_id = excluded.import_id, line_id = excluded.line_id, machine_id = excluded.machine_id,
  shift = excluded.shift, ended_at = excluded.ended_at, good_count = excluded.good_count,
  scrap_count = excluded.scrap_count, ideal_cycle_seconds = excluded.ideal_cycle_seconds,
  source_row = excluded.source_row, match_method = excluded.match_method, match_reason = excluded.match_reason
"""
# Brief 161 (0072): the same, plus what the plant reported. Brief 145's table import still uses _UPSERT_RUN.
_UPSERT_RUN_PLANT = """
insert into production_run (id, tenant_id, import_id, line_id, machine_id, line_ref, machine_ref, natural_key,
                            shift, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds, source_row,
                            match_method, match_reason, plant_availability, plant_performance, plant_quality,
                            plant_oee, ideal_cycle_basis)
values (:id, :t, :imp, :l, :m, :lref, :mref, :key, :shift, :start, :end, :good, :scrap, :ideal, :row, :method,
        :reason, :pa, :pp, :pq, :po, :basis)
on conflict (tenant_id, natural_key) do update set
  import_id = excluded.import_id, line_id = excluded.line_id, machine_id = excluded.machine_id,
  shift = excluded.shift, ended_at = excluded.ended_at, good_count = excluded.good_count,
  scrap_count = excluded.scrap_count, ideal_cycle_seconds = excluded.ideal_cycle_seconds,
  source_row = excluded.source_row, match_method = excluded.match_method, match_reason = excluded.match_reason,
  plant_availability = excluded.plant_availability, plant_performance = excluded.plant_performance,
  plant_quality = excluded.plant_quality, plant_oee = excluded.plant_oee,
  ideal_cycle_basis = excluded.ideal_cycle_basis
"""


def save_import(s: TenantSession, filename: str, result: MesResult) -> MesImport:
    """Match a parsed export against the tenant's machines and lines and store it with provenance.
    Unmatched rows are stored too (no line or machine) and listed on the import for review."""
    machines, lines = match_candidates(s)
    matcher = MesMatcher(machines, lines)
    imp_id = uuid7()
    rejected = [{"row": r.row_number, "reason": r.reason} for r in result.rejected[:MAX_REJECTED_STORED]]
    warnings = [{"row": w.row_number, "message": w.message}
                for w in getattr(result, "warnings", [])[:MAX_WARNINGS_STORED]]
    execute(s, "insert into mes_import (id, tenant_id, filename, kind, file_type, column_map, total_rows, "
               "imported_rows, rejected_rows, rejected, warnings, imported_by) values (:id, :t, :f, :k, :ft, "
               "cast(:cm as jsonb), :tot, :imp, :rej, cast(:rejected as jsonb), cast(:warnings as jsonb), :u)",
            id=imp_id, t=s.tenant_id, f=filename[:255], k=result.kind, ft=result.file_type,
            cm=json.dumps(result.column_map), tot=result.total_rows, imp=result.valid_rows,
            rej=len(result.rejected), rejected=json.dumps(rejected), warnings=json.dumps(warnings), u=s.user_id)
    matched = waiting = 0
    unmatched: list[dict[str, Any]] = []
    with_machines = {mc.line_id for mc in machines}
    items = result.events if result.kind == "downtime" else result.runs
    known = known_names.aliases(s)
    line_names = {ln.id: ln.name for ln in lines}
    line_of = {mc.id: mc.line_id for mc in machines}
    by_line: dict[str, MesMatcher] = {}         # one line's machines, for a name several lines share
    for item in items:
        lid = known.line(item.line_ref) or (matcher.match(None, item.line_ref).line_id if item.line_ref else None)
        mid = known.machine(item.machine_ref, lid)
        if mid is not None:
            m = MesMatch(mid, line_of[mid], "alias",
                         f"a person confirmed what {item.machine_ref!r} is called here")
        else:
            m = matcher.match(item.machine_ref, line_names.get(lid or "", item.line_ref))
        if m.machine_id is None and item.machine_ref and lid is not None:        # brief 358: the row names its line
            if lid not in by_line:
                by_line[lid] = MesMatcher([mc for mc in machines if mc.line_id == lid], lines)
            own = by_line[lid].match(item.machine_ref, None)
            m = own if own.machine_id is not None else m
        # a row that names a machine is matched by that machine only: its line alone is not the answer
        hit = m.machine_id is not None or (m.matched and not item.machine_ref)
        asks = known_names.waits(item.machine_ref, m.machine_id, m.line_id, known.not_machines, with_machines)
        matched += hit
        waiting += asks
        if not hit and len(unmatched) < MAX_UNMATCHED_STORED:
            unmatched.append({"row": item.source_row, "machine_ref": item.machine_ref,
                              "line_ref": item.line_ref, "reason": m.reason, "waiting": asks})
        common = dict(id=uuid7(), t=s.tenant_id, imp=imp_id, l=m.line_id, m=m.machine_id, lref=item.line_ref,
                      mref=item.machine_ref, start=item.start, end=item.end, row=item.source_row,
                      method=m.method, reason=m.reason)
        if result.kind == "downtime":
            key = f"{item.machine_ref or ''}|{item.line_ref or ''}|{item.start.isoformat()}"
            oee_loss = getattr(item, "oee_loss", None)
            execute(s, _UPSERT_EVENT_CLASS, key=key, code=item.reason_code, text=item.reason_text,
                    planned=item.planned, oee_loss=(not item.planned) if oee_loss is None else oee_loss, **common)
        else:
            key = f"{item.line_ref or ''}|{item.machine_ref or ''}|{item.start.isoformat()}"
            execute(s, _UPSERT_RUN_PLANT, key=key, shift=item.shift, good=item.good, scrap=item.scrap,
                    ideal=item.ideal_cycle_seconds, pa=getattr(item, "plant_availability", None),
                    pp=getattr(item, "plant_performance", None), pq=getattr(item, "plant_quality", None),
                    po=getattr(item, "plant_oee", None), basis=getattr(item, "ideal_cycle_basis", None), **common)
    execute(s, "update mes_import set matched_rows = :n, waiting_rows = :w, unmatched = cast(:u as jsonb) "
               "where id = :id", n=matched, w=waiting, u=json.dumps(unmatched), id=imp_id)
    return get_import(s, imp_id)


def import_file(s: TenantSession, data: bytes, filename: str, *, kind: Optional[str] = None,
                column_map: Optional[dict[str, str]] = None, day_first: Optional[bool] = None) -> MesImport:
    """Parse + match + store. Parse errors (MesParseError) propagate before anything is written."""
    result = import_mes(data, kind=kind, column_map=column_map, day_first=day_first)
    return save_import(s, filename, result)


def get_import(s: TenantSession, import_id: UUID) -> MesImport:
    r = one_or_none(s, "select id, filename, kind, file_type, column_map, total_rows, imported_rows, "
                       "rejected_rows, matched_rows, waiting_rows, rejected, unmatched, warnings, created_at from mes_import "
                       "where id = :id", id=import_id)
    if r is None:
        raise StoreNotFound(f"MES import {import_id} not found", details={"table": "mes_import", "id": str(import_id)})
    return _map_import(r)


# ---- read ---------------------------------------------------------------------------------

_RUN_COLS = ("r.id, r.line_id, r.machine_id, r.line_ref, r.machine_ref, r.shift, r.started_at, r.ended_at, "
             "r.good_count, r.scrap_count, r.ideal_cycle_seconds, i.filename as source_file, r.source_row, "
             "r.plant_availability, r.plant_performance, r.plant_quality, r.plant_oee, r.ideal_cycle_basis")
_RUN_FROM = "from production_counted r left join mes_import i on i.id = r.import_id"
_EV_COLS = ("e.id, e.line_id, e.machine_id, m.name as machine_name, e.line_ref, e.machine_ref, e.started_at, "
            "e.ended_at, e.reason_code, e.reason_text, e.planned, i.filename as source_file, e.source_row, "
            "e.match_method, e.oee_loss")
_EV_FROM = ("from downtime_counted e left join mes_import i on i.id = e.import_id "
            "left join machine m on m.id = e.machine_id")


def _run(r) -> StoredRun:
    return StoredRun(id=r.id, line_id=r.line_id, machine_id=r.machine_id, line_ref=r.line_ref,
                     machine_ref=r.machine_ref, shift=r.shift, started_at=r.started_at, ended_at=r.ended_at,
                     good=r.good_count, scrap=r.scrap_count, ideal_cycle_seconds=float(r.ideal_cycle_seconds),
                     source_file=r.source_file, source_row=r.source_row,
                     plant_availability=r.plant_availability, plant_performance=r.plant_performance,
                     plant_quality=r.plant_quality, plant_oee=r.plant_oee, ideal_cycle_basis=r.ideal_cycle_basis)


def _event(r) -> StoredEvent:
    return StoredEvent(id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine_name=r.machine_name,
                       line_ref=r.line_ref, machine_ref=r.machine_ref, started_at=r.started_at, ended_at=r.ended_at,
                       reason_code=r.reason_code, reason_text=r.reason_text, planned=r.planned,
                       source_file=r.source_file, source_row=r.source_row, match_method=r.match_method,
                       oee_loss=getattr(r, "oee_loss", None))


def runs_for_line(s: TenantSession, line_id: UUID, start: datetime, end: datetime, *,
                  export_only: bool = False) -> list[StoredRun]:
    """Production rows of a line (line-level and per machine) starting in [start, end), oldest first. What counts
    (brief 373); ``export_only`` is every row of the plant's exports as stored, for the export check."""
    require_visible(s, "line", line_id)
    frm = _RUN_FROM.replace("production_counted", "production_run") if export_only else _RUN_FROM
    only = "and r.connection_id is null " if export_only else ""
    got = rows(s, f"select {_RUN_COLS} {frm} where r.line_id = :l {only}and r.started_at >= :a "
                  "and r.started_at < :b order by r.started_at, r.id limit :n",
               l=line_id, a=start, b=end, n=MAX_READ)
    return [_run(r) for r in got]


class PeriodRow(NamedTuple):
    """What the KPI rules read of a production row. A named tuple: a few weeks of a line are thousands of these."""
    line_id: str | None
    machine_id: str | None
    shift: str | None
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_file: str | None
    source_row: int | None


class RunStart(NamedTuple):
    """The first production row of one UTC day and shift label, and how many rows that day and label have."""
    id: UUID
    started_at: datetime
    shift: str | None
    runs: int


def period_rows(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[PeriodRow]:
    """The same rows as ``runs_for_line``, with only what the KPI rules read (brief 327): a line writes a row per
    machine per hour. Attribute names are ``StoredRun``'s; the two ids come as text, which is what the rules take."""
    require_visible(s, "line", line_id)
    return list(map(PeriodRow._make, rows(
        s, "select r.line_id::text, r.machine_id::text, r.shift, r.started_at, r.ended_at, r.good_count, "
           f"r.scrap_count, r.ideal_cycle_seconds::float8, i.filename, r.source_row {_RUN_FROM} "
           "where r.line_id = :l and r.started_at >= :a and r.started_at < :b order by r.started_at, r.id limit :n",
        l=line_id, a=start, b=end, n=MAX_READ)))


def run_starts(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[RunStart]:
    """The same rows as ``runs_for_line``, one per UTC day and shift label: all that what-changed reads (whether a
    label ran in a window of whole UTC days, and its first row there). Oldest first."""
    require_visible(s, "line", line_id)
    day = "(started_at at time zone 'UTC')::date"
    return list(map(RunStart._make, rows(
        s, f"select id, started_at, shift, runs from (select distinct on ({day}, shift) id, started_at, shift, "
           f"count(*) over (partition by {day}, shift) as runs from (select id, started_at, shift from production_counted "
           "where line_id = :l and started_at >= :a and started_at < :b order by started_at, id limit :n) r "
           f"order by {day}, shift, started_at, id) first order by started_at, id",
        l=line_id, a=start, b=end, n=MAX_READ)))


def unread_rows(s: TenantSession, line_id: UUID, start: datetime, end: datetime,
                machine_id: Optional[UUID] = None) -> list:
    """Parts made while not read that touch [start, end) (brief 383): store.parts_not_read."""
    return parts_not_read.for_line(s, line_id, start, end, machine_id)


def events_for_line(s: TenantSession, line_id: UUID, start: datetime, end: datetime, *,
                    export_only: bool = False) -> list[StoredEvent]:
    """Stops of a line or its machines overlapping [start, end), oldest first. ``export_only`` as for the runs."""
    require_visible(s, "line", line_id)
    frm = _EV_FROM.replace("downtime_counted", "downtime_event") if export_only else _EV_FROM
    only = "and e.source = 'file' " if export_only else ""
    got = rows(s, f"select {_EV_COLS} {frm} where e.line_id = :l {only}and e.ended_at > :a and e.started_at < :b "
                  "order by e.started_at, e.id limit :n", l=line_id, a=start, b=end, n=MAX_READ)
    return [_event(r) for r in got]


def runs_between(s: TenantSession, start: datetime, end: datetime) -> list[StoredRun]:
    """Every matched production row of the tenant starting in [start, end) (bounded)."""
    got = rows(s, f"select {_RUN_COLS} {_RUN_FROM} where r.line_id is not null and r.started_at >= :a "
                  "and r.started_at < :b order by r.started_at, r.id limit :n", a=start, b=end, n=MAX_READ)
    return [_run(r) for r in got]


def events_between(s: TenantSession, start: datetime, end: datetime) -> list[StoredEvent]:
    """Every matched stop of the tenant overlapping [start, end) (bounded)."""
    got = rows(s, f"select {_EV_COLS} {_EV_FROM} where e.line_id is not null and e.ended_at > :a "
                  "and e.started_at < :b order by e.started_at, e.id limit :n", a=start, b=end, n=MAX_READ)
    return [_event(r) for r in got]


class LineId(NamedTuple):
    id: UUID


def all_lines(s: TenantSession, limit: int = 500) -> list[LineId]:
    """Every line of the tenant (RLS), bounded."""
    return [LineId(r.id) for r in rows(s, "select id from line order by id limit :n", n=limit)]


def line_names(s: TenantSession, ids: Sequence[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    return {r.id: r.name for r in rows(s, "select id, name from line where id = any(:ids)", ids=list(ids))}


def machine_names(s: TenantSession, ids: Sequence[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    return {r.id: r.name for r in rows(s, "select id, name from machine where id = any(:ids)", ids=list(ids))}


__all__ = [
    "LineId", "all_lines", "MAX_READ", "MesImport", "StoredEvent", "StoredRun", "events_between", "events_for_line", "get_import",
    "import_file", "line_names", "machine_names", "match_candidates", "period_rows", "run_starts", "runs_between", "runs_for_line",
    "save_import",
]
