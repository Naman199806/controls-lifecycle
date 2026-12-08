"""Pilot onboarding and tracker (brief 107): one pilot per line, its results, and the line facts the
onboarding checklist, review queue and line health report read.

* ``pilot``: start date, goals agreed up front, baseline KPIs, the line's cost of downtime per hour and
  where that figure came from.
* ``pilot_result``: "found 14 parts", "avoided a 6-hour stop", with the evidence ids it rests on. Only
  results a person confirmed count in the pilot report.
* Line facts (read-only): machines with PM / manual / fault-code counts, the line's work orders in a
  window, what each onboarding card has received, and the matches that still need a person.

Nothing here writes to a PLC, MES or CMMS. Verdicts and numbers are ``rules.line_health``'s job.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

RESULT_KINDS = ("parts_found", "stop_avoided", "downtime_reduced", "repeat_fault_fixed", "knowledge_added", "other")
UNITS = ("parts", "hours", "faults", "machines", "usd", "count")
STATUSES = ("active", "closed")
BASELINE_KEYS = ("downtime_hours", "mttr_hours", "repeat_faults", "failures", "since", "until", "captured_at",
                 "source")
MAX_GOALS = 10
MAX_GOAL_CHARS = 200
MAX_EVIDENCE = 200
MAX_RESULTS = 200
MAX_COST_PER_HOUR = 10_000_000
MAX_LINE_MACHINES = 2_000
MAX_LINE_ORDERS = 20_000
MAX_REVIEW_ITEMS = 25
PLC_SOURCES = ("l5x", "aml", "gxworks_csv")
ROBOT_SOURCES = ("fanuc_ls", "abb_rapid", "robot_alarm_csv")
_CURSOR = "pilot"


@dataclass(frozen=True)
class Pilot:
    id: UUID
    line_id: UUID
    start_date: date
    goals: list[str]
    baseline: dict[str, Any]
    cost_per_hour: float
    cost_source: str
    status: str
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class PilotResult:
    id: UUID
    pilot_id: UUID
    kind: str
    value: float
    unit: str
    summary: str
    evidence_ids: list[str]
    created_by: Optional[UUID]
    created_at: datetime
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None


@dataclass(frozen=True)
class MachineFacts:
    id: UUID
    name: str
    criticality: Optional[int]
    pm_tasks: int
    manuals: int
    fault_codes: int


@dataclass(frozen=True)
class LineOrder:
    id: UUID
    external_id: Optional[str]         # the CMMS work-order number
    machine_id: Optional[UUID]
    machine: Optional[str]
    opened_at: datetime
    closed_at: Optional[datetime]
    failure_code: Optional[str]
    description: Optional[str]
    downtime_minutes: Optional[int]
    type: str


@dataclass(frozen=True)
class OnboardingCounts:
    line_id: UUID
    plant_id: UUID
    machines: int
    plc_devices: int
    plc_files: int
    robot_files: int
    hmi_alarms: int
    manuals: int
    storerooms: int
    spare_items: int
    work_orders: int           # work orders matched to a machine on this line
    work_order_imports: int    # CMMS files imported by the tenant (they may match other lines)
    unmatched_work_orders: int


@dataclass(frozen=True)
class ReviewItem:
    kind: str                  # "machine" (a CMMS asset to match) | "part" (a proposal to confirm)
    ref: str                   # asset label, or the extraction id
    label: str
    detail: str
    count: int
    impact_minutes: int        # downtime minutes behind it (last window); biggest first
    machine_id: Optional[UUID]
    target: str                # where a person settles it: "work_orders" | "review"


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


_P_COLS = ("id, line_id, start_date, goals, baseline, cost_per_hour, cost_source, status, created_by, created_at, "
           "updated_at")
_R_COLS = ("id, pilot_id, kind, value, unit, summary, evidence_ids, created_by, created_at, confirmed_by, "
           "confirmed_at")


def _map_p(r: Any) -> Pilot:
    return Pilot(id=r.id, line_id=r.line_id, start_date=r.start_date, goals=_json(r.goals, []),
                 baseline=_json(r.baseline, {}), cost_per_hour=float(r.cost_per_hour), cost_source=r.cost_source,
                 status=r.status, created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _map_r(r: Any) -> PilotResult:
    return PilotResult(id=r.id, pilot_id=r.pilot_id, kind=r.kind, value=float(r.value), unit=r.unit,
                       summary=r.summary, evidence_ids=list(r.evidence_ids or []), created_by=r.created_by,
                       created_at=r.created_at, confirmed_by=r.confirmed_by, confirmed_at=r.confirmed_at)


# ---- validation -----------------------------------------------------------------------------

def _goals(goals: Sequence[str]) -> list[str]:
    if isinstance(goals, str) or not isinstance(goals, (list, tuple)):
        raise _bad("goals", "goals must be a list of short sentences")
    out = [g.strip() for g in goals if isinstance(g, str) and g.strip()]
    if len(out) != len([g for g in goals]) or len(out) > MAX_GOALS or any(len(g) > MAX_GOAL_CHARS for g in out):
        raise _bad("goals", f"at most {MAX_GOALS} goals of 1 to {MAX_GOAL_CHARS} characters")
    return out


def _cost(cost_per_hour: Any) -> Decimal:
    try:
        v = Decimal(str(cost_per_hour))
    except Exception:  # noqa: BLE001
        raise _bad("cost_per_hour", "cost_per_hour must be a number") from None
    if not v.is_finite() or v < 0 or v > MAX_COST_PER_HOUR:
        raise _bad("cost_per_hour", f"cost_per_hour must be between 0 and {MAX_COST_PER_HOUR}")
    return v.quantize(Decimal("0.01"))


def _source(cost_source: Any) -> str:
    v = (cost_source or "").strip() if isinstance(cost_source, str) else ""
    if not 1 <= len(v) <= 500:
        raise _bad("cost_source", "say where the cost of downtime comes from (1 to 500 characters)")
    return v


def _baseline(baseline: Any) -> dict[str, Any]:
    if not isinstance(baseline, dict):
        raise _bad("baseline", "baseline must be an object")
    extra = set(baseline) - set(BASELINE_KEYS)
    if extra:
        raise _bad("baseline", f"unknown baseline keys {sorted(extra)}", allowed=list(BASELINE_KEYS))
    for k in ("downtime_hours", "mttr_hours", "repeat_faults", "failures"):
        v = baseline.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            raise _bad("baseline", f"baseline {k} must be a number of zero or more")
    return dict(baseline)


# ---- pilots ---------------------------------------------------------------------------------

def create_pilot(s: TenantSession, line_id: UUID, *, start_date: date, cost_per_hour: Any, cost_source: str,
                 goals: Sequence[str] = (), baseline: Optional[dict[str, Any]] = None) -> Pilot:
    """Start the pilot of one line. A line has at most one pilot (409 on a second)."""
    require_visible(s, "line", line_id)
    if not isinstance(start_date, date):
        raise _bad("start_date", "start_date must be a date")
    cost, src, gl, bl = _cost(cost_per_hour), _source(cost_source), _goals(goals), _baseline(baseline or {})
    if pilot_for_line(s, line_id) is not None:
        raise StoreInvalidTransition("this line already has a pilot", details={"line_id": str(line_id)})
    pid = uuid7()
    execute(s, "insert into pilot (id, tenant_id, line_id, start_date, goals, baseline, cost_per_hour, cost_source, "
               "created_by) values (:id, :t, :l, :d, cast(:g as jsonb), cast(:b as jsonb), :c, :src, :u)",
            id=pid, t=s.tenant_id, l=line_id, d=start_date, g=json.dumps(gl), b=json.dumps(bl, default=str),
            c=cost, src=src, u=s.user_id)
    return get_pilot(s, pid)


def get_pilot(s: TenantSession, pilot_id: UUID) -> Pilot:
    r = one_or_none(s, f"select {_P_COLS} from pilot where id = :id", id=pilot_id)
    if r is None:
        raise StoreNotFound(f"pilot {pilot_id} not found", details={"table": "pilot", "id": str(pilot_id)})
    return _map_p(r)


def pilot_for_line(s: TenantSession, line_id: UUID) -> Optional[Pilot]:
    r = one_or_none(s, f"select {_P_COLS} from pilot where line_id = :l", l=line_id)
    return _map_p(r) if r else None


def list_pilots(s: TenantSession, *, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Pilot]:
    """Newest first (UUIDv7), keyset paged."""
    n = clamp_limit(limit)
    key = decode_cursor(_CURSOR, cursor)
    where, params = ("where id < :before", {"before": UUID(key[0])}) if key is not None else ("", {})
    got = rows(s, f"select {_P_COLS} from pilot {where} order by id desc limit :lim", lim=n + 1, **params)
    nxt = encode_cursor(_CURSOR, [str(got[n - 1].id)]) if len(got) > n else None
    return Page(items=[_map_p(r) for r in got[:n]], next_cursor=nxt)


def update_pilot(s: TenantSession, pilot_id: UUID, *, start_date: Optional[date] = None,
                 goals: Optional[Sequence[str]] = None, cost_per_hour: Any = None,
                 cost_source: Optional[str] = None, status: Optional[str] = None) -> Pilot:
    sets, params = [], {"id": pilot_id}
    if start_date is not None:
        if not isinstance(start_date, date):
            raise _bad("start_date", "start_date must be a date")
        sets.append("start_date = :d")
        params["d"] = start_date
    if goals is not None:
        sets.append("goals = cast(:g as jsonb)")
        params["g"] = json.dumps(_goals(goals))
    if cost_per_hour is not None:
        sets.append("cost_per_hour = :c")
        params["c"] = _cost(cost_per_hour)
    if cost_source is not None:
        sets.append("cost_source = :src")
        params["src"] = _source(cost_source)
    if status is not None:
        if status not in STATUSES:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        sets.append("status = :st")
        params["st"] = status
    get_pilot(s, pilot_id)
    if sets:
        execute(s, f"update pilot set {', '.join(sets)}, updated_at = now() where id = :id", **params)
    return get_pilot(s, pilot_id)


def set_baseline(s: TenantSession, pilot_id: UUID, baseline: dict[str, Any]) -> Pilot:
    bl = _baseline(baseline)
    get_pilot(s, pilot_id)
    execute(s, "update pilot set baseline = cast(:b as jsonb), updated_at = now() where id = :id",
            b=json.dumps(bl, default=str), id=pilot_id)
    return get_pilot(s, pilot_id)


# ---- results --------------------------------------------------------------------------------

def add_result(s: TenantSession, pilot_id: UUID, *, kind: str, value: Any, unit: str, summary: str,
               evidence_ids: Sequence[str] = (), confirm: bool = False) -> PilotResult:
    """Record a result. It counts in the pilot report only once a person confirms it."""
    if kind not in RESULT_KINDS:
        raise _bad("kind", f"kind must be one of {list(RESULT_KINDS)}", allowed=list(RESULT_KINDS))
    if unit not in UNITS:
        raise _bad("unit", f"unit must be one of {list(UNITS)}", allowed=list(UNITS))
    try:
        v = Decimal(str(value))
    except Exception:  # noqa: BLE001
        raise _bad("value", "value must be a number") from None
    if not v.is_finite() or v < 0 or v >= Decimal("1e12"):
        raise _bad("value", "value must be zero or more")
    text = (summary or "").strip() if isinstance(summary, str) else ""
    if not 1 <= len(text) <= 300:
        raise _bad("summary", "summary must be 1 to 300 characters")
    ev = list(dict.fromkeys(e.strip() for e in evidence_ids if isinstance(e, str) and e.strip()))
    if len(ev) > MAX_EVIDENCE or any(len(e) > 120 for e in ev):
        raise _bad("evidence_ids", f"at most {MAX_EVIDENCE} evidence ids of up to 120 characters")
    get_pilot(s, pilot_id)
    if one_or_none(s, "select count(*) as n from pilot_result where pilot_id = :p", p=pilot_id).n >= MAX_RESULTS:
        raise _bad("pilot_id", f"a pilot keeps at most {MAX_RESULTS} results")
    rid = uuid7()
    execute(s, "insert into pilot_result (id, tenant_id, pilot_id, kind, value, unit, summary, evidence_ids, "
               "created_by, confirmed_by, confirmed_at) values (:id, :t, :p, :k, :v, :u, :sm, :ev, :by, "
               ":cb, case when :conf then now() end)",
            id=rid, t=s.tenant_id, p=pilot_id, k=kind, v=v.quantize(Decimal("0.01")), u=unit, sm=text, ev=ev,
            by=s.user_id, cb=s.user_id if confirm else None, conf=bool(confirm))
    return get_result(s, rid)


def get_result(s: TenantSession, result_id: UUID) -> PilotResult:
    r = one_or_none(s, f"select {_R_COLS} from pilot_result where id = :id", id=result_id)
    if r is None:
        raise StoreNotFound(f"pilot result {result_id} not found", details={"table": "pilot_result"})
    return _map_r(r)


def confirm_result(s: TenantSession, result_id: UUID) -> PilotResult:
    """A person confirms the result: it now counts in the pilot report. Confirming twice is refused."""
    cur = get_result(s, result_id)
    if cur.confirmed:
        raise StoreInvalidTransition("this result is already confirmed", details={"id": str(result_id)})
    if s.user_id is None:
        raise StoreInvalidTransition("a person must confirm a result", details={"id": str(result_id)})
    execute(s, "update pilot_result set confirmed_by = :u, confirmed_at = now() where id = :id and confirmed_at is null",
            u=s.user_id, id=result_id)
    return get_result(s, result_id)


def delete_result(s: TenantSession, result_id: UUID) -> None:
    """Withdraw a result that was never confirmed (a confirmed result stays)."""
    cur = get_result(s, result_id)
    if cur.confirmed:
        raise StoreInvalidTransition("a confirmed result cannot be withdrawn", details={"id": str(result_id)})
    execute(s, "delete from pilot_result where id = :id and confirmed_at is null", id=result_id)


def list_results(s: TenantSession, pilot_id: UUID, *, confirmed_only: bool = False) -> list[PilotResult]:
    get_pilot(s, pilot_id)
    where = " and confirmed_at is not null" if confirmed_only else ""
    return [_map_r(r) for r in rows(s, f"select {_R_COLS} from pilot_result where pilot_id = :p{where} "
                                       "order by id limit :n", p=pilot_id, n=MAX_RESULTS)]


# ---- line facts (read-only) ----------------------------------------------------------------

def _line_plant(s: TenantSession, line_id: UUID) -> UUID:
    r = one_or_none(s, "select plant_id from line where id = :l", l=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    return r.plant_id


_MANUALS = ("(select count(distinct d.id) from document d where d.kind = 'manual' and (d.machine_id = m.id "
            "or exists (select 1 from extraction x where x.source_document_id = d.id "
            "and x.source_kind = 'manual_pdf' and x.payload->>'machine_id' = m.id::text)))")
_FAULT_CODES = ("(select count(*) from fault_code f where f.machine_id = m.id or (f.model is not null "
                "and lower(f.model) = lower(coalesce(m.model, '')) "
                "and lower(coalesce(f.oem, '')) = lower(coalesce(m.oem, ''))))")


def line_machines(s: TenantSession, line_id: UUID) -> list[MachineFacts]:
    """Machines of the line with their active PM tasks, manuals and confirmed fault codes. Bounded."""
    _line_plant(s, line_id)
    got = rows(s, "select m.id, m.name, m.criticality, "
                  "(select count(*) from pm_task p where p.machine_id = m.id and p.status = 'active') as pm, "
                  f"{_MANUALS} as manuals, {_FAULT_CODES} as codes "
                  "from machine m where m.line_id = :l order by m.name, m.id limit :n", l=line_id, n=MAX_LINE_MACHINES)
    return [MachineFacts(id=r.id, name=r.name, criticality=r.criticality, pm_tasks=r.pm, manuals=r.manuals,
                         fault_codes=r.codes) for r in got]


def line_work_orders(s: TenantSession, line_id: UUID, *, since: datetime, until: datetime) -> list[LineOrder]:
    """Work orders matched to the line's machines, opened in [since, until]. Bounded, oldest first."""
    _line_plant(s, line_id)
    got = rows(s, "select w.id, w.external_id, w.machine_id, m.name as machine, w.opened_at, w.closed_at, w.failure_code, "
                  "w.description, w.downtime_minutes, w.wo_type from work_order w join machine m on m.id = w.machine_id "
                  "where m.line_id = :l and w.opened_at between :a and :b order by w.opened_at, w.id limit :n",
               l=line_id, a=since, b=until, n=MAX_LINE_ORDERS)
    return [LineOrder(id=r.id, external_id=r.external_id, machine_id=r.machine_id, machine=r.machine, opened_at=r.opened_at,
                      closed_at=r.closed_at, failure_code=r.failure_code, description=r.description,
                      downtime_minutes=r.downtime_minutes, type=r.wo_type) for r in got]


