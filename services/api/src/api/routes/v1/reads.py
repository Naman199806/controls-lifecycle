"""GET /v1/...: the read-only part of the API. Scope `plant:read`. Every list is cursor-paged and tenant-isolated."""
from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any, Callable, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from . import queries as q
from .common import CursorQ, LimitQ, Page, operation_id, parse_time, read_scope, session_for
from .schemas import (V1AlarmOut, V1AssetOut, V1HandoverOut, V1KpiOut, V1LineOut, V1OeeOut, V1PlantOut, V1StopOut, V1WorkOrderOut)

router = APIRouter(prefix="/v1", tags=["v1"], dependencies=[read_scope], generate_unique_id_function=operation_id)

Session = Annotated[Callable[[], Any], Depends(session_for)]
FromQ = Annotated[Optional[str], Query(alias="from", description="Start (inclusive), ISO 8601, e.g. 2026-01-31T00:00:00Z.")]
ToQ = Annotated[Optional[str], Query(alias="to", description="End (exclusive), ISO 8601.")]


def _run(session: Callable[[], Any], fn, *args) -> dict[str, Any]:
    with session() as s:
        items, nxt = fn(s, *args)
    return {"items": items, "next_cursor": nxt}


@router.get("/plants", response_model=Page[V1PlantOut], summary="List plants")
def list_plants(session: Session, cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.plants, cursor, limit)


@router.get("/lines", response_model=Page[V1LineOut], summary="List lines")
def list_lines(session: Session, plant_id: Optional[UUID] = None, cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.lines, plant_id, cursor, limit)


@router.get("/assets", response_model=Page[V1AssetOut], summary="List assets (machines)",
            description="Filter by `external_id` (+ `external_system`) to find the machine your ERP/CMMS calls by that id.")
def list_assets(session: Session, line_id: Optional[UUID] = None, external_id: Optional[str] = None,
                external_system: Optional[str] = None, cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.assets, line_id, external_id, external_system, cursor, limit)


STOPS_HELP = (
    "Each row says its `source`. Without `counted` these are the stop log's rows as stored, planned stops included; "
    "adding up `duration_seconds` is **not** the downtime Racklore shows. To get that number, ask for "
    "`counted=true` with `line_id`, `from` and `to` (at most 366 days) and add up `counted_seconds` over every page. "
    "Those rows come from one record: the stop log when it covers the window, else failure work orders "
    "(`source: work_orders`), never both. Planned stops are left out, each stop counts only inside the window, and "
    "overlapping time on one machine counts once. See docs/impact-method.md.")


@router.get("/stops", response_model=Page[V1StopOut], summary="List stops (downtime events), oldest first",
            description=STOPS_HELP)
def list_stops(session: Session, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
               planned: Optional[bool] = None, from_: FromQ = None, to: ToQ = None, cursor: CursorQ = None,
               limit: LimitQ = 50,
               counted: Annotated[bool, Query(description="The rows behind the downtime number; see above.")] = False):
    start, end = parse_time(from_, "from"), parse_time(to, "to")
    if not counted:
        return _run(session, q.stops, line_id, machine_id, planned, start, end, cursor, limit)
    if line_id is None or start is None or end is None or not timedelta(0) < end - start <= timedelta(days=367):
        raise HTTPException(422, "counted=true needs line_id, from and to, with to after from by at most 366 days")
    return _run(session, q.counted_stops, line_id, machine_id, start, end, cursor, limit)


@router.get("/oee", response_model=Page[V1OeeOut], summary="OEE by shift or by day",
            description="`grain=shift` reads the shift reports (0-1 fractions); `grain=day` reads the KPI library's daily OEE.")
def list_oee(session: Session, grain: Literal["shift", "day"] = "shift", line_id: Optional[UUID] = None,
             from_: FromQ = None, to: ToQ = None, cursor: CursorQ = None, limit: LimitQ = 50):
    fn = q.oee_shift if grain == "shift" else q.oee_day
    return _run(session, fn, line_id, parse_time(from_, "from"), parse_time(to, "to"), cursor, limit)


@router.get("/work-orders", response_model=Page[V1WorkOrderOut], summary="List work orders")
def list_work_orders(session: Session, machine_id: Optional[UUID] = None,
                     status: Optional[Literal["open", "closed"]] = None, from_: FromQ = None, to: ToQ = None,
                     cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.work_orders, machine_id, status, parse_time(from_, "from"), parse_time(to, "to"),
                cursor, limit)


@router.get("/alarms", response_model=Page[V1AlarmOut], summary="List alarm events (what the machine said)")
def list_alarms(session: Session, machine_id: Optional[UUID] = None,
                kind: Optional[Literal["raised", "acked", "cleared"]] = None, from_: FromQ = None, to: ToQ = None,
                cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.alarms, machine_id, kind, parse_time(from_, "from"), parse_time(to, "to"), cursor, limit)


@router.get("/handovers", response_model=Page[V1HandoverOut], summary="List shift handovers")
def list_handovers(session: Session, line_id: Optional[UUID] = None,
                   status: Optional[Literal["draft", "signed", "acknowledged"]] = None, from_: FromQ = None,
                   to: ToQ = None, cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.handovers, line_id, status, parse_time(from_, "from"), parse_time(to, "to"), cursor, limit)


@router.get("/kpis", response_model=Page[V1KpiOut], summary="List computed KPI values")
def list_kpis(session: Session, kpi_key: Optional[str] = None, owner_kind: Optional[str] = None,
              owner_id: Optional[UUID] = None, grain: Optional[Literal["day", "week"]] = None, from_: FromQ = None,
              to: ToQ = None, cursor: CursorQ = None, limit: LimitQ = 50):
    return _run(session, q.kpis, kpi_key, owner_kind, owner_id, grain, parse_time(from_, "from"), parse_time(to, "to"),
                cursor, limit)
