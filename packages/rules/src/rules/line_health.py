"""Line health (brief 107): the deterministic report a pilot line gets on day one.

Sections, each number cited to the rows it came from (``evidence`` ids such as ``device:<id>``,
``work_order:<id>``, ``machine:<id>``):

* obsolete parts: installed devices whose lifecycle record says Discontinued or End of Life, and how
  many of those have no usable spare on the shelf (only when a spares list was provided: never guessed);
* repeat faults: failure work orders opened in the last ``WINDOW_DAYS`` days, grouped per machine by
  ``rules.repeat_faults`` (brief 118): the order's failure code, else a fault code written in the text
  ("SRVO-062", "F004"), else a confirmed entry of the plant's failure-code map, else the normalised
  description (synonyms folded, similar wording joined); two or more is a repeat. Hours lost are the recorded
  downtime minutes; cost is hours x the line's cost of downtime per hour;
* history (brief 118): when the caller says where the work-order history starts (``history_from``), how many
  days before ``as_of`` it covers, and a fixed note when that is fewer than ``WINDOW_DAYS``: the report uses
  what is there and says so;
* PM gaps: machines with failures in the window and no active PM task;
* knowledge gaps: machines with no manual or no fault codes;
* one headline sentence, always one of ``HEADLINE_TEMPLATES`` filled with the numbers above.
  Never written by an AI.

Pure: no clock (``as_of`` is an input), no I/O, no LLM. Inputs are sorted before anything is summed,
so the same inputs give the same report in any order. A lifecycle status of Unknown is never counted
as safe or as obsolete: it is listed apart. Nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Mapping, Optional, Sequence

from . import downtime
from . import repeat_faults as rf

METHOD_VERSION = "line-health-2026-12c"
WINDOW_DAYS = 90
REPEAT_MIN = 2
OBSOLETE = ("discontinued", "end_of_life")
LIFECYCLE_STATUSES = ("active", "active_mature", "end_of_life", "discontinued", "unknown")
#: The onboarding cards, in checklist order. ``missing`` lists the ones not provided.
INPUTS = ("plc", "robot_hmi", "manuals", "spares", "work_orders")
INPUT_LABELS = {"plc": "PLC project", "robot_hmi": "Robot / HMI backups", "manuals": "Manuals",
                "spares": "Spares list", "work_orders": "CMMS work-order export"}
DEFAULT_COST_PER_HOUR = 25_000.0
DEFAULT_COST_SOURCE = ("Racklore default for a high-volume line (industry surveys put unplanned downtime "
                       "at about $25K an hour). Replace it with your plant's own figure.")
MAX_ROWS = 25                       # rows per section in the report (totals always count everything)

#: Fixed sentences. The headline is always one of these, filled with numbers from the sections.
HEADLINE_TEMPLATES: dict[str, str] = {
    "obsolete_no_spare_and_faults": (
        "{no_spare} discontinued or end-of-life {parts_word} with no spare on a line that costs {rate} an hour, "
        "and repeat faults cost {hours} hours ({cost}) in the last {days} days."),
    "obsolete_no_spare": (
        "{no_spare} discontinued or end-of-life {parts_word} with no spare on a line that costs {rate} an hour."),
    "obsolete_spares_unchecked": (
        "{installed} discontinued or end-of-life {parts_word} installed on a line that costs {rate} an hour. "
        "Add the spares list to see which have no spare."),
    "repeat_faults": (
        "Repeat faults cost {hours} hours ({cost}) in the last {days} days on a line that costs {rate} an hour."),
    "nothing_found": (
        "No discontinued or end-of-life parts without a spare and no repeat faults in the files provided."),
    "no_data": "Add a PLC project or a work-order export to build the line health report.",
}

#: Fixed sentences about how much work-order history the report rests on (brief 118).
HISTORY_TEMPLATES: dict[str, str] = {
    "short": ("The work-order history covers {days} {days_word} before {as_of} (from {first}); a full baseline "
              "needs {window}. The report uses those {days} {days_word}."),
    "full": "The work-order history covers {days} days before {as_of} (from {first}); the {window}-day window is full.",
    "none": "The work-order history has no work orders on or before {as_of}.",
}

_STATUS_RANK = {"discontinued": 0, "end_of_life": 1}


# ---- inputs ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class MachineIn:
    id: str
    name: str
    pm_tasks: int = 0                  # active PM tasks
    manuals: int = 0                   # manuals attached to the machine
    fault_codes: int = 0               # confirmed fault codes (machine or its model)


@dataclass(frozen=True)
class PartIn:
    device_id: str
    machine_id: str
    machine: str
    device_name: str
    catalog_number: str
    lifecycle_status: str
    lifecycle_source: Optional[str]
    spares_on_shelf: Optional[int]     # usable exact spares; None when no spares list was checked


@dataclass(frozen=True)
class WorkOrderIn:
    id: str
    machine_id: Optional[str]          # None while the work order is not matched to a machine
    machine: Optional[str]             # machine name, or the CMMS asset label when unmatched
    opened_at: datetime
    closed_at: Optional[datetime]
    failure_code: Optional[str]
    description: Optional[str]
    downtime_minutes: Optional[int]
    type: str                          # corrective | preventive | inspection | other
    part_refs: tuple[str, ...] = ()    # catalog numbers named on the order (brief 118)

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective" or (bool(self.failure_code) and self.type not in ("preventive", "inspection"))


@dataclass(frozen=True)
class LineHealthInputs:
    line: str
    machines: Sequence[MachineIn]
    parts: Sequence[PartIn]
    work_orders: Sequence[WorkOrderIn]
    cost_per_hour: float
    cost_source: str
    as_of: date
    provided: frozenset = frozenset()   # which of INPUTS the line has
    fault_map: Sequence[rf.CodeMapEntry] = ()   # the plant's confirmed failure-code map (brief 118)
    history_from: Optional[date] = None         # first day of the work-order history, when known


# ---- outputs --------------------------------------------------------------------------------

@dataclass(frozen=True)
class ObsoletePart:
    device_id: str
    machine_id: str
    machine: str
    device_name: str
    catalog_number: str
    lifecycle_status: str
    lifecycle_source: Optional[str]
    spares_on_shelf: Optional[int]
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class ObsoleteSection:
    installed: int
    no_spare: Optional[int]            # None when no spares list was checked
    spares_checked: bool
    unknown: int
    rows: tuple[ObsoletePart, ...]
    evidence: tuple[str, ...]
    no_spare_evidence: tuple[str, ...]
    unknown_evidence: tuple[str, ...]


@dataclass(frozen=True)
class RepeatFault:
    machine_id: Optional[str]
    machine: str
    fault: str                         # normalised failure code, or the normalised description
    by: str                            # "failure_code" | "description"
    occurrences: int
    hours_lost: float
    cost: int
    without_downtime: int              # occurrences with no downtime recorded (count 0 hours)
    first_opened: date
    last_opened: date
    evidence: tuple[str, ...]
    basis: str = "failure_code"        # rules.repeat_faults.BASES
    label: str = ""                    # what a person reads ("SRVO-062", "comms loss hmi")
    parts: tuple[str, ...] = ()        # catalog numbers named on the orders
    suggested_code: Optional[str] = None   # description groups: a failure code a person may confirm


@dataclass(frozen=True)
class FaultSection:
    window_days: int
    since: date
    until: date
    failures: int
    rows: tuple[RepeatFault, ...]
    total_hours: float
    total_cost: int
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class PmGap:
    machine_id: str
    machine: str
    failures: int
    hours_lost: float
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class KnowledgeGap:
    machine_id: str
    machine: str
    missing: tuple[str, ...]           # "manual", "fault_codes"
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Headline:
    template_id: str
    text: str
    values: dict[str, Any] = field(hash=False, compare=True)


@dataclass(frozen=True)
class Kpis:
    since: date
    until: date
    failures: int
    downtime_hours: float
    mttr_hours: Optional[float]
    repeat_faults: int
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class History:
    first: date                        # first day of the work-order history
    days: int                          # days it covers before as_of
    enough: bool                       # days >= WINDOW_DAYS
    template_id: str                   # short | full | none
    text: str


@dataclass(frozen=True)
class LineHealth:
    line: str
    as_of: date
    cost_per_hour: float
    cost_source: str
    machines: int
    obsolete: ObsoleteSection
    faults: FaultSection
    pm_gaps: tuple[PmGap, ...]
    knowledge_gaps: tuple[KnowledgeGap, ...]
    kpis: Kpis
    headline: Headline
    missing: tuple[str, ...]
    method: tuple[str, ...]
    method_version: str = METHOD_VERSION
    history: Optional[History] = None

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(self)


def _jsonable(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    return obj


# ---- formatting -----------------------------------------------------------------------------

def _round(v: float, places: int) -> float:
    q = Decimal(1).scaleb(-places)
    return float(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def _trim(d: Decimal) -> str:
    s = format(d, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def format_money(value: float) -> str:
    """$950, $25K, $87.5K, $1.25M (half up; trailing zeros dropped)."""
    v = Decimal(str(value))
    if abs(v) >= 1_000_000:
        return "$" + _trim((v / 1_000_000).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) + "M"
    if abs(v) >= 1_000:
        return "$" + _trim((v / 1_000).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) + "K"
    return "$" + _trim(v.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_hours(value: float) -> str:
    return _trim(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _day(d: datetime) -> date:
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).date()


def _window(as_of: date, days: int = WINDOW_DAYS) -> tuple[date, date]:
    return as_of - timedelta(days=days), as_of


def _in_window(o: WorkOrderIn, since: date, until: date) -> bool:
    return since <= _day(o.opened_at) <= until


def _failures(orders: Sequence[WorkOrderIn], since: date, until: date) -> list[WorkOrderIn]:
    return sorted((o for o in orders if o.is_failure and _in_window(o, since, until)),
                  key=lambda o: (o.opened_at.isoformat(), o.id))


def _groups(fails: Sequence[WorkOrderIn],
            fault_map: Sequence[rf.CodeMapEntry] = ()) -> list[tuple[rf.FaultGroup, list[WorkOrderIn]]]:
    by_id = {o.id: o for o in fails}
    return [(g, [by_id[i] for i in g.order_ids]) for g in rf.group_orders(fails, code_map=fault_map)]


def _order_minutes(orders: Sequence[WorkOrderIn]) -> dict[str, float]:
    """Minutes of each failure work order as ``rules.downtime`` counts them (brief 364): recorded downtime, else open
    to close at most 8 hours, and one machine's overlapping orders once. An order that cannot be timed is absent."""
    by_machine: dict[str, list[WorkOrderIn]] = {}
    for o in orders:                       # an unmatched order has no machine to share time with
        by_machine.setdefault(o.machine_id or f"order:{o.id}", []).append(o)
    return {x.id: (x.ended_at - x.started_at).total_seconds() / 60.0
            for group in by_machine.values() for x in downtime.order_stops(group)}


