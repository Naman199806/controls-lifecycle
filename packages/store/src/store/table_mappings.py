"""Saved table mappings and imports from any table (brief 145).

* ``table_mapping``: per line and source name, the mapping a person confirmed (header -> field) with the
  table's signature. ``for_source`` finds it; the API compares signatures: same headers import with no
  questions, a changed header asks again.
* ``save_stops`` / ``save_counts``: the rows go to the existing records through ``store.kpis`` (mes_import +
  downtime_event / production_run, upserted by natural key so next week's export updates instead of
  duplicating). A stop whose log says what fixed it also becomes a resolved incident linked to its
  downtime_event, so "seen before" finds it (one incident per downtime_event, never twice).
* ``save_work_orders``: through ``store.work_orders`` (work_order_import + work_order, upserted by number).

Tenant isolation is Postgres RLS (migration 0066). FK checks bypass RLS, so the line is checked visible first.
Read-only toward the plant: nothing is written to a PLC, MES, CMMS or the plant's database.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from parser import WorkOrder
from parser.mes import DowntimeEvent, ProductionRun

from . import kpis
from . import work_orders as wo_store
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

TARGETS = ("stops", "work_orders", "production")
MAX_HEADERS = 200
MAX_MACHINES = 2_000
MAX_SOURCE = 120
_SIG = re.compile(r"^[0-9a-f]{32}$")


def source_key(name: str) -> str:
    """"Line 3 stops.xlsx" and "LINE_3 STOPS" are one source: letters and digits, lower case."""
    import unicodedata

    t = unicodedata.normalize("NFKD", str(name or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]", "", t)[:MAX_SOURCE]


@dataclass(frozen=True)
class SavedMapping:
    id: UUID
    line_id: UUID
    source_name: str
    target: str
    signature: str
    headers: list[str]
    mapping: dict[str, str]
    options: dict[str, Any]
    confirmed_by: Optional[UUID]
    confirmed_at: datetime
    use_count: int = 0
    last_used_at: Optional[datetime] = None
    last_summary: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class LineContext:
    line_id: UUID
    line: str
    plant: Optional[str]
    machines: list[tuple[str, str]] = field(default_factory=list)    # (id, name)
    default_locale: str = "en"


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _map(r: Any) -> SavedMapping:
    return SavedMapping(id=r.id, line_id=r.line_id, source_name=r.source_name, target=r.target, signature=r.signature,
                        headers=list(r.headers), mapping=_json(r.mapping, {}), options=_json(r.options, {}),
                        confirmed_by=r.confirmed_by, confirmed_at=r.confirmed_at, use_count=r.use_count,
                        last_used_at=r.last_used_at, last_summary=_json(r.last_summary, None))


_COLS = ("id, line_id, source_name, target, signature, headers, mapping, options, confirmed_by, confirmed_at, "
         "use_count, last_used_at, last_summary")


def line_context(s: TenantSession, line_id: UUID) -> LineContext:
    """The line's name, plant, machines (bounded) and the tenant's default language."""
    r = one_or_none(s, "select l.id, l.name, p.name as plant from line l left join plant p on p.id = l.plant_id "
                       "where l.id = :l", l=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    ms = rows(s, "select id, name from machine where line_id = :l order by name, id limit :n", l=line_id,
              n=MAX_MACHINES)
    loc = one_or_none(s, "select default_locale from tenant where id = :t", t=s.tenant_id)
    return LineContext(r.id, r.name, r.plant, [(str(m.id), m.name) for m in ms],
                       getattr(loc, "default_locale", None) or "en")


def for_source(s: TenantSession, line_id: UUID, source_name: str) -> Optional[SavedMapping]:
    key = source_key(source_name)
    if not key:
        return None
    r = one_or_none(s, f"select {_COLS} from table_mapping where line_id = :l and source_key = :k",
                    l=line_id, k=key)
    return _map(r) if r else None


def get(s: TenantSession, mapping_id: UUID) -> SavedMapping:
    r = one_or_none(s, f"select {_COLS} from table_mapping where id = :id", id=mapping_id)
    if r is None:
        raise StoreNotFound(f"table mapping {mapping_id} not found",
                            details={"table": "table_mapping", "id": str(mapping_id)})
    return _map(r)


def list_for_line(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[SavedMapping]:
    require_visible(s, "line", line_id)
    return paged_by_id(s, "table_mapping", f"select {_COLS} from table_mapping", ["line_id = :l"], {"l": line_id},
                       cursor, limit, _map)


def save(s: TenantSession, line_id: UUID, *, source_name: str, target: str, signature: str,
         headers: Sequence[str], mapping: Mapping[str, str], options: Mapping[str, Any] | None = None) -> SavedMapping:
    """Insert or replace the source's mapping (a person confirmed it now)."""
    require_visible(s, "line", line_id)
    name = (source_name or "").strip()[:MAX_SOURCE]
    key = source_key(name)
    if not key:
        raise StoreInvalidInput("name the source (letters or digits)", details={"field": "source_name"})
    if target not in TARGETS:
        raise StoreInvalidInput(f"unknown target {target!r}", details={"field": "target"})
    if not _SIG.match(signature or ""):
        raise StoreInvalidInput("bad signature", details={"field": "signature"})
    hs = [str(h)[:200] for h in headers][:MAX_HEADERS]
    if not hs or set(mapping) - set(hs):
        raise StoreInvalidInput("the mapping must name the table's headers", details={"field": "mapping"})
    r = one_or_none(
        s, "insert into table_mapping (id, tenant_id, line_id, source_name, source_key, target, signature, headers, "
           "mapping, options, confirmed_by) values (:id, :t, :l, :n, :k, :tg, :sig, :h, cast(:m as jsonb), "
           "cast(:o as jsonb), :u) on conflict (tenant_id, line_id, source_key) do update set "
           "source_name = excluded.source_name, target = excluded.target, signature = excluded.signature, "
           "headers = excluded.headers, mapping = excluded.mapping, options = excluded.options, "
           "confirmed_by = excluded.confirmed_by, confirmed_at = now(), updated_at = now() returning id",
        id=uuid7(), t=s.tenant_id, l=line_id, n=name, k=key, tg=target, sig=signature, h=hs,
        m=json.dumps(dict(mapping)), o=json.dumps(dict(options or {}), default=str), u=s.user_id)
    return get(s, r.id)


