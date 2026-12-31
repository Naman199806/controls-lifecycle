"""Work-order repository: CMMS exports imported read-only, matched to machines and devices.

Each work order keeps its provenance (import -> file name, format; row in that file). A re-import
of the same export updates rows by (format, external id) and never overrides a manual match.
An asset name the rules cannot match falls back to the machine names a person confirmed on the
day-one report (``machine_alias``, brief 118), so the plant settles each CMMS spelling once.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from parser import normalize_catalog_number
from parser.messy import normalise_machine_name
from parser.workorders import (
    DeviceCandidate, MachineCandidate, WorkOrder, WorkOrderMatcher, WorkOrderResult, import_work_orders_csv,
)

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession

MAX_CANDIDATES = 20_000      # machines / devices loaded for matching in one import
MAX_REJECTED_STORED = 500    # rejected rows kept on the import record


@dataclass(frozen=True)
class StoredWorkOrder:
    id: UUID
    import_id: UUID | None
    source_file: str | None
    source_format: str | None
    source_row: int | None
    external_id: str
    opened_at: datetime
    closed_at: datetime | None
    asset_ref: str | None
    part_ref: str | None
    raw_part_ref: str | None
    description: str | None
    failure_code: str | None
    downtime_minutes: int | None
    type: str
    machine_id: UUID | None
    device_id: UUID | None
    match_status: str
    match_method: str | None
    match_reason: str | None

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective" or (bool(self.failure_code) and self.type != "preventive")


@dataclass(frozen=True)
class WorkOrderImport:
    id: UUID
    filename: str
    format: str
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    rejected: list[dict[str, Any]] = field(default_factory=list)
    created_at: datetime | None = None


_COLS = ("w.id, w.import_id, i.filename as source_file, w.source_format, w.source_row, w.external_id, "
         "w.opened_at, w.closed_at, w.asset_ref, w.raw_part_ref, w.description, w.failure_code, "
         "w.downtime_minutes, w.wo_type, w.machine_id, w.device_id, w.match_status, w.match_method, "
         "w.match_reason")
_FROM = "from work_order w left join work_order_import i on i.id = w.import_id"


def _map(r) -> StoredWorkOrder:
    base = normalize_catalog_number(r.raw_part_ref)[0] if r.raw_part_ref else None
    return StoredWorkOrder(
        id=r.id, import_id=r.import_id, source_file=r.source_file, source_format=r.source_format,
        source_row=r.source_row, external_id=r.external_id or "", opened_at=r.opened_at,
        closed_at=r.closed_at, asset_ref=r.asset_ref, part_ref=base or None, raw_part_ref=r.raw_part_ref,
        description=r.description, failure_code=r.failure_code, downtime_minutes=r.downtime_minutes,
        type=r.wo_type, machine_id=r.machine_id, device_id=r.device_id, match_status=r.match_status,
        match_method=r.match_method, match_reason=r.match_reason,
    )


def _map_import(r) -> WorkOrderImport:
    rej = r.rejected if isinstance(r.rejected, list) else json.loads(r.rejected or "[]")
    return WorkOrderImport(id=r.id, filename=r.filename, format=r.format, total_rows=r.total_rows,
                           imported_rows=r.imported_rows, rejected_rows=r.rejected_rows,
                           matched_rows=r.matched_rows, rejected=rej, created_at=r.created_at)


# ---- import -------------------------------------------------------------------------------

def match_candidates(s: TenantSession) -> tuple[list[MachineCandidate], list[DeviceCandidate]]:
    """Every machine and device of the tenant (RLS), bounded, for the matcher."""
    ms = rows(s, "select id, name, external_id from machine order by id limit :n", n=MAX_CANDIDATES)
    ds = rows(s, "select id, machine_id, name, raw_catalog_number from device "
                 "where machine_id is not null order by id limit :n", n=MAX_CANDIDATES)
    machines = [MachineCandidate(id=str(r.id), name=r.name, asset_id=r.external_id) for r in ms]
    devices = []
    for r in ds:
        base, series = normalize_catalog_number(r.raw_catalog_number or "")
        devices.append(DeviceCandidate(id=str(r.id), machine_id=str(r.machine_id), name=r.name or "",
                                       catalog_number=base, series=series))
    return machines, devices


_UPSERT = """
insert into work_order (tenant_id, machine_id, opened_on, description, import_id, source_format, source_row,
                        external_id, opened_at, closed_at, asset_ref, raw_part_ref, failure_code,
                        downtime_minutes, wo_type, device_id, match_status, match_method, match_reason)
values (:t, :m, :on, :descr, :imp, :fmt, :row, :ext, :opened, :closed, :asset, :part, :fc, :dt, :typ, :d,
        :status, :method, :reason)