def _hours(orders: Sequence[WorkOrderIn], minutes: Mapping[str, float]) -> float:
    return _round(sum(minutes.get(o.id, 0.0) for o in orders) / 60.0, 2)


def _wo_ev(orders: Sequence[WorkOrderIn]) -> tuple[str, ...]:
    return tuple(f"work_order:{o.id}" for o in sorted(orders, key=lambda o: (o.opened_at.isoformat(), o.id)))


# ---- sections -------------------------------------------------------------------------------

def compute_kpis(orders: Sequence[WorkOrderIn], *, since: date, until: date,
                 fault_map: Sequence[rf.CodeMapEntry] = ()) -> Kpis:
    """Downtime hours, time to repair (downtime divided by stops, ``rules.downtime``) and repeat faults, by work
    orders alone."""
    fails = _failures(orders, since, until)
    minutes = _order_minutes(fails)
    mttr = _round(sum(sorted(minutes.values())) / len(minutes) / 60.0, 2) if minutes else None
    repeats = sum(1 for _, v in _groups(fails, fault_map) if len(v) >= REPEAT_MIN)
    return Kpis(since=since, until=until, failures=len(fails), downtime_hours=_hours(fails, minutes), mttr_hours=mttr,
                repeat_faults=repeats, evidence=_wo_ev(fails))


