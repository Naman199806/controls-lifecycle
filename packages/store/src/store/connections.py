"""Live plant connections (brief 113): connection, signal map, health log, raw signals, derived KPI rows.

* A connection is one read-only source (OPC UA, MQTT, SQL, PI Web API, Canary, MES REST / SQL view) for one line.
  Only a label for its endpoint is stored: URLs with credentials, passwords and tokens are refused, because
  secrets stay in the collector's local config on the plant network.
* The signal map names, for each address (tag, topic or column), one machine of the line and one role.
  `save_map` replaces the whole map (a person confirmed every row in the wizard).
* Raw signals are kept (deduped on connection, address, ts) so every KPI traces back to them and the wizard can
  preview events before the connection is turned on. A value is a row of ``connection_value`` under its signal's
  number (``connection_series``, brief 381: a third of the space). Values written before that are still in
  ``connection_signal`` until ``move_values`` has moved them, so every read looks in both (``values_at`` and the view
  ``connection_signal_all``).
* Raw values older than the company's raw setting are removed by the daily job (brief 376). The job first writes the
  connection's `raw_removed_before`; a rebuild never reaches behind it, so what was worked out from removed values
  stays. Each address keeps the value that was in force at that line (the state or count the next hour is worked out
  from), which for a quiet address is also its last value.
* `replace_derived` writes the stops and production periods that `rules.signals` built (in the API) into
  downtime_event (source 'connection') and production_run, with the raw-signal trace on each row; brief 75's
  KPI reads then use them like imported rows. Rows of a window are replaced, never duplicated.

Read-only toward the plant: nothing in this module writes to a PLC, SCADA, historian or MES.
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

KINDS = ("opcua", "mqtt", "sql", "pi", "canary", "mes_rest", "mes_sql", "plc")
STATUSES = ("draft", "tested", "mapped", "on", "off")
ROLES = ("run_state", "good_count", "reject_count", "fault_code", "speed")
COUNTER_ROLES = ("good_count", "reject_count")
MAX_COUNTER_LIMIT = 4_294_967_295
MAX_DROPS = 2_000            # places a counter went down that are looked at for "seen N times", newest first
EVENT_KINDS = ("created", "tested", "test_failed", "browsed", "mapped", "on", "off", "down", "up", "degraded",
               "automation", "counter")
MAX_BROWSE = 5_000           # browse rows kept on the connection
MAX_MAP = 2_000              # mapped addresses per connection
MAX_GAPS_IN = 500            # gaps per upload
MAX_GAPS_READ = 2_000
MAX_SIGNALS_IN = 5_000       # raw signals per upload
MAX_SIGNALS_READ = 100_000   # raw signals read in one page; a rebuild reads every page of its window (brief 358)
MAX_TEXT = 200
FIRST_SLICE = timedelta(hours=2)   # signals_between: the first stretch of time read at once
DEFAULT_AUTOMATION = {"open_incident_on_fault": False}

_SECRET = re.compile(r"://[^/\s@]*:[^/\s@]*@|(pass(word|wd)?|pwd|secret|token|api[_-]?key)\s*[=:]", re.I)


# ---- records ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Connection:
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    kind: str
    endpoint_label: str
    status: str
    last_seen: Optional[datetime]
    health: dict[str, Any]
    browse: list[dict[str, Any]]
    automation: dict[str, Any]
    mapped: int
    created_at: datetime
    updated_at: datetime
    candidates_until: Optional[datetime] = None          # brief 365: read the tags waiting for approval until then
    raw_removed_before: Optional[datetime] = None   # source time; raw values before it were removed (brief 376)
    raw_removed_at: Optional[datetime] = None


@dataclass(frozen=True)
class MapIn:
    address: str
    machine_id: UUID
    role: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MapRow:
    id: UUID
    address: str
    machine_id: UUID
    machine_name: Optional[str]
    role: str
    params: dict[str, Any]
    confirmed_by: Optional[UUID]
    confirmed_at: datetime
    last_value: Optional[str]
    last_seen: Optional[datetime]
    approval_id: Optional[UUID] = None                   # brief 365: the rows one approval covered
    data_type: Optional[str] = None                      # brief 382: as the source reports it
    counter_limit: Optional[int] = None                  # brief 382: set by a person
    counter_reset_by_hand: bool = False


@dataclass(frozen=True)
class LatestValue:
    value: Optional[str]
    read_at: datetime                                    # when the newest reading arrived
    changed_at: datetime                                 # when the value now held was first seen
    watched_since: datetime                              # when the first reading arrived


@dataclass(frozen=True)
class ConnEvent:
    id: UUID
    kind: str
    detail: dict[str, Any]
    at: datetime


@dataclass(frozen=True)
class SignalIn:
    address: str
    ts: datetime
    value: Any


@dataclass(frozen=True)
class RawSignal:
    address: str
    ts: datetime
    value: Any                   # float, text or None


@dataclass(frozen=True)
class SaveSignalsResult:
    received: int
    accepted: int
    duplicates: int
    unmapped: int
    first_ts: Optional[datetime]
    last_ts: Optional[datetime]


@dataclass(frozen=True)
class ConnectionGap:
    connection_id: UUID
    start: datetime
    end: datetime
    reason: str


@dataclass(frozen=True)
class Reading:
    """A stretch in which the collector was really reading a connection (brief 368). `ended` None: still being read."""
    id: UUID
    start: datetime
    until: datetime
    ended: Optional[str] = None


@dataclass(frozen=True)
class GapIn:
    start: datetime
    end: datetime
    reason: str
    addresses: Sequence[str] = ()


@dataclass(frozen=True)
class DerivedStop:
    machine_id: UUID
    state: str
    start: datetime
    end: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool
    trace: list[str]


@dataclass(frozen=True)
class DerivedRun:
    machine_id: UUID
    shift: Optional[str]
    start: datetime
    end: datetime
    good: int
    reject: int
    ideal_cycle_seconds: Optional[float]
    trace: list[str]


@dataclass(frozen=True)
class DerivedUnread:
    """Parts a counter moved across a stretch that was not read (brief 383)."""
    machine_id: UUID
    role: str                # good | reject
    start: datetime
    end: datetime
    parts: int
    at_least: bool = False


# ---- helpers ------------------------------------------------------------------------------------

def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _aware(ts: Any, name: str) -> datetime:
    if not isinstance(ts, datetime) or ts.tzinfo is None:
        raise _bad(name, f"{name} must be a timezone-aware time (UTC)")
    return ts


_COLS = ("c.id, c.line_id, l.name as line_name, c.kind, c.endpoint_label, c.status, c.last_seen, c.health, "
         "c.browse, c.automation, c.created_at, c.updated_at, c.candidates_until, c.raw_removed_before, c.raw_removed_at, "
         "(select count(*) from signal_map m where m.connection_id = c.id) as mapped")
_FROM = "from connection c left join line l on l.id = c.line_id"


def _conn(r: Any) -> Connection:
    return Connection(id=r.id, line_id=r.line_id, line_name=r.line_name, kind=r.kind,
                      endpoint_label=r.endpoint_label, status=r.status, last_seen=r.last_seen,
                      health=_json(r.health, {}), browse=_json(r.browse, []),
                      automation={**DEFAULT_AUTOMATION, **_json(r.automation, {})}, mapped=int(r.mapped),
                      created_at=r.created_at, updated_at=r.updated_at, candidates_until=r.candidates_until,
                      raw_removed_before=r.raw_removed_before, raw_removed_at=r.raw_removed_at)


def check_label(label: Optional[str]) -> str:
    """An endpoint label is a name for people; refuse anything that looks like it holds a credential."""
    text_ = (label or "").strip()
    if not text_ or len(text_) > 200:
        raise _bad("endpoint_label", "the endpoint label needs 1-200 characters")
    if _SECRET.search(text_):
        raise _bad("endpoint_label", "the endpoint label looks like it holds a password or token: keep secrets in "
                                     "the collector's local config and give the connection a plain name here")
    return text_


def log_event(s: TenantSession, connection_id: UUID, kind: str, detail: Optional[Mapping[str, Any]] = None) -> None:
    if kind not in EVENT_KINDS:
        raise _bad("kind", f"unknown connection event {kind!r}")
    execute(s, "insert into connection_event (id, tenant_id, connection_id, kind, detail, at) "
               "values (:id, :t, :c, :k, cast(:d as jsonb), clock_timestamp())",
            id=uuid7(), t=s.tenant_id, c=connection_id, k=kind, d=json.dumps(dict(detail or {}), default=str))


def _touch(s: TenantSession, connection_id: UUID, sets: str = "", **params: Any) -> None:
    sql = "update connection set updated_at = now()" + (f", {sets}" if sets else "") + " where id = :id"
    if execute(s, sql, id=connection_id, **params) == 0:
        raise StoreNotFound(f"connection {connection_id} not found",
                            details={"table": "connection", "id": str(connection_id)})


# ---- where the values are (brief 381) -------------------------------------------------------------
#
# Each helper is SQL text built from column names and bound parameters only, never from a value.

def _halves(connection: str, address: str, where: str) -> tuple[str, str]:
    return ("select v.ts, v.value_num, v.value_text, v.received_at from connection_value v where v.series_id = "
            f"(select k.id from connection_series k where k.connection_id = {connection} and k.address = {address}) "
            f"and {where}",
            "select o.ts, o.value_num, o.value_text, o.received_at from connection_signal o "
            f"where o.connection_id = {connection} and o.address = {address} and {where}")


def values_at(connection: str, address: str, where: str = "true") -> str:
    """(ts, value_num, value_text, received_at) of one signal, old and new rows together, as a FROM item. ``where``
    goes inside each half: Postgres does not use an index for a condition written around them."""
    new, old = _halves(connection, address, where)
    return f"({new} union all {old})"


def first_values(connection: str, address: str, where: str = "true", *, newest: bool = True, limit: str = "1") -> str:
    """The newest (or oldest) ``limit`` values of one signal, as a FROM item. Each half is ordered and cut on its own, so
    each is read from its index however much it holds."""
    order = f"order by ts {'desc' if newest else 'asc'} limit {limit}"
    new, old = _halves(connection, address, where)
    return f"(select * from (({new} {order}) union all ({old} {order})) both_halves {order})"


def newest_ts(connection: str, before: str = "'infinity'") -> str:
    """The time of the newest value of a connection (before ``before``): one index probe for each of its signals."""
    return ("greatest((select max(m.ts) from connection_series k cross join lateral (select v.ts from connection_value v "
            f"where v.series_id = k.id and v.ts < {before} order by v.ts desc limit 1) m "
            f"where k.connection_id = {connection}), (select max(o.ts) from connection_signal o "
            f"where o.connection_id = {connection} and o.ts < {before}))")


def _first_ts_after(connection: str, at_: str) -> str:
    return ("least((select min(m.ts) from connection_series k cross join lateral (select v.ts from connection_value v "
            f"where v.series_id = k.id and v.ts > {at_} order by v.ts limit 1) m where k.connection_id = {connection}), "
            f"(select min(o.ts) from connection_signal o where o.connection_id = {connection} and o.ts > {at_}))")


#: the addresses of connection :c that hold a value in either table; the old one is walked by its index, never scanned
_ADDRESSES = """
    with recursive old(address) as (
      (select address from connection_signal where connection_id = :c order by address limit 1)
      union all
      select (select x.address from connection_signal x where x.connection_id = :c and x.address > old.address
              order by x.address limit 1) from old where old.address is not null),
    a(address) as (select address from old where address is not null
                   union select address from connection_series where connection_id = :c)"""


# ---- connection -----------------------------------------------------------------------------------

def create(s: TenantSession, line_id: UUID, kind: str, endpoint_label: str) -> Connection:
    if kind not in KINDS:
        raise _bad("kind", f"kind must be one of {', '.join(KINDS)}", value=kind)
    label = check_label(endpoint_label)
    require_visible(s, "line", line_id)
    cid = uuid7()
    execute(s, "insert into connection (id, tenant_id, line_id, kind, endpoint_label, automation, created_by) "
               "values (:id, :t, :l, :k, :e, cast(:a as jsonb), :u)",
            id=cid, t=s.tenant_id, l=line_id, k=kind, e=label, a=json.dumps(DEFAULT_AUTOMATION), u=s.user_id)
    log_event(s, cid, "created", {"kind": kind})
    return get(s, cid)


def get(s: TenantSession, connection_id: UUID) -> Connection:
    r = one_or_none(s, f"select {_COLS} {_FROM} where c.id = :id", id=connection_id)
    if r is None:
        raise StoreNotFound(f"connection {connection_id} not found",
                            details={"table": "connection", "id": str(connection_id)})
    return _conn(r)


def list_connections(s: TenantSession, *, line_id: Optional[UUID] = None, cursor: Optional[str] = None,
                     limit: Optional[int] = None, line_ids: Optional[Sequence[str]] = None) -> Page[Connection]:
    n = clamp_limit(limit)
    key = decode_cursor("connection", cursor)
    where, params = ["true"], {"lim": n + 1}
    if line_id is not None:
        where.append("c.line_id = :l")
        params["l"] = line_id
    if line_ids is not None:                                       # brief 371: a key's own lines
        where.append("c.line_id = any(cast(:ls as uuid[]))")
        params["ls"] = [str(x) for x in line_ids]
    if key is not None:
        where.append("c.id > :after")
        params["after"] = UUID(key[0])
    got = rows(s, f"select {_COLS} {_FROM} where {' and '.join(where)} order by c.id limit :lim", **params)
    nxt = encode_cursor("connection", [got[n - 1].id]) if len(got) > n else None
    return Page(items=[_conn(r) for r in got[:n]], next_cursor=nxt)


def set_status(s: TenantSession, connection_id: UUID, status: str) -> Connection:
    if status not in STATUSES:
        raise _bad("status", f"status must be one of {', '.join(STATUSES)}", value=status)
    _touch(s, connection_id, "status = :st", st=status)
    if status in ("on", "off"):
        log_event(s, connection_id, status)
    return get(s, connection_id)


def set_automation(s: TenantSession, connection_id: UUID, *, open_incident_on_fault: bool) -> Connection:
    auto = {"open_incident_on_fault": bool(open_incident_on_fault)}
    _touch(s, connection_id, "automation = cast(:a as jsonb)", a=json.dumps(auto))
    log_event(s, connection_id, "automation", auto)
    return get(s, connection_id)


def set_health(s: TenantSession, connection_id: UUID, health: Mapping[str, Any], *,
               event: Optional[str] = None) -> None:
    _touch(s, connection_id, "health = cast(:h as jsonb)", h=json.dumps(dict(health), default=str))
    if event:
        log_event(s, connection_id, event, {k: health[k] for k in ("status", "warnings") if k in health})


def list_events(s: TenantSession, connection_id: UUID, *, limit: int = 50) -> list[ConnEvent]:
    require_visible(s, "connection", connection_id)
    got = rows(s, "select id, kind, detail, at from connection_event where connection_id = :c "
                  "order by at desc, id desc limit :n", c=connection_id, n=max(1, min(limit, 200)))
    return [ConnEvent(id=r.id, kind=r.kind, detail=_json(r.detail, {}), at=r.at) for r in got]


# ---- test and browse ------------------------------------------------------------------------------

def save_browse(s: TenantSession, connection_id: UUID, items: Sequence[Mapping[str, Any]], *, ok: bool,
                error: Optional[str] = None) -> Connection:
    """The collector's connection test: ok with what it could browse, or the error it got."""
    c = get(s, connection_id)
    if not ok:
        log_event(s, connection_id, "test_failed", {"error": (error or "unknown error")[:500]})
        return c
    clean = []
    for it in list(items)[:MAX_BROWSE]:
        addr = str(it.get("address") or "").strip()[:500]
        if addr:
            kept = {"address": addr, "name": str(it.get("name") or addr)[:200]}
            if it.get("data_type"):
                kept["data_type"] = str(it["data_type"])[:40]
            clean.append(kept)
    status = "tested" if c.status == "draft" else c.status
    _touch(s, connection_id, "browse = cast(:b as jsonb), status = :st, last_seen = coalesce(last_seen, now())",
           b=json.dumps(clean), st=status)
    log_event(s, connection_id, "tested", {"browsed": len(clean)})
    types = {x["address"]: x["data_type"] for x in clean if x.get("data_type")}
    for r in get_map(s, connection_id):
        if r.address in types and types[r.address] != r.data_type:
            execute(s, "update signal_map set data_type = :d where id = :id", d=types[r.address], id=r.id)
    return get(s, connection_id)


