"""Deterministic risk scores. A planning signal only; it never says a part is safe to install.

  POST /risk/devices                     (rules:read)  score devices sent in the body, plus a roll-up
  POST /machines/{id}/risk/refresh       (plant:write) score every stored device of a machine and save it
  GET  /machines/{id}/risk               (plant:read)  the latest saved scores with their factors

A refresh reads, in one tenant session (RLS): the machine's devices, each device's confirmed lifecycle
record (``store.catalog.latest_lifecycle``), storeroom stock of the machine's plant (matched by
``parser.match_installed_base``) and failure work orders (``store.work_orders`` +
``rules.failure_history``). Scores come from ``rules.score_device``; same inputs, same scores. No LLM.

The whole machine is scored too (brief 70, ``rules.score_equipment``): the lifecycle of its oem + model
when that is a catalog part of category ``equipment``, its key spare parts (confirmed rows of its OEM
manuals, with their own lifecycle and shelf count), its failure work orders and its criticality. A PLC
cell or uncategorized machine with no model has no machine-level score: its parts are its devices.
The saved ``score`` column is the worse of the machine score and the worst device score.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional, Sequence
from uuid import UUID

import store
from fastapi import APIRouter, Body, Depends, HTTPException
from parser import Match, match_installed_base, normalize_catalog_number
from rules import KeyPart, failure_history, score_device, score_equipment, score_machine
from rules.risk import FAILURE_WINDOW_MONTHS, LIFECYCLE_STATUSES, MachineRisk
from store import risk_scores as _risk_scores  # noqa: F401  (loads store.risk_scores; not in store/__init__ yet)

from ..core.auth import Principal
from ..db import tenant_db
from ..deps import require
from ..schemas.risk import (
    DeviceRiskOut, EquipmentRiskOut, KeyPartOut, MachineRiskOut, RiskDevicesRequest, RiskDevicesResponse,
    RiskRefreshIn,
)

router = APIRouter(tags=["risk"])

PAGE = 200
MAX_MACHINE_DEVICES = 5000      # one refresh scores at most this many devices
DEFAULT_CRITICALITY = 3
COMPONENTS_VERSION = 2       # 2: adds the whole-machine score (brief 70)
NO_OWN_SCORE = frozenset({"plc_cell", "other"})


def get_risk_clock() -> Callable[[], datetime]:
    """Clock for the failure-history window (overridden in tests so scores are reproducible)."""
    return lambda: datetime.now(timezone.utc)


@router.post("/risk/devices", response_model=RiskDevicesResponse,
             dependencies=[Depends(require("rules:read"))])
def risk_devices(body: RiskDevicesRequest) -> RiskDevicesResponse:
    scores = []
    try:
        for item in body.items:
            device = item.device.to_device()
            match = item.match.to_match(device) if item.match else None
            scores.append(score_device(
                device, item.lifecycle_status, match, item.criticality, item.downtime_cost_per_hour,
                firmware_age_years=item.firmware_age_years))
        machine = score_machine(scores)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return RiskDevicesResponse(scores=scores, machine=machine)


# ---- persisted machine risk -----------------------------------------------------------------

def _drain(fetch: Callable[[Optional[str]], Any], limit: Optional[int] = None) -> list:
    out, cursor = [], None
    for _ in range(10_000):  # bounded: a broken cursor cannot loop forever
        page = fetch(cursor)
        out.extend(page.items)
        if limit is not None and len(out) > limit:
            raise HTTPException(422, f"This machine has more than {limit} devices. Risk is refreshed for at most "
                                     f"{limit} devices at once.")
        cursor = page.next_cursor
        if cursor is None:
            break
    return out


def _storeroom_items(s: Any, machine: Any, requested: Optional[list[UUID]]) -> tuple[list[UUID], Optional[list]]:
    """Storerooms to check (requested ones must be in the machine's plant) and their stock; None = none."""
    if requested is None:
        ids = list(store.risk_scores.plant_storeroom_ids(s, machine.id))
    else:
        line = store.lines.get(s, machine.line_id)
        ids = list(dict.fromkeys(requested))
        for sid in ids:
            room = store.storeroom.get(s, sid)
            if str(room.plant_id) != str(line.plant_id):
                raise store.StoreNotFound(f"storeroom {sid} not found in this machine's plant")
    if not ids:
        return [], None
    items: list = []
    for sid in ids:
        items += [r.item for r in _drain(lambda c, sid=sid: store.storeroom.list(s, sid, cursor=c, limit=PAGE))]
    return ids, items


def score_machine_devices(
    stored: Sequence[Any], *, criticality: Optional[int], downtime_cost_per_hour: Optional[float],
    lifecycle: Mapping[UUID, Any], matches: Optional[Mapping[UUID, Match]],
    history: Mapping[UUID, Sequence[Any]], as_of: datetime,
) -> tuple[list[DeviceRiskOut], MachineRisk]:
    """Pure: stored devices + facts -> device scores (highest first) and the machine roll-up."""
    crit = criticality or DEFAULT_CRITICALITY
    downtime = float(downtime_cost_per_hour) if downtime_cost_per_hour is not None else None
    out: list[DeviceRiskOut] = []
    for d in stored:
        rec = lifecycle.get(d.id)
        status = rec.status if rec is not None and rec.status in LIFECYCLE_STATUSES else "unknown"
        h = failure_history(history.get(d.id, ()), as_of=as_of)
        match = matches.get(d.id) if matches is not None else None
        sc = score_device(d.device, status, match, crit, downtime, failure_history=h)
        out.append(DeviceRiskOut(
            **sc.model_dump(), device_id=d.id, lifecycle_status=status,
            lifecycle_source_url=rec.source_url if rec is not None and status != "unknown" else None,
            failures=h.failures, failure_downtime_minutes=h.downtime_minutes))
    out.sort(key=lambda x: (-x.score, x.device_name, str(x.device_id)))
    return out, score_machine(out)


def has_equipment_score(machine: Any) -> bool:
    """A machine gets its own score when it has a model, or a category other than a PLC cell / ``other``.

    A PLC cell (and an uncategorized machine, the default for every machine made before categories) is
    scored through its devices only, exactly as before.
    """
    return bool((getattr(machine, "model", None) or "").strip()) or \
        (getattr(machine, "category", None) or "other") not in NO_OWN_SCORE


def shelf_count(part: Any, items: Optional[Sequence[Any]]) -> int:
    """Usable storeroom count for a key part: same base catalog number, compatible series and manufacturer."""
    if not items:
        return 0
    vendor = (part.manufacturer or "").casefold()
    total = 0
    for it in items:
        base, series = normalize_catalog_number(it.raw_catalog_number or it.catalog_number)
        if base != part.catalog_number:
            continue
        series = it.series or series
        if part.series and series and part.series != series:
            continue
        maker = (it.manufacturer or "").casefold()
        if vendor and maker and vendor != maker:
            continue
        total += max(int(it.qty_on_hand or 0), 0)
    return total


def score_whole_machine(
    machine: Any, *, part_id: Optional[UUID], lifecycle: Optional[Any], key_parts: Sequence[Any],
    part_lifecycle: Mapping[UUID, Any], items: Optional[Sequence[Any]], orders: Sequence[Any], as_of: datetime,
) -> EquipmentRiskOut:
    """Pure: a machine + facts -> its own score with cited factors (rules.score_equipment)."""
    status = lifecycle.status if lifecycle is not None and lifecycle.status in LIFECYCLE_STATUSES else "unknown"
    source = lifecycle.source_url if lifecycle is not None and status != "unknown" else None
    parts_out: list[KeyPartOut] = []
    for kp in key_parts:
        rec = part_lifecycle.get(kp.catalog_part_id)
        kst = rec.status if rec is not None and rec.status in LIFECYCLE_STATUSES else "unknown"
        parts_out.append(KeyPartOut(
            catalog_part_id=kp.catalog_part_id, manufacturer=kp.manufacturer, catalog_number=kp.catalog_number,
            series=kp.series, description=kp.description, lifecycle_status=kst,
            lifecycle_source_url=rec.source_url if rec is not None and kst != "unknown" else None,
            qty_on_shelf=shelf_count(kp, items)))
    h = failure_history(orders, as_of=as_of)
    model = (machine.model or "").strip() or None
    cost = machine.downtime_cost_per_hour
    sc = score_equipment(
        machine.name, model or "", status, lifecycle_source=source,
        key_parts=[KeyPart(catalog_number=p.catalog_number, description=p.description,
                           lifecycle_status=p.lifecycle_status, lifecycle_source=p.lifecycle_source_url,
                           qty_on_shelf=p.qty_on_shelf) for p in parts_out],
        machine_criticality=machine.criticality or DEFAULT_CRITICALITY,
        downtime_cost_per_hour=float(cost) if cost is not None else None, failure_history=h)
    return EquipmentRiskOut(
        **sc.model_dump(), category=getattr(machine, "category", None) or "other", oem=machine.oem, model=model,
        catalog_part_id=part_id, lifecycle_status=status, lifecycle_source_url=source, key_parts=parts_out,
        failures=h.failures, failure_downtime_minutes=h.downtime_minutes)


def _equipment(s: Any, machine: Any, items: Optional[list], as_of: datetime) -> Optional[EquipmentRiskOut]:
    if not has_equipment_score(machine):
        return None
    part = store.risk_scores.equipment_part(s, getattr(machine, "oem", None), getattr(machine, "model", None))
    kparts = store.risk_scores.key_parts(s, machine.id)
    ids = sorted({k.catalog_part_id for k in kparts} | ({part.id} if part else set()), key=str)
    records = store.catalog.latest_lifecycle(s, ids) if ids else {}
    return score_whole_machine(
        machine, part_id=part.id if part else None, lifecycle=records.get(part.id) if part else None,
        key_parts=kparts, part_lifecycle=records, items=items,
        orders=store.risk_scores.machine_history(s, machine.id), as_of=as_of)


def _refresh(s: Any, machine_id: UUID, storeroom_ids: Optional[list[UUID]], as_of: datetime) -> MachineRiskOut:
    machine = store.machines.get(s, machine_id)
    stored = _drain(lambda c: store.devices.list_by_machine(s, machine.id, cursor=c, limit=PAGE),
                    MAX_MACHINE_DEVICES)
    parts = store.risk_scores.resolve_parts(s, stored)
    records = store.catalog.latest_lifecycle(s, sorted(set(parts.values()), key=str)) if parts else {}
    lifecycle = {dev_id: records[p] for dev_id, p in parts.items() if p in records}
    room_ids, items = _storeroom_items(s, machine, storeroom_ids)
    matches = None
    if items is not None:
        found = match_installed_base([d.device for d in stored], items)
        matches = {d.id: m for d, m in zip(stored, found)}
    history = store.work_orders.history_for_devices(s, [d.id for d in stored])
    scores, roll = score_machine_devices(
        stored, criticality=machine.criticality, downtime_cost_per_hour=machine.downtime_cost_per_hour,
        lifecycle=lifecycle, matches=matches, history=history, as_of=as_of)
    equipment = _equipment(s, machine, items, as_of)
    out = MachineRiskOut(
        machine_id=machine.id, computed_at=None, as_of=as_of, failure_window_months=FAILURE_WINDOW_MONTHS,
        weights_version=roll.weights_version, spares_checked=matches is not None, storeroom_ids=room_ids,
        machine=roll, equipment=equipment, scores=scores)
    components = {"version": COMPONENTS_VERSION, **out.model_dump(mode="json", exclude={"machine_id", "computed_at"})}
    worst = max(roll.max_score, equipment.score if equipment else 0)
    saved = store.risk_scores.save(s, machine.id, score=worst, components=components)
    return out.model_copy(update={"computed_at": saved.computed_at})


def _from_saved(machine_id: UUID, saved: Any) -> MachineRiskOut:
    if saved is None:
        return MachineRiskOut(machine_id=machine_id, computed_at=None)
    comp = {k: v for k, v in saved.components.items() if k in MachineRiskOut.model_fields}
    return MachineRiskOut.model_validate({**comp, "machine_id": machine_id, "computed_at": saved.computed_at})


@router.post("/machines/{machine_id}/risk/refresh", response_model=MachineRiskOut)
def refresh_machine_risk(
    machine_id: UUID,
    body: Optional[RiskRefreshIn] = Body(default=None),
    principal: Principal = Depends(require("plant:write")),
    clock: Callable[[], datetime] = Depends(get_risk_clock),
) -> MachineRiskOut:
    as_of = clock()
    with tenant_db(principal) as s:
        return _refresh(s, machine_id, body.storeroom_ids if body else None, as_of)


@router.get("/machines/{machine_id}/risk", response_model=MachineRiskOut)
def get_machine_risk(machine_id: UUID, principal: Principal = Depends(require("plant:read"))) -> MachineRiskOut:
    with tenant_db(principal) as s:
        saved = store.risk_scores.latest(s, machine_id)
    return _from_saved(machine_id, saved)