def mark_used(s: TenantSession, mapping_id: UUID, summary: Mapping[str, Any]) -> None:
    execute(s, "update table_mapping set use_count = use_count + 1, last_used_at = now(), "
               "last_summary = cast(:sm as jsonb) where id = :id", id=mapping_id, sm=json.dumps(dict(summary), default=str))


def delete(s: TenantSession, mapping_id: UUID) -> None:
    get(s, mapping_id)
    execute(s, "delete from table_mapping where id = :id", id=mapping_id)


# ---- imports -------------------------------------------------------------------------------------------
#
# Machines are resolved inside the line by the caller (rules.table_mapping.match_machines: a person's alias or
# a high-score name match) and passed as ``machine_ids`` (raw name -> machine id). The tenant-wide matchers of
# store.kpis / store.work_orders are not used: "Filler 1" exists on many lines. A row whose machine is not
# resolved is kept on the line (machine_id null) and listed for review.

@dataclass(frozen=True)
class StopIncident:
    """A stop whose log says what fixed it: becomes a resolved incident (what fixed it last time)."""
    event: DowntimeEvent
    title: str
    fix_text: str


@dataclass(frozen=True)
class ImportResult:
    import_id: UUID
    kind: str                    # downtime | production | work_orders
    imported: int
    matched: int
    incidents_created: int = 0


def _machine_ids(s: TenantSession, line_id: UUID, machine_ids: Mapping[str, str]) -> dict[str, UUID]:
    """Only machines of this line (RLS-visible) are accepted."""
    if not machine_ids:
        return {}
    ok = {str(r.id) for r in rows(s, "select id from machine where line_id = :l limit :n", l=line_id, n=MAX_MACHINES)}
    return {raw: UUID(mid) for raw, mid in machine_ids.items() if str(mid) in ok}