# ---- signal map -----------------------------------------------------------------------------------

def _map_row(r: Any) -> MapRow:
    return MapRow(id=r.id, address=r.address, machine_id=r.machine_id, machine_name=r.machine_name, role=r.role,
                  params=_json(r.params, {}), confirmed_by=r.confirmed_by, confirmed_at=r.confirmed_at,
                  last_value=r.last_value, last_seen=r.last_seen, approval_id=r.approval_id, data_type=r.data_type,
                  counter_limit=r.counter_limit, counter_reset_by_hand=r.counter_reset_by_hand)


def get_map(s: TenantSession, connection_id: UUID) -> list[MapRow]:
    require_visible(s, "connection", connection_id)
    got = rows(s, "select m.id, m.address, m.machine_id, mc.name as machine_name, m.role, m.params, m.confirmed_by, "
                  "m.confirmed_at, m.last_value, m.last_seen, m.approval_id, m.data_type, "
                  "m.counter_limit, m.counter_reset_by_hand from signal_map m "
                  "left join machine mc on mc.id = m.machine_id where m.connection_id = :c "
                  "order by m.address limit :n", c=connection_id, n=MAX_MAP)
    return [_map_row(r) for r in got]


def _checked(s: TenantSession, c: Connection, items: Sequence[MapIn]) -> list[MapIn]:
    """The rows as they may be stored: each machine on the connection's line, an address once, a machine each role
    once, and an ideal cycle time with every good count."""
    on_line = {r.id for r in rows(s, "select id from machine where line_id = :l", l=c.line_id)}
    seen_addr: set[str] = set()
    seen_role: set[tuple[UUID, str]] = set()
    clean: list[MapIn] = []
    for it in items:
        addr = (it.address or "").strip()
        if not addr or len(addr) > 500:
            raise _bad("address", "each mapped address needs 1-500 characters")
        if it.role not in ROLES:
            raise _bad("role", f"role must be one of {', '.join(ROLES)}", value=it.role)
        if it.machine_id not in on_line:
            raise _bad("machine_id", "each mapped machine must be on the connection's line",
                       machine_id=str(it.machine_id))
        if addr in seen_addr:
            raise _bad("address", f"the address {addr!r} is mapped more than once")
        if (it.machine_id, it.role) in seen_role:
            raise _bad("role", f"a machine can have each role only once ({it.role})")
        params = dict(it.params or {})
        if it.role == "good_count":
            ideal = params.get("ideal_cycle_seconds")
            if not isinstance(ideal, (int, float)) or isinstance(ideal, bool) or not math.isfinite(ideal) or ideal <= 0:
                raise _bad("params", "a good-count signal needs the machine's ideal cycle time in seconds "
                                     "(params.ideal_cycle_seconds > 0) for performance")
        seen_addr.add(addr)
        seen_role.add((it.machine_id, it.role))
        clean.append(MapIn(addr, it.machine_id, it.role, params))
    return clean


