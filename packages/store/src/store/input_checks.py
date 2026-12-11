"""Input checks (brief 153): the history the fixed rules compare against, the rows of an import, and what a person
decided about a flagged row (keep / fix / exclude, migration 0069).

* History: the line's unplanned stops (downtime_event), the machines' rated cycle (fastest ideal cycle time in
  their production_run rows), a parameter's process samples. All bounded.
* Imports: any import that feeds the numbers. ``mes`` (brief 145's stop and count tables, and the MES import:
  mes_import -> downtime_event / production_run), ``work_orders`` (brief 118 / 145: work_order_import ->
  work_order) and ``process`` (process_import -> process_sample).
* Decisions: one per record. ``fix`` corrects our copy of the record (stop end, count, reading value, work-order
  downtime minutes) and keeps the old and new value; ``exclude`` leaves it out of the impact number.

Import rows are read in pages of PAGE_ROWS (keyset, so memory stays flat per query) up to MAX_IMPORT_ROWS, a
safety cap far above any importer's own row limit. Never silent (brief 161): the rows come back as ``RowsRead``,
which carries ``rows_checked``, ``rows_total`` and ``summary`` ("checked X of Y rows") when the cap is hit.

Tenant isolation is Postgres RLS. FK checks bypass RLS, so the line and the record are checked visible first.
Read-only toward the plant: nothing is written to a PLC, MES, historian or CMMS.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidCursor, StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

log = logging.getLogger("store.input_checks")

MAX_HISTORY = 20_000
MAX_IMPORT_ROWS = 250_000   # safety cap only; the MES importer takes at most 100,000 rows per file
PAGE_ROWS = 5_000           # rows per query when reading an import
_LAST = 2_147_483_647       # sorts rows without a source row last (integer max)
MAX_MACHINES = 2_000
RECORD_KINDS = ("stop", "count", "reading", "work_order")
IMPORT_KINDS = ("mes", "work_orders", "process")
DECISIONS = ("keep", "fix", "exclude")

RecordKind = Literal["stop", "count", "reading", "work_order"]
ImportKind = Literal["mes", "work_orders", "process"]


@dataclass(frozen=True)
class MachineInfo:
    id: UUID
    name: str
    line_id: UUID
    line: str


@dataclass(frozen=True)
class StopRow:
    id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    machine_ref: Optional[str]
    started_at: datetime
    ended_at: datetime
    source_row: Optional[int]
    planned: bool = False


@dataclass(frozen=True)
class CountRow:
    id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_row: Optional[int]


@dataclass(frozen=True)
class ReadingRow:
    parameter_id: UUID
    parameter: str
    unit: Optional[str]
    machine_id: UUID
    ts: datetime
    value: float
    source_row: Optional[int]

    @property
    def record_id(self) -> str:
        return reading_id(self.parameter_id, self.ts)


@dataclass(frozen=True)
class WorkOrderRow:
    id: UUID
    machine_id: Optional[UUID]
    opened_at: Optional[datetime]
    closed_at: Optional[datetime]
    downtime_minutes: Optional[int]
    external_id: Optional[str]
    source_row: Optional[int]


@dataclass(frozen=True)
class ImportInfo:
    kind: ImportKind
    id: UUID
    filename: str
    detail: str                  # downtime | production | work_orders | process
    created_at: datetime
    line_id: UUID
    rows: int


@dataclass(frozen=True)
class Decision:
    id: UUID
    line_id: Optional[UUID]
    record_kind: str
    record_id: str
    import_kind: Optional[str]
    import_id: Optional[UUID]
    rules: list[str]
    decision: str
    old_value: Optional[float]
    new_value: Optional[float]
    note: Optional[str]
    decided_by: Optional[UUID]
    decided_at: datetime


def reading_id(parameter_id: Any, ts: datetime) -> str:
    return f"{parameter_id}|{ts.isoformat()}"


# ---- line, machines, history -----------------------------------------------------------------------------

def line_name(s: TenantSession, line_id: UUID) -> str:
    r = one_or_none(s, "select name from line where id = :l", l=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    return r.name


def machines(s: TenantSession, ids: Sequence[UUID]) -> dict[UUID, MachineInfo]:
    """Machines by id with the line each belongs to (only RLS-visible ones)."""
    if not ids:
        return {}
    got = rows(s, "select m.id, m.name, m.line_id, l.name as line from machine m join line l on l.id = m.line_id "
                  "where m.id = any(:ids) limit :n", ids=list(ids)[:MAX_MACHINES], n=MAX_MACHINES)
    return {r.id: MachineInfo(r.id, r.name, r.line_id, r.line) for r in got}


def machines_named(s: TenantSession, names: Sequence[str]) -> dict[str, list[MachineInfo]]:
    """Folded machine name -> machines of the tenant with that name (to see a stop logged with another line's
    machine). Bounded."""
    keys = sorted({(n or "").strip().lower() for n in names if (n or "").strip()})[:MAX_MACHINES]
    if not keys:
        return {}
    got = rows(s, "select m.id, m.name, m.line_id, l.name as line from machine m join line l on l.id = m.line_id "
                  "where lower(btrim(m.name)) = any(:k) limit :n", k=keys, n=MAX_MACHINES)
    out: dict[str, list[MachineInfo]] = {}
    for r in got:
        out.setdefault(r.name.strip().lower(), []).append(MachineInfo(r.id, r.name, r.line_id, r.line))
    return out


def stop_history(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[StopRow]:
    """The line's unplanned stops starting in [start, end), newest first, bounded. Stops a person excluded after
    input checks are not history: a typo must not become the yardstick."""
    require_visible(s, "line", line_id)
    got = rows(s, "select e.id, e.line_id, e.machine_id, e.machine_ref, e.started_at, e.ended_at, e.source_row, "
                  "e.planned from downtime_event e where e.line_id = :l and not e.planned and e.started_at >= :a "
                  "and e.started_at < :b and not exists (select 1 from input_check_decision d where "
                  "d.record_kind = 'stop' and d.record_id = e.id::text and d.decision = 'exclude') "
                  "order by e.started_at desc, e.id limit :n", l=line_id, a=start, b=end, n=MAX_HISTORY)
    return [StopRow(r.id, r.line_id, r.machine_id, r.machine_ref, r.started_at, r.ended_at, r.source_row, r.planned)
            for r in got]


def rated_cycles(s: TenantSession, machine_ids: Sequence[UUID]) -> dict[UUID, float]:
    """Each machine's rated cycle: the fastest ideal cycle seconds on its production records."""
    if not machine_ids:
        return {}
    got = rows(s, "select machine_id, min(ideal_cycle_seconds) as c from production_run where machine_id = any(:m) "
                  "group by machine_id", m=list(machine_ids)[:MAX_MACHINES])
    return {r.machine_id: float(r.c) for r in got}