def _mes_import(s: TenantSession, *, filename: str, kind: str, file_type: str, column_map: Mapping[str, str],
                total: int, imported: int, skipped: Sequence[tuple[int, str]]) -> UUID:
    imp_id = uuid7()
    rej = [{"row": r, "reason": why[:300]} for r, why in skipped[:kpis.MAX_REJECTED_STORED]]
    execute(s, "insert into mes_import (id, tenant_id, filename, kind, file_type, column_map, total_rows, "
               "imported_rows, rejected_rows, rejected, imported_by) values (:id, :t, :f, :k, :ft, cast(:cm as jsonb), "
               ":tot, :imp, :rej, cast(:rejected as jsonb), :u)",
            id=imp_id, t=s.tenant_id, f=filename[:255], k=kind, ft=file_type if file_type in ("csv", "xlsx") else "csv",
            cm=json.dumps(dict(column_map)), tot=total, imp=imported, rej=len(skipped), rejected=json.dumps(rej),
            u=s.user_id)
    return imp_id


def _finish(s: TenantSession, imp_id: UUID, matched: int, unmatched: list[dict[str, Any]]) -> None:
    execute(s, "update mes_import set matched_rows = :n, unmatched = cast(:u as jsonb) where id = :id",
            n=matched, u=json.dumps(unmatched[:kpis.MAX_UNMATCHED_STORED]), id=imp_id)


def stop_key(e: DowntimeEvent) -> str:
    """downtime_event.natural_key, as store.kpis writes it: a re-import updates the row."""
    return f"{e.machine_ref or ''}|{e.line_ref or ''}|{e.start.isoformat()}"


def save_stops(s: TenantSession, line_id: UUID, *, filename: str, file_type: str, column_map: Mapping[str, str],
               events: Sequence[DowntimeEvent], skipped: Sequence[tuple[int, str]], data_rows: int,
               machine_ids: Mapping[str, str] | None = None, incidents: Sequence[StopIncident] = ()) -> ImportResult:
    """Stops -> downtime_event (natural key machine|line|start, like every other stop source) and resolved
    incidents for stops whose log says what fixed them."""
    require_visible(s, "line", line_id)
    ids = _machine_ids(s, line_id, machine_ids or {})
    imp_id = _mes_import(s, filename=filename, kind="downtime", file_type=file_type, column_map=column_map,
                         total=max(data_rows, len(events)), imported=len(events), skipped=skipped)
    matched, unmatched = 0, []
    for e in events:
        mid = ids.get(e.machine_ref or "")
        if mid is not None:
            matched += 1
        else:
            unmatched.append({"row": e.source_row, "machine_ref": e.machine_ref, "line_ref": e.line_ref,
                              "reason": "machine not matched in this line: kept on the line for review"})
        execute(s, kpis._UPSERT_EVENT_CLASS, id=uuid7(), t=s.tenant_id, imp=imp_id, l=line_id, m=mid, lref=e.line_ref,
                mref=e.machine_ref, key=stop_key(e), start=e.start, end=e.end, code=e.reason_code, text=e.reason_text,
                planned=e.planned, oee_loss=e.oee_loss, row=e.source_row, method="table:machine" if mid else "table:line",
                reason="matched in the line (alias or name)" if mid else "line of the upload")
    _finish(s, imp_id, matched, unmatched)
    made = sum(_incident(s, line_id, inc, filename) for inc in incidents)
    return ImportResult(imp_id, "downtime", len(events), matched, made)


def _incident(s: TenantSession, line_id: UUID, inc: StopIncident, filename: str) -> int:
    e = inc.event
    ev = one_or_none(s, "select id, machine_id, line_id from downtime_event where natural_key = :k", k=stop_key(e))
    if ev is None or one_or_none(s, "select 1 as x from incident where downtime_event_id = :d", d=ev.id):
        return 0
    code = (e.reason_code or "").strip().upper()[:40] or None
    title = (inc.title or "Stop").strip()[:200] or "Stop"
    summary = f"Imported from {filename[:120]} row {e.source_row}."
    fix = inc.fix_text.strip()[:2000]
    search = " ".join(p for p in (title, code, fix, e.reason_text, summary) if p)[:20000]
    execute(s, "insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, "
               "started_at, resolved_at, downtime_event_id, opened_by, summary, fix_text, search_text) values "
               "(:id, :t, :m, :l, :title, 'resolved', 2, :code, :start, :end, :d, :u, :summary, :fix, :search)",
            id=uuid7(), t=s.tenant_id, m=ev.machine_id, l=ev.line_id or line_id, title=title, code=code,
            start=e.start, end=e.end, d=ev.id, u=s.user_id, summary=summary, fix=fix, search=search)
    return 1