def _insert_row(s: TenantSession, connection_id: UUID, it: MapIn, *, approval_id: Optional[UUID] = None,
                prev: Optional[MapRow] = None, data_type: Optional[str] = None) -> None:
    same = prev is not None and (prev.machine_id, prev.role) == (it.machine_id, it.role)
    execute(s, "insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, params, "
               "confirmed_by, last_value, last_seen, approval_id, data_type, counter_limit, counter_reset_by_hand) "
               "values (:id, :t, :c, :a, :m, :r, cast(:p as jsonb), :u, :lv, :ls, :ap, :dt, :cl, :ch)",
            id=uuid7(), t=s.tenant_id, c=connection_id, a=it.address, m=it.machine_id, r=it.role,
            p=json.dumps(it.params, default=str), u=s.user_id, lv=prev.last_value if prev else None,
            ls=prev.last_seen if prev else None, ap=approval_id,
            dt=data_type or (prev.data_type if prev else None),
            cl=prev.counter_limit if same else None, ch=prev.counter_reset_by_hand if same else False)


def _types(c: Connection) -> dict[str, str]:
    """The data type the source reported for each address it listed."""
    return {b["address"]: b["data_type"] for b in c.browse if b.get("data_type")}


def save_map(s: TenantSession, connection_id: UUID, items: Sequence[MapIn]) -> list[MapRow]:
    """Replace the connection's map. Each machine must be on the connection's line; an address maps once and a
    machine has each role once; a good-count row needs the machine's ideal cycle time."""
    c = get(s, connection_id)
    if len(items) > MAX_MAP:
        raise _bad("items", f"at most {MAX_MAP} mapped signals per connection")
    clean = _checked(s, c, items)
    old = {r.address: r for r in get_map(s, connection_id)}
    execute(s, "delete from signal_map where connection_id = :c", c=connection_id)
    for it in clean:
        prev = old.get(it.address)
        same = prev is not None and (prev.machine_id, prev.role) == (it.machine_id, it.role)
        _insert_row(s, connection_id, it, approval_id=prev.approval_id if prev is not None and same else None,
                    prev=prev, data_type=_types(c).get(it.address))
    status = "mapped" if c.status in ("draft", "tested") and clean else c.status
    _touch(s, connection_id, "status = :st", st=status)
    log_event(s, connection_id, "mapped", {"signals": len(clean)})
    return get_map(s, connection_id)


def set_counter(s: TenantSession, connection_id: UUID, address: str, *, limit: Optional[int],
                reset_by_hand: bool) -> MapRow:
    """What a person says about one mapped counter: it starts again after ``limit``, or it is reset by hand, or
    (neither) the rule decides. Logged on the connection."""
    old = next((r for r in get_map(s, connection_id) if r.address == address), None)
    if old is None or old.role not in COUNTER_ROLES:
        raise _bad("address", "that address is not mapped as a counter on this connection")
    if limit is not None and (reset_by_hand or not 1 <= limit <= MAX_COUNTER_LIMIT):
        raise _bad("limit", f"give a limit from 1 to {MAX_COUNTER_LIMIT}, or say it is reset by hand, not both")
    execute(s, "update signal_map set counter_limit = :l, counter_reset_by_hand = :h where id = :id",
            l=limit, h=bool(reset_by_hand), id=old.id)
    log_event(s, connection_id, "counter", {
        "address": address, "limit": limit, "reset_by_hand": bool(reset_by_hand), "was_limit": old.counter_limit,
        "was_reset_by_hand": old.counter_reset_by_hand, "by": str(s.user_id) if s.user_id else None})
    _touch(s, connection_id)
    return next(r for r in get_map(s, connection_id) if r.id == old.id)


def counter_drops(s: TenantSession, connection_id: UUID, address: str) -> list[tuple[float, datetime, float, datetime]]:
    """Where this counter's held values went down: (value before, its time, value, its time), newest first."""
    require_visible(s, "connection", connection_id)
    got = rows(s, "select pv, pts, value_num, ts from (select value_num, ts, lag(value_num) over w as pv, "
                  f"lag(ts) over w as pts from {values_at(':c', ':a', 'value_num is not null')} both_ "
                  "window w as (order by ts)) x where value_num < pv "
                  "order by ts desc limit :n", c=connection_id, a=address, n=MAX_DROPS)
    return [(r.pv, r.pts, r.value_num, r.ts) for r in got]


def first_signal_at(s: TenantSession, connection_id: UUID) -> Optional[datetime]:
    """The source time of the oldest raw value still held."""
    require_visible(s, "connection", connection_id)
    r = one_or_none(s, f"select {_first_ts_after(':c', "'-infinity'")} as at", c=connection_id)
    return r.at if r is not None else None


def approve_signals(s: TenantSession, connection_id: UUID, approval_id: UUID, items: Sequence[MapIn]) -> list[MapRow]:
    """Add the rows one approval covers (brief 365); the rows already there stay as they are. Returns the new ones."""
    c = get(s, connection_id)
    old = get_map(s, connection_id)
    if len(old) + len(items) > MAX_MAP:
        raise _bad("items", f"at most {MAX_MAP} mapped signals per connection")
    clean = _checked(s, c, items)
    addresses, signals = {r.address for r in old}, {(r.machine_id, r.role) for r in old}
    for it in clean:
        if it.address in addresses or (it.machine_id, it.role) in signals:
            raise _bad("address", f"{it.address!r} or this machine's {it.role} is already approved")
        _insert_row(s, connection_id, it, approval_id=approval_id, data_type=_types(c).get(it.address))
    status = "mapped" if c.status in ("draft", "tested") and clean else c.status
    _touch(s, connection_id, "status = :st", st=status)
    log_event(s, connection_id, "mapped", {"signals": len(old) + len(clean), "approved": len(clean)})
    new = {it.address for it in clean}
    return [r for r in get_map(s, connection_id) if r.address in new]


def remove_approved(s: TenantSession, connection_id: UUID, approval_id: UUID,
                    machine_id: Optional[UUID] = None) -> list[MapRow]:
    """Take back what one approval added, or one machine of it. Returns the rows removed."""
    c = get(s, connection_id)
    old = get_map(s, connection_id)
    gone = [r for r in old if r.approval_id == approval_id and (machine_id is None or r.machine_id == machine_id)]
    for r in gone:
        execute(s, "delete from signal_map where id = :id", id=r.id)
    if gone:
        status = "tested" if c.status == "mapped" and len(gone) == len(old) else c.status
        _touch(s, connection_id, "status = :st", st=status)
        log_event(s, connection_id, "mapped", {"signals": len(old) - len(gone), "undone": len(gone)})
    return gone


def read_candidates(s: TenantSession, connection_id: UUID, until: datetime) -> None:
    """Ask the collector to also read the tags waiting for approval, until ``until``."""
    _touch(s, connection_id, "candidates_until = :u", u=_aware(until, "until"))