def onboarding_counts(s: TenantSession, line_id: UUID) -> OnboardingCounts:
    """What each onboarding card has received for this line (a card is done when its count is > 0)."""
    plant_id = _line_plant(s, line_id)
    r = one_or_none(
        s,
        "with ms as (select id from machine where line_id = :l) select "
        "(select count(*) from ms) as machines, "
        "(select count(*) from device d where d.machine_id in (select id from ms) and d.source = any(:plc)) as plc_devices, "
        "(select count(distinct d.source_document_id) from device d where d.machine_id in (select id from ms) "
        " and d.source = any(:plc) and d.source_document_id is not null) as plc_files, "
        "(select count(*) from document d where d.machine_id in (select id from ms) and d.kind = any(:robot)) "
        " as robot_files, "
        "(select count(*) from alarm_map a where a.machine_id in (select id from ms)) as hmi_alarms, "
        "(select count(*) from storeroom r where r.plant_id = :p) as storerooms, "
        "(select count(*) from storeroom_item i join storeroom r on r.id = i.storeroom_id where r.plant_id = :p) "
        " as spare_items, "
        "(select count(*) from work_order w where w.machine_id in (select id from ms)) as work_orders, "
        "(select count(*) from work_order_import) as wo_imports, "
        "(select count(*) from work_order w where w.machine_id is null) as unmatched",
        l=line_id, p=plant_id, plc=list(PLC_SOURCES), robot=list(ROBOT_SOURCES))
    manuals = one_or_none(s, "select count(distinct d.id) as n from document d join machine m on m.line_id = :l "
                             "where d.kind = 'manual' and (d.machine_id = m.id or exists (select 1 from extraction x "
                             "where x.source_document_id = d.id and x.source_kind = 'manual_pdf' "
                             "and x.payload->>'machine_id' = m.id::text))", l=line_id).n
    return OnboardingCounts(line_id=line_id, plant_id=plant_id, machines=r.machines, plc_devices=r.plc_devices,
                            plc_files=r.plc_files, robot_files=r.robot_files, hmi_alarms=r.hmi_alarms,
                            manuals=manuals, storerooms=r.storerooms, spare_items=r.spare_items,
                            work_orders=r.work_orders, work_order_imports=r.wo_imports,
                            unmatched_work_orders=r.unmatched)