def save_counts(s: TenantSession, line_id: UUID, *, filename: str, file_type: str, column_map: Mapping[str, str],
                runs: Sequence[ProductionRun], skipped: Sequence[tuple[int, str]], data_rows: int,
                machine_ids: Mapping[str, str] | None = None) -> ImportResult:
    """Production counts -> production_run (natural key line|machine|start, like store.kpis)."""
    require_visible(s, "line", line_id)
    ids = _machine_ids(s, line_id, machine_ids or {})
    imp_id = _mes_import(s, filename=filename, kind="production", file_type=file_type, column_map=column_map,
                         total=max(data_rows, len(runs)), imported=len(runs), skipped=skipped)
    matched, unmatched = 0, []
    for r in runs:
        mid = ids.get(r.machine_ref or "")
        if mid is not None:
            matched += 1
        elif r.machine_ref:
            unmatched.append({"row": r.source_row, "machine_ref": r.machine_ref, "line_ref": r.line_ref,
                              "reason": "machine not matched in this line: counted for the line"})
        key = f"{r.line_ref or ''}|{r.machine_ref or ''}|{r.start.isoformat()}"
        execute(s, kpis._UPSERT_RUN, id=uuid7(), t=s.tenant_id, imp=imp_id, l=line_id, m=mid, lref=r.line_ref,
                mref=r.machine_ref, key=key, shift=r.shift, start=r.start, end=r.end, good=r.good, scrap=r.scrap,
                ideal=r.ideal_cycle_seconds, row=r.source_row, method="table:machine" if mid else "table:line",
                reason="matched in the line (alias or name)" if mid else "line of the upload")
    _finish(s, imp_id, matched + sum(1 for r in runs if not r.machine_ref), unmatched)
    return ImportResult(imp_id, "production", len(runs), matched)


def save_work_orders(s: TenantSession, line_id: UUID, *, filename: str, column_map: Mapping[str, str],
                     orders: Sequence[WorkOrder], skipped: Sequence[tuple[int, str]], data_rows: int,
                     machine_ids: Mapping[str, str] | None = None) -> ImportResult:
    """Work orders -> work_order (upserted by number; a person's manual match is never overwritten)."""
    require_visible(s, "line", line_id)
    ids = _machine_ids(s, line_id, machine_ids or {})
    rej = [{"row": r, "reason": why[:300]} for r, why in skipped[:wo_store.MAX_REJECTED_STORED]]
    imp = one_or_none(
        s, "insert into work_order_import (tenant_id, filename, format, total_rows, imported_rows, rejected_rows, "
           "rejected, imported_by) values (:t, :f, 'generic', :tot, :imp, :rej, cast(:rejected as jsonb), :u) "
           "returning id",
        t=s.tenant_id, f=filename[:255], tot=max(data_rows, len(orders)), imp=len(orders), rej=len(skipped),
        rejected=json.dumps(rej), u=s.user_id)
    matched = 0
    for o in orders:
        mid = ids.get(o.asset_ref or "")
        matched += mid is not None
        execute(s, wo_store._UPSERT, t=s.tenant_id, m=mid, on=o.opened_at.date(), descr=o.description, imp=imp.id,
                fmt="generic", row=o.source_row, ext=o.external_id, opened=o.opened_at, closed=o.closed_at,
                asset=o.asset_ref, part=o.raw_part_ref, fc=o.failure_code, dt=o.downtime_minutes, typ=o.type, d=None,
                status="matched" if mid else "unmatched", method="table:machine" if mid else None,
                reason="matched in the line (alias or name)" if mid else "machine not matched in this line")
    execute(s, "update work_order_import set matched_rows = :n where id = :id", n=matched, id=imp.id)
    return ImportResult(imp.id, "work_orders", len(orders), matched)


__all__ = ["ImportResult", "LineContext", "SavedMapping", "StopIncident", "TARGETS", "delete", "for_source", "get",
           "line_context", "list_for_line", "mark_used", "save", "save_counts", "save_stops", "save_work_orders",
           "source_key", "stop_key"]