def latest_values(s: TenantSession, connection_id: UUID, addresses: Sequence[str]) -> dict[str, LatestValue]:
    """For each address with a reading: its newest value, when that value began and when reading it began."""
    require_visible(s, "connection", connection_id)
    recent = "ts >= n.ts - interval '1 hour'"
    differs = "(value_num is distinct from n.value_num or value_text is distinct from n.value_text)"
    after_change = (f"{recent} and ts > coalesce((select d.ts from "
                    f"{first_values(':c', 'a.address', differs)} d), '-infinity')")
    got = rows(s, f"""
        select a.address, n.value_num, n.value_text, n.received_at,
               (select min(x.received_at) from {values_at(':c', 'a.address', after_change)} x) as changed_at,
               (select min(f.received_at) from {values_at(':c', 'a.address', recent)} f) as watched_since
          from unnest(cast(:a as text[])) as a(address)
          join lateral {first_values(':c', 'a.address')} n on true
    """, c=connection_id, a=list(addresses)[:MAX_MAP])
    return {r.address: LatestValue(value=r.value_text if r.value_num is None else f"{r.value_num:.15g}",
                                   read_at=r.received_at, changed_at=r.changed_at, watched_since=r.watched_since)
            for r in got}


# ---- raw signals ----------------------------------------------------------------------------------

def _split(v: Any) -> tuple[Optional[float], Optional[str]]:
    if v is None:
        return None, None
    if isinstance(v, bool):
        return (1.0 if v else 0.0), None
    if isinstance(v, (int, float)):
        return (float(v), None) if math.isfinite(v) else (None, None)
    return None, str(v)[:MAX_TEXT]


def writes_new(s: TenantSession | ServiceSession) -> bool:
    """Where an upload writes (brief 381): false until the move of the old values has been started."""
    return bool(one_or_none(s, "select writes_new from connection_value_store").writes_new)


def _insert_values(s: TenantSession, connection_id: UUID, addresses: list[str], times: list[datetime],
                   nums: list[Optional[float]], texts: list[Optional[str]], received_at: datetime) -> int:
    """One statement for the whole upload: a round trip per value made a week's backlog take days (brief 363). A value
    held already, in either table, is left as it is. Returns how many were new."""
    sent = ("unnest(cast(:a as text[]), cast(:ts as timestamptz[]), cast(:n as double precision[]), "
            "cast(:x as text[])) with ordinality as u(address, ts, num, txt, n_)")
    params: dict[str, Any] = {"t": s.tenant_id, "c": connection_id, "r": received_at, "a": addresses, "ts": times,
                              "n": nums, "x": texts}
    if not writes_new(s):
        return execute(
            s, "insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num, value_text, "
               "received_at) select u.id, :t, :c, u.address, u.ts, u.num, u.txt, :r from unnest(cast(:ids as uuid[]), "
               "cast(:a as text[]), cast(:ts as timestamptz[]), cast(:n as double precision[]), cast(:x as text[])) "
               "with ordinality as u(id, address, ts, num, txt, n_) where not exists (select 1 from connection_series k "
               "join connection_value v on v.series_id = k.id where k.connection_id = :c and k.address = u.address "
               "and v.ts = u.ts) order by u.n_ on conflict (connection_id, address, ts) do nothing",
            ids=[uuid7() for _ in addresses], **params)
    _ensure_series(s, s.tenant_id, connection_id, addresses)
    return execute(
        s, "insert into connection_value (ts, received_at, value_num, series_id, tenant_id, value_text) "
           f"select u.ts, :r, u.num, k.id, :t, u.txt from {sent} "
           "join connection_series k on k.connection_id = :c and k.address = u.address "
           "where not exists (select 1 from connection_signal o where o.connection_id = :c and o.address = u.address "
           "and o.ts = u.ts) order by k.id, u.ts, u.n_ on conflict (series_id, ts) do nothing", **params)


def _ensure_series(s: TenantSession | ServiceSession, tenant_id: UUID, connection_id: UUID,
                   addresses: Sequence[str]) -> None:
    """A number for each signal not seen before (asked first, so an upload of known signals uses no numbers)."""
    execute(s, "insert into connection_series (tenant_id, connection_id, address) "
               "select :t, :c, a.address from (select distinct unnest(cast(:a as text[])) as address) a "
               "where not exists (select 1 from connection_series k where k.connection_id = :c and "
               "k.address = a.address) order by a.address on conflict (connection_id, address) do nothing",
            t=tenant_id, c=connection_id, a=list(addresses))


def save_signals(s: TenantSession, connection_id: UUID, items: Sequence[SignalIn], *,
                 received_at: datetime) -> SaveSignalsResult:
    """Keep raw values (a repeat of the same address and time is a duplicate), update last value / last seen."""
    require_visible(s, "connection", connection_id)
    if len(items) > MAX_SIGNALS_IN:
        raise _bad("items", f"at most {MAX_SIGNALS_IN} signals per upload")
    for it in items:
        if not (it.address or "").strip() or len(it.address) > 500:
            raise _bad("address", "each signal needs an address of 1-500 characters")
        _aware(it.ts, "ts")
    _aware(received_at, "received_at")
    mapped = {r.address for r in rows(s, "select address from signal_map where connection_id = :c", c=connection_id)}
    unmapped = 0
    newest: dict[str, SignalIn] = {}
    addresses, times, nums, texts = [], [], [], []
    for it in items:
        addr = it.address.strip()
        num, txt = _split(it.value)
        addresses.append(addr)
        times.append(it.ts)
        nums.append(num)
        texts.append(txt)
        if addr not in mapped:
            unmapped += 1
        cur = newest.get(addr)
        if cur is None or it.ts > cur.ts:
            newest[addr] = it
    accepted = 0 if not items else _insert_values(s, connection_id, addresses, times, nums, texts, received_at)
    dup = len(items) - accepted
    latest = [(a, _split(it.value), it.ts) for a, it in newest.items() if a in mapped]
    if latest:
        execute(s, "update signal_map m set last_value = u.v, last_seen = u.ts from unnest(cast(:a as text[]), "
                   "cast(:v as text[]), cast(:ts as timestamptz[])) as u(address, v, ts) "
                   "where m.connection_id = :c and m.address = u.address and (m.last_seen is null or m.last_seen <= u.ts)",
                c=connection_id, a=[a for a, _v, _t in latest],
                v=[txt if txt is not None else (None if num is None else f"{num:g}") for _a, (num, txt), _t in latest],
                ts=[ts for _a, _v, ts in latest])
    ts_all = [it.ts for it in items]
    if ts_all:
        _touch(s, connection_id, "last_seen = greatest(coalesce(last_seen, :ts), :ts)", ts=max(ts_all))
    return SaveSignalsResult(received=len(items), accepted=accepted, duplicates=dup, unmapped=unmapped,
                             first_ts=min(ts_all) if ts_all else None, last_ts=max(ts_all) if ts_all else None)


def _raw(r: Any) -> RawSignal:
    return RawSignal(address=r.address, ts=r.ts, value=r.value_num if r.value_num is not None else r.value_text)


def signals_between(s: TenantSession, connection_id: UUID, start: datetime, end: datetime, *,
                    addresses: Optional[Sequence[str]] = None) -> list[RawSignal]:
    """Every raw value with start <= ts < end, oldest first. Read a slice of time after the other, the slice growing
    over quiet stretches and each one in pages: a rebuild replaces the whole window, so a value left out here would be
    time taken out of the numbers without anyone being told."""
    require_visible(s, "connection", connection_id)
    extra = " and address = any(:addrs)" if addresses is not None else ""
    out: list[RawSignal] = []
    params: dict[str, Any] = {"c": connection_id, "n": MAX_SIGNALS_READ}
    if addresses is not None:
        params["addrs"] = list(addresses)
    at_, step = start, FIRST_SLICE
    while at_ < end:
        upto = end if end - at_ <= step else at_ + step
        after, got_here = "", 0
        params.update(a=at_, b=upto)
        while True:
            got = rows(s, "select address, ts, value_num, value_text from connection_signal_all where "
                          f"connection_id = :c and ts >= :a and ts < :b{extra}{after} order by ts, address limit :n",
                       **params)
            out += [_raw(r) for r in got]
            got_here += len(got)
            if len(got) < MAX_SIGNALS_READ:
                break
            after = " and (ts, address) > (:at, :addr)"                # (address, ts) is unique per connection
            params.update(a=got[-1].ts, at=got[-1].ts, addr=got[-1].address)
        at_ = upto
        if got_here < MAX_SIGNALS_READ // 4:
            step *= 4
    return out


def last_before(s: TenantSession, connection_id: UUID, at_: datetime, addresses: Sequence[str]) -> list[RawSignal]:
    """The newest raw value of each address strictly before `at_` (the state / counter at a window start)."""
    if not addresses:
        return []
    # one index probe per address: `distinct on` read every older value, so each batch of a long backlog cost more
    # than the one before (brief 363)
    got = rows(s, "select a.address, x.ts, x.value_num, x.value_text from unnest(cast(:addrs as text[])) a(address) "
                  f"cross join lateral {first_values(':c', 'a.address', 'ts < :at')} x",
               c=connection_id, addrs=list(addresses), at=at_)
    return sorted((_raw(r) for r in got), key=lambda r: (r.ts, r.address))