def _obsolete(parts: Sequence[PartIn], spares_checked: bool) -> ObsoleteSection:
    obs = [p for p in parts if p.lifecycle_status in OBSOLETE]
    unknown = sorted((p for p in parts if p.lifecycle_status not in LIFECYCLE_STATUSES or p.lifecycle_status == "unknown"),
                     key=lambda p: (p.machine, p.device_name, p.device_id))
    no_spare = [p for p in obs if spares_checked and not (p.spares_on_shelf or 0) > 0]
    obs.sort(key=lambda p: (0 if p in no_spare else 1, _STATUS_RANK[p.lifecycle_status], p.machine,
                            p.device_name, p.device_id))
    rows = tuple(ObsoletePart(device_id=p.device_id, machine_id=p.machine_id, machine=p.machine,
                              device_name=p.device_name, catalog_number=p.catalog_number,
                              lifecycle_status=p.lifecycle_status, lifecycle_source=p.lifecycle_source,
                              spares_on_shelf=p.spares_on_shelf if spares_checked else None,
                              evidence=(f"device:{p.device_id}",)) for p in obs)
    return ObsoleteSection(
        installed=len(obs), no_spare=len(no_spare) if spares_checked else None, spares_checked=spares_checked,
        unknown=len(unknown), rows=rows, evidence=tuple(sorted(f"device:{p.device_id}" for p in obs)),
        no_spare_evidence=tuple(sorted(f"device:{p.device_id}" for p in no_spare)),
        unknown_evidence=tuple(f"device:{p.device_id}" for p in unknown))