on conflict (tenant_id, source_format, external_id) do update set
  opened_on = excluded.opened_on, description = excluded.description, import_id = excluded.import_id,
  source_row = excluded.source_row, opened_at = excluded.opened_at, closed_at = excluded.closed_at,
  asset_ref = excluded.asset_ref, raw_part_ref = excluded.raw_part_ref,
  failure_code = excluded.failure_code, downtime_minutes = excluded.downtime_minutes,
  wo_type = excluded.wo_type,
  machine_id   = case when work_order.match_status = 'manual' then work_order.machine_id   else excluded.machine_id end,
  device_id    = case when work_order.match_status = 'manual' then work_order.device_id    else excluded.device_id end,
  match_method = case when work_order.match_status = 'manual' then work_order.match_method else excluded.match_method end,
  match_reason = case when work_order.match_status = 'manual' then work_order.match_reason else excluded.match_reason end,
  match_status = case when work_order.match_status = 'manual' then 'manual' else excluded.match_status end
"""


def save_import(s: TenantSession, filename: str, result: WorkOrderResult, *,
                document_id: UUID | None = None, threshold: float | None = None) -> WorkOrderImport:
    """Match a parsed export against the tenant's machines/devices and store it with provenance."""
    if document_id is not None:
        require_visible(s, "document", document_id)
    machines, devices = match_candidates(s)
    matcher = (WorkOrderMatcher(machines, devices) if threshold is None
               else WorkOrderMatcher(machines, devices, threshold))
    rejected = [{"row": r.row_number, "reason": r.reason} for r in result.rejected[:MAX_REJECTED_STORED]]
    imp = one_or_none(
        s, "insert into work_order_import (tenant_id, filename, format, source_document_id, total_rows, "
           "imported_rows, rejected_rows, rejected, imported_by) values (:t, :f, :fmt, :doc, :tot, :imp, :rej, "
           "cast(:rejected as jsonb), :u) returning id",
        t=s.tenant_id, f=filename[:255], fmt=result.format, doc=document_id, tot=result.total_rows,
        imp=len(result.orders), rej=len(result.rejected), rejected=json.dumps(rejected), u=s.user_id)
    aliases = _confirmed_aliases(s)
    matched = 0
    for o in result.orders:
        m = matcher.match(o)
        if m.machine_id is None and o.asset_ref:
            mid = aliases.get(normalise_machine_name(o.asset_ref))
            if mid is not None:
                m = replace(m, machine_id=mid, machine_method="alias", machine_score=1.0,  # type: ignore[arg-type]
                            reason=f"asset {o.asset_ref!r} is a machine name a person confirmed; {m.reason}")
        matched += m.matched
        method = "+".join(x for x in (m.machine_method, m.device_method) if x) or None
        execute(s, _UPSERT, t=s.tenant_id, m=m.machine_id, on=o.opened_at.date(), descr=o.description,
                imp=imp.id, fmt=result.format, row=o.source_row, ext=o.external_id, opened=o.opened_at,
                closed=o.closed_at, asset=o.asset_ref, part=o.raw_part_ref, fc=o.failure_code,
                dt=o.downtime_minutes, typ=o.type, d=m.device_id,
                status="matched" if m.matched else "unmatched", method=method, reason=m.reason)
    execute(s, "update work_order_import set matched_rows = :n where id = :id", n=matched, id=imp.id)
    return get_import(s, imp.id)


def _confirmed_aliases(s: TenantSession) -> dict[str, str]:
    """Normalised CMMS machine name -> machine id, from names a person confirmed (any line of the tenant). A
    spelling confirmed for different machines on two lines is ambiguous here and left unmatched."""
    seen: dict[str, set[str]] = {}
    for r in rows(s, "select normalised, machine_id from machine_alias order by id limit :n", n=MAX_CANDIDATES):
        seen.setdefault(r.normalised, set()).add(str(r.machine_id))
    for r in rows(s, "select raw_name, machine_id from known_name where kind = 'machine' and same "
                     "order by id limit :n", n=MAX_CANDIDATES):
        seen.setdefault(normalise_machine_name(r.raw_name), set()).add(str(r.machine_id))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def import_csv(s: TenantSession, data: bytes, filename: str, *, format: Optional[str] = None,  # noqa: A002
               column_map: Optional[dict[str, str]] = None, day_first: Optional[bool] = None,
               decimal: Optional[str] = None, document_id: UUID | None = None) -> WorkOrderImport:
    """Parse + match + store. Parse errors (WorkOrderParseError) propagate before anything is written.
    Used by the API for small files and by the worker job for large ones."""
    result = import_work_orders_csv(data, format=format, column_map=column_map, day_first=day_first, decimal=decimal)
    return save_import(s, filename, result, document_id=document_id)