def timestamps_since(s: TenantSession, connection_id: UUID, since: datetime) -> dict[str, list[datetime]]:
    """Value times per address since `since` (bounded), for gap checks."""
    got = rows(s, "select address, ts from connection_signal_all where connection_id = :c and ts >= :a "
                  "order by address, ts limit :n", c=connection_id, a=since, n=MAX_SIGNALS_READ)
    out: dict[str, list[datetime]] = {}
    for r in got:
        out.setdefault(r.address, []).append(r.ts)
    return out


# ---- stretches that could not be read (brief 336) -----------------------------------------------------

def save_gaps(s: TenantSession, connection_id: UUID, gaps: Sequence[GapIn]) -> int:
    """Keep each gap once (by its start); a resend with a later end widens it. Returns how many were given."""
    require_visible(s, "connection", connection_id)
    for g in gaps:
        if _aware(g.end, "end") <= _aware(g.start, "start"):
            raise _bad("end", "a gap must end after it starts")
        execute(s, "insert into connection_gap (id, tenant_id, connection_id, started_at, ended_at, reason, addresses) "
                   "values (:id, :t, :c, :a, :b, :why, cast(:ad as jsonb)) on conflict (connection_id, started_at) "
                   "do update set ended_at = greatest(connection_gap.ended_at, excluded.ended_at)",
                id=uuid7(), t=s.tenant_id, c=connection_id, a=g.start, b=g.end, why=g.reason[:300] or "not read",
                ad=json.dumps([str(a)[:500] for a in g.addresses][:MAX_MAP]))
    return len(gaps)


def gaps_between(s: TenantSession, connection_id: UUID, start: datetime, end: datetime) -> list[ConnectionGap]:
    """The connection's gaps that overlap [start, end), oldest first (bounded)."""
    require_visible(s, "connection", connection_id)
    got = rows(s, "select connection_id, started_at, ended_at, reason from connection_gap where connection_id = :c "
                  "and ended_at > :a and started_at < :b order by started_at limit :n",
               c=connection_id, a=start, b=end, n=MAX_GAPS_READ)
    return [ConnectionGap(r.connection_id, r.started_at, r.ended_at, r.reason) for r in got]


