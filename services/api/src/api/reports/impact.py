"""Read a line's stops and work orders from the store and hand them to ``rules.impact`` (brief 140).

The one place the API turns stored rows into the impact rule's inputs, so the pilot tracker, the pilot report and
project impact feed the rule the same way. Read-only; no LLM.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Optional

from rules import impact
from rules import line_health as lh

from .line_health.gather import day_bounds, orders_in


def stops_from_events(events: Iterable[Any]) -> list[impact.ImpactStop]:
    """Unplanned stops from the MES / PLC stop log (``store.kpis`` events). Planned stops are not downtime."""
    return [impact.ImpactStop(start=e.started_at, end=e.ended_at,
                              machine=str(e.machine_id) if e.machine_id else None, fault_code=e.reason_code,
                              ref=f"{e.source_file or 'MES import'} row {e.source_row}")
            for e in events if not e.planned]


def orders_from_work_orders(orders: Iterable[lh.WorkOrderIn]) -> list[impact.ImpactWorkOrder]:
    return [impact.ImpactWorkOrder(id=o.id, machine=o.machine_id or o.machine, opened_at=o.opened_at,
                                   closed_at=o.closed_at, failure_code=o.failure_code,
                                   downtime_minutes=o.downtime_minutes, type=o.type) for o in orders]


def plant_cost(cost_per_hour: Optional[float], cost_source: Optional[str]) -> tuple[Optional[float], Optional[str]]:
    """The pilot's cost of downtime counts as the plant's own figure only when someone changed the default."""
    if cost_per_hour is None or cost_per_hour <= 0 or (cost_source or "") == lh.DEFAULT_COST_SOURCE:
        return None, None
    return float(cost_per_hour), cost_source


def line_impact(s: Any, line_id: Any, *, baseline: impact.ImpactWindow, pilot: impact.ImpactWindow,
                cost_per_hour: Optional[float] = None, cost_source: Optional[str] = None) -> impact.ImpactResult:
    """``rules.impact`` over the line's stop log (if any) and its work orders for the two windows."""
    from store import downtime as downtime_read  # not re-exported by store/__init__

    lo, hi = day_bounds(baseline.start, pilot.end)
    records = downtime_read.line_records(s, line_id, lo, hi)
    events = records.events
    orders = orders_in(s, line_id, baseline.start, pilot.end)
    log = None if records.log_first is None else (records.log_first, records.log_until or records.log_first)
    cph, src = plant_cost(cost_per_hour, cost_source)
    return impact.compute(baseline=baseline, pilot=pilot, stops=stops_from_events(events),
                          work_orders=orders_from_work_orders(orders), plant_cost_per_hour=cph,
                          plant_cost_source=src, log_extent=log)


def pilot_impact(s: Any, line_id: Any, *, start: date, as_of: date, cost_per_hour: Optional[float],
                 cost_source: Optional[str]) -> impact.ImpactResult:
    """The goal's number for a pilot: the 30 days before ``start`` against the pilot's first 30 days."""
    b, p = impact.pilot_windows(start, as_of)
    return line_impact(s, line_id, baseline=b, pilot=p, cost_per_hour=cost_per_hour, cost_source=cost_source)


__all__ = ["line_impact", "orders_from_work_orders", "pilot_impact", "plant_cost", "stops_from_events"]
