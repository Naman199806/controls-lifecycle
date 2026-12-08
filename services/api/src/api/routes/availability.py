"""Part availability for a whole screen in one call (brief 90).

POST /parts/availability   {catalog_numbers, plant_id?} -> per part: on the shelf by storeroom (bin, plant),
                           total, other plants' stock, installed on (machines), lifecycle + source,
                           spare policy min if set, lead time if known.

"Do we have one, and is it still made?" gets the same answer on every screen: Select a part, troubleshoot,
retrofit, CAD, proposals, manuals, device page and spares all read this. Stock, installed base and the
newest confirmed lifecycle record come from ``store.availability`` (one bounded read, tenant RLS). Counting
follows the spares rule: same base catalog number, same series when both name one; stock in another series
is shown apart and never counted. Lead time is the datasheet value from the selection spec catalog
(``rules.selection``), cited. This answers what is on hand; it never says a part fits: a rule verdict decides
any replacement. Read-only: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Optional
from uuid import UUID

import store
import store.availability  # noqa: F401  (attribute used at call time so tests can swap it)
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from rules import selection

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["parts"])

MAX_PARTS = 200
NOTE = ("On the shelf counts the same catalog number (and series, when both name one). Stock in another "
        "series is shown apart and never counted. A rule verdict decides any replacement.")
POLICY_SOURCE = "Storeroom min qty (storeroom import)"
LIFECYCLE_LABELS = {"active": "Active", "active_mature": "Active Mature", "end_of_life": "End of Life",
                    "discontinued": "Discontinued", "unknown": "Unknown"}
CatalogNumber = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class AvailabilityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_numbers: list[CatalogNumber] = Field(
        min_length=1, max_length=MAX_PARTS, description="Catalog numbers shown on the screen (duplicates merged)")
    plant_id: Optional[UUID] = Field(default=None, description="Count this plant's storerooms as on the shelf")


class ShelfLocationOut(BaseModel):
    storeroom_id: UUID
    storeroom_name: str
    plant_id: Optional[UUID]
    plant_name: Optional[str]
    bin: Optional[str]
    quantity: int
    min_qty: Optional[int]


class OtherPlantOut(BaseModel):
    plant_id: Optional[UUID] = Field(description="null: a storeroom not assigned to any plant")
    plant_name: Optional[str]
    quantity: int
    storerooms: list[str]


class InstalledOnOut(BaseModel):
    machine_id: UUID
    machine_name: str
    plant_id: UUID
    plant_name: str
    count: int
    device_ids: list[UUID] = Field(description="Devices of this part on the machine (first 20): their rule verdict")


class LifecycleOut(BaseModel):
    status: str = Field(description="active | active_mature | end_of_life | discontinued | unknown")
    label: str
    source_url: Optional[str] = Field(description="The confirmed record's source; null when unknown")
    checked_on: Optional[date]
    last_time_buy: Optional[date]
    manufacturer: Optional[str]


class SparePolicyOut(BaseModel):
    min_qty: Optional[int]
    max_qty: Optional[int] = Field(description="Not stored yet: always null")
    source: str


class LeadTimeOut(BaseModel):
    days: int
    source: str


class PartAvailabilityOut(BaseModel):
    catalog_number: str = Field(description="As asked")
    base_catalog_number: str
    series: Optional[str]
    on_shelf: list[ShelfLocationOut] = Field(description="Where it is, for this plant (every plant when none given)")
    on_shelf_total: int
    other_plants: list[OtherPlantOut]
    other_series_on_shelf: int = Field(description="Same base number, another series: never counted")
    installed_on: list[InstalledOnOut]
    installed_total: int
    lifecycle: LifecycleOut
    spare_policy: Optional[SparePolicyOut]
    lead_time: Optional[LeadTimeOut]
    summary: str = Field(description='e.g. "3 in Storeroom A (bin 12)" or "None in stock: 10-day lead time"')
    other_plants_summary: Optional[str] = Field(description='e.g. "2 at Akron plant"')


class AvailabilityOut(BaseModel):
    plant_id: Optional[UUID]
    plant_name: Optional[str]
    items: list[PartAvailabilityOut]
    note: str = NOTE


# ---- pure helpers -----------------------------------------------------------------------------

def _lead_times() -> dict[str, LeadTimeOut]:
    from parser import normalize_catalog_number

    out: dict[str, LeadTimeOut] = {}
    for p in selection.default_spec_catalog().parts:
        if p.lead_time_days is not None:
            out.setdefault(normalize_catalog_number(p.catalog_number)[0], LeadTimeOut(days=p.lead_time_days,
                                                                                      source=p.source))
    return out



def shelf_summary(locations: list[ShelfLocationOut], lead: Optional[LeadTimeOut]) -> str:
    """'3 in Storeroom A (bin 12), 1 in B, +1 more' or 'None in stock: 10-day lead time'. Zero is never hidden."""
    stocked = [x for x in locations if x.quantity > 0]
    if not stocked:
        return f"None in stock: {lead.days}-day lead time" if lead else "None in stock: lead time not known"
    parts = [f"{x.quantity} in {x.storeroom_name}" + (f" (bin {x.bin})" if x.bin else "") for x in stocked[:2]]
    if len(stocked) > 2:
        parts.append(f"+{len(stocked) - 2} more")
    return ", ".join(parts)


def other_summary(others: list[OtherPlantOut]) -> Optional[str]:
    if not others:
        return None
    return ", ".join(f"{o.quantity} at {o.plant_name}" if o.plant_id is not None
                     else f"{o.quantity} in {', '.join(o.storerooms)} (no plant)" for o in others)


def _locations(rows) -> list[ShelfLocationOut]:
    grouped: dict[tuple, ShelfLocationOut] = {}
    for r in rows:
        key = (r.storeroom_id, r.bin)
        cur = grouped.get(key)
        if cur is None:
            grouped[key] = ShelfLocationOut(storeroom_id=r.storeroom_id, storeroom_name=r.storeroom_name,
                                            plant_id=r.plant_id, plant_name=r.plant_name, bin=r.bin,
                                            quantity=max(0, r.quantity), min_qty=r.min_qty)
        else:
            mins = [m for m in (cur.min_qty, r.min_qty) if m is not None]
            grouped[key] = cur.model_copy(update={"quantity": cur.quantity + max(0, r.quantity),
                                                  "min_qty": sum(mins) if mins else None})
    return sorted(grouped.values(), key=lambda x: (-x.quantity, x.storeroom_name, x.bin or ""))


def part_out(p, plant_id: Optional[UUID], leads: dict[str, LeadTimeOut]) -> PartAvailabilityOut:
    """Pure: a store.availability.PartStock -> the response line."""
    here = [r for r in p.shelf if plant_id is None or r.plant_id == plant_id]
    elsewhere = [r for r in p.shelf if plant_id is not None and r.plant_id != plant_id and r.quantity > 0]
    locs = _locations(here)
    others: dict[Optional[UUID], OtherPlantOut] = {}
    for r in elsewhere:
        o = others.setdefault(r.plant_id, OtherPlantOut(plant_id=r.plant_id, plant_name=r.plant_name, quantity=0,
                                                        storerooms=[]))
        o.quantity += r.quantity
        if r.storeroom_name not in o.storerooms:
            o.storerooms.append(r.storeroom_name)
    other_list = sorted(others.values(), key=lambda o: (o.plant_id is None, -o.quantity, o.plant_name or ""))
    machines: dict[UUID, InstalledOnOut] = {}
    for d in p.installed:
        m = machines.setdefault(d.machine_id, InstalledOnOut(machine_id=d.machine_id, machine_name=d.machine_name,
                                                             plant_id=d.plant_id, plant_name=d.plant_name, count=0,
                                                             device_ids=[]))
        m.count += 1
        if len(m.device_ids) < 20:
            m.device_ids.append(d.device_id)
    installed = sorted(machines.values(), key=lambda m: (m.plant_id != plant_id if plant_id else False, -m.count,
                                                         m.machine_name))
    lc = p.lifecycle
    status = lc.status if lc is not None and lc.status in LIFECYCLE_LABELS else "unknown"
    lifecycle = LifecycleOut(status=status, label=LIFECYCLE_LABELS[status],
                             source_url=lc.source_url if lc is not None and status != "unknown" else None,
                             checked_on=lc.checked_on if lc is not None else None,
                             last_time_buy=lc.last_time_buy if lc is not None else None,
                             manufacturer=lc.manufacturer if lc is not None else None)
    mins = [x.min_qty for x in locs if x.min_qty is not None]
    policy = SparePolicyOut(min_qty=sum(mins), max_qty=None, source=POLICY_SOURCE) if mins else None
    lead = leads.get(p.key.catalog_number)
    total = sum(x.quantity for x in locs)
    return PartAvailabilityOut(
        catalog_number=p.key.requested, base_catalog_number=p.key.catalog_number, series=p.key.series,
        on_shelf=[x for x in locs if x.quantity > 0], on_shelf_total=total, other_plants=other_list,
        other_series_on_shelf=sum(max(0, r.quantity) for r in p.other_series
                                  if plant_id is None or r.plant_id == plant_id),
        installed_on=installed, installed_total=sum(m.count for m in installed), lifecycle=lifecycle,
        spare_policy=policy, lead_time=lead, summary=shelf_summary(locs, lead),
        other_plants_summary=other_summary(other_list))


# ---- route ------------------------------------------------------------------------------------

@router.post("/parts/availability", response_model=AvailabilityOut)
def parts_availability(body: AvailabilityIn, principal=Depends(require("plant:read"))) -> AvailabilityOut:
    with tenant_db(principal) as s:
        plant_name = None
        if body.plant_id is not None:
            plant_name = store.plants.get(s, body.plant_id).name   # 404 for a missing or other-tenant plant
        parts = store.availability.for_catalog_numbers(s, body.catalog_numbers)
    leads = _lead_times()
    return AvailabilityOut(plant_id=body.plant_id, plant_name=plant_name,
                           items=[part_out(p, body.plant_id, leads) for p in parts])
