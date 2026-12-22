"""Collect the line health inputs from the store in one tenant session (RLS decides what is visible).

Lifecycle: each device's catalog part (``store.risk_scores.resolve_parts``) and its latest lifecycle record
(``store.catalog.latest_lifecycle``); no record reads Unknown. Spares: the stock of the plant's storerooms,
matched with ``parser.match_installed_base`` (exact spares only). Work orders: the line's, last 90 days.
Nothing here writes; nothing here decides (``rules.line_health`` does).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Optional

import store
from parser import match_installed_base
from rules import line_health as lh
from store import pilot as pilot_store

PAGE = 500                    # the store's largest page: fewer round trips on a big storeroom
MAX_LINE_DEVICES = 5000


class LineTooLarge(Exception):
    def __init__(self, limit: int):
        super().__init__(f"This line has more than {limit} devices.")
        self.limit = limit


@dataclass(frozen=True)
class LineContext:
    line_id: Any
    line: str
    plant_id: Any
    plant: str
    pilot: Optional[Any]
    cost_per_hour: float
    cost_source: str


@dataclass(frozen=True)
class Gathered:
    ctx: LineContext
    inputs: lh.LineHealthInputs
    counts: Any                                 # store.pilot.OnboardingCounts
    labels: dict[str, str]                      # evidence id -> what a person recognises


def _drain(fetch: Callable[[Optional[str]], Any], cap: int = 10_000) -> list:
    out, cursor = [], None
    for _ in range(cap):
        page = fetch(cursor)
        out.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    return out


def line_context(s: Any, line_id: Any) -> LineContext:
    line = store.lines.get(s, line_id)
    plant = store.plants.get(s, line.plant_id)
    p = pilot_store.pilot_for_line(s, line.id)
    cost = p.cost_per_hour if p else lh.DEFAULT_COST_PER_HOUR
    src = p.cost_source if p else lh.DEFAULT_COST_SOURCE
    return LineContext(line_id=line.id, line=line.name, plant_id=plant.id, plant=plant.name, pilot=p,
                       cost_per_hour=float(cost), cost_source=src)


def provided(c: Any) -> frozenset:
    """Which onboarding cards have data (the checklist ticks)."""
    have = {"plc": c.plc_devices > 0, "robot_hmi": c.robot_files + c.hmi_alarms > 0, "manuals": c.manuals > 0,
            "spares": c.spare_items > 0, "work_orders": c.work_orders > 0}
    return frozenset(k for k, v in have.items() if v)


def day_bounds(since: date, until: date) -> tuple[datetime, datetime]:
    return (datetime.combine(since, time.min, tzinfo=timezone.utc),
            datetime.combine(until, time.max, tzinfo=timezone.utc))


def orders_in(s: Any, line_id: Any, since: date, until: date,
              labels: Optional[dict[str, str]] = None) -> list[lh.WorkOrderIn]:
    a, b = day_bounds(since, until)
    out = []
    for o in pilot_store.line_work_orders(s, line_id, since=a, until=b):
        if labels is not None and o.external_id:
            labels[f"work_order:{o.id}"] = f"WO {o.external_id}"
        out.append(lh.WorkOrderIn(id=str(o.id), machine_id=str(o.machine_id) if o.machine_id else None,
                                  machine=o.machine, opened_at=o.opened_at, closed_at=o.closed_at,
                                  failure_code=o.failure_code, description=o.description,
                                  downtime_minutes=o.downtime_minutes, type=o.type))
    return out


def gather_line(s: Any, line_id: Any, *, as_of: date, max_devices: int = MAX_LINE_DEVICES,
                ctx: Optional[LineContext] = None) -> Gathered:
    ctx = ctx or line_context(s, line_id)
    counts = pilot_store.onboarding_counts(s, ctx.line_id)
    have = provided(counts)
    facts = pilot_store.line_machines(s, ctx.line_id)
    labels: dict[str, str] = {f"machine:{m.id}": m.name for m in facts}

    room_ids: list = []
    if facts:
        room_ids = list(store.risk_scores.plant_storeroom_ids(s, facts[0].id))
    items: Optional[list] = None
    if room_ids:
        items = []
        for sid in room_ids:
            items += [r.item for r in _drain(lambda c, sid=sid: store.storeroom.list(s, sid, cursor=c, limit=PAGE))]
    spares_checked = items is not None and "spares" in have

    parts: list[lh.PartIn] = []
    budget = max_devices
    by_machine: dict = {}                       # one query for the line's devices, not one per machine
    for d in store.search_index.devices_for_machines(s, [m.id for m in facts]):
        by_machine.setdefault(d.machine_id, []).append(d)
    if sum(len(by_machine.get(m.id, [])) for m in facts) > budget:
        raise LineTooLarge(max_devices)
    every = [d for m in facts for d in by_machine.get(m.id, [])]
    resolved = store.risk_scores.resolve_parts(s, every) if every else {}      # the whole line at once, not per machine
    records = store.catalog.latest_lifecycle(s, sorted(set(resolved.values()), key=str)) if resolved else {}
    for m in facts:
        stored = by_machine.get(m.id, [])
        if not stored:
            continue
        matches = {}
        if spares_checked:
            matches = {d.id: x for d, x in zip(stored, match_installed_base([d.device for d in stored], items))}
        for d in stored:
            rec = records.get(resolved.get(d.id)) if resolved.get(d.id) else None
            status = rec.status if rec is not None and rec.status in lh.LIFECYCLE_STATUSES else "unknown"
            mt = matches.get(d.id)
            on_shelf = None
            if spares_checked:
                on_shelf = mt.qty_available if mt is not None and mt.match_type == "exact" else 0
            parts.append(lh.PartIn(device_id=str(d.id), machine_id=str(m.id), machine=m.name, device_name=d.device.name,
                                   catalog_number=d.device.catalog_number, lifecycle_status=status,
                                   lifecycle_source=rec.source_url if rec is not None and status != "unknown" else None,
                                   spares_on_shelf=on_shelf))
            labels[f"device:{d.id}"] = f"{m.name} / {d.device.name}"

    since = as_of - timedelta(days=lh.WINDOW_DAYS)
    orders = orders_in(s, ctx.line_id, since, as_of, labels)
    inputs = lh.LineHealthInputs(
        line=ctx.line, as_of=as_of, cost_per_hour=ctx.cost_per_hour, cost_source=ctx.cost_source,
        machines=tuple(lh.MachineIn(id=str(m.id), name=m.name, pm_tasks=m.pm_tasks, manuals=m.manuals,
                                    fault_codes=m.fault_codes) for m in facts),
        parts=tuple(parts), work_orders=tuple(orders), provided=have if spares_checked else have - {"spares"})
    return Gathered(ctx=ctx, inputs=inputs, counts=counts, labels=labels)


__all__ = ["Gathered", "LineContext", "LineTooLarge", "day_bounds", "gather_line", "line_context",
           "orders_in", "provided"]