def _faults(orders: Sequence[WorkOrderIn], rate: float, as_of: date,
            fault_map: Sequence[rf.CodeMapEntry] = ()) -> FaultSection:
    since, until = _window(as_of)
    fails = _failures(orders, since, until)
    minutes = _order_minutes(fails)
    rows: list[RepeatFault] = []
    for g, group in _groups(fails, fault_map):
        if len(group) < REPEAT_MIN:
            continue
        hours = _hours(group, minutes)
        rows.append(RepeatFault(
            machine_id=g.machine_id, machine=g.machine, fault=g.key, by=g.by, occurrences=len(group),
            hours_lost=hours, cost=int(_round(hours * rate, 0)),
            without_downtime=sum(1 for o in group if o.downtime_minutes is None),
            first_opened=_day(group[0].opened_at), last_opened=_day(group[-1].opened_at), evidence=_wo_ev(group),
            basis=g.basis, label=g.label, parts=g.parts,
            suggested_code=rf.suggest_code(g.words) if g.basis == "description" else None))
    rows.sort(key=lambda r: (-r.hours_lost, -r.occurrences, r.machine, r.fault))
    total_hours = _round(sum(r.hours_lost for r in rows), 2)
    ev = tuple(sorted({e for r in rows for e in r.evidence}))
    return FaultSection(window_days=WINDOW_DAYS, since=since, until=until, failures=len(fails), rows=tuple(rows),
                        total_hours=total_hours, total_cost=int(_round(total_hours * rate, 0)), evidence=ev)


def _pm_gaps(machines: Sequence[MachineIn], orders: Sequence[WorkOrderIn], as_of: date) -> tuple[PmGap, ...]:
    since, until = _window(as_of)
    by_machine: dict[str, list[WorkOrderIn]] = defaultdict(list)
    for o in _failures(orders, since, until):
        if o.machine_id is not None:
            by_machine[o.machine_id].append(o)
    minutes = _order_minutes([o for group in by_machine.values() for o in group])
    out = [PmGap(machine_id=m.id, machine=m.name, failures=len(by_machine[m.id]), hours_lost=_hours(by_machine[m.id], minutes),
                 evidence=(f"machine:{m.id}", *_wo_ev(by_machine[m.id])))
           for m in machines if m.pm_tasks <= 0 and by_machine.get(m.id)]
    return tuple(sorted(out, key=lambda g: (-g.hours_lost, -g.failures, g.machine, g.machine_id)))


def _knowledge_gaps(machines: Sequence[MachineIn]) -> tuple[KnowledgeGap, ...]:
    out = []
    for m in sorted(machines, key=lambda m: (m.name, m.id)):
        missing = tuple(x for x, n in (("manual", m.manuals), ("fault_codes", m.fault_codes)) if n <= 0)
        if missing:
            out.append(KnowledgeGap(machine_id=m.id, machine=m.name, missing=missing, evidence=(f"machine:{m.id}",)))
    return tuple(out)


def _headline(obs: ObsoleteSection, faults: FaultSection, rate: float, has_data: bool) -> Headline:
    common = {"rate": format_money(rate), "days": faults.window_days, "hours": format_hours(faults.total_hours),
              "cost": format_money(faults.total_cost)}
    has_faults = bool(faults.rows)
    if obs.spares_checked and obs.no_spare:
        tid = "obsolete_no_spare_and_faults" if has_faults else "obsolete_no_spare"
        values = {**common, "no_spare": obs.no_spare, "parts_word": "part" if obs.no_spare == 1 else "parts"}
    elif not obs.spares_checked and obs.installed:
        tid = "obsolete_spares_unchecked"
        values = {**common, "installed": obs.installed, "parts_word": "part" if obs.installed == 1 else "parts"}
    elif has_faults:
        tid, values = "repeat_faults", common
    elif has_data:
        tid, values = "nothing_found", {}
    else:
        tid, values = "no_data", {}
    return Headline(template_id=tid, text=HEADLINE_TEMPLATES[tid].format(**values), values=values)