def parameters(s: TenantSession, ids: Sequence[UUID]) -> dict[UUID, Any]:
    if not ids:
        return {}
    got = rows(s, "select p.id, p.name, p.unit, p.machine_id, m.line_id from process_parameter p "
                  "join machine m on m.id = p.machine_id where p.id = any(:ids)", ids=list(ids)[:MAX_MACHINES])
    return {r.id: r for r in got}


def parameter_history(s: TenantSession, parameter_id: UUID, start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """(ts, value) of one parameter in [start, end], newest first, bounded."""
    got = rows(s, "select ts, value from process_sample where parameter_id = :p and ts >= :a and ts <= :b "
                  "order by ts desc limit :n", p=parameter_id, a=start, b=end, n=MAX_HISTORY)
    return [(r.ts, float(r.value)) for r in got]


# ---- imports ---------------------------------------------------------------------------------------------

def imports_for_line(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                     limit: Optional[int] = None) -> Page[ImportInfo]:
    """The imports that put rows on this line, newest first: stop / count tables and MES files, work orders,
    process data. Cursor-paged on (created_at, id)."""
    require_visible(s, "line", line_id)
    n = clamp_limit(limit)
    where, params = "", {"l": line_id, "n": n + 1}
    c = decode_cursor("input_check_imports", cursor)
    if c is not None:
        try:
            at, cid = datetime.fromisoformat(c[0]), UUID(c[1])
        except (IndexError, ValueError):
            raise StoreInvalidCursor("invalid pagination cursor", details={"list": "input_check_imports"}) from None
        where = "and (created_at, id) < (:at, :cid)"
        params.update(at=at, cid=cid)
    sql = (
        "select * from ("
        " select 'mes' as kind, i.id, i.filename, i.kind as detail, i.created_at,"
        "        (select count(*) from downtime_event e where e.import_id = i.id and e.line_id = :l)"
        "      + (select count(*) from production_run r where r.import_id = i.id and r.line_id = :l) as n"
        " from mes_import i"
        " union all"
        " select 'work_orders', i.id, i.filename, 'work_orders', i.created_at,"
        "        (select count(*) from work_order w join machine m on m.id = w.machine_id"
        "          where w.import_id = i.id and m.line_id = :l)"
        " from work_order_import i"
        " union all"
        " select 'process', i.id, i.filename, 'process', i.created_at, i.imported_samples"
        " from process_import i join machine m on m.id = i.machine_id where m.line_id = :l"
        f") x where n > 0 {where} order by created_at desc, id desc limit :n")
    got = rows(s, sql, **params)
    items = [ImportInfo(r.kind, r.id, r.filename, r.detail, r.created_at, line_id, int(r.n)) for r in got[:n]]
    nxt = encode_cursor("input_check_imports", [items[-1].created_at.isoformat(), items[-1].id]) \
        if len(got) > n and items else None
    return Page(items=items, next_cursor=nxt)


def import_info(s: TenantSession, kind: str, import_id: UUID) -> tuple[str, str, datetime]:
    """(filename, detail, created_at) of one import."""
    table = {"mes": "mes_import", "work_orders": "work_order_import", "process": "process_import"}.get(kind)
    if table is None:
        raise StoreInvalidInput(f"unknown import kind {kind!r}", details={"field": "kind"})
    detail = "i.kind" if kind == "mes" else f"'{kind}'"
    r = one_or_none(s, f"select i.filename, {detail} as detail, i.created_at from {table} i where i.id = :id",
                    id=import_id)
    if r is None:
        raise StoreNotFound(f"import {import_id} not found", details={"table": table, "id": str(import_id)})
    return r.filename, r.detail, r.created_at


class RowsRead(list):
    """The rows of one import, read in pages. ``rows_checked`` is how many came back, ``rows_total`` how many the
    import has; they differ only when the MAX_IMPORT_ROWS safety cap stopped the read (then say so: ``summary``)."""

    rows_total: int = 0

    @property
    def rows_checked(self) -> int:
        return len(self)

    @property
    def truncated(self) -> bool:
        return self.rows_total > len(self)

    @property
    def summary(self) -> str:
        return f"checked {self.rows_checked} of {self.rows_total} rows"


def _paged(s: TenantSession, *, select: str, frm: str, keys: tuple[str, str, str], count_from: str,
           import_id: UUID) -> RowsRead:
    """Every row of ``select ... frm`` (which filters on ``:i``) ordered by the three ``keys``, PAGE_ROWS at a time
    (keyset paging), up to MAX_IMPORT_ROWS. Counts the import's rows only when the cap is hit."""
    k = ", ".join(keys)
    out = RowsRead()
    after: Optional[tuple] = None
    while len(out) < MAX_IMPORT_ROWS:
        n = min(PAGE_ROWS, MAX_IMPORT_ROWS - len(out))
        where = "" if after is None else f" and ({k}) > (:k0, :k1, :k2)"
        params = {} if after is None else {"k0": after[0], "k1": after[1], "k2": after[2]}
        got = rows(s, f"select {select}, {keys[0]} as pk0, {keys[1]} as pk1, {keys[2]} as pk2 {frm}{where} "
                      f"order by {k} limit :n", i=import_id, n=n, **params)
        out.extend(got)
        if len(got) < n:
            break
        after = (got[-1].pk0, got[-1].pk1, got[-1].pk2)
    if len(out) >= MAX_IMPORT_ROWS:
        r = one_or_none(s, f"select count(*) as n {count_from}", i=import_id)
        out.rows_total = int(r.n) if r is not None else len(out)
        if out.truncated:
            log.warning("input_checks_capped", extra={"event": "input_checks_capped", "rows_checked": len(out),
                                                      "rows_total": out.rows_total})
    else:
        out.rows_total = len(out)
    return out


def _mapped(got: RowsRead, fn) -> RowsRead:
    out = RowsRead(fn(r) for r in got)
    out.rows_total = got.rows_total
    return out


def import_stops(s: TenantSession, import_id: UUID) -> RowsRead:
    got = _paged(s, select="id, line_id, machine_id, machine_ref, started_at, ended_at, source_row, planned",
                 frm="from downtime_event where import_id = :i",
                 keys=(f"coalesce(source_row, {_LAST})", "started_at", "id"),
                 count_from="from downtime_event where import_id = :i", import_id=import_id)
    return _mapped(got, lambda r: StopRow(r.id, r.line_id, r.machine_id, r.machine_ref, r.started_at, r.ended_at,
                                          r.source_row, r.planned))


def import_counts(s: TenantSession, import_id: UUID) -> RowsRead:
    got = _paged(s, select="id, line_id, machine_id, started_at, ended_at, good_count, scrap_count, "
                           "ideal_cycle_seconds, source_row",
                 frm="from production_run where import_id = :i",
                 keys=(f"coalesce(source_row, {_LAST})", "started_at", "id"),
                 count_from="from production_run where import_id = :i", import_id=import_id)
    return _mapped(got, lambda r: CountRow(r.id, r.line_id, r.machine_id, r.started_at, r.ended_at, r.good_count,
                                           r.scrap_count, float(r.ideal_cycle_seconds), r.source_row))


def import_work_orders(s: TenantSession, import_id: UUID) -> RowsRead:
    """(work order, line of its machine)."""
    got = _paged(s, select="w.id, w.machine_id, w.opened_at, w.closed_at, w.downtime_minutes, w.external_id, "
                           "w.source_row, m.line_id",
                 frm="from work_order w left join machine m on m.id = w.machine_id where w.import_id = :i",
                 keys=(f"coalesce(w.source_row, {_LAST})", "coalesce(w.opened_at, 'infinity'::timestamptz)", "w.id"),
                 count_from="from work_order where import_id = :i", import_id=import_id)
    return _mapped(got, lambda r: (WorkOrderRow(r.id, r.machine_id, r.opened_at, r.closed_at, r.downtime_minutes,
                                                r.external_id, r.source_row), r.line_id))


def import_readings(s: TenantSession, import_id: UUID) -> RowsRead:
    got = _paged(s, select="x.parameter_id, p.name, p.unit, p.machine_id, x.ts, x.value, x.source_row",
                 frm="from process_sample x join process_parameter p on p.id = x.parameter_id where x.import_id = :i",
                 keys=(f"coalesce(x.source_row, {_LAST})", "x.ts", "x.parameter_id"),
                 count_from="from process_sample where import_id = :i", import_id=import_id)
    return _mapped(got, lambda r: ReadingRow(r.parameter_id, r.name, r.unit, r.machine_id, r.ts, float(r.value),
                                             r.source_row))


# ---- decisions -------------------------------------------------------------------------------------------

_DEC_COLS = ("id, line_id, record_kind, record_id, import_kind, import_id, rules, decision, old_value, new_value, "
             "note, decided_by, decided_at")


def _dec(r: Any) -> Decision:
    return Decision(r.id, r.line_id, r.record_kind, r.record_id, r.import_kind, r.import_id, list(r.rules or []),
                    r.decision, r.old_value, r.new_value, r.note, r.decided_by, r.decided_at)


def decisions_for(s: TenantSession, record_kind: str, record_ids: Sequence[str]) -> dict[str, Decision]:
    if not record_ids:
        return {}
    got = rows(s, f"select {_DEC_COLS} from input_check_decision where record_kind = :k and record_id = any(:ids)",
               k=record_kind, ids=[str(x) for x in record_ids][:MAX_IMPORT_ROWS])
    return {r.record_id: _dec(r) for r in got}


def _record_line_and_value(s: TenantSession, kind: str, record_id: str) -> tuple[Optional[UUID], float]:
    """The record's line and its current value (stop minutes, count, reading, work-order downtime minutes)."""
    try:
        if kind == "reading":
            pid, ts = record_id.split("|", 1)
            r = one_or_none(s, "select m.line_id, x.value as v from process_sample x join process_parameter p "
                               "on p.id = x.parameter_id join machine m on m.id = p.machine_id "
                               "where x.parameter_id = :p and x.ts = :ts", p=UUID(pid), ts=datetime.fromisoformat(ts))
        elif kind == "stop":
            r = one_or_none(s, "select line_id, extract(epoch from ended_at - started_at) / 60.0 as v "
                               "from downtime_event where id = :id", id=UUID(record_id))
        elif kind == "count":
            r = one_or_none(s, "select line_id, good_count + scrap_count as v from production_run where id = :id",
                            id=UUID(record_id))
        elif kind == "work_order":
            r = one_or_none(s, "select m.line_id, w.downtime_minutes as v from work_order w left join machine m "
                               "on m.id = w.machine_id where w.id = :id", id=UUID(record_id))
        else:
            raise StoreInvalidInput(f"unknown record kind {kind!r}", details={"field": "record_kind"})
    except ValueError:
        raise StoreInvalidInput("bad record id", details={"field": "record_id"}) from None
    if r is None:
        raise StoreNotFound(f"{kind} {record_id} not found", details={"table": kind, "id": record_id})
    return r.line_id, (float(r.v) if r.v is not None else float("nan"))


def _apply_fix(s: TenantSession, kind: str, record_id: str, value: float) -> None:
    if kind == "stop":
        if value < 0:
            raise StoreInvalidInput("a stop lasts 0 minutes or more", details={"field": "value"})
        execute(s, "update downtime_event set ended_at = started_at + make_interval(secs => :m * 60) where id = :id",
                m=value, id=UUID(record_id))
    elif kind == "count":
        if value < 0 or value != int(value):
            raise StoreInvalidInput("a count is a whole number, 0 or more", details={"field": "value"})
        # the corrected total: scrap stays as it was, good takes the rest
        execute(s, "update production_run set good_count = greatest(cast(:v as integer) - scrap_count, 0) "
                   "where id = :id", v=int(value), id=UUID(record_id))
    elif kind == "reading":
        pid, ts = record_id.split("|", 1)
        execute(s, "update process_sample set value = :v where parameter_id = :p and ts = :ts", v=value,
                p=UUID(pid), ts=datetime.fromisoformat(ts))
    elif kind == "work_order":
        if value < 0 or value != int(value):
            raise StoreInvalidInput("downtime minutes are a whole number, 0 or more", details={"field": "value"})
        execute(s, "update work_order set downtime_minutes = :v where id = :id", v=int(value), id=UUID(record_id))


def decide(s: TenantSession, *, record_kind: str, record_id: str, decision: str, rules: Sequence[str] = (),
           value: Optional[float] = None, note: Optional[str] = None, import_kind: Optional[str] = None,
           import_id: Optional[UUID] = None) -> Decision:
    """Record (or change) what a person decided about one flagged record. ``fix`` corrects our copy."""
    if record_kind not in RECORD_KINDS:
        raise StoreInvalidInput(f"unknown record kind {record_kind!r}", details={"field": "record_kind"})
    if decision not in DECISIONS:
        raise StoreInvalidInput(f"decide keep, fix or exclude, not {decision!r}", details={"field": "decision"})
    if import_kind is not None and import_kind not in IMPORT_KINDS:
        raise StoreInvalidInput(f"unknown import kind {import_kind!r}", details={"field": "import_kind"})
    if (decision == "fix") != (value is not None):
        raise StoreInvalidInput("a fix needs the corrected value (and only a fix has one)", details={"field": "value"})
    if value is not None and not math.isfinite(value):
        raise StoreInvalidInput("the corrected value must be a number", details={"field": "value"})
    line_id, current = _record_line_and_value(s, record_kind, record_id)
    prev = decisions_for(s, record_kind, [record_id]).get(record_id)
    old = prev.old_value if prev is not None and prev.decision == "fix" else current
    if decision == "fix":
        _apply_fix(s, record_kind, record_id, float(value))  # type: ignore[arg-type]
    elif prev is not None and prev.decision == "fix" and prev.old_value is not None and math.isfinite(prev.old_value):
        _apply_fix(s, record_kind, record_id, prev.old_value)       # undo an earlier fix: back to the file's value
    r = one_or_none(
        s, "insert into input_check_decision (id, tenant_id, line_id, record_kind, record_id, import_kind, import_id, "
           "rules, decision, old_value, new_value, note, decided_by) values (:id, :t, :l, :k, :r, :ik, :ii, :rules, "
           ":d, :old, :new, :note, :u) on conflict (tenant_id, record_kind, record_id) do update set "
           "rules = excluded.rules, decision = excluded.decision, old_value = excluded.old_value, "
           "new_value = excluded.new_value, note = excluded.note, decided_by = excluded.decided_by, "
           "decided_at = now(), import_kind = coalesce(excluded.import_kind, input_check_decision.import_kind), "
           "import_id = coalesce(excluded.import_id, input_check_decision.import_id) returning id",
        id=uuid7(), t=s.tenant_id, l=line_id, k=record_kind, r=str(record_id), ik=import_kind, ii=import_id,
        rules=[str(x)[:40] for x in rules][:10], d=decision,
        old=old if decision == "fix" and math.isfinite(old) else None,
        new=float(value) if value is not None else None, note=(note or "").strip()[:500] or None, u=s.user_id)
    got = one_or_none(s, f"select {_DEC_COLS} from input_check_decision where id = :id", id=r.id)
    return _dec(got)


def excluded(s: TenantSession, line_id: UUID, record_kind: str = "stop") -> list[str]:
    """Record ids of the line a person excluded after input checks (the impact number leaves them out)."""
    require_visible(s, "line", line_id)
    got = rows(s, "select record_id from input_check_decision where line_id = :l and record_kind = :k "
                  "and decision = 'exclude' order by record_id limit :n", l=line_id, k=record_kind, n=MAX_HISTORY)
    return [r.record_id for r in got]


def excluded_stop_starts(s: TenantSession, line_id: UUID) -> list[tuple[UUID, datetime]]:
    """(downtime_event id, start) of the stops a person excluded on this line."""
    require_visible(s, "line", line_id)
    got = rows(s, "select e.id, e.started_at from input_check_decision d join downtime_event e "
                  "on e.id = cast(d.record_id as uuid) where d.line_id = :l and d.record_kind = 'stop' "
                  "and d.decision = 'exclude' order by e.started_at limit :n", l=line_id, n=MAX_HISTORY)
    return [(r.id, r.started_at) for r in got]


def history_window(at: datetime, days: int) -> tuple[datetime, datetime]:
    return at - timedelta(days=days), at + timedelta(seconds=1)


__all__ = ["CountRow", "DECISIONS", "Decision", "IMPORT_KINDS", "ImportInfo", "MachineInfo", "PAGE_ROWS",
           "RECORD_KINDS", "RowsRead",
           "ReadingRow", "StopRow", "WorkOrderRow", "decide", "decisions_for", "excluded", "excluded_stop_starts",
           "history_window", "import_counts", "import_info", "import_readings", "import_stops", "import_work_orders",
           "imports_for_line", "line_name", "machines", "machines_named", "parameter_history", "parameters",
           "rated_cycles", "reading_id", "stop_history"]
