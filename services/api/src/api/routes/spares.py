"""Spares recommendations: which spares a plant should buy first, how many, and why.

GET /plants/{plant_id}/spares/recommendations       most urgent first, with totals (cursor paged)
GET /plants/{plant_id}/spares/recommendations.csv   the same list as a CSV download

Quantities come from ``rules.spares.recommend_spares`` (deterministic, versioned policy file, every
reason cited). The installed base, confirmed lifecycle records and storeroom stock are read through
``store.alerts.scan_facts``; failure history through ``store.work_orders``. Only storerooms assigned
to the plant count. This never names a substitute part and never says a part is compatible or safe
to install: a Discontinued part links to its migration plan, where replacements are judged.
Read-only: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import base64
import binascii
import csv
import io
import re
from datetime import date, datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from rules import failure_history
from rules.spares import (
    InstalledUnit, Priority, ShelfStock, SparesReport, SpareRecommendation, SparesTotals,
    recommend_spares,
)
from store.errors import StoreInvalidCursor

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["spares"])

DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
NOTE = ("Quantities only. A rule verdict on the migration plan decides any replacement; "
        "a different series on the shelf is not counted as a spare.")


class SparesRecommendationsOut(BaseModel):
    plant_id: str
    plant_name: str
    items: list[SpareRecommendation]
    totals: SparesTotals = Field(description="For the whole plant, whatever the page or filter.")
    policy_version: str
    as_of: date
    next_cursor: Optional[str] = None
    note: str = NOTE


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _report(principal, plant_id: UUID) -> tuple[str, SparesReport]:
    from store import alerts, plants, work_orders

    with tenant_db(principal) as s:
        plant = plants.get(s, plant_id)  # 404 for a missing or other-tenant plant
        facts = alerts.scan_facts(s)
        devices = [d for d in facts.devices if d.plant_id == plant.id]
        history = work_orders.history_for_devices(s, [d.id for d in devices])
    now = _now()
    units = [InstalledUnit(
        device_id=str(d.id), raw_catalog_number=d.raw_catalog_number, vendor=d.vendor or "",
        machine_id=str(d.machine_id), criticality=d.criticality, lifecycle_status=d.lifecycle_status,
        lifecycle_source_url=d.lifecycle_source_url,
        # Integration note: store.alerts.DeviceFact does not carry the record's last_time_buy yet.
        last_time_buy=getattr(d, "lifecycle_last_time_buy", None),
        failures=failure_history(history.get(d.id, ()), as_of=now) if history.get(d.id) else None,
    ) for d in devices]
    shelf = [ShelfStock(raw_catalog_number=sp.raw_catalog_number, quantity=sp.quantity,
                        manufacturer=sp.manufacturer, description=getattr(sp, "description", None))
             for sp in facts.spares if sp.plant_id == plant.id]
    return plant.name, recommend_spares(units, shelf, as_of=now)


def _cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode()


def _offset(cursor: Optional[str]) -> int:
    if not cursor:
        return 0
    try:
        text = base64.urlsafe_b64decode(cursor.encode()).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise StoreInvalidCursor("invalid cursor") from None
    m = re.fullmatch(r"o:(\d{1,9})", text)
    if not m:
        raise StoreInvalidCursor("invalid cursor")
    return int(m.group(1))


@router.get("/plants/{plant_id}/spares/recommendations", response_model=SparesRecommendationsOut)
def spares_recommendations(
    plant_id: UUID,
    priority: Optional[list[Priority]] = Query(None, description="Only these priority bands."),
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> SparesRecommendationsOut:
    start = _offset(cursor)
    name, report = _report(principal, plant_id)
    items = [i for i in report.items if not priority or i.priority in priority]
    page = items[start:start + limit]
    more = start + limit < len(items)
    return SparesRecommendationsOut(
        plant_id=str(plant_id), plant_name=name, items=page, totals=report.totals,
        policy_version=report.policy_version, as_of=report.as_of,
        next_cursor=_cursor(start + limit) if more else None)


CSV_COLUMNS = ("priority", "catalog_number", "vendor", "description", "installed", "machines", "on_shelf",
               "other_series_on_shelf", "target", "shortfall", "lifecycle_status", "last_time_buy", "failures",
               "action", "reasons", "policy_version", "as_of")


def _cell(value) -> str:
    """Text for one CSV cell; a leading = + - @ (a spreadsheet formula) is neutralised with a quote."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/plants/{plant_id}/spares/recommendations.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "The recommendations as CSV."}})
def spares_recommendations_csv(plant_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    name, report = _report(principal, plant_id)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for i in report.items:
        w.writerow([_cell(v) for v in (
            i.priority, i.catalog_number, i.vendor, i.description, i.installed_qty, i.machines, i.on_shelf,
            i.mismatch_on_shelf, i.target_qty, i.shortfall, i.lifecycle_status, i.last_time_buy, i.failures,
            i.action, " | ".join(i.reasons), report.policy_version, report.as_of)])
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "plant"
    filename = f"spares-{slug}-{report.as_of.isoformat()}.csv"
    return Response(content=out.getvalue(), media_type="text/csv; charset=utf-8",
                     headers={"Content-Disposition": f'attachment; filename="{filename}"'})