def review_queue(s: TenantSession, line_id: UUID, *, since: datetime,
                 limit: int = MAX_REVIEW_ITEMS) -> list[ReviewItem]:
    """Matches that need a person, biggest impact (downtime minutes since ``since``) first.

    * machine: CMMS asset labels on work orders that matched no machine (tenant-wide: an unmatched
      order has no line yet), impact = their downtime;
    * part: proposals still waiting for a person on the line's machines (manual parts, fault codes,
      asset details), impact = that machine's failure downtime.
    """
    _line_plant(s, line_id)
    n = max(1, min(int(limit), MAX_REVIEW_ITEMS))
    machines = rows(
        s, "select coalesce(nullif(trim(w.asset_ref), ''), '(no asset)') as label, count(*) as n, "
           "coalesce(sum(w.downtime_minutes) filter (where w.opened_at >= :since), 0) as minutes "
           "from work_order w where w.machine_id is null group by 1 "
           "order by minutes desc, n desc, label limit :n", since=since, n=n)
    out = [ReviewItem(kind="machine", ref=r.label, label=r.label,
                      detail=f"{r.n} work order{'s' if r.n != 1 else ''} name this asset; match it to a machine",
                      count=r.n, impact_minutes=int(r.minutes), machine_id=None, target="work_orders")
           for r in machines]
    parts = rows(
        s, "with ms as (select id, name from machine where line_id = :l), "
           "dt as (select w.machine_id, coalesce(sum(w.downtime_minutes), 0) as minutes from work_order w "
           "  where w.machine_id in (select id from ms) and w.opened_at >= :since "
           "  and (w.wo_type = 'corrective' or (w.failure_code is not null and w.wo_type not in ('preventive', 'inspection'))) "
           "  group by w.machine_id) "
           "select x.id, x.target_table, x.payload, ms.id as machine_id, ms.name as machine, "
           "coalesce(dt.minutes, 0) as minutes from extraction x "
           "join ms on ms.id::text = x.payload->>'machine_id' left join dt on dt.machine_id = ms.id "
           "where x.status = 'proposed' order by minutes desc, ms.name, x.id limit :n",
        l=line_id, since=since, n=n)
    for r in parts:
        p = _json(r.payload, {})
        what = {"machine_spare_part": "spare part", "fault_code": "fault code"}.get(r.target_table, "machine detail")
        ident = p.get("catalog_number") or p.get("part_number") or p.get("code") or p.get("model") or ""
        out.append(ReviewItem(kind="part", ref=str(r.id), label=f"{r.machine}: {what} {ident}".strip(),
                              detail=f"Proposed {what} waiting for a person to confirm or reject",
                              count=1, impact_minutes=int(r.minutes), machine_id=r.machine_id, target="review"))
    out.sort(key=lambda i: (-i.impact_minutes, -i.count, i.kind, i.label, i.ref))
    return out[:n]


__all__ = [
    "BASELINE_KEYS", "MAX_RESULTS", "PLC_SOURCES", "RESULT_KINDS", "ROBOT_SOURCES", "STATUSES", "UNITS",
    "LineOrder", "MachineFacts", "OnboardingCounts", "Pilot", "PilotResult", "ReviewItem",
    "add_result", "confirm_result", "create_pilot", "delete_result", "get_pilot", "get_result", "line_machines",
    "line_work_orders", "list_pilots", "list_results", "onboarding_counts", "pilot_for_line", "review_queue",
    "set_baseline", "update_pilot",
]
