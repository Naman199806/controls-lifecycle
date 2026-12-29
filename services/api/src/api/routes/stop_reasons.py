"""Stop reasons entered at the machine (brief 211): the open stops queue, a reason in two taps, split and merge,
and the share of downtime minutes that have a reason.

GET  /machines/{id}/stops                   recent stops with their reason, for linking one to a ticket (brief 222)
GET  /machines/{id}/stop-reasons/queue      this machine's stops with no reason, newest first, with a suggestion each
GET  /lines/{id}/stop-reasons/queue         the same for a whole line
POST /stop-reasons/sync                     reasons from the phone's outbox (retry-safe by client_id; per-item result)
POST /stop-reasons/merge                    one reason for several short stops of one machine
POST /stops/{id}/split                      cut one stop in two at a time: two causes
GET  /stops/{id}/reasons                    the stop as it arrived, its split and every reason ever given (newest first)
GET  /lines/{id}/stop-reasons/coverage      % of downtime minutes with a reason, per shift

The reasons come from the plant's loss tree and the fault map (brief 213, through ``LossTreeSource``). Suggestions come
from two fixed rules (``api.stop_reasons_rules``), never from an AI, and a suggestion saves nothing: the operator
confirms it. The original stop (``downtime_event``) is never changed; reasons and splits are appended beside it.
Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from rules import downtime as downtime_rule

from .. import downtime as downtime_api
from .. import stop_reasons_rules as rules
from ..db import tenant_db
from ..area_scope import AREA_DESCRIPTION, scope_of
from ..deps import require

router = APIRouter(tags=["stop-reasons"])
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))

QUEUE_DAYS = 7
QUEUE_MAX = 50
MAX_BATCH = 100
USAGE_DAYS = 90
USAGE_MAX = 5000
PHOTO_REF_RE = re.compile(r"^floor-photo-[0-9a-f]{32}\.(png|jpg|webp)$")


# ---- the loss tree (brief 213) --------------------------------------------------------------------------------------

class LossTreeSource(Protocol):
    """What brief 213 exports. Until it lands, ``SampleLossTree`` answers, and the queue says so (``sample_tree``)."""

    def reasons(self, s: Any, tenant_id: UUID, plant_id: UUID) -> list[rules.Reason]: ...
    def fault_map(self, s: Any, tenant_id: UUID, machine_id: UUID) -> dict[str, str]: ...
    def is_sample(self) -> bool: ...


_SAMPLE = [
    ("jam_infeed", "Jam at infeed", "Breakdown › Filler › Jam at infeed", "breakdowns"),
    ("motor_trip", "Motor tripped", "Breakdown › Drive › Motor tripped", "breakdowns"),
    ("sensor_fault", "Sensor fault", "Breakdown › Sensors › Sensor fault", "breakdowns"),
    ("changeover", "Format changeover", "Setup and changeover › Format changeover", "setup_changeover"),
    ("label_empty", "Label roll empty", "Minor stop › Labeller › Label roll empty", "minor_stops"),
    ("no_product", "Waiting for product", "Minor stop › Upstream › Waiting for product", "minor_stops"),
    ("blocked_out", "Blocked downstream", "Minor stop › Downstream › Blocked downstream", "minor_stops"),
    ("running_slow", "Running slow", "Speed loss › Running slow", "speed_loss"),
    ("startup_rejects", "Startup rejects", "Startup rejects › Startup rejects", "startup_rejects"),
    ("cleaning", "Cleaning (planned)", "Planned stop › Cleaning", "planned"),
]


class SampleLossTree:
    def reasons(self, s: Any, tenant_id: UUID, plant_id: UUID) -> list[rules.Reason]:
        return [rules.Reason(i, label, path, big) for i, label, path, big in _SAMPLE]

    def fault_map(self, s: Any, tenant_id: UUID, machine_id: UUID) -> dict[str, str]:
        return {}

    def is_sample(self) -> bool:
        return True


def _loss_tree() -> LossTreeSource:
    return SampleLossTree()


# ---- schemas --------------------------------------------------------------------------------------------------------

class StopReasonChoice(BaseModel):
    id: str
    label: str
    path: str
    big_loss: Optional[str] = None


class StopSuggestionOut(BaseModel):
    reason_id: str
    text: str = Field(description='"Suggested: Jam at infeed (fault F21)"')
    rule: Literal["fault_map", "same_as_last_stop"]
    basis: str


class StopQueueItem(BaseModel):
    stop_id: str
    segment: int = Field(description="0 = the whole stop (or the part before a split), 1 = the part after a split")
    machine_id: str
    machine_name: str
    started_at: datetime
    ended_at: Optional[datetime]
    minutes: Optional[float] = Field(description="None while the stop is still running")
    running: bool
    fault_code: Optional[str]
    ask_now: bool = Field(description="A stop longer than the plant threshold that has ended: ask for the reason now")
    split: bool
    suggestion: Optional[StopSuggestionOut]
    not_read_after: bool = Field(default=False, description="Reading ended when this stop did: what the machine did "
                                                            "next is not known (brief 368)")


class StopQueueOut(BaseModel):
    machine_id: Optional[str]
    line_id: str
    threshold_minutes: float
    sample_tree: bool = Field(description="True until the plant has its own loss tree (brief 213)")
    tiles: list[StopReasonChoice] = Field(description="The six most used reasons, most used first")
    reasons: list[StopReasonChoice] = Field(description="Every reason, for search")
    stops: list[StopQueueItem]
    area_name: Optional[str] = None
    waiting_elsewhere: int = Field(default=0, description="Stops with no reason outside the chosen area")


class StopReasonIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=80, description="Made on the phone: a retry stores once")
    stop_id: UUID
    segment: Literal[0, 1] = 0
    reason_id: str = Field(min_length=1, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)
    photo_ref: Optional[str] = Field(default=None, max_length=200)
    confirmed_suggestion: bool = False


class StopReasonSyncIn(BaseModel):
    items: list[StopReasonIn] = Field(min_length=1, max_length=MAX_BATCH)


class StopReasonItemResult(BaseModel):
    client_id: str
    status: Literal["saved", "duplicate", "rejected"]
    code: Optional[str] = None
    message: Optional[str] = None


class StopReasonSyncOut(BaseModel):
    results: list[StopReasonItemResult]


class StopMergeIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=70)
    stop_ids: list[UUID] = Field(min_length=2, max_length=rules.MERGE_MAX_STOPS)
    reason_id: str = Field(min_length=1, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)


class StopMergeOut(BaseModel):
    merge_group: str
    stop_ids: list[str]
    duplicate: bool


class StopSplitIn(BaseModel):
    split_at: datetime


class StopSplitOut(BaseModel):
    stop_id: str
    split_at: datetime
    parts: list[dict[str, Any]]


class StopReasonRow(BaseModel):
    id: str
    segment: int
    reason_id: str
    reason_label: str
    source: str
    fault_code: Optional[str]
    note: Optional[str]
    photo_ref: Optional[str]
    merge_group: Optional[str]
    assigned_by: Optional[str]
    created_at: datetime
    in_force: bool


class StopHistory(BaseModel):
    stop_id: str
    machine_id: str
    machine_name: str
    started_at: datetime
    ended_at: Optional[datetime]
    fault_code: Optional[str]
    original_note: str = "The stop as it arrived is never changed: reasons and splits are added beside it."
    split_at: Optional[datetime]
    reasons: list[StopReasonRow]


class StopCoverageShift(BaseModel):
    key: str
    label: str
    start: datetime
    end: datetime
    downtime_minutes: float
    with_reason_minutes: float
    pct: Optional[float] = Field(description="None when the shift had no downtime: nothing to cover")


class StopCoverageOut(BaseModel):
    line_id: str
    days: int
    by_shift: bool = Field(description="False: the line has no shift calendar, so whole days are shown")
    pct: Optional[float]
    downtime_minutes: float
    with_reason_minutes: float
    shifts: list[StopCoverageShift]
    rule: str = "The share is the minutes of finished stops that have a reason, over the minutes of all finished stops."
    running_minutes: float = Field(
        default=0, description="Part of downtime_minutes from a stop still running; the share is of finished stops")
    line_source: Optional[downtime_api.SourceName] = Field(
        default=None, description="The record the line's downtime comes from; work_orders means this view is empty")


class RecentStop(BaseModel):
    stop_id: str
    started_at: datetime
    ended_at: Optional[datetime]
    minutes: Optional[float] = Field(description="None while the stop is still running")
    fault_code: Optional[str]
    reason: Optional[str] = Field(description="The reason a person gave, if any; never guessed")
    planned: bool


# ---- rows from the database -----------------------------------------------------------------------------------------

@dataclass
class MachineInfo:
    id: UUID
    name: str
    line_id: UUID
    plant_id: UUID


@dataclass
class StopRow:
    stop: rules.StopRec
    machine_name: str
    line_id: str
    split_at: Optional[datetime] = None
    reasons: list[rules.Given] = field(default_factory=list)       # in force: newest per segment
    not_read_after: bool = False


class Source(Protocol):
    def machine(self, s: Any, tenant_id: UUID, machine_id: UUID) -> Optional[MachineInfo]: ...
    def line(self, s: Any, tenant_id: UUID, line_id: UUID) -> Optional[tuple[UUID, str]]: ...
    def stops(self, s: Any, tenant_id: UUID, *, machine_id: Optional[UUID], line_id: Optional[UUID],
              start: datetime, end: Optional[datetime] = None, ids: Optional[list[UUID]] = None) -> list[StopRow]: ...
    def usage(self, s: Any, tenant_id: UUID, plant_id: UUID, since: datetime) -> list[str]: ...
    def history(self, s: Any, tenant_id: UUID, stop_id: UUID) -> list[dict[str, Any]]: ...
    def add_reasons(self, s: Any, tenant_id: UUID, user_id: Optional[UUID], rows: list[dict[str, Any]]) -> list[bool]: ...
    def add_split(self, s: Any, tenant_id: UUID, user_id: Optional[UUID], stop_id: UUID, at: datetime) -> None: ...
    def merge_exists(self, s: Any, tenant_id: UUID, client_id: str) -> Optional[str]: ...
    def calendar(self, s: Any, tenant_id: UUID, line_id: UUID) -> Optional[dict[str, Any]]: ...
    def records(self, s: Any, line_id: UUID, start: datetime, end: datetime) -> Any: ...


def _text(sql: str) -> Any:
    from sqlalchemy import text

    return text(sql)


def _rows(s: Any, sql: str, **params: Any) -> list[Any]:
    return list(s.conn.execute(_text(sql), params))


_STOP_COLS = ("d.id, d.machine_id, d.line_id, d.started_at, d.ended_at, d.is_open, d.planned, d.reason_code, "
              "coalesce(m.name, d.machine_ref, 'Unknown machine') as machine_name, "
              # brief 368: a gap begins where the stop ends, or the last stretch read was closed there
              "(d.connection_id is not null and (exists (select 1 from connection_gap g where g.connection_id = "
              "d.connection_id and g.started_at = d.ended_at) or exists (select 1 from connection_reading r where "
              "r.connection_id = d.connection_id and r.ended is not null and r.until_at = d.ended_at and not exists "
              "(select 1 from connection_reading n where n.connection_id = r.connection_id and n.until_at > r.until_at))))"
              " as not_read_after")


class SqlSource:
    def records(self, s: Any, line_id: UUID, start: datetime, end: datetime) -> Any:
        from store import downtime

        return downtime.line_records(s, line_id, start, end, now=end)

    def machine(self, s: Any, tenant_id: UUID, machine_id: UUID) -> Optional[MachineInfo]:
        r = _rows(s, "select m.id, m.name, m.line_id, l.plant_id from machine m join line l on l.id = m.line_id "
                     "where m.id = :m and m.tenant_id = :t", m=machine_id, t=tenant_id)
        return MachineInfo(r[0].id, r[0].name, r[0].line_id, r[0].plant_id) if r else None

    def line(self, s: Any, tenant_id: UUID, line_id: UUID) -> Optional[tuple[UUID, str]]:
        r = _rows(s, "select plant_id, name from line where id = :l and tenant_id = :t", l=line_id, t=tenant_id)
        return (r[0].plant_id, r[0].name) if r else None

    def stops(self, s: Any, tenant_id: UUID, *, machine_id: Optional[UUID], line_id: Optional[UUID],
              start: datetime, end: Optional[datetime] = None, ids: Optional[list[UUID]] = None) -> list[StopRow]:
        where, p = ["d.tenant_id = :t", "d.machine_id is not null"], {"t": tenant_id}
        if ids is not None:
            where.append("d.id = any(:ids)")
            p["ids"] = ids
        else:
            where.append("d.ended_at >= :a")
            p["a"] = start
            if end is not None:
                where.append("d.started_at < :b")
                p["b"] = end
        if machine_id is not None:
            where.append("d.machine_id = :m")
            p["m"] = machine_id
        if line_id is not None:
            where.append("d.line_id = :l")
            p["l"] = line_id
        found = _rows(s, f"select {_STOP_COLS} from downtime_counted d left join machine m on m.id = d.machine_id "
                         f"where {' and '.join(where)} order by d.started_at desc limit 5000", **p)
        by_id = {r.id: r for r in found}
        if not by_id:
            return []
        splits = {r.stop_id: r.split_at for r in reversed(_rows(
            s, "select distinct on (stop_id) stop_id, split_at from stop_split where tenant_id = :t and stop_id = any(:ids) "
               "order by stop_id, created_at desc", t=tenant_id, ids=list(by_id)))}
        given: dict[UUID, list[rules.Given]] = {}
        for r in _rows(s, "select distinct on (stop_id, segment) stop_id, segment, reason_id, reason_label, fault_code, created_at "
                          "from stop_reason where tenant_id = :t and stop_id = any(:ids) order by stop_id, segment, created_at desc",
                       t=tenant_id, ids=list(by_id)):
            given.setdefault(r.stop_id, []).append(rules.Given(str(r.stop_id), r.segment, r.reason_id, r.reason_label,
                                                              r.fault_code, r.created_at))
        out = []
        for r in found:
            open_ = bool(r.is_open)
            rec = rules.StopRec(str(r.id), str(r.machine_id), r.started_at, None if open_ else r.ended_at, r.reason_code, bool(r.planned))
            out.append(StopRow(rec, r.machine_name, str(r.line_id), splits.get(r.id), given.get(r.id, []),
                               bool(r.not_read_after)))
        return out

    def usage(self, s: Any, tenant_id: UUID, plant_id: UUID, since: datetime) -> list[str]:
        return [r.reason_id for r in _rows(
            s, "select r.reason_id from stop_reason r join downtime_counted d on d.id = r.stop_id join line l on l.id = d.line_id "
               "where r.tenant_id = :t and l.plant_id = :p and r.created_at >= :a order by r.created_at desc limit :n",
            t=tenant_id, p=plant_id, a=since, n=USAGE_MAX)]

    def history(self, s: Any, tenant_id: UUID, stop_id: UUID) -> list[dict[str, Any]]:
        return [dict(r._mapping) for r in _rows(
            s, "select id, segment, reason_id, reason_label, source, fault_code, note, photo_ref, merge_group, assigned_by, created_at "
               "from stop_reason where tenant_id = :t and stop_id = :sid order by created_at desc", t=tenant_id, sid=stop_id)]

    def add_reasons(self, s: Any, tenant_id: UUID, user_id: Optional[UUID], rows: list[dict[str, Any]]) -> list[bool]:
        saved = []
        for r in rows:
            got = _rows(s, "insert into stop_reason (id, tenant_id, stop_id, segment, reason_id, reason_label, source, fault_code, note, "
                           "photo_ref, merge_group, client_id, assigned_by) values (:id, :t, :stop, :seg, :rid, :label, :src, :fault, "
                           ":note, :photo, :grp, :cid, :u) on conflict (tenant_id, client_id) where client_id is not null do nothing "
                           "returning id", id=uuid4(), t=tenant_id, stop=r["stop_id"], seg=r["segment"], rid=r["reason_id"],
                        label=r["reason_label"], src=r["source"], fault=r["fault_code"], note=r["note"], photo=r["photo_ref"],
                        grp=r.get("merge_group"), cid=r["client_id"], u=user_id)
            saved.append(bool(got))
        return saved

    def add_split(self, s: Any, tenant_id: UUID, user_id: Optional[UUID], stop_id: UUID, at: datetime) -> None:
        s.conn.execute(_text("insert into stop_split (id, tenant_id, stop_id, split_at, created_by) values (:id, :t, :sid, :a, :u)"),
                       dict(id=uuid4(), t=tenant_id, sid=stop_id, a=at, u=user_id))

    def merge_exists(self, s: Any, tenant_id: UUID, client_id: str) -> Optional[str]:
        r = _rows(s, "select merge_group from stop_reason where tenant_id = :t and client_id = :c", t=tenant_id, c=f"{client_id}#0")
        return str(r[0].merge_group) if r and r[0].merge_group else None

    def calendar(self, s: Any, tenant_id: UUID, line_id: UUID) -> Optional[dict[str, Any]]:
        import json

        r = _rows(s, "select tz, shifts from line_shift_calendar where line_id = :l and tenant_id = :t", l=line_id, t=tenant_id)
        if not r:
            return None
        shifts = r[0].shifts if not isinstance(r[0].shifts, str) else json.loads(r[0].shifts)
        return {"tz": r[0].tz, "shifts": shifts}


def _source() -> Source:
    return SqlSource()


def get_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


# ---- helpers --------------------------------------------------------------------------------------------------------

def _need(principal: Any, scope: str) -> None:
    """Belt and braces: the dependency already checked the scope."""
    if not principal.has_scope(scope):
        raise HTTPException(403, "Not allowed to perform this action")


def _ids(principal: Any) -> tuple[UUID, Optional[UUID]]:
    uid = None if principal.user_id is None else UUID(str(principal.user_id))
    return UUID(str(principal.tenant_id)), uid


def _out(r: rules.Reason) -> StopReasonChoice:
    return StopReasonChoice(id=r.id, label=r.label, path=r.path, big_loss=r.big_loss)


def _segments(row: StopRow) -> list[tuple[int, datetime, Optional[datetime]]]:
    st = row.stop
    if row.split_at is not None and st.ended_at is not None and st.started_at < row.split_at < st.ended_at:
        return [(0, st.started_at, row.split_at), (1, row.split_at, st.ended_at)]
    return [(0, st.started_at, st.ended_at)]


def build_queue(rows: list[StopRow], *, reasons: dict[str, rules.Reason], fault_map: dict[str, str],
                history: list[tuple[rules.StopRec, rules.Given]], threshold: float = rules.LONG_STOP_MIN) -> list[StopQueueItem]:
    out: list[StopQueueItem] = []
    for row in rows:
        st = row.stop
        if st.planned:
            continue
        done = {g.segment for g in row.reasons}
        for seg, a, b in _segments(row):
            if seg in done:
                continue
            sug = rules.suggest(st, reasons=reasons, fault_map=fault_map, earlier=history)
            m = rules.minutes(a, b)
            out.append(StopQueueItem(
                stop_id=st.id, segment=seg, machine_id=st.machine_id, machine_name=row.machine_name, started_at=a, ended_at=b,
                minutes=None if m is None else round(m, 1), running=b is None, fault_code=rules.norm_fault(st.fault_code),
                ask_now=rules.needs_reason_now(rules.StopRec(st.id, st.machine_id, a, b, st.fault_code, st.planned), has_reason=False,
                                               threshold_min=threshold),
                split=row.split_at is not None, not_read_after=row.not_read_after and b == st.ended_at,
                suggestion=None if sug is None else StopSuggestionOut(reason_id=sug.reason_id, text=sug.text, rule=sug.rule, basis=sug.basis)))
    out.sort(key=lambda q: q.started_at, reverse=True)
    return out


def _earlier(rows: list[StopRow]) -> list[tuple[rules.StopRec, rules.Given]]:
    return [(r.stop, g) for r in rows for g in r.reasons if g.segment == 0]


def _queue(principal: Any, *, machine_id: Optional[UUID], line_id: Optional[UUID], area: Optional[str] = None) -> StopQueueOut:
    tenant_id, _ = _ids(principal)
    src, tree, now = _source(), _loss_tree(), get_now()
    with tenant_db(principal) as s:
        if machine_id is not None:
            m = src.machine(s, tenant_id, machine_id)
            if m is None:
                raise HTTPException(404, "No such machine")
            plant_id, line = m.plant_id, m.line_id
        else:
            ln = src.line(s, tenant_id, line_id)  # type: ignore[arg-type]
            if ln is None:
                raise HTTPException(404, "No such line")
            plant_id, line = ln[0], line_id
        reasons = {r.id: r for r in tree.reasons(s, tenant_id, plant_id)}
        rows = src.stops(s, tenant_id, machine_id=machine_id, line_id=None if machine_id else line_id,
                         start=now - timedelta(days=QUEUE_DAYS))
        fmap: dict[str, str] = {}
        for mid in {r.stop.machine_id for r in rows} | ({str(machine_id)} if machine_id else set()):
            fmap.update({(rules.norm_fault(k) or ""): v for k, v in tree.fault_map(s, tenant_id, UUID(mid)).items()})
        used = src.usage(s, tenant_id, plant_id, now - timedelta(days=USAGE_DAYS))
        scope = scope_of(s, line_id, area) if machine_id is None else None
    queue = build_queue(rows, reasons=reasons, fault_map=fmap, history=_earlier(rows))
    elsewhere = 0
    if scope:      # before the cap, so an area's older stops are not crowded out by another area's newer ones
        here = [q for q in queue if scope.holds(q.machine_id)]
        elsewhere, queue = len(queue) - len(here), here
    queue = queue[:QUEUE_MAX]
    top = rules.top_reason_ids(used, reasons)
    # Fewer than six used so far: fill with the tree's own order so there are always tiles to tap.
    tiles = [reasons[i] for i in top] + [r for r in reasons.values() if r.id not in top][: max(0, rules.TOP_TILES - len(top))]
    return StopQueueOut(machine_id=None if machine_id is None else str(machine_id), line_id=str(line), threshold_minutes=rules.LONG_STOP_MIN,
                    sample_tree=tree.is_sample(), tiles=[_out(r) for r in tiles], reasons=[_out(r) for r in reasons.values()], stops=queue,
                        area_name=scope.name if scope else None, waiting_elsewhere=elsewhere)


# ---- routes ---------------------------------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/stop-reasons/queue", response_model=StopQueueOut)
def machine_queue(machine_id: UUID = Path(...), principal=READ) -> StopQueueOut:
    return _queue(principal, machine_id=machine_id, line_id=None)


@router.get("/lines/{line_id}/stop-reasons/queue", response_model=StopQueueOut)
def line_queue(line_id: UUID = Path(...), area: Optional[str] = Query(None, max_length=64, description=AREA_DESCRIPTION),
               principal=READ) -> StopQueueOut:
    return _queue(principal, machine_id=None, line_id=line_id, area=area)


def _check_photo(ref: Optional[str]) -> None:
    if ref is not None and not PHOTO_REF_RE.match(ref):
        raise rules.StopRuleError("That photo reference is not one the floor app made.")


@router.post("/stop-reasons/sync", response_model=StopReasonSyncOut)
def sync(body: StopReasonSyncIn, principal=WRITE) -> StopReasonSyncOut:
    _need(principal, "plant:write")
    tenant_id, user_id = _ids(principal)
    src, tree = _source(), _loss_tree()
    results: list[StopReasonItemResult] = []
    with tenant_db(principal) as s:
        stops = {UUID(r.stop.id): r for r in src.stops(s, tenant_id, machine_id=None, line_id=None, start=get_now(),
                                                       ids=list({i.stop_id for i in body.items}))}
        plants: dict[str, dict[str, rules.Reason]] = {}
        for item in body.items:
            row = stops.get(item.stop_id)
            try:
                if row is None:
                    raise rules.StopRuleError("That stop no longer exists.")
                if row.stop.planned:
                    raise rules.StopRuleError("A planned stop has no reason to give.")
                if item.segment == 1 and not any(seg == 1 for seg, _, _ in _segments(row)):
                    raise rules.StopRuleError("That stop is not split.")
                _check_photo(item.photo_ref)
                if row.line_id not in plants:
                    ln = src.line(s, tenant_id, UUID(row.line_id))
                    plants[row.line_id] = {r.id: r for r in tree.reasons(s, tenant_id, ln[0])} if ln else {}
                reason = plants[row.line_id].get(item.reason_id)
                if reason is None:
                    raise rules.StopRuleError("That reason is not in the plant's loss tree (it may have been retired).")
                saved = src.add_reasons(s, tenant_id, user_id, [dict(
                    client_id=item.client_id, stop_id=item.stop_id, segment=item.segment, reason_id=reason.id,
                    reason_label=reason.label, source="suggestion_confirmed" if item.confirmed_suggestion else "operator",
                    fault_code=rules.norm_fault(row.stop.fault_code), note=(item.note or "").strip() or None, photo_ref=item.photo_ref)])[0]
                results.append(StopReasonItemResult(client_id=item.client_id, status="saved" if saved else "duplicate"))
            except rules.StopRuleError as e:
                results.append(StopReasonItemResult(client_id=item.client_id, status="rejected", code="STOP_REASON_REFUSED", message=str(e)))
    return StopReasonSyncOut(results=results)


@router.post("/stop-reasons/merge", response_model=StopMergeOut)
def merge(body: StopMergeIn, principal=WRITE) -> StopMergeOut:
    _need(principal, "plant:write")
    tenant_id, user_id = _ids(principal)
    src, tree = _source(), _loss_tree()
    ids = list(dict.fromkeys(body.stop_ids))
    with tenant_db(principal) as s:
        existing = src.merge_exists(s, tenant_id, body.client_id)
        if existing:
            return StopMergeOut(merge_group=existing, stop_ids=[str(i) for i in ids], duplicate=True)
        found = src.stops(s, tenant_id, machine_id=None, line_id=None, start=get_now(), ids=ids)
        if len(found) != len(ids):
            raise HTTPException(404, "One of those stops no longer exists")
        try:
            rules.check_merge([r.stop for r in found], with_reason=[r.stop.id for r in found if r.reasons])
        except rules.StopRuleError as e:
            raise HTTPException(422, str(e)) from None
        ln = src.line(s, tenant_id, UUID(found[0].line_id))
        reason = {r.id: r for r in tree.reasons(s, tenant_id, ln[0])}.get(body.reason_id) if ln else None
        if reason is None:
            raise HTTPException(422, "That reason is not in the plant's loss tree")
        group = uuid4()
        ordered = sorted(found, key=lambda r: r.stop.started_at)
        src.add_reasons(s, tenant_id, user_id, [dict(
            client_id=f"{body.client_id}#{n}", stop_id=UUID(r.stop.id), segment=0, reason_id=reason.id, reason_label=reason.label,
            source="operator", fault_code=rules.norm_fault(r.stop.fault_code), note=(body.note or "").strip() or None, photo_ref=None,
            merge_group=group) for n, r in enumerate(ordered)])
    return StopMergeOut(merge_group=str(group), stop_ids=[r.stop.id for r in ordered], duplicate=False)


@router.get("/machines/{machine_id}/stops", response_model=list[RecentStop])
def recent_stops(machine_id: UUID = Path(...), days: int = Query(QUEUE_DAYS, ge=1, le=31), principal=READ) -> list[RecentStop]:
    tenant_id, _ = _ids(principal)
    src, now = _source(), get_now()
    with tenant_db(principal) as s:
        if src.machine(s, tenant_id, machine_id) is None:
            raise HTTPException(404, "No such machine")
        found = src.stops(s, tenant_id, machine_id=machine_id, line_id=None, start=now - timedelta(days=days), end=now)
    out = []
    for row in sorted(found, key=lambda r: r.stop.started_at, reverse=True)[:100]:
        st = row.stop
        out.append(RecentStop(stop_id=st.id, started_at=st.started_at, ended_at=st.ended_at,
                              minutes=None if st.ended_at is None else round((st.ended_at - st.started_at).total_seconds() / 60, 1),
                              fault_code=st.fault_code, planned=st.planned,
                              reason=", ".join(g.reason_label for g in sorted(row.reasons, key=lambda g: g.segment)) or None))
    return out


@router.post("/stops/{stop_id}/split", response_model=StopSplitOut, status_code=201)
def split(body: StopSplitIn, stop_id: UUID = Path(...), principal=WRITE) -> StopSplitOut:
    _need(principal, "plant:write")
    tenant_id, user_id = _ids(principal)
    src = _source()
    with tenant_db(principal) as s:
        found = src.stops(s, tenant_id, machine_id=None, line_id=None, start=get_now(), ids=[stop_id])
        if not found:
            raise HTTPException(404, "No such stop")
        if found[0].stop.planned:
            raise HTTPException(422, "A planned stop is not split")
        try:
            (a0, a1), (b0, b1) = rules.split(found[0].stop, body.split_at)
        except rules.StopRuleError as e:
            raise HTTPException(422, str(e)) from None
        src.add_split(s, tenant_id, user_id, stop_id, body.split_at)
    return StopSplitOut(stop_id=str(stop_id), split_at=body.split_at, parts=[
        {"segment": 0, "started_at": a0, "ended_at": a1, "minutes": round((a1 - a0).total_seconds() / 60, 1)},
        {"segment": 1, "started_at": b0, "ended_at": b1, "minutes": round((b1 - b0).total_seconds() / 60, 1)}])


@router.get("/stops/{stop_id}/reasons", response_model=StopHistory)
def stop_history(stop_id: UUID = Path(...), principal=READ) -> StopHistory:
    tenant_id, _ = _ids(principal)
    src = _source()
    with tenant_db(principal) as s:
        found = src.stops(s, tenant_id, machine_id=None, line_id=None, start=get_now(), ids=[stop_id])
        if not found:
            raise HTTPException(404, "No such stop")
        hist = src.history(s, tenant_id, stop_id)
    row = found[0]
    force = {(g.segment, g.reason_id) for g in row.reasons}
    seen: set[int] = set()
    out: list[StopReasonRow] = []
    for h in hist:                                      # newest first: the first of each segment is the one in force
        first = h["segment"] not in seen
        seen.add(h["segment"])
        out.append(StopReasonRow(id=str(h["id"]), segment=h["segment"], reason_id=h["reason_id"], reason_label=h["reason_label"],
                             source=h["source"], fault_code=h["fault_code"], note=h["note"], photo_ref=h["photo_ref"],
                             merge_group=None if h["merge_group"] is None else str(h["merge_group"]),
                             assigned_by=None if h["assigned_by"] is None else str(h["assigned_by"]), created_at=h["created_at"],
                             in_force=first and (h["segment"], h["reason_id"]) in force))
    return StopHistory(stop_id=str(stop_id), machine_id=row.stop.machine_id, machine_name=row.machine_name, started_at=row.stop.started_at,
                       ended_at=row.stop.ended_at, fault_code=row.stop.fault_code, split_at=row.split_at, reasons=out)


def _windows(cal: Optional[dict[str, Any]], start: datetime, end: datetime, days: int) -> tuple[list[rules.Window], bool]:
    if cal and cal.get("shifts"):
        from datetime import time

        from rules import shift as rs

        def hm(v: str) -> time:
            h, m = str(v).split(":")[:2]
            return time(int(h), int(m))

        try:
            c = rs.Calendar(tz=cal["tz"], shifts=tuple(rs.ShiftDef(name=str(x["name"]), start=hm(x["start"]), end=hm(x["end"]))
                                                       for x in cal["shifts"]))
            wins = [w for w in rs.shift_windows(c, start, end) if w.start < end]
            return [rules.Window(w.key, f"{w.day.strftime('%a %d %b')} {w.name}", max(w.start, start), min(w.end, end)) for w in wins], True
        except Exception:  # noqa: BLE001 - a broken calendar falls back to whole days, never to an error on the line home
            pass
    return rules.day_windows(end, days), False


@router.get("/lines/{line_id}/stop-reasons/coverage", response_model=StopCoverageOut)
def coverage(line_id: UUID = Path(...), days: int = Query(7, ge=1, le=31),
             area: Optional[str] = Query(None, max_length=64, description=AREA_DESCRIPTION), principal=READ) -> StopCoverageOut:
    tenant_id, _ = _ids(principal)
    src, now = _source(), get_now()
    start = now - timedelta(days=days)
    with tenant_db(principal) as s:
        if src.line(s, tenant_id, line_id) is None:
            raise HTTPException(404, "No such line")
        cal = src.calendar(s, tenant_id, line_id)
        rows = src.stops(s, tenant_id, machine_id=None, line_id=line_id, start=start, end=now)
        records = src.records(s, line_id, start, now)
        scope = scope_of(s, line_id, area)
    if scope:
        rows = [r for r in rows if scope.holds(r.stop.machine_id)]
    d = downtime_rule.choose(records, start, now)
    stops = [r.stop for r in rows]
    splits = {r.stop.id: r.split_at for r in rows if r.split_at}
    reasons = [g for r in rows for g in r.reasons]
    total = None                               # the line's stop time, a running stop included
    if d.source != downtime_rule.NONE:
        # the stops the line's number counts (brief 364): once per machine, open ones to now, line-level ones too
        by_id = {r.id: r for r in stops}
        counted = [x for x in d.records if x.source == downtime_rule.STOP_LOG
                   and (not scope or scope.holds(x.machine_id))]
        stops = [rules.StopRec(x.id, x.machine_id, max(x.started_at, start), min(x.ended_at, now),
                               by_id[x.id].fault_code if x.id in by_id else x.reason_code, False)
                 for x in counted if not (x.id in by_id and by_id[x.id].ended_at is None)]
        total = round(sum(downtime_rule.minutes_in(x, start, now) for x in counted), 1)
    wins, by_shift = _windows(cal, start, now, days)
    cov = rules.coverage(wins, stops, reasons, splits)
    whole = rules.coverage([rules.Window("all", "all", start, now)], stops, reasons, splits)
    finished = round(sum(c.downtime_minutes for c in whole), 1)
    return StopCoverageOut(line_id=str(line_id), days=days, by_shift=by_shift, pct=rules.overall(whole),
                       line_source=None if d.source == downtime_rule.NONE else d.source,
                       downtime_minutes=finished if total is None else total,
                       running_minutes=0 if total is None else max(0, round(total - finished, 1)),
                       with_reason_minutes=round(sum(c.with_reason_minutes for c in whole), 1),
                       shifts=[StopCoverageShift(key=c.key, label=c.label, start=c.start, end=c.end, downtime_minutes=c.downtime_minutes,
                                             with_reason_minutes=c.with_reason_minutes, pct=c.pct) for c in cov])
