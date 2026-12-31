"""What the line assistant may look at: a bounded, read-only snapshot of one line, loaded by the caller.

The API loads it from the store (``ai`` never imports ``store``). Everything is plain data; the one
callable, ``machine_tools``, runs brief 73's troubleshooting tools for one machine and is injected by the
caller (one AI feature never imports another).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional


@dataclass(frozen=True)
class Citation:
    """One source a number or claim links to. ``id`` is what tool results carry as ``source_id``."""
    id: str
    kind: str             # kpi | loss | event | flag | param | work_order | part | risk | proposal | alarm | machine
    #                       | fault_code | manual | plc (the last three from the machine troubleshooting tools)
    label: str            # what a person reads: "OEE 2026-12-01 to 2026-12-02"
    href: Optional[str] = None


@dataclass(frozen=True)
class MachineRef:
    id: str
    name: str
    category: Optional[str] = None
    oem: Optional[str] = None
    model: Optional[str] = None
    risk_score: Optional[int] = None      # last saved risk score (rules.risk), if any


@dataclass(frozen=True)
class ProductionRun:
    id: str
    machine_id: Optional[str]
    shift: Optional[str]
    start: datetime
    end: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    source_ref: str = ""                  # "mes.csv row 4"


@dataclass(frozen=True)
class DowntimeEvent:
    id: str
    machine_id: Optional[str]             # None: the whole line stopped
    start: datetime
    end: datetime
    planned: bool
    reason_code: Optional[str]
    reason_text: Optional[str]
    source_ref: str = ""


@dataclass(frozen=True)
class ProcessParam:
    id: str
    machine_id: str
    name: str
    unit: Optional[str]
    status: str                           # rules.spc status as stored: in_control | drifting | out_of_spec | ...
    cpk: Optional[float] = None
    flag_count: int = 0
    last_value: Optional[float] = None
    lsl: Optional[float] = None
    usl: Optional[float] = None


@dataclass(frozen=True)
class ProcessFlag:
    id: str
    machine_id: str
    parameter_id: str
    parameter_name: str
    kind: str                             # spc_rule | out_of_spec
    rule_id: str                          # nelson_N | above_usl | below_lsl
    title: str
    start: datetime
    end: datetime
    citation: str                         # the rule's cited source (rules.spc)
    unit: Optional[str] = None
    peak: Optional[float] = None
    limit_value: Optional[float] = None


@dataclass(frozen=True)
class WorkOrder:
    id: str                               # external id from the CMMS export
    machine_id: str
    opened_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    description: Optional[str] = None
    failure_code: Optional[str] = None
    downtime_minutes: Optional[int] = None
    type: Optional[str] = None
    part_ref: Optional[str] = None


@dataclass(frozen=True)
class SparePart:
    machine_id: str
    catalog_number: str
    description: Optional[str] = None
    manufacturer: Optional[str] = None
    lifecycle_status: str = "unknown"     # rules.risk LIFECYCLE_STATUSES
    lifecycle_source_url: Optional[str] = None
    qty_on_shelf: Optional[int] = None    # None: no storeroom checked


@dataclass(frozen=True)
class Proposal:
    id: str
    title: str
    category: str
    horizon: str
    status: str                           # draft | accepted | rejected | done
    loss_label: str
    payback: dict[str, Any]               # rules.payback.PaybackResult as JSON: the only money the assistant states
    machine_id: Optional[str] = None
    calculator_version: str = ""


@dataclass(frozen=True)
class RobotAlarm:
    machine_id: str
    code: str
    text: str
    occurred_at: str                      # ISO 8601 as exported
    severity: Optional[str] = None


# (machine_id, tool name, args) -> (tool result, citations for its source_ids). Brief 73's tools.
MachineTools = Callable[[str, str, dict[str, Any]], tuple[dict[str, Any], list[Citation]]]


@dataclass
class LineContext:
    line_id: str
    line_name: str
    now: datetime
    plant_name: Optional[str] = None
    machines: list[MachineRef] = field(default_factory=list)
    runs: list[ProductionRun] = field(default_factory=list)
    events: list[DowntimeEvent] = field(default_factory=list)
    params: list[ProcessParam] = field(default_factory=list)
    flags: list[ProcessFlag] = field(default_factory=list)
    work_orders: list[WorkOrder] = field(default_factory=list)
    parts: list[SparePart] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    alarms: list[RobotAlarm] = field(default_factory=list)
    machine_tools: Optional[MachineTools] = None
    records: Any = None                 # ``rules.downtime.LineRecords`` of the lookback (brief 357)
    unread: tuple = ()                  # stretches with parts made while not read (brief 383)

    def machine_name(self, machine_id: Optional[str]) -> Optional[str]:
        if machine_id is None:
            return None
        return next((m.name for m in self.machines if m.id == machine_id), machine_id)


__all__ = ["Citation", "DowntimeEvent", "LineContext", "MachineRef", "MachineTools", "ProcessFlag", "ProcessParam",
           "ProductionRun", "Proposal", "RobotAlarm", "SparePart", "WorkOrder"]
