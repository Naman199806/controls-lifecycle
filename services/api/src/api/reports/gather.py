"""Collect report inputs from the store inside one tenant session (RLS decides what is visible).

A plant or machine that the caller's tenant cannot see raises ``store.StoreNotFound`` (404).
Lifecycle facts come from a pluggable lookup: the store has no tenant-side "latest lifecycle record
per catalog part" read yet (see the PR's integration notes), so the default lookup uses
``store.catalog.latest_lifecycle`` when it exists and otherwise reports every device as Unknown.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence
from uuid import UUID

import store
from parser import match_installed_base

from .build import DeviceInput, MachineData
from .model import LifecycleFact

PAGE = 200
# Hard ceiling per report; a bigger plant is exported per machine.
MAX_REPORT_DEVICES = 5000

LifecycleLookup = Callable[[Any, Sequence[Any]], Mapping[UUID, LifecycleFact]]


class ReportTooLarge(Exception):
    def __init__(self, limit: int):
        super().__init__(f"This report has more than {limit} devices. Export it per machine instead.")
        self.limit = limit


@dataclass(frozen=True)
class Gathered:
    plant_name: str
    scope_name: str
    machine_name: Optional[str]
    machines: list[MachineData]


def _drain(fetch: Callable[[Optional[str]], Any]) -> list:
    out, cursor = [], None
    for _ in range(10_000):  # bounded: a broken cursor cannot loop forever
        page = fetch(cursor)
        out.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    return out


def store_lifecycle_lookup(s: Any, stored: Sequence[Any]) -> Mapping[UUID, LifecycleFact]:
    """Latest lifecycle record per catalog part, read through the tenant session.

    Expects ``store.catalog.latest_lifecycle(s, part_ids) -> {part_id: LifecycleRecord}`` (proposed in
    the PR integration notes). Until the store offers it, every device reads Unknown, never a guess.
    """
    fn = getattr(store.catalog, "latest_lifecycle", None)
    part_ids = sorted({d.catalog_part_id for d in stored if getattr(d, "catalog_part_id", None)}, key=str)
    if fn is None or not part_ids:
        return {}
    records = fn(s, part_ids)
    out: dict[UUID, LifecycleFact] = {}
    for d in stored:
        part = getattr(d, "catalog_part_id", None)
        rec = records.get(part) if part else None
        if rec is not None:
            out[d.id] = LifecycleFact(status=rec.status, source_url=rec.source_url, checked_on=rec.checked_on)
    return out


def _storeroom_items(s: Any, plant_id: UUID, storeroom_ids: Iterable[UUID]) -> Optional[list]:
    ids = list(dict.fromkeys(storeroom_ids))
    if not ids:
        return None
    items: list = []
    for sid in ids:
        room = store.storeroom.get(s, sid)
        if str(room.plant_id) != str(plant_id):
            raise store.StoreNotFound(f"storeroom {sid} not found in this plant")
        items += [r.item for r in _drain(lambda c, sid=sid: store.storeroom.list(s, sid, cursor=c, limit=PAGE))]
    return items


def _machine_data(s: Any, machine: Any, line_name: str, items: Optional[list], lookup: LifecycleLookup,
                  budget: list[int]) -> MachineData:
    stored = _drain(lambda c: store.devices.list_by_machine(s, machine.id, cursor=c, limit=PAGE))
    budget[0] -= len(stored)
    if budget[0] < 0:
        raise ReportTooLarge(MAX_REPORT_DEVICES)
    facts = lookup(s, stored)
    devices = [DeviceInput(d.device, facts.get(d.id) or LifecycleFact.unknown()) for d in stored]
    matches = None
    if items is not None:
        matches = {m.device_name: m for m in match_installed_base([d.device for d in stored], items)}
    downtime = machine.downtime_cost_per_hour
    return MachineData(name=machine.name, line_name=line_name, criticality=machine.criticality,
                       downtime_cost_per_hour=float(downtime) if downtime is not None else None,
                       devices=devices, matches=matches)


def gather_machine(s: Any, machine_id: UUID, *, storeroom_ids: Iterable[UUID] = (),
                   lookup: LifecycleLookup = store_lifecycle_lookup,
                   max_devices: int = MAX_REPORT_DEVICES) -> Gathered:
    machine = store.machines.get(s, machine_id)
    line = store.lines.get(s, machine.line_id)
    plant = store.plants.get(s, line.plant_id)
    items = _storeroom_items(s, plant.id, storeroom_ids)
    md = _machine_data(s, machine, line.name, items, lookup, [max_devices])
    return Gathered(plant_name=plant.name, scope_name=machine.name, machine_name=machine.name, machines=[md])


def gather_plant(s: Any, plant_id: UUID, *, storeroom_ids: Iterable[UUID] = (),
                 lookup: LifecycleLookup = store_lifecycle_lookup,
                 max_devices: int = MAX_REPORT_DEVICES) -> Gathered:
    plant = store.plants.get(s, plant_id)
    items = _storeroom_items(s, plant.id, storeroom_ids)
    budget = [max_devices]
    machines: list[MachineData] = []
    for line in _drain(lambda c: store.lines.list(s, plant_id=plant.id, cursor=c, limit=PAGE)):
        for m in _drain(lambda c, lid=line.id: store.machines.list(s, line_id=lid, cursor=c, limit=PAGE)):
            machines.append(_machine_data(s, m, line.name, items, lookup, budget))
    return Gathered(plant_name=plant.name, scope_name=plant.name, machine_name=None, machines=machines)


__all__ = [
    "MAX_REPORT_DEVICES", "Gathered", "LifecycleLookup", "ReportTooLarge", "gather_machine", "gather_plant",
    "store_lifecycle_lookup",
]