def get_import(s: TenantSession, import_id: UUID) -> WorkOrderImport:
    r = one_or_none(s, "select id, filename, format, total_rows, imported_rows, rejected_rows, matched_rows, "
                       "rejected, created_at from work_order_import where id = :id", id=import_id)
    if r is None:
        raise StoreNotFound(f"work order import {import_id} not found",
                            details={"table": "work_order_import", "id": str(import_id)})
    return _map_import(r)


# ---- read ---------------------------------------------------------------------------------

def _page(s: TenantSession, kind: str, where: str, params: dict[str, Any], cursor: str | None,
          limit: int | None) -> Page[StoredWorkOrder]:
    """Newest first: keyset on (opened_at desc, id desc)."""
    n = clamp_limit(limit)
    key = decode_cursor(kind, cursor)
    sql = f"select {_COLS} {_FROM} where {where} and w.opened_at is not null"
    params = dict(params, _lim=n + 1)
    if key is not None:
        try:
            params["_at"], params["_id"] = datetime.fromisoformat(key[0]), UUID(key[1])
        except (ValueError, IndexError):
            from .errors import StoreInvalidCursor
            raise StoreInvalidCursor("invalid pagination cursor", details={"list": kind}) from None
        sql += " and (w.opened_at, w.id) < (:_at, :_id)"
    sql += " order by w.opened_at desc, w.id desc limit :_lim"
    got = rows(s, sql, **params)
    items = [_map(r) for r in got[:n]]
    nxt = encode_cursor(kind, [got[n - 1].opened_at.isoformat(), got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def get(s: TenantSession, work_order_id: UUID) -> StoredWorkOrder:
    r = one_or_none(s, f"select {_COLS} {_FROM} where w.id = :id", id=work_order_id)
    if r is None:
        raise StoreNotFound(f"work order {work_order_id} not found",
                            details={"table": "work_order", "id": str(work_order_id)})
    return _map(r)


def list_by_machine(s: TenantSession, machine_id: UUID, cursor: str | None = None,
                    limit: int | None = None) -> Page[StoredWorkOrder]:
    require_visible(s, "machine", machine_id)
    return _page(s, "work_order_machine", "w.machine_id = :m", {"m": machine_id}, cursor, limit)


def list_by_device(s: TenantSession, device_id: UUID, cursor: str | None = None,
                   limit: int | None = None) -> Page[StoredWorkOrder]:
    require_visible(s, "device", device_id)
    return _page(s, "work_order_device", "w.device_id = :d", {"d": device_id}, cursor, limit)


def list_unmatched(s: TenantSession, cursor: str | None = None,
                   limit: int | None = None) -> Page[StoredWorkOrder]:
    return _page(s, "work_order_unmatched", "w.match_status = 'unmatched'", {}, cursor, limit)


def history_for_devices(s: TenantSession, device_ids: Sequence[UUID]) -> dict[UUID, list[StoredWorkOrder]]:
    """All work orders of the given devices (for risk scoring), grouped by device."""
    out: dict[UUID, list[StoredWorkOrder]] = {d: [] for d in device_ids}
    if not device_ids:
        return out
    got = rows(s, f"select {_COLS} {_FROM} where w.device_id = any(:ids) and w.opened_at is not null "
                  "order by w.opened_at, w.id", ids=list(device_ids))
    for r in got:
        out.setdefault(r.device_id, []).append(_map(r))
    return out


# ---- manual match -------------------------------------------------------------------------

def set_match(s: TenantSession, work_order_id: UUID, *, machine_id: UUID | None = None,
              device_id: UUID | None = None) -> StoredWorkOrder:
    """A person attaches a work order to a machine and/or device. Kept across re-imports."""
    if machine_id is None and device_id is None:
        raise StoreInvalidInput("give a machine_id or a device_id", details={"fields": ["machine_id", "device_id"]})
    get(s, work_order_id)
    if device_id is not None:
        dev = one_or_none(s, "select machine_id from device where id = :id", id=device_id)
        if dev is None:
            raise StoreNotFound(f"device {device_id} not found", details={"table": "device", "id": str(device_id)})
        if machine_id is not None and dev.machine_id is not None and dev.machine_id != machine_id:
            raise StoreInvalidInput("the device is not on that machine",
                                    details={"device_id": str(device_id), "machine_id": str(machine_id)})
        machine_id = machine_id or dev.machine_id
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
    execute(s, "update work_order set machine_id = :m, device_id = :d, match_status = 'manual', "
               "match_method = 'manual', match_reason = 'matched by a person' where id = :id",
            m=machine_id, d=device_id, id=work_order_id)
    return get(s, work_order_id)


__all__ = [
    "MAX_CANDIDATES", "StoredWorkOrder", "WorkOrder", "WorkOrderImport", "get", "get_import",
    "history_for_devices", "import_csv", "list_by_device", "list_by_machine", "list_unmatched",
    "match_candidates", "save_import", "set_match",
]