def line_gaps(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[ConnectionGap]:
    """Gaps of the line's connections that are on, overlapping [start, end): the newest MAX_GAPS_READ, oldest first."""
    got = rows(s, "select g.connection_id, g.started_at, g.ended_at, g.reason from connection_gap g join connection c "
                  "on c.id = g.connection_id where c.line_id = :l and c.status = 'on' and g.ended_at > :a "
                  "and g.started_at < :b order by g.started_at desc limit :n",
               l=line_id, a=start, b=end, n=MAX_GAPS_READ)
    return [ConnectionGap(r.connection_id, r.started_at, r.ended_at, r.reason) for r in reversed(got)]


def line_unread(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[tuple[datetime, Optional[datetime], str]]:
    """``line_gaps`` and ``unread_now`` in one read: (start, end, reason) for a gap, (last value, None, endpoint name)
    for a source that cannot be read now. For pages that count their queries (the cockpit)."""
    got = rows(s, "(select g.started_at as a, g.ended_at as b, g.reason as what from connection_gap g "
                  "join connection c on c.id = g.connection_id where c.line_id = :l and c.status = 'on' "
                  "and g.ended_at > :a and g.started_at < :b order by g.started_at desc limit :n) union all "
                  "(select greatest(n.ts, (select max(until_at) from connection_reading r where r.connection_id = c.id)), "
                  "cast(null as timestamptz), c.endpoint_label from connection c "
                  f"cross join lateral (select {newest_ts('c.id')} as ts) n where c.line_id = :l and c.status = 'on' "
                  "and c.health->>'status' = 'down' and n.ts is not null)",
               l=line_id, a=start, b=end, n=MAX_GAPS_READ)
    return [(r.a, r.b, r.what) for r in got]


def unread_machines(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[str]:
    """The machines fed by a connection of the line that has a gap in [start, end) or cannot be read now."""
    return [r.name for r in rows(s, f"""
        select distinct m.name from connection c
        join signal_map sm on sm.connection_id = c.id join machine m on m.id = sm.machine_id
        where c.line_id = :l and c.status = 'on' and (
          exists (select 1 from connection_gap g where g.connection_id = c.id and g.ended_at > :a and g.started_at < :b)
          or (c.health->>'status' = 'down'
              and {newest_ts('c.id')} < :b))
        order by 1 limit 200
    """, l=line_id, a=start, b=end)]


# ---- when the source was being read (brief 368) -----------------------------------------------------

READINGS_READ = 500


def _reading(r: Any) -> Reading:
    return Reading(r.stretch_id, r.started_at, r.until_at, r.ended)


def save_reading(s: TenantSession, connection_id: UUID, stretches: Sequence[Reading]) -> dict[UUID, Reading]:
    """Keep each stretch once (by the collector's id): it only ever gets longer, and an end once given stays. Returns
    what was held before for the ones already known."""
    require_visible(s, "connection", connection_id)
    held = {r.stretch_id: _reading(r) for r in rows(
        s, "select stretch_id, started_at, until_at, ended from connection_reading where connection_id = :c and "
           "stretch_id = any(:ids)", c=connection_id, ids=[x.id for x in stretches])}
    for x in stretches:
        execute(s, "insert into connection_reading (tenant_id, connection_id, stretch_id, started_at, until_at, ended) "
                   "values (:t, :c, :i, :a, :b, :e) on conflict (connection_id, stretch_id) do update set "
                   "until_at = greatest(connection_reading.until_at, excluded.until_at), "
                   "ended = coalesce(connection_reading.ended, excluded.ended), reported_at = now()",
                t=s.tenant_id, c=connection_id, i=x.id, a=x.start, b=max(x.start, x.until), e=x.ended)
    return held


def reading_upto(s: TenantSession, connection_id: UUID, at_: datetime) -> list[Reading]:
    """The stretches that had started by `at_`, newest first (bounded)."""
    return [_reading(r) for r in rows(
        s, "select stretch_id, started_at, until_at, ended from connection_reading where connection_id = :c and "
           "started_at <= :at order by started_at desc limit :n", c=connection_id, at=at_, n=READINGS_READ)]


def reading_until(s: TenantSession, connection_id: UUID) -> Optional[datetime]:
    """The last moment the collector is known to have been reading; None when it never said."""
    r = one_or_none(s, "select max(until_at) as b from connection_reading where connection_id = :c", c=connection_id)
    return r.b if r is not None else None


# ---- old raw values go (brief 376) -----------------------------------------------------------------

REMOVE_BATCH = 5000


@dataclass(frozen=True)
class RemovalTarget:
    tenant_id: UUID
    connection_id: UUID
    raw_days: int                        # the company's one raw setting
    offset_s: float                      # seconds the source's clock is behind (negative: ahead)
    received_to: Optional[datetime]      # its newest value, or where an unfinished catch-up began: the plant PC may
                                         # still hold what comes after, so nothing there is past the setting yet


#: how far behind a source's clock is: the accepted correction, else what brief 366 judged it to be
_OFFSET_SQL = ("coalesce((select k.seconds from clock_correction k where k.connection_id = c.id and k.undone_at is null "
               "and k.until_ts is null limit 1), case when c.health->'clock'->>'verdict' in ('behind', 'ahead') "
               "then cast(c.health->'clock'->>'offset_s' as double precision) end, 0)")


#: where the first value begins that is still to come or to be worked out; null when nothing is waiting. ``holds_from`` is
#: the oldest value the plant PC says it has still to send, written by the API only when it reads as a time (brief 379)
_WAITING_SQL = ("least((select least(u.from_ts, u.pending_from) from connection_catch_up u where u.connection_id = c.id "
                "and u.done_at is null), cast(c.health->>'holds_from' as timestamptz))")
#: up to where this connection's values are in and worked out: its newest value, or the newest one before what is
#: waiting. Not the waiting value itself: the hours between the two are finished only when it is worked out, and need the
#: values before them. (least() leaves nulls aside)
_RECEIVED_SQL = (f"(select case when w.at_ is null then {newest_ts('c.id')} "
                 f"else least(w.at_, {newest_ts('c.id', 'w.at_')}) end from (select {_WAITING_SQL} as at_) w)")


def removal_targets(s: ServiceSession, connection_id: Optional[UUID] = None) -> list[RemovalTarget]:
    """Every connection of every company, with what decides how far back its raw values are kept. With an id only that
    one, its row locked: what is decided stands until the caller commits."""
    one = connection_id is not None
    if one:
        execute(s, "select 1 from connection where id = :c for update", c=connection_id)
    got = rows(s, "select c.tenant_id, c.id, coalesce(t.raw_days, 30) as raw_days, "
                  f"{_OFFSET_SQL} as offset_s, {_RECEIVED_SQL} as received_to from connection c "
                  f"left join ts_settings t on t.tenant_id = c.tenant_id {'where c.id = :c ' if one else ''}"
                  "order by c.tenant_id, c.id", **({"c": connection_id} if one else {}))
    return [RemovalTarget(r.tenant_id, r.id, int(r.raw_days), float(r.offset_s), r.received_to) for r in got]


def removal_line(t: RemovalTarget, now: datetime) -> datetime:
    """The source time below which this connection's values are past the setting: a whole hour (numbers are built by the
    hour), never past what was received and worked out: after an outage longer than the setting, the numbers for it are
    still to come. With a source clock that is off the hour is one of our time too: an hour of ours that is not finished
    keeps all its values, also those the source wrote under the hour before."""
    line = now - timedelta(days=t.raw_days, seconds=t.offset_s)
    if t.received_to is not None:
        line = min(line, t.received_to)
    line, off = line.astimezone(timezone.utc), timedelta(seconds=t.offset_s)
    return min(_hour_of(line), _hour_of(line + off) - off)


def _hour_of(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def removable(s: ServiceSession, connection_id: UUID, line: datetime) -> list[tuple[str, datetime]]:
    """(address, keep) for each address with values to remove: everything older than `keep`, the newest value before
    `line`. One index probe per address, never a scan of the values."""
    got = rows(s, f"""{_ADDRESSES}
        select a.address, k.ts from a
        cross join lateral {first_values(':c', 'a.address', 'ts < :line')} k
        where exists (select 1 from {values_at(':c', 'a.address', 'ts < k.ts')} o)""",
               c=connection_id, line=line)
    return [(r.address, r.ts) for r in got]


def mark_removed(s: ServiceSession, connection_id: UUID, line: datetime, now: datetime) -> None:
    """Written (and committed) before the first value goes, so no rebuild reaches behind it. It never moves back."""
    execute(s, "update connection set raw_removed_before = greatest(coalesce(raw_removed_before, :l), :l), "
               "raw_removed_at = :n where id = :c", c=connection_id, l=line, n=now)


def remove_batch(s: ServiceSession, connection_id: UUID, address: str, keep: datetime,
                 batch: int = REMOVE_BATCH) -> int:
    """Remove the oldest `batch` values of one address older than `keep`, noting the hours they fell in."""
    note = """, hours as (
          insert into connection_data_hour (tenant_id, connection_id, hour)
          select distinct tenant_id, cast(:c as uuid), date_trunc('hour', ts, 'UTC') from gone
          on conflict do nothing)
        select count(*) as n from gone"""
    total, batch = 0, max(batch, 1)
    for gone in (                            # the old table first: it holds the older values
            """with gone as (
              delete from connection_signal where ctid = any(array(
                select ctid from connection_signal where connection_id = :c and address = :a and ts < :k
                order by ts limit :n)) returning tenant_id, ts)""",
            """with gone as (
              delete from connection_value where ctid = any(array(
                select v.ctid from connection_value v join connection_series k on k.id = v.series_id
                where k.connection_id = :c and k.address = :a and v.ts < :k order by v.ts limit :n))
              returning tenant_id, ts)"""):
        if total < batch:
            total += int(one_or_none(s, gone + note, c=connection_id, a=address, k=keep, n=batch - total).n)
    return total


MOVE_BATCH = 5000


def start_new_writes(s: ServiceSession) -> None:
    """From now uploads write to ``connection_value``. The previous release cannot see those: start the move only once
    there is no going back to it."""
    execute(s, "update connection_value_store set writes_new = true")


def old_connections(s: ServiceSession) -> list[tuple[UUID, UUID]]:
    """(tenant, connection) for every connection, of all companies, that still has values in the old table."""
    return [(r.tenant_id, r.id) for r in rows(
        s, "select c.tenant_id, c.id from connection c where exists (select 1 from connection_signal o "
           "where o.connection_id = c.id) order by c.tenant_id, c.id")]


def old_addresses(s: ServiceSession, connection_id: UUID) -> list[str]:
    return [r.address for r in rows(s, """
        with recursive old(address) as (
          (select address from connection_signal where connection_id = :c order by address limit 1)
          union all
          select (select x.address from connection_signal x where x.connection_id = :c and x.address > old.address
                  order by x.address limit 1) from old where old.address is not null)
        select address from old where address is not null""", c=connection_id)]


def move_batch(s: ServiceSession, tenant_id: UUID, connection_id: UUID, address: str, batch: int = MOVE_BATCH) -> int:
    """Move the oldest `batch` values of one signal to the new table, in this transaction: a reader sees each value in
    one place or the other. Returns how many left the old table."""
    _ensure_series(s, tenant_id, connection_id, [address])
    r = one_or_none(s, """
        with gone as (
          delete from connection_signal where ctid = any(array(
            select ctid from connection_signal where connection_id = :c and address = :a order by ts limit :n))
          returning tenant_id, ts, received_at, value_num, value_text),
        put as (
          insert into connection_value (ts, received_at, value_num, series_id, tenant_id, value_text)
          select g.ts, g.received_at, g.value_num, k.id, g.tenant_id, g.value_text from gone g
          cross join (select id from connection_series where connection_id = :c and address = :a) k
          order by g.ts
          on conflict (series_id, ts) do nothing)
        select count(*) as n from gone""", c=connection_id, a=address, n=max(batch, 1))
    return int(r.n)


def behind_values(s: ServiceSession, now: datetime, slack: timedelta) -> dict[UUID, datetime]:
    """Company -> the oldest live value still held more than `slack` past its raw setting. The one value per address
    that was in force at the removal line is not counted: a value counts only when a newer one of the same address is
    past the limit too."""
    got = rows(s, f"""
        select t.tenant_id, min(o.ts) as oldest
        from (select c.tenant_id, c.id, {_OFFSET_SQL} as off, coalesce(st.raw_days, 30) as raw_days,
                     date_trunc('hour', {_RECEIVED_SQL}, 'UTC') as received
              from connection c left join ts_settings st on st.tenant_id = c.tenant_id) t
        cross join lateral (
            select least(cast(:now as timestamptz) - make_interval(days => t.raw_days) - cast(:slack as interval)
                         - make_interval(secs => t.off), t.received) as line) l
        cross join lateral (
            select min(f.ts) + make_interval(secs => t.off) as ts from (
              select k.address from connection_series k where k.connection_id = t.id
              union select distinct o.address from connection_signal o where o.connection_id = t.id) a
            cross join lateral (
              select w.ts, count(*) over () as n
                from {first_values('t.id', 'a.address', 'ts < l.line', newest=False, limit='2')} w
              order by w.ts limit 1) f
            where f.n > 1) o
        where o.ts is not null
        group by t.tenant_id""", now=now, slack=slack)
    return {r.tenant_id: r.oldest for r in got}


#: the removal line in the time the numbers are shown in (an accepted clock correction added)
_KEPT_SQL = ("select max(c.raw_removed_before + make_interval(secs => coalesce((select k.seconds from clock_correction k "
             "where k.connection_id = c.id and k.undone_at is null and k.until_ts is null limit 1), 0))) as a "
             "from connection c where ")


def kept_from(s: TenantSession, connection_ids: Sequence[UUID]) -> Optional[datetime]:
    """From when all of these connections still hold their raw values; None when nothing was ever removed."""
    if not connection_ids:
        return None
    return one_or_none(s, _KEPT_SQL + "c.id = any(:ids)", ids=list(connection_ids)).a


@dataclass(frozen=True)
class Removed:
    connection_id: UUID
    line_id: Optional[UUID]
    label: str
    before: datetime
    on: datetime


def removed_values(s: TenantSession, line_id: Optional[UUID] = None) -> list[Removed]:
    """The connections (of one line, or all) whose old raw values have been removed."""
    extra = " and line_id = :l" if line_id is not None else ""
    got = rows(s, "select id, line_id, endpoint_label, raw_removed_before, raw_removed_at from connection where "
                  f"raw_removed_before is not null{extra} order by raw_removed_before desc, id limit 200",
               **({} if line_id is None else {"l": line_id}))
    return [Removed(r.id, r.line_id, r.endpoint_label, r.raw_removed_before, r.raw_removed_at) for r in got]


def extend_stop(s: TenantSession, connection_id: UUID, machine_id: UUID, started_at: datetime,
                ended_at: datetime) -> None:
    """A stop whose start is older than the values held: only its end moves; its start and reason stay as they are."""
    execute(s, "update downtime_event set ended_at = greatest(started_at, :e) where connection_id = :c and "
               "machine_id = :m and started_at = :a", c=connection_id, m=machine_id, a=started_at, e=ended_at)


class HeldStop(NamedTuple):
    state: Optional[str]
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool


def held_stop(s: TenantSession, connection_id: UUID, machine_id: UUID, started_at: datetime) -> Optional[HeldStop]:
    """What a derived stop says of itself, for one whose values were removed."""
    r = one_or_none(s, "select live_state, reason_code, reason_text, planned from downtime_event where "
                       "connection_id = :c and machine_id = :m and started_at = :a limit 1",
                    c=connection_id, m=machine_id, a=started_at)
    return None if r is None else HeldStop(r.live_state, r.reason_code, r.reason_text, r.planned)


def newest_stop_states(s: TenantSession, connection_id: UUID, at_: datetime) -> dict[UUID, Optional[str]]:
    """Machine -> the state (stopped / faulted / none) of its newest derived stop that starts before `at_`."""
    got = rows(s, "select distinct on (machine_id) machine_id, live_state from downtime_event where connection_id = :c "
                  "and started_at < :at and machine_id is not null order by machine_id, started_at desc",
               c=connection_id, at=at_)
    return {r.machine_id: r.live_state for r in got}


# ---- derived KPI rows -------------------------------------------------------------------------------

def newest_stops(s: TenantSession, connection_id: UUID, at_: datetime) -> dict[UUID, tuple[datetime, datetime]]:
    """Machine -> (start, end) of its newest derived stop that starts before `at_`. The end is only how far the numbers
    had got when it was written: whether the stop was still running at `at_` is for the values to say."""
    got = rows(s, "select m.machine_id, d.started_at, d.ended_at from (select distinct machine_id from signal_map where "
                  "connection_id = :c and role = 'run_state') m cross join lateral (select started_at, ended_at from "
                  "downtime_event x where x.connection_id = :c and x.machine_id = m.machine_id and x.started_at < :at "
                  "order by x.started_at desc limit 1) d", c=connection_id, at=at_)
    return {r.machine_id: (r.started_at, r.ended_at) for r in got}


QUIET_UP_TO = timedelta(days=31)


def periods_until(s: TenantSession, connection_id: UUID, at_: datetime,
                  back: timedelta = QUIET_UP_TO) -> Optional[datetime]:
    """How far the derived periods before `at_` reach, when one began within `back`; None when there is none. A plant
    can be quiet for a whole weekend or longer: nothing changes, nothing is sent, and those hours are still its own."""
    r = one_or_none(s, "select max(ended_at) as b from production_run where connection_id = :c and started_at < :at "
                       "and started_at >= :a", c=connection_id, at=at_, a=at_ - back)
    return r.b if r is not None else None


def any_signal_between(s: TenantSession, connection_id: UUID, start: datetime, end: datetime) -> bool:
    """Whether a raw value with start <= ts < end is held: one index probe, however long the stretch."""
    return one_or_none(s, "select 1 as a from connection_signal_all where connection_id = :c and ts >= :a and ts < :b "
                          "limit 1",
                       c=connection_id, a=start, b=end) is not None


def stops_crossing(s: TenantSession, connection_id: UUID, at_: datetime) -> dict[UUID, datetime]:
    """Machine -> end of its derived stop that starts before `at_` and runs past it (for a rebuild that stops there)."""
    got = rows(s, "select machine_id, max(ended_at) as b from downtime_event where connection_id = :c and "
                  "started_at < :at and ended_at > :at and machine_id is not null group by machine_id",
               c=connection_id, at=at_)
    return {r.machine_id: r.b for r in got}


def move_stops(s: TenantSession, connection_id: UUID, since: datetime, moved,
               not_before: Optional[datetime] = None) -> int:
    """Move this connection's derived stops from `since` on to new times (a clock correction, brief 366): in place, so
    the reasons, incidents and tags on them stay. ``moved(time)`` gives a time's new value. A stop that began before
    ``not_before`` was worked out from values that are gone, and keeps its times (brief 376)."""
    got = rows(s, "select id, machine_id, started_at, ended_at from downtime_event where connection_id = :c and "
                  "ended_at >= :a and started_at >= coalesce(cast(:n as timestamptz), '-infinity') and machine_id is not null",
               c=connection_id, a=since, n=not_before)
    new = [(r, moved(r.started_at), moved(r.ended_at)) for r in got]
    new = [(r, a, max(a, b)) for r, a, b in new if (a, b) != (r.started_at, r.ended_at)]
    for r, _a, _b in new:                     # two steps: one stop may move onto the time another is leaving
        execute(s, "update downtime_event set natural_key = :k where id = :id", k=f"moving:{r.id}", id=r.id)
    for r, a, b in new:
        execute(s, "update downtime_event set started_at = :a, ended_at = :b, natural_key = :k where id = :id",
                a=a, b=b, k=f"conn:{connection_id}:{r.machine_id}:{a.isoformat()}", id=r.id)
    return len(new)


def next_signal_at(s: TenantSession, connection_id: UUID, after: datetime) -> Optional[datetime]:
    """The time of the oldest value held that is newer than `after`."""
    r = one_or_none(s, f"select {_first_ts_after(':c', ':at')} as a",
                    c=connection_id, at=after)
    return r.a if r is not None else None


def next_values_at(s: TenantSession, connection_id: UUID, addresses: Sequence[str], at: datetime) -> list[datetime]:
    """When each of these signals was next read at or after `at`, oldest first (brief 383: the counter reading a gap
    ends in). Each counter has its own: rejects can be read again hours before the good parts are."""
    found = set()
    for address in addresses:
        r = one_or_none(s, f"select ts from {first_values(':c', ':ad', 'ts >= :at', newest=False)} v",
                        c=connection_id, ad=address, at=at)
        if r is not None:
            found.add(r.ts)
    return sorted(found)


def log_thinned(s: TenantSession, connection_id: UUID, start: datetime, end: datetime, removed: int, reason: str,
                addresses: Sequence[str]) -> None:
    """A stretch whose fast analog values the collector thinned (brief 362), once in the health log. Not a gap: the
    counters and states in it are whole, so no number changes."""
    require_visible(s, "connection", connection_id)
    detail = {"thinned_from": start.isoformat(), "thinned_to": end.isoformat(), "values_removed": removed,
              "reason": reason[:300], "addresses": [str(a)[:500] for a in addresses][:50]}
    seen = one_or_none(s, "select 1 as x from connection_event where connection_id = :c and kind = 'degraded' and "
                          "detail->>'thinned_from' = :a and detail->>'values_removed' = :n limit 1",
                       c=connection_id, a=detail["thinned_from"], n=str(removed))
    if seen is None:
        log_event(s, connection_id, "degraded", detail)


def last_signal_at(s: TenantSession, connection_id: UUID) -> Optional[datetime]:
    """The time of the newest value held from this connection."""
    r = one_or_none(s, f"select {newest_ts(':c')} as a", c=connection_id)
    return r.a if r is not None else None


BEHIND_MIN_UPLOADS = 10


def source_lag(s: TenantSession, connection_id: UUID, since: datetime, enough: Optional[float] = None) -> Optional[float]:
    """Seconds every value of this connection since `since` was old when it arrived (the smallest of them), once enough
    uploads say so: a source whose clock runs behind. None with fewer uploads (a first snapshot is often old).

    Only a delay over `enough` matters to the caller. When the newest value arrived sooner than that, the smallest
    delay is no larger, so None is returned from one index probe: the full question reads every value since `since`,
    which while a backlog is worked in includes all that was read since the link came back (brief 372)."""
    if enough is not None:
        newest = one_or_none(s, "select extract(epoch from (m.received_at - m.ts)) as lag from ("
                                "select x.ts, x.received_at from connection_series k cross join lateral (select ts, "
                                "received_at from connection_value where series_id = k.id and ts >= :a "
                                "order by ts desc limit 1) x where k.connection_id = :c union all (select ts, "
                                "received_at from connection_signal where connection_id = :c and ts >= :a "
                                "order by ts desc limit 1)) m order by m.ts desc limit 1",
                             c=connection_id, a=since)
        if newest is None or float(newest.lag) <= enough:
            return None
    r = one_or_none(s, "select count(distinct received_at) as n, "
                       "min(extract(epoch from (received_at - ts))) as lag from connection_signal_all "
                       "where connection_id = :c and ts >= :a", c=connection_id, a=since)
    return float(r.lag) if r is not None and r.n >= BEHIND_MIN_UPLOADS and r.lag is not None else None


def unread_now(s: TenantSession, line_id: UUID) -> list[tuple[str, datetime]]:
    """(endpoint name, time of its last value) for each connection of the line that is on and cannot be read now."""
    return [(r.endpoint_label, r.last) for r in rows(s, f"""
        select c.endpoint_label, greatest(n.ts, (select max(until_at) from connection_reading g
                                                 where g.connection_id = c.id)) as last
        from connection c cross join lateral (select {newest_ts('c.id')} as ts) n
        where c.line_id = :l and c.status = 'on' and c.health->>'status' = 'down' and n.ts is not null
    """, l=line_id)]


@dataclass(frozen=True)
class LiveStateIn:
    machine_id: UUID
    state: str                           # running | stopped | faulted | idle
    since: datetime
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None
    clipped: bool = False                # `since` is only where the rebuild started looking, not when the state began


def set_live_states(s: TenantSession, connection_id: UUID, states: Sequence[LiveStateIn]) -> None:
    """What each machine of this connection is doing now, where the map, the floor screen and the machine card read it
    (``live_source``, brief 86). A clipped start never replaces an earlier one of the same state."""
    c = get(s, connection_id)
    on_line = {r.id for r in rows(s, "select id from machine where line_id = :l", l=c.line_id)}
    for x in states:
        if x.machine_id not in on_line:
            continue
        execute(s, """
            insert into live_source (id, tenant_id, kind, machine_id, state, state_since, state_reason_code,
                                     state_reason_text, last_seen)
            values (:i, :t, :k, :m, :st, :since, :code, :txt, now())
            on conflict (tenant_id, machine_id, kind) do update set
              state_since = case when :clipped and live_source.state = excluded.state
                                  and live_source.state_since < excluded.state_since
                                 then live_source.state_since else excluded.state_since end,
              state = excluded.state, state_reason_code = excluded.state_reason_code,
              state_reason_text = excluded.state_reason_text, last_seen = now(), updated_at = now()""",
                i=uuid7(), t=s.tenant_id, k=c.kind, m=x.machine_id, st=x.state, since=x.since,
                code=(x.reason_code or "")[:100] or None, txt=(x.reason_text or "")[:500] or None, clipped=x.clipped)


def touch_live(s: TenantSession, connection_id: UUID) -> None:
    """The collector is reading this connection: its machines' states are still current."""
    c = get(s, connection_id)
    execute(s, "update live_source set last_seen = now(), updated_at = now() where kind = :k and machine_id in "
               "(select machine_id from signal_map where connection_id = :c and role = 'run_state')",
            k=c.kind, c=connection_id)


def replace_derived(s: TenantSession, connection_id: UUID, start: datetime, end: datetime,
                    stops: Sequence[DerivedStop], runs: Sequence[DerivedRun],
                    running: Optional[Mapping[UUID, datetime]] = None,
                    unread: Sequence[DerivedUnread] = ()) -> list[DerivedStop]:
    """Replace this connection's derived rows starting in [start, end), and for each machine in `running` its stops
    from that earlier time on. Returns the faulted stops that were not there before (for automation hooks).

    A stop that is still there is updated, never recreated: the reason someone gave it, the department's work and the
    incident all hang on its id, and an upload comes every second."""
    c = get(s, connection_id)
    on_line = {r.id for r in rows(s, "select id from machine where line_id = :l", l=c.line_id)}
    before = {r.natural_key for r in rows(
        s, "select natural_key from downtime_event where connection_id = :c and started_at >= :a and started_at < :b",
        c=connection_id, a=start, b=end)}
    since = dict(running or {})
    kept = [f"conn:{connection_id}:{x.machine_id}:{x.start.isoformat()}" for x in stops]
    execute(s, "delete from downtime_event where connection_id = :c and started_at >= :a and started_at < :b "
               "and natural_key <> all(cast(:kept as text[]))", c=connection_id, a=start, b=end, kept=kept)
    for machine_id, a in since.items():
        at_ = {"c": connection_id, "m": machine_id, "a": a, "b": start}
        before |= {r.natural_key for r in rows(
            s, "select natural_key from downtime_event where connection_id = :c and machine_id = :m and "
               "started_at >= :a and started_at < :b", **at_)}
        execute(s, "delete from downtime_event where connection_id = :c and machine_id = :m and started_at >= :a "
                   "and started_at < :b and natural_key <> all(cast(:kept as text[]))", **at_, kept=kept)
    execute(s, "delete from production_run where connection_id = :c and started_at >= :a and started_at < :b",
            c=connection_id, a=start, b=end)
    new: list[DerivedStop] = []
    for st in stops:
        if (st.machine_id not in on_line or not since.get(st.machine_id, start) <= st.start < end
                or st.end < st.start):
            continue
        key = f"conn:{connection_id}:{st.machine_id}:{st.start.isoformat()}"
        execute(s, "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, "
                   "ended_at, reason_code, reason_text, planned, match_method, match_reason, source, live_state, "
                   "connection_id, trace) values (:id, :t, :l, :m, :k, :a, :b, :code, :txt, :p, 'connection', "
                   ":why, 'connection', :ls, :c, cast(:tr as jsonb)) "
                   "on conflict (tenant_id, natural_key) do update set ended_at = excluded.ended_at, "
                   "reason_code = excluded.reason_code, reason_text = excluded.reason_text, "
                   "live_state = excluded.live_state, "
                   "planned = excluded.planned, trace = excluded.trace",
                id=uuid7(), t=s.tenant_id, l=c.line_id, m=st.machine_id, k=key, a=st.start, b=st.end,
                code=(st.reason_code or None) and st.reason_code[:100], txt=(st.reason_text or None)
                and st.reason_text[:500], p=st.planned, why=f"live connection {c.endpoint_label}"[:500],
                ls=st.state if st.state in ("stopped", "faulted") else None, c=connection_id,
                tr=json.dumps(st.trace[:20]))
        if key not in before and st.state == "faulted":
            new.append(st)
    for rn in runs:
        if rn.machine_id not in on_line or not (start <= rn.start < end) or rn.end <= rn.start:
            continue
        if not rn.ideal_cycle_seconds or rn.ideal_cycle_seconds <= 0:
            continue                       # production_run needs an ideal cycle time; the map requires one
        key = f"conn:{connection_id}:{rn.machine_id}:{rn.start.isoformat()}"
        execute(s, "insert into production_run (id, tenant_id, line_id, machine_id, natural_key, shift, started_at, "
                   "ended_at, good_count, scrap_count, ideal_cycle_seconds, match_method, match_reason, "
                   "connection_id, trace) values (:id, :t, :l, :m, :k, :sh, :a, :b, :g, :r, :ideal, 'connection', "
                   ":why, :c, cast(:tr as jsonb)) on conflict (tenant_id, natural_key) do update set "
                   "ended_at = excluded.ended_at, good_count = excluded.good_count, "
                   "scrap_count = excluded.scrap_count, ideal_cycle_seconds = excluded.ideal_cycle_seconds, "
                   "shift = excluded.shift, trace = excluded.trace",
                id=uuid7(), t=s.tenant_id, l=c.line_id, m=rn.machine_id, k=key, sh=rn.shift, a=rn.start, b=rn.end,
                g=max(0, int(rn.good)), r=max(0, int(rn.reject)), ideal=float(rn.ideal_cycle_seconds),
                why=f"live connection {c.endpoint_label}"[:500], c=connection_id, tr=json.dumps(rn.trace[:20]))
    # parts not read are placed by the first reading after them: the same rows of the window, worked out again
    execute(s, "delete from parts_not_read where connection_id = :c and to_ts >= :a and to_ts < :b",
            c=connection_id, a=start, b=end)
    for u in unread:
        if u.machine_id not in on_line or not (start <= u.end < end) or u.end <= u.start:
            continue
        execute(s, "insert into parts_not_read (id, tenant_id, connection_id, line_id, machine_id, role, from_ts, "
                   "to_ts, parts, at_least) values (:id, :t, :c, :l, :m, :r, :a, :b, :n, :al) "
                   "on conflict (connection_id, machine_id, role, to_ts) do update set from_ts = excluded.from_ts, "
                   "parts = excluded.parts, at_least = excluded.at_least",
                id=uuid7(), t=s.tenant_id, c=connection_id, l=c.line_id, m=u.machine_id, r=u.role, a=u.start, b=u.end,
                n=u.parts, al=u.at_least)
    return new


__all__ = [
    "Connection", "ConnectionGap", "ConnEvent", "DEFAULT_AUTOMATION", "GapIn", "gaps_between", "line_gaps", "log_thinned", "move_stops", "next_signal_at", "next_values_at", "stops_crossing",
    "save_gaps", "Reading", "save_reading", "reading_upto", "reading_until", "DerivedRun", "DerivedUnread", "DerivedStop", "KINDS", "any_signal_between", "MapIn", "MapRow",
    "LiveStateIn", "RawSignal", "ROLES", "STATUSES", "SaveSignalsResult", "SignalIn", "check_label", "create", "newest_stops", "periods_until",
    "get", "get_map", "last_before", "last_signal_at", "list_connections", "list_events", "log_event", "replace_derived",
    "LatestValue", "approve_signals", "latest_values", "read_candidates", "remove_approved", "save_browse", "save_map", "save_signals", "set_automation", "set_health", "set_live_states", "set_status", "source_lag",
    "signals_between", "touch_live", "unread_now",
    "timestamps_since",
    "REMOVE_BATCH", "Removed", "RemovalTarget", "behind_values", "extend_stop", "HeldStop", "held_stop", "kept_from", "mark_removed",
    "newest_stop_states", "removable", "removal_line", "removal_targets", "remove_batch", "removed_values",
    "MOVE_BATCH", "first_values", "move_batch", "newest_ts", "old_addresses", "old_connections", "start_new_writes", "values_at",
    "writes_new",
]
