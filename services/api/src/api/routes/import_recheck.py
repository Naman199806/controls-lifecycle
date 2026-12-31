"""Files read before (brief 394): which of a company's past imports hold numbers, and, given the file again, what
would differ if it were read today. Read only: nothing stored is changed."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from parser import AppError
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import read_upload, require
from ..reading_choice import csv_headers, format_key, with_kept

router = APIRouter()
MAX_BYTES = 5 * 1024 * 1024
MAX_SHOWN = 50
Kind = Literal["work_orders", "mes", "process"]


class PastImportOut(BaseModel):
    id: UUID
    kind: Kind
    filename: str
    created_at: datetime


class PastImportPage(BaseModel):
    items: list[PastImportOut]
    next_cursor: Optional[str] = None


class DifferenceOut(BaseModel):
    row: int
    field: str
    stored: str
    new: str


class RecheckOut(BaseModel):
    compared: int
    differing: int
    differences: list[DifferenceOut]


def _new_values(principal, kind: str, data: bytes) -> dict[tuple[int, str], Any]:
    """What the file would read as today, keyed like ``store.import_recheck.stored_values``: today's rules, with the
    choice kept for this file format."""
    if kind == "mes":
        from parser.mes import preview_mes

        headers = preview_mes(data, 0)[0]
    else:
        headers = csv_headers(data)
    kept = with_kept(principal, format_key(kind, headers), {})
    out: dict[tuple[int, str], Any] = {}
    if kind == "work_orders":
        from parser.workorders import import_work_orders_csv

        for o in import_work_orders_csv(data, **kept).orders:
            for f in ("opened_at", "closed_at", "downtime_minutes"):
                out[(o.source_row, f)] = getattr(o, f)
    elif kind == "mes":
        from parser.mes import import_mes

        r = import_mes(data, **kept)
        for e in r.events:
            out[(e.source_row, "started_at")], out[(e.source_row, "ended_at")] = e.start, e.end
        for x in r.runs:
            for f, v in (("started_at", x.start), ("ended_at", x.end), ("good_count", x.good),
                         ("scrap_count", x.scrap), ("ideal_cycle_seconds", x.ideal_cycle_seconds)):
                out[(x.source_row, f)] = v
    else:
        from parser.process import import_process_csv

        for name, series in import_process_csv(data, **kept).parameters.items():
            for sample in series.samples:
                out[(sample.source_row, name)] = sample.value
    return out


def _shown(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(timespec="minutes")
    return f"{v:g}" if isinstance(v, float) else str(v)


def _compare(stored: dict, new: dict) -> RecheckOut:
    keys = sorted(set(stored) & set(new))
    # a stored row the new reading refuses is a difference too
    rows_read = {row for row, _ in new}
    refused = sorted(k for k in set(stored) - set(new) if k[0] not in rows_read and stored[k] is not None)
    diff = [(k, new[k]) for k in keys if _shown(stored[k]) != _shown(new[k])] + [(k, None) for k in refused]
    return RecheckOut(compared=len(keys) + len(refused), differing=len(diff),
                      differences=[DifferenceOut(row=k[0], field=k[1], stored=_shown(stored[k]), new=_shown(v))
                                   for k, v in diff[:MAX_SHOWN]])


@router.get("/imports/recheck", response_model=PastImportPage)
def list_past_imports(cursor: Optional[str] = None, limit: int = Query(default=20, ge=1, le=100),
                      principal=Depends(require("plant:read"))) -> PastImportPage:
    from store import import_recheck

    with tenant_db(principal) as s:
        page = import_recheck.list_past(s, cursor=cursor, limit=limit)
    return PastImportPage(items=[PastImportOut(id=i.id, kind=i.kind, filename=i.filename, created_at=i.created_at)
                                 for i in page.items], next_cursor=page.next_cursor)


@router.post("/imports/recheck/{kind}/{import_id}", response_model=RecheckOut)
async def recheck_import(kind: Kind, import_id: UUID, request: Request,
                         principal=Depends(require("ingest:write"))) -> RecheckOut:
    _, data, _ = await read_upload(request, MAX_BYTES)
    return await run_in_threadpool(_recheck, principal, kind, import_id, data)


def _recheck(principal, kind: str, import_id: UUID, data: bytes) -> RecheckOut:
    from store import import_recheck

    with tenant_db(principal) as s:
        stored = import_recheck.stored_values(s, kind, import_id)
    try:
        new = _new_values(principal, kind, data)
    except AppError as exc:
        raise HTTPException(422, str(exc)) from None
    return _compare(stored, new)