def _method(rate: float, source: str) -> tuple[str, ...]:
    return (
        "Obsolete parts are installed devices whose latest lifecycle record says Discontinued or End of Life. "
        "Each status shows its source. Unknown means not researched yet; it is listed apart and never counted "
        "as safe.",
        "No spare means no usable exact spare on the shelf of the plant's storeroom. Without a spares list this "
        "is not claimed.",
        f"Repeat faults are failure work orders opened in the last {WINDOW_DAYS} days, grouped per machine by "
        "their failure code, else a fault code written in the description (SRVO-062, F004), else the plant's "
        "confirmed failure-code map, else the description (synonyms folded, similar wording joined); "
        f"{REPEAT_MIN} or more is a repeat. Preventive and inspection orders never count as failures.",
        "Hours lost count work orders alone, as the downtime rule times them: the recorded downtime minutes, else "
        "open to close (at most 8 hours), and one machine's overlapping orders once. "
        f"Cost is hours x the line's cost of downtime ({format_money(rate)} an hour; source: {source}).",
        "PM gaps are machines with failures in the window and no active PM task. Knowledge gaps are machines "
        "with no manual or no confirmed fault codes.",
        "The headline is one of a fixed set of sentences filled with the numbers above. It is never written "
        "by an AI. This report never says a part is compatible or safe to install.",
        f"Method version {METHOD_VERSION}. The same inputs always give the same report.",
    )


def history_note(first: Optional[date], as_of: date, window: int = WINDOW_DAYS) -> Optional[History]:
    """How much work-order history the report rests on (``first``: its first day). None when unknown."""
    if first is None:
        return None
    if first > as_of:
        return History(first=first, days=0, enough=False, template_id="none",
                       text=HISTORY_TEMPLATES["none"].format(as_of=as_of.isoformat()))
    days = (as_of - first).days
    tid = "full" if days >= window else "short"
    text = HISTORY_TEMPLATES[tid].format(days=days, days_word="day" if days == 1 else "days",
                                         as_of=as_of.isoformat(), first=first.isoformat(), window=window)
    return History(first=first, days=days, enough=days >= window, template_id=tid, text=text)


def line_health(inp: LineHealthInputs) -> LineHealth:
    rate = float(inp.cost_per_hour)
    if not rate >= 0:
        raise ValueError("cost_per_hour must be zero or more")
    unknown_inputs = set(inp.provided) - set(INPUTS)
    if unknown_inputs:
        raise ValueError(f"unknown inputs {sorted(unknown_inputs)}; expected some of {list(INPUTS)}")
    machines = tuple(sorted(inp.machines, key=lambda m: (m.name, m.id)))
    spares_checked = "spares" in inp.provided
    obs = _obsolete(inp.parts, spares_checked)
    fmap = tuple(inp.fault_map)
    faults = _faults(inp.work_orders, rate, inp.as_of, fmap)
    since, until = _window(inp.as_of)
    has_data = bool(inp.parts) or bool(inp.work_orders) or bool({"plc", "work_orders"} & set(inp.provided))
    return LineHealth(
        line=inp.line, as_of=inp.as_of, cost_per_hour=rate, cost_source=inp.cost_source, machines=len(machines),
        obsolete=obs, faults=faults, pm_gaps=_pm_gaps(machines, inp.work_orders, inp.as_of),
        knowledge_gaps=_knowledge_gaps(machines),
        kpis=compute_kpis(inp.work_orders, since=since, until=until, fault_map=fmap),
        headline=_headline(obs, faults, rate, has_data),
        missing=tuple(x for x in INPUTS if x not in inp.provided), method=_method(rate, inp.cost_source),
        history=history_note(inp.history_from, inp.as_of))


def as_of_datetime(d: date) -> datetime:
    """End of ``d`` in UTC: the upper bound used to read work orders for a report dated ``d``."""
    return datetime.combine(d, time.max, tzinfo=timezone.utc)


__all__ = [
    "DEFAULT_COST_PER_HOUR", "DEFAULT_COST_SOURCE", "HEADLINE_TEMPLATES", "HISTORY_TEMPLATES", "INPUTS", "INPUT_LABELS", "METHOD_VERSION",
    "OBSOLETE", "REPEAT_MIN", "WINDOW_DAYS",
    "FaultSection", "Headline", "History", "KnowledgeGap", "Kpis", "LineHealth", "LineHealthInputs", "MachineIn",
    "ObsoletePart", "ObsoleteSection", "PartIn", "PmGap", "RepeatFault", "WorkOrderIn",
    "as_of_datetime", "compute_kpis", "format_hours", "format_money", "history_note", "line_health",
]
