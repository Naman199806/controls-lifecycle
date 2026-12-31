"""Files read before brief 394: the past imports that stored numbers or dates, and what they stored, so a file can
be read again under today's rule and compared. Reads only: nothing here writes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, rows
from .errors import StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession

KINDS = ("work_orders", "mes", "process")
_TABLES = {"work_orders": "work_order_import", "mes": "mes_import", "process": "process_import"}


@dataclass(frozen=True)
class PastImport:
    id: UUID
    kind: str
    filename: str
    created_at: datetime


def list_past(s: TenantSession, *, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[PastImport]:
    """Newest first, over the three kinds of import."""
    n = clamp_limit(limit)
    key = decode_cursor("past_imports", cursor)
    union = " union all ".join(f"select id, '{k}' as kind, filename, created_at from {t}" for k, t in _TABLES.items())
    params: dict[str, Any] = {"n": n + 1}
    where = ""
    if key is not None:
        where = " where (created_at, id) < (cast(:at as timestamptz), cast(:id as uuid))"
        params.update(at=key[0], id=key[1])
    got = rows(s, f"select * from ({union}) x{where} order by created_at desc, id desc limit :n", **params)
    items = [PastImport(r.id, r.kind, r.filename, r.created_at) for r in got[:n]]
    nxt = encode_cursor("past_imports", [items[-1].created_at.isoformat(), str(items[-1].id)]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def stored_values(s: TenantSession, kind: str, import_id: UUID) -> dict[tuple[int, str], Any]:
    """{(file row, field): the stored number or time} for one import of this company."""
    table = _TABLES[kind]
    if one_or_none(s, f"select id from {table} where id = :i", i=import_id) is None:
        raise StoreNotFound(f"import {import_id} not found", details={"table": table, "id": str(import_id)})
    out: dict[tuple[int, str], Any] = {}

    def take(sql: str, *fields: str) -> None:
        for r in rows(s, sql, i=import_id):
            for f in fields:
                out[(r.source_row, f)] = getattr(r, f)

    if kind == "work_orders":
        take("select source_row, opened_at, closed_at, downtime_minutes from work_order where import_id = :i",
             "opened_at", "closed_at", "downtime_minutes")
    elif kind == "mes":
        take("select source_row, started_at, ended_at from downtime_event where import_id = :i",
             "started_at", "ended_at")
        take("select source_row, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds "
             "from production_run where import_id = :i",
             "started_at", "ended_at", "good_count", "scrap_count", "ideal_cycle_seconds")
    else:
        for r in rows(s, "select t.source_row, p.name, t.value from tag_reading t "
                         "join process_parameter p on p.id = t.parameter_id where t.import_id = :i", i=import_id):
            out[(r.source_row, r.name)] = r.value
    return out
