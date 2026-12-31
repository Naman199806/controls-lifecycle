"""Live plant connections (brief 113): connect a line once, and OEE, downtime, MTBF / MTTR and faults flow in.

Wizard (people; plant:read to look, plant:write to change):
    POST /connections                       pick the source kind and name the endpoint (no secrets: they stay
                                            in the collector's local config; the answer carries a config snippet)
    GET  /connections?line_id=              list;  GET /connections/{id}  one, with status and health
    GET  /connections/{id}/browse           what the collector could browse + role suggestions from names
    GET|PUT /connections/{id}/map           the signal map a person confirmed (machine + role per address)
    GET  /connections/{id}/preview?minutes= events and KPIs from the raw values, nothing saved
    POST /connections/{id}/status           {on: true|false}: on builds KPI rows from the raw values
    PUT  /connections/{id}/automation       {open_incident_on_fault}: off by default
    GET  /connections/{id}/health           last value seen, stale tags, gaps, clock drift, "connection down"
    GET  /connections/{id}/events           the health log
    GET  /connections/{id}/identity         who the source says it is (brief 377)

Collector (an API key with ingest:write; outbound HTTPS from the plant):
    GET  /collector/connections             what the installed service may run: id, kind, name (brief 334)
    GET  /connections/{id}/collector/map    POST .../collector/browse | signals | health

Rules: `rules.signals` turns raw values into run / stop events and counts, then `rules.kpi` computes OEE,
downtime by reason and MTBF / MTTR (deterministic, cited). When the connection is on, each upload rebuilds the
rows of the hours it touched in downtime_event / production_run, which brief 75's KPI reads (and the machine
Performance page) use with no file import. Read-only toward plant systems: nothing here writes to a PLC,
SCADA, historian or MES; the collector only reads.
"""
from __future__ import annotations

import contextlib
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal, Mapping, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .. import catch_up as cu
from .. import key_lines
from .. import source_clock as sck
from .. import source_identity as sid
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["connections"])
log = logging.getLogger(__name__)

MAX_SIGNALS = 5_000
MAX_BROWSE_IN = 5_000
MAX_MAP_IN = 2_000
TURN_ON_LOOKBACK = timedelta(hours=24)     # raw values already received when a connection is turned on
CLOSE_BACK = timedelta(hours=13)
HEALTH_GAP_WINDOW = timedelta(hours=1)
DEFAULT_PREVIEW_MINUTES = 10

Kind = Literal["opcua", "mqtt", "sql", "pi", "canary", "mes_rest", "mes_sql", "plc"]
Role = Literal["run_state", "good_count", "reject_count", "fault_code", "speed"]
Scalar = Union[bool, int, float, str, None]


SHOW_RESUBSCRIBE = timedelta(hours=24)        # data health says a resubscribe happened for this long
SAME_RESUBSCRIBE = timedelta(seconds=30)      # heartbeats repeat it; the age they give jitters by the network
# "waiting": a PC that does not have the connection set up never overrules one that has read it (a company may run
# several plant PCs). A PC that has it but lost its password is believed once the reading has been silent this long.
READING_STILL = timedelta(minutes=5)
WAITING_WORDS = "waiting for its password on the plant PC"


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


def _store():
    from store import connections
    return connections


def _clocks():
    from store import source_clock
    return source_clock


def _corrected(st: Any, s: Any, cid: UUID) -> Any:
    """The store as the numbers are worked out: with the source's clock correction, when one was accepted (366)."""
    fix = sck.of(_clocks().active(s, cid))
    return st if fix is None else sck.Corrected(st, fix)


def _catch_up():
    from store import catch_up
    return catch_up


def _changeovers():
    from store import changeovers
    return changeovers


# ---- schemas ----------------------------------------------------------------------------------

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConnectionIn(_In):
    line_id: UUID
    kind: Kind
    endpoint_label: str = Field(min_length=1, max_length=200,
                                description="A name people recognise, e.g. 'Line 1 KepServer'. Never a password.")


class LiveConnectionOut(BaseModel):
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    kind: str
    endpoint_label: str
    status: str
    last_seen: Optional[datetime]
    health: dict[str, Any]
    automation: dict[str, Any]
    mapped: int
    browsed: int
    created_at: datetime
    collector_config: str


class LiveConnectionPage(BaseModel):
    items: list[LiveConnectionOut]
    next_cursor: Optional[str] = None


class BrowseItem(BaseModel):
    address: str = Field(min_length=1, max_length=500)
    name: Optional[str] = Field(default=None, max_length=500)
    data_type: Optional[str] = Field(default=None, max_length=40, description="The integer type the source reports")


class CounterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: str = Field(min_length=1, max_length=500)
    limit: Optional[int] = Field(default=None, ge=1, le=4_294_967_295, description="It starts again after this")
    reset_by_hand: bool = False


class CounterOut(BaseModel):
    address: str
    machine_id: UUID
    machine_name: Optional[str] = None
    role: str
    data_type: Optional[str] = None
    set_limit: Optional[int] = None
    reset_by_hand: bool = False
    found_limit: Optional[int] = Field(default=None, description="The limit the held values show it starts again after")
    seen: int = Field(default=0, description="Times the held values show it starting again there")
    last_at: Optional[datetime] = None


class CountersOut(BaseModel):
    items: list[CounterOut]


class LiveSuggestionOut(BaseModel):
    address: str
    name: str
    role: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    why: str
    confirmed: bool = False


class BrowseOut(BaseModel):
    items: list[BrowseItem]
    suggestions: list[LiveSuggestionOut]
    machines: list[dict[str, Any]]


class MapItemIn(_In):
    address: str = Field(min_length=1, max_length=500)
    machine_id: UUID
    role: Role
    params: dict[str, Any] = Field(default_factory=dict)


class MapIn(_In):
    items: list[MapItemIn] = Field(max_length=MAX_MAP_IN)


class MapItemOut(BaseModel):
    address: str
    machine_id: UUID
    machine_name: Optional[str]
    role: str
    params: dict[str, Any]
    last_value: Optional[str]
    last_seen: Optional[datetime]
    confirmed_at: Optional[datetime]


class MapOut(BaseModel):
    items: list[MapItemOut]


class CollectorMapItem(BaseModel):
    address: str
    machine_id: Optional[UUID]            # none: waiting for approval, read so its value shows (brief 365)
    role: str
    params: dict[str, Any]


class CollectorMapOut(BaseModel):
    status: str
    items: list[CollectorMapItem]


class CollectorConnectionOut(BaseModel):
    id: UUID
    kind: str
    endpoint_label: str
    line_name: Optional[str]
    status: str


class CollectorConnectionPage(BaseModel):
    items: list[CollectorConnectionOut]
    next_cursor: Optional[str] = None


class CollectorBrowseIn(_In):
    ok: bool
    error: Optional[str] = Field(default=None, max_length=500)
    items: list[BrowseItem] = Field(default_factory=list, max_length=MAX_BROWSE_IN)


class SignalItem(_In):
    address: str = Field(min_length=1, max_length=500)
    ts: AwareDatetime
    value: Scalar = None


class EdgeHealthIn(_In):
    """What the collector reports about itself with each batch and heartbeat (brief 283)."""
    samples_per_minute: dict[str, int] = Field(default_factory=dict, max_length=200)   # per machine id (or address)
    lag_seconds: Optional[float] = Field(default=None, ge=0)
    buffer_depth: Optional[int] = Field(default=None, ge=0)
    oldest_buffered_ts: Optional[str] = Field(default=None, max_length=40)
    evicted: Optional[int] = Field(default=None, ge=0)
    early_evicted: Optional[int] = Field(default=None, ge=0)
    last_error: Optional[str] = Field(default=None, max_length=500)
    clock_skew_s: Optional[float] = None
    ntp_offset_s: Optional[float] = None
    warnings: list[str] = Field(default_factory=list, max_length=10)


class ReadStretchIn(_In):
    """A stretch in which the collector was really reading this source (brief 368), by the server's clock."""
    id: UUID                                      # made by the collector: the same stretch on every send
    start: AwareDatetime
    until: AwareDatetime                          # the last moment known good
    ended: Optional[Literal["stopped", "source_down", "power_off"]] = None        # None: still being read

    @model_validator(mode="after")
    def _ordered(self):
        if self.until < self.start:
            raise ValueError("a stretch cannot end before it starts")
        return self


class SignalsIn(_In):
    items: list[SignalItem] = Field(max_length=MAX_SIGNALS)
    sent_at: Optional[AwareDatetime] = None
    batch_id: Optional[str] = Field(default=None, min_length=8, max_length=64)   # same id on every retry of a batch
    seq: Optional[int] = Field(default=None, ge=0)
    late: bool = False                                                            # a backfill after an outage
    edge: Optional[EdgeHealthIn] = None
    reading: Optional[list[ReadStretchIn]] = Field(default=None, max_length=500)      # None: an older collector


class Rebuilt(BaseModel):
    start: datetime
    end: datetime
    stops: int
    periods: int
    kept_from: Optional[datetime] = Field(default=None, description="Set when the values reached behind what is still "
                                          "kept: nothing before this was worked out again (brief 376)")


class IncidentOpened(BaseModel):
    incident_id: UUID
    machine_id: UUID
    fault_code: Optional[str]
    troubleshoot_url: str


class SignalsOut(BaseModel):
    received: int
    accepted: int
    duplicates: int
    unmapped: int
    batch_id: Optional[str] = None
    replayed: bool = False            # every value was already stored: a resend of a batch we had accepted
    late: int = 0                     # values accepted from a batch flagged late: valid, marked as backfill
    rebuilt: Optional[Rebuilt] = None
    incidents_opened: list[IncidentOpened] = Field(default_factory=list)


class GapReportIn(_In):
    """A stretch the collector could not read after a dropped link and could not get back (brief 336)."""
    start: AwareDatetime
    end: AwareDatetime
    reason: str = Field(min_length=1, max_length=300)
    addresses: list[str] = Field(default_factory=list, max_length=2000)
    thinned: Optional[int] = Field(default=None, ge=1)   # brief 362: not a gap, this many analog values were thinned

    @model_validator(mode="after")
    def _ordered(self):
        if self.end <= self.start:
            raise ValueError("a gap must end after it starts")
        return self


class GapsIn(_In):
    items: list[GapReportIn] = Field(min_length=1, max_length=500)


class GapsOut(BaseModel):
    saved: int
    rebuilt: Optional[Rebuilt] = None


class ResubscribedIn(_In):
    """The collector stopped being given values and subscribed again (brief 333)."""
    ago_s: float = Field(ge=0, le=31_536_000)
    reason: str = Field(max_length=500)
    count: int = Field(ge=1)                      # in this run of the collector


class SourceClockIn(_In):
    """What the collector measured about this source's clock (brief 366): received minus the value's own time, in
    seconds, summarised. ``rules.source_clock`` reads it; no value is changed."""
    method: Literal["subscription", "query", "none"]
    values: int = Field(ge=0)
    buckets: int = Field(ge=0, le=10_000)
    span_s: float = Field(ge=0, le=86_400)
    low_s: Optional[float] = Field(default=None, ge=-10**9, le=10**9, allow_inf_nan=False)
    typical_s: Optional[float] = Field(default=None, ge=-10**9, le=10**9, allow_inf_nan=False)


class HealthIn(_In):
    # quiet: connected, no new values for a while. waiting: not set up on the plant PC yet (brief 334)
    status: Literal["up", "quiet", "down", "waiting"]
    waiting_for: Optional[Literal["setup", "password"]] = None
    quiet_for_s: Optional[float] = Field(default=None, ge=0, le=31_536_000)
    buffered: int = Field(default=0, ge=0)
    error: Optional[str] = Field(default=None, max_length=500)
    sent_at: Optional[AwareDatetime] = None
    edge: Optional[EdgeHealthIn] = None
    resubscribed: Optional[ResubscribedIn] = None
    waiting_nodes: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=200)
    # brief 366, its own block: an older collector sends none, which reads "cannot tell"
    source_clock: Optional[SourceClockIn] = None
    # brief 377: what the source says about itself; an older collector sends none
    identity: Optional[sid.SourceIdentityIn] = None
    # brief 368: oldest first; an older collector sends no such list, and a status from the supervisor sends none
    reading: Optional[list[ReadStretchIn]] = Field(default=None, max_length=500)


class LiveStatusIn(_In):
    on: bool


class AutomationIn(_In):
    open_incident_on_fault: bool


class LiveEventOut(BaseModel):
    kind: str
    detail: dict[str, Any]
    at: datetime


class LiveEventsOut(BaseModel):
    items: list[LiveEventOut]


class SignalHealth(BaseModel):
    address: str
    role: str
    machine_name: Optional[str]
    last_value: Optional[str]
    last_seen: Optional[datetime]
    stale: bool


class LiveGapOut(BaseModel):
    address: str
    start: datetime
    end: datetime
    minutes: float


class HealthOut(BaseModel):
    status: Literal["ok", "degraded", "down"]
    collector: Optional[str]
    last_seen: Optional[datetime]
    stale: list[str]
    gaps: list[LiveGapOut]
    clock_drift_seconds: Optional[float]
    buffered: Optional[int]
    warnings: list[str]
    alert: Optional[str]
    signals: list[SignalHealth]
    edge: Optional[dict[str, Any]] = None      # rate per machine, lag, buffer depth, last error, clock (brief 283)


class PreviewEvent(BaseModel):
    machine_id: UUID
    machine_name: Optional[str]
    state: str
    start: datetime
    end: datetime
    minutes: float
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool
    refs: list[str]


class PreviewMachine(BaseModel):
    machine_id: UUID
    machine_name: Optional[str]
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    good: int
    reject: int
    downtime_minutes: float
    planned_minutes: float
    mtbf_minutes: Optional[float]
    mttr_minutes: Optional[float]
    failures: int
    avg_speed: Optional[float]
    formula: dict[str, str]
    downtime_by_reason: list[dict[str, Any]]


class LivePreviewOut(BaseModel):
    start: datetime
    end: datetime
    window_minutes: int
    signals: int
    events: list[PreviewEvent]
    machines: list[PreviewMachine]
    warnings: list[str]
    source: str


# ---- helpers ------------------------------------------------------------------------------------

_CONFIG = {
    "opcua": 'endpoint = "opc.tcp://<server>:4840"\nusername = "<read-only user>"\npassword_env = "OPCUA_PASSWORD"',
    "mqtt": 'host = "<broker>"\nport = 8883\nusername = "<read-only user>"\npassword_env = "MQTT_PASSWORD"\n'
            'topics = ["spBv1.0/<group>/+/#"]',
    "sql": 'dialect = "mssql"\ndsn_env = "PLANT_SQL_DSN"\nallow_list = "allow_list.toml"\nquery = "signals"',
    "pi": 'base_url = "https://<pi-server>/piwebapi"\nusername = "<read-only identity>"\npassword_env = "PI_PASSWORD"',
    "canary": 'base_url = "https://<canary>:55236/api/v2"\ntoken_env = "CANARY_API_TOKEN"',
    "mes_rest": 'base_url = "https://<mes>"\npath = "/export/line-status"\nprofile = "ignition"\ntoken_env = "MES_TOKEN"',
    "mes_sql": 'dialect = "mssql"\ndsn_env = "MES_SQL_DSN"\nallow_list = "allow_list.toml"\nquery = "line_status"',
    "plc": 'protocol = "rockwell"  # or siemens, modbus, mitsubishi\nhost = "<plc address>"\ntags = ["<address>"]',
}


def collector_config(c: Any) -> str:
    """The TOML a plant IT person saves next to the collector (docs/connect/collector.md). No secrets: each
    password or token is an environment variable NAME set on the collector host."""
    return (f'# {c.endpoint_label} ({c.kind}), line {c.line_name or c.line_id}\n'
            f'api_url = "<this API, https://...>"\napi_key_env = "COLLECTOR_API_KEY"\n'
            f'connection_id = "{c.id}"\nstate_dir = "state"\n\n[source]\nkind = "{c.kind}"\n{_CONFIG[c.kind]}\n')


def _out(c: Any) -> LiveConnectionOut:
    return LiveConnectionOut(id=c.id, line_id=c.line_id, line_name=c.line_name, kind=c.kind,
                         endpoint_label=c.endpoint_label, status=c.status, last_seen=c.last_seen, health=c.health,
                         automation=c.automation, mapped=c.mapped, browsed=len(c.browse), created_at=c.created_at,
                         collector_config=collector_config(c))


def _bad(message: str, **details: Any):
    from store.errors import StoreInvalidInput
    return StoreInvalidInput(message, details=details)


def _machines(s: Any, line_id: UUID) -> dict[UUID, str]:
    import store
    out: dict[UUID, str] = {}
    cursor = None
    for _ in range(50):
        page = store.machines.list(s, line_id=line_id, cursor=cursor, limit=200)
        for m in page.items:
            out[UUID(str(m.id))] = m.name
        cursor = page.next_cursor
        if not cursor:
            break
    return out


def _hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def _configs(rows: list[Any], line_id: UUID):
    """Signal map rows -> rules.signals machine configs and address -> (machine, role)."""
    from rules import signals as sg

    return sg.machine_configs(rows, line_id)


def _shift_windows(s: Any, line_id: UUID, start: datetime, end: datetime):
    """The line's shift windows over [start, end), or None (no calendar: every hour counts)."""
    import store
    from rules import shift as rs

    try:
        cal = store.shifts.get_calendar(s, line_id)
    except Exception:  # noqa: BLE001 - no calendar module / table: hourly periods
        return None
    if cal is None or not cal.shifts:
        return None

    def hm(v: str):
        h, m = str(v).split(":")[:2]
        from datetime import time
        return time(int(h), int(m))
    try:
        c = rs.Calendar(tz=cal.tz, shifts=tuple(rs.ShiftDef(name=str(x["name"]), start=hm(x["start"]), end=hm(x["end"]))
                                                for x in cal.shifts))
        rs.validate_calendar(c)
        return rs.shift_windows(c, start, end)
    except (rs.ShiftCalendarError, ValueError, KeyError):
        return None


def _signals(st: Any, s: Any, cid: UUID, addr: dict[str, tuple[str, str]], start: datetime, end: datetime):
    """Raw values in [start, end) plus each mapped address's last value before start, as rules.signals.Signal."""
    from rules import signals as sg

    raw = st.last_before(s, cid, start, list(addr)) + st.signals_between(s, cid, start, end, addresses=list(addr))
    return sg.signals_from(raw, addr)


def _inputs(st: Any, s: Any, conn: Any, start: datetime, end: datetime, *, speed: bool, closing: bool = False):
    """What the rules need for [start, end): the values, the machines, the shifts and what could not be read. With
    `closing` also the values read exactly at `end`."""
    rows = st.get_map(s, conn.id)
    machines, addr = _configs(rows, conn.line_id)
    if not speed:                       # speed changes no stop and no count; leaving it unread halves a rebuild
        addr = {a: m for a, m in addr.items() if m[1] != "speed"}
    sigs = _signals(st, s, conn.id, addr, start, end + timedelta(microseconds=1) if closing else end)
    # also a gap before the window: the counter's last reading before it can lie on the far side of one
    since = min((x.ts for x in sigs if x.role in ("good_count", "reject_count")), default=start)
    return sigs, machines, _shift_windows(s, conn.line_id, start, end), [
        (g.start, g.end) for g in st.gaps_between(s, conn.id, min(since, start), end)]


def _events_and_counts(sigs: list[Any], machines: list[Any], *, start: datetime, end: datetime,
                       shifts: Optional[list[Any]], gaps: list[tuple[datetime, datetime]]) -> tuple[list, list, list]:
    """The events and counts of `rules.signals.report`, without the KPIs an upload never reads, and each rule given one
    machine's values at a time: the report looks through every value once for each machine, which was most of what a
    backlog upload cost (brief 372). The same rules in the same order (test_rebuild_same.py holds them together)."""
    from rules import signals as sg

    own: dict[str, list[Any]] = {}
    for x in sigs:
        own.setdefault(x.machine_id, []).append(x)
    windows = [(x, y, label) for a, b, label in sg.split_periods(start, end, shifts=shifts)
               for x, y in sg.without_gaps(a, b, gaps)]
    events: list[Any] = []
    counts: list[Any] = []
    unread: list[Any] = []
    for m in sorted(machines, key=lambda m: m.machine_id):
        mine = own.get(m.machine_id, [])
        events += [e.model_copy(update={"start": a, "end": b}) for e in sg.build_events(mine, [m], start=start, end=end)
                   for a, b in sg.without_gaps(e.start, e.end, gaps)]
        # nothing is known of a machine before its first reading
        since = min((x.ts for x in mine if x.role in ("run_state", "good_count", "reject_count")), default=start)
        counts += sg.count_periods(mine, [m], [(max(a, since), b, label) for a, b, label in windows if b > since], gaps)
        unread += sg.unread_parts(mine, [m], gaps)
    return events, counts, unread


def _current_states(st: Any, events: list[Any], since: dict[str, datetime], start: datetime, end: datetime) -> list[Any]:
    """What each machine is doing at the end of the rebuilt window. A machine whose newest stretch ends before it (a
    gap) is left as it was."""
    by_machine: dict[str, list[Any]] = {}
    for e in events:
        by_machine.setdefault(e.machine_id, []).append(e)
    out = []
    for mid, mine in by_machine.items():
        mine.sort(key=lambda e: e.start)
        last = first = mine[-1]
        if last.end < end:
            continue
        for e in reversed(mine[:-1]):
            if e.state != last.state or e.end != first.start:
                break
            first = e
        out.append(st.LiveStateIn(machine_id=UUID(mid), state=last.state, since=first.start,
                                  reason_code=last.reason_code, reason_text=last.reason_text, clipped=first.start <= since.get(mid, start)))
    return out


def _behind_newer(st: Any, s: Any, cid: UUID, last_ts: datetime) -> Optional[datetime]:
    """Where to stop rebuilding while a backlog is coming in, oldest first, with newer values far ahead of it (brief
    362: a collector sends what it reads now beside an old backlog). The end of the hour after the batch; None when
    nothing newer is beyond that, so the rebuild runs to now as usual. Without this every batch of a week's backlog
    would work out the whole week again. A stop already known to run past it keeps its end (see `_rebuild`).

    Only for that case (brief 379): whatever stands past it was built without these values, so the end of the catch-up
    works it out again. Values older than what is already worked out are worked out from there to the furthest point."""
    newer = st.next_signal_at(s, cid, last_ts)
    stop = _hour(last_ts) + timedelta(hours=2)
    return stop if newer is not None and newer >= stop else None


def _running(st: Any, s: Any, conn: Any, sigs: list[Any], machines: list[Any], ws: datetime,
             known_from: Optional[datetime]) -> dict[UUID, tuple[datetime, datetime]]:
    """Machine -> (start, end) of the stop it was in when the window opens at `ws`.

    Its row may end earlier: a stop is written up to the moment of the upload, and a stopped machine often sends
    nothing until it runs again. Then the last state read before `ws` says it was still stopped, if the collector was
    there all the time (`known_from`, None = values in order from its own store)."""
    from rules import signals as sg

    held = st.newest_stops(s, conn.id, ws)
    last: dict[str, Any] = {}
    for x in sigs:
        if x.role == "run_state" and x.ts < ws and (x.machine_id not in last or x.ts >= last[x.machine_id].ts):
            last[x.machine_id] = x
    out = {}
    for m in machines:
        mid = UUID(m.machine_id)
        if mid not in held:
            continue
        x = last.get(m.machine_id)
        stopped = x is not None and m.state_rule.classify(x.value) in sg.STOP_STATES
        if held[mid][1] >= ws or (stopped and (known_from is None or held[mid][1] >= known_from)):
            out[mid] = held[mid]
    return out


def _before_the_gap(st: Any, s: Any, conn: Any, machine_id: UUID, since: datetime, floor: Optional[datetime]
                    ) -> tuple[datetime, list[datetime], bool]:
    """Where the stop held from `since` really began, when `since` is only where reading went on after a stretch that
    was not read, the edges between, and whether it goes back further than the values held. The stop is one: its reason is what was read at its true start, never the fault
    code that happened to stand when reading went on."""
    from rules import signals as sg

    edges: list[datetime] = []
    while True:
        gaps = [(g.start, g.end) for g in st.gaps_between(s, conn.id, since - timedelta(microseconds=1), since)]
        held = st.newest_stops(s, conn.id, since).get(machine_id) if gaps else None
        if held is None or held[1] >= since:
            return since, edges, False
        between = [(g.start, g.end) for g in st.gaps_between(s, conn.id, held[1], since)]
        if sg.without_gaps(held[1], since, between):
            return since, edges, False
        if floor is not None and held[0] < floor:
            return since, edges, True
        edges += [since, held[1]]
        since = held[0]


def _running_stops(st: Any, s: Any, conn: Any, running: dict[UUID, tuple[datetime, datetime]], sigs: list[Any],
                   machines: list[Any], ws: datetime, end: datetime, floor: Optional[datetime] = None) -> list[Any]:
    """The events of the machines in `running`, each from the start of that stop.

    The state did not change while the stop held runs, so only the values around its start (the state, and the fault
    code a PLC may write a few seconds later) and those after its end are read again."""
    from rules import signals as sg

    addr = {r.address: (str(r.machine_id), r.role) for r in st.get_map(s, conn.id) if r.role in ("run_state", "fault_code")}
    config = {m.machine_id: m for m in machines}
    out: list[Any] = []
    for machine_id, (since, until) in running.items():
        mid = str(machine_id)
        mine = {a: m for a, m in addr.items() if m[0] == mid}
        began, edges, gone = _before_the_gap(st, s, conn, machine_id, since, floor)
        got = []
        for a in sorted({began, since, *edges}):
            got += _signals(st, s, conn.id, mine, a, min(a + sg.REASON_GRACE + timedelta(microseconds=1), ws))
        if until < ws:
            got += _signals(st, s, conn.id, mine, until, ws)
        got += [x for x in sigs if x.machine_id == mid and x.role in ("run_state", "fault_code")]
        events = sg.build_events(got, [config[mid]], start=began, end=end)
        gaps = [(g.start, g.end) for g in st.gaps_between(s, conn.id, began, end)]
        out += [e.model_copy(update={"start": a, "end": b}) for e in events
                for a, b in sg.without_gaps(e.start, e.end, gaps) if a >= since]      # what stands before stays
        if out and gone and out[-1].machine_id == mid:                  # its true start was removed: the reason it has
            i = next((i for i, e in enumerate(out) if e.machine_id == mid and e.start == since and e.is_stop), None)
            was = st.held_stop(s, conn.id, machine_id, since)
            if i is not None and was is not None:
                out[i] = out[i].model_copy(update={"reason_code": was.reason_code, "reason_text": was.reason_text,
                                                   "planned": was.planned})
    return out


def _carried_on(st: Any, s: Any, conn: Any, early: dict, built: list[Any], ws: datetime,
                gaps: list[tuple[datetime, datetime]]) -> dict[UUID, Any]:
    """Machine -> the stretch opening at `ws` (or where reading went on, when `ws` lies in a gap) that is the same stop
    as the one begun before it (same state)."""
    if not early:
        return {}
    from rules import signals as sg

    states = st.newest_stop_states(s, conn.id, ws)
    out: dict[UUID, Any] = {}
    for e in built:
        mid = UUID(e.machine_id)
        if (mid in early and mid not in out and e.is_stop and states.get(mid) in (None, e.state)
                and not sg.without_gaps(ws, e.start, gaps)):
            out[mid] = e
    return out


def _work_out_pending(st: Any, s: Any, conn: Any, row: Any, *, final: bool = False
                      ) -> tuple[Any, Optional[Rebuilt], list]:
    """Work what is stored but waiting into the numbers; the row with nothing left pending. ``final``: the catch-up ends
    here, so where the backlog meets what was sent beside it is worked out too, up to now."""
    if row.pending_from is None and not (final and row.upto is not None):
        return row, None, []
    # from no later than where the last one got to: the hours between stood without these values
    first = min(x for x in (row.pending_from, row.upto) if x is not None)
    # to the furthest point reached so far, also when these values are older than it: two batches of one upload overlap
    # by a moment nearly every time, and working out up to now for that made each hour of a week cost the whole week
    upto = max(x for x in (row.pending_to, row.upto) if x is not None)
    rebuilt, new = _rebuild(st, s, conn, first, upto, in_order=True,
                            until=None if final else _behind_newer(st, s, conn.id, upto))
    return replace(row, upto=upto, pending_from=None, pending_to=None), rebuilt, new


def _upload(st: Any, s: Any, conn: Any, body: SignalsIn, res: Any) -> tuple[Optional[Rebuilt], list, Any]:
    """Work an upload into the numbers. While the connection is catching up (brief 363) the backlog is worked out once
    for each hour of the plant instead of once for each batch. Returns (rebuilt, new faulted stops, the catch-up)."""
    repo = _catch_up()
    now = _now()
    row = repo.open_row(s, conn.id)
    if row is None and conn.status == "on":
        waited = cu.oldest_waiting(body.edge, now, len(body.items))
        if waited is None and body.late and res.accepted and now - res.last_ts > cu.LATE:     # a resend is not news
            waited = res.first_ts
        if waited is not None:
            row = repo.start(s, conn.id, from_ts=waited, reconnected_at=now)
    if row is None:
        if conn.status != "on" or res.first_ts is None or not res.accepted:
            return None, [], None
        rebuilt, new = _rebuild(st, s, conn, res.first_ts, res.last_ts)
        return rebuilt, new, None

    rebuilt, new = None, []
    finished = cu.all_sent(body.edge, len(body.items))
    beside = res.first_ts is not None and cu.ahead(row, res.first_ts)
    if beside:
        row = replace(row, ahead_from=min(row.ahead_from or res.first_ts, res.first_ts))
    if res.first_ts is not None and res.accepted and not beside and cu.from_before(row, res.first_ts):
        row = cu.noted(row, res.first_ts, res.last_ts, now)
        finished = finished or cu.reached(row, res.last_ts)
        if finished or cu.hour_completed(row):
            row, rebuilt, new = _work_out_pending(st, s, conn, row, final=finished)
    else:                                    # read since the link came back (or a resend): worked out as it arrives
        if finished:
            row, _old, new = _work_out_pending(st, s, conn, row, final=True)
        if conn.status == "on" and res.first_ts is not None and res.accepted:
            rebuilt, more = _rebuild(st, s, conn, res.first_ts, res.last_ts, in_order=finished)
            new = new + more
    if finished:
        row = replace(row, done_at=now)
    repo.save(s, row)
    return rebuilt, new, row


LAG_OVER = timedelta(minutes=15)
COUNTER_ROLES = ("good_count", "reject_count")


def _rebuild(st: Any, s: Any, conn: Any, first_ts: datetime, last_ts: Optional[datetime], *,
             live: bool = True, until: Optional[datetime] = None, in_order: bool = False,
             quiet: Optional[timedelta] = None) -> tuple[Rebuilt, list]:
    """Rebuild this connection's KPI rows from the hour of `first_ts` to now. A stop that was running then is worked
    out from its own start. (Moving the whole window back to it instead read hours again for every upload, and once
    five hours in a row began with some machine stopped, cut a stop in two: brief 363.)

    The times given are the source's own; with a clock correction everything from here on is in corrected time."""
    st = _corrected(st, s, conn.id)
    if isinstance(st, sck.Corrected):
        first_ts = st.fix.apply(first_ts)
        last_ts = None if last_ts is None else st.fix.apply(last_ts)
        # rows are built by the hour of corrected time: never only up to the middle of one
        until = None if until is None else _hour(st.fix.apply(until) + timedelta(hours=1) - timedelta(microseconds=1))
    # A count read exactly on the hour closes the hour before it (rules.signals.count_periods): that hour is built again.
    ws = _hour(first_ts - timedelta(microseconds=1))
    # Raw values before this were removed (brief 376): what was worked out from them stays as it is.
    line = getattr(conn, "raw_removed_before", None)
    floor = None
    if line is not None:
        floor = st.fix.apply(line) if isinstance(st, sck.Corrected) else line
        floor = _hour(floor) if floor == _hour(floor) else _hour(floor) + timedelta(hours=1)
        if (last_ts or first_ts) < floor or (until is not None and until <= floor):
            return Rebuilt(start=floor, end=floor, stops=0, periods=0, kept_from=floor), []
    told = bool((conn.health or {}).get("reading"))           # the collector says when it was reading (brief 368)
    known_from = None
    if not in_order:
        run = _read_since(st, s, conn, ws) if told else None
        # an older collector: the last upload's own time can be a little before the first heartbeat that was noted
        known_from = run or datetime.fromisoformat(_heard(conn, _now())["heard_since"]) - READING_STILL
    reach = st.periods_until(s, conn.id, ws, back=quiet or CLOSE_BACK)
    if reach is None and quiet is None:
        # further back (a shut weekend) only across hours that hold no value: values there were worked out as they came,
        # and reading days of them again made one upload take many minutes
        far = st.periods_until(s, conn.id, ws)
        if far is not None and not st.any_signal_between(s, conn.id, far + timedelta(microseconds=1), ws):
            reach = far
    if reach is not None and reach < ws and (known_from is None or reach >= known_from):    # hours not finished yet
        ws = _hour(reach)
    clipped = floor is not None and (ws < floor or first_ts < floor)
    if floor is not None:
        ws = max(ws, floor)
    _changeovers().redo(s, conn.line_id, ws)                 # stored changeovers from here on are read again (380)
    from rules import signals as sg
    from rules.data_quality import CLOCK_LIMIT_S

    # Looked at over a quarter of an hour at least: right after a full hour too few uploads could say that the source's
    # clock is behind, and its numbers ran ahead to our time until enough had come.
    lag = st.source_lag(s, conn.id, min(ws, (last_ts or first_ts) - LAG_OVER), CLOCK_LIMIT_S)
    behind = timedelta(seconds=lag) if lag is not None and lag > CLOCK_LIMIT_S else timedelta(0)
    end = max(_now() - behind, (last_ts or first_ts) + timedelta(seconds=1))
    if until is not None and until < end:
        end, live = until, False                             # old news: the current state stays what it is
    # up to now, also when the source turned out to be behind: rows built ahead of it before that was known go too
    clear_to = end if until is not None and end == until else max(end, _now())
    read_to = st.reading_until(s, conn.id) if told else None
    if read_to is not None:                                  # nothing is claimed past the last moment it was read
        newest = st.last_signal_at(s, conn.id)
        least = max(newest + timedelta(microseconds=1) if newest else ws, ws + timedelta(seconds=1))
        end = min(end, max(read_to - behind, least))
    elif (conn.health or {}).get("status") == "down":        # a source that cannot be read: nothing past its last value
        newest = st.last_signal_at(s, conn.id)               # the window excludes its end, so end just after it
        end = max(newest + timedelta(microseconds=1) if newest else end, ws + timedelta(seconds=1))
    # a count read exactly at `until` closes the hour that ends there
    sigs, machines, shifts, gaps = _inputs(st, s, conn, ws, end, speed=False, closing=end == until)
    built, counts, unread = _events_and_counts(sigs, machines, start=ws, end=end, shifts=shifts, gaps=gaps)
    running = _running(st, s, conn, sigs, machines, ws, known_from)
    events = [e for e in built if UUID(e.machine_id) not in running]
    # a stop that began before the values held: its start cannot be worked out again, only how long it goes on
    early = {m: (a, b) for m, (a, b) in running.items() if floor is not None and a < floor}
    running = {m: v for m, v in running.items() if m not in early}
    events = [e for e in events if UUID(e.machine_id) not in early]
    carried = _carried_on(st, s, conn, early, built, ws, gaps)
    events += _running_stops(st, s, conn, running, sigs, machines, ws, end, floor)
    if until is not None and end == until:                    # what is held past it already says when that stop ended
        past = st.stops_crossing(s, conn.id, until)
        events = [e.model_copy(update={"end": past[UUID(e.machine_id)]})
                  if e.is_stop and e.end == until and UUID(e.machine_id) in past else e for e in events]
    for mid, (since, _until) in early.items():
        mine = [e for e in built if UUID(e.machine_id) == mid]
        now_ = carried.get(mid)
        again = next((e for e in mine if not e.is_stop and not sg.without_gaps(ws, e.start, gaps)), None)
        reached = now_.end if now_ is not None else ws if again is not None and mine[0] is again else None
        if reached is not None:                                          # it went on, or was running again by then
            between = [(g.start, g.end) for g in st.gaps_between(s, conn.id, since, reached)]
            first, *rest = sg.without_gaps(since, reached, between) or [(since, since)]
            st.extend_stop(s, conn.id, mid, since, first[1])
            if rest:                        # a stretch not read lies in it: what follows is written beside it, as it is
                was = st.held_stop(s, conn.id, mid, since)               # everywhere else, with the reason it began with
                running[mid] = (rest[0][0], reached)
                like = now_ if now_ is not None else mine[0].model_copy(update={"state": was.state or "stopped"})
                events += [like.model_copy(update={"start": x, "end": y, "reason_code": was.reason_code,
                                                   "reason_text": was.reason_text, "planned": was.planned})
                           for x, y in rest]
                early[mid] = rest[-1]
        events += [e for e in mine if e is not now_]
    stops = [st.DerivedStop(machine_id=UUID(e.machine_id), state=e.state, start=e.start, end=e.end,
                            reason_code=e.reason_code, reason_text=e.reason_text, planned=e.planned, trace=e.refs)
             for e in events if e.is_stop]
    runs = [st.DerivedRun(machine_id=UUID(c.machine_id), shift=c.shift, start=c.start, end=c.end, good=c.good,
                          reject=c.reject, ideal_cycle_seconds=c.ideal_cycle_seconds, trace=c.refs + c.reject_refs)
            for c in counts]
    new = st.replace_derived(s, conn.id, ws, clear_to, stops, runs, {m: a for m, (a, _b) in running.items()},
                             [st.DerivedUnread(machine_id=UUID(u.machine_id), role=u.role, start=u.start, end=u.end,
                                               parts=u.parts, at_least=u.at_least) for u in unread])
    if live:                                                  # not when told it is down: that is not news from it
        now_in = events + [e.model_copy(update={"start": early[m][0]}) for m, e in carried.items()]
        since = {str(m): a for m, (a, _b) in {**running, **early}.items()}
        st.set_live_states(s, conn.id, _current_states(st, now_in, since, ws, end))
    return Rebuilt(start=ws, end=end, stops=len(stops), periods=len(runs), kept_from=floor if clipped else None), new


def _open_incidents(s: Any, conn: Any, faults: list, outage: Any = None) -> list[IncidentOpened]:
    """Automation (off by default): a new fault event opens an incident with its fault code filled in, and the
    answer links troubleshooting for that machine and code. Best effort: never fails the upload."""
    if not conn.automation.get("open_incident_on_fault") or not faults:
        return []
    from store import incidents

    names = _machines(s, conn.line_id)
    out = []
    for f in faults:
        try:
            conn_ = getattr(s, "conn", None)
            with (conn_.begin_nested() if conn_ is not None and hasattr(conn_, "begin_nested")
                  else contextlib.nullcontext()):
                what = f.reason_text or f.reason_code or "fault"
                inc = incidents.create(s, incidents.IncidentIn(
                    title=f"{what} on {names.get(f.machine_id, 'machine')} (live connection)"[:200],
                    machine_id=f.machine_id, fault_code=f.reason_code, started_at=f.start, severity=2))
                if outage is not None and f.end <= outage.reconnected_at:     # over before we heard of it
                    incidents.add_event(s, inc.id, incidents.EventIn(
                        kind="note", text=f"Recorded after the connection came back. This fault ended at "
                                          f"{f.end.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC."))
        except Exception:  # noqa: BLE001 - the signals are saved; log and carry on
            log.warning("auto-open incident skipped", exc_info=True)
            continue
        url = f"/machines/{f.machine_id}/troubleshoot" + (f"?fault={f.reason_code}" if f.reason_code else "")
        out.append(IncidentOpened(incident_id=inc.id, machine_id=f.machine_id, fault_code=f.reason_code,
                                  troubleshoot_url=url))
    return out


# ---- wizard ------------------------------------------------------------------------------------

@router.post("/connections", response_model=LiveConnectionOut, status_code=201)
def create_connection(body: ConnectionIn, principal=Depends(require("plant:write"))) -> LiveConnectionOut:
    with tenant_db(principal) as s:
        return _out(_store().create(s, body.line_id, body.kind, body.endpoint_label))


@router.get("/connections", response_model=LiveConnectionPage)
def list_connections(line_id: Optional[UUID] = None, cursor: Optional[str] = None,
                     limit: int = Query(default=50, ge=1, le=200),
                     principal=Depends(require("plant:read"))) -> LiveConnectionPage:
    with tenant_db(principal) as s:
        page = _store().list_connections(s, line_id=line_id, cursor=cursor, limit=limit)
    return LiveConnectionPage(items=[_out(c) for c in page.items], next_cursor=page.next_cursor)


@router.get("/connections/{connection_id}", response_model=LiveConnectionOut)
def get_connection(connection_id: UUID, principal=Depends(require("plant:read"))) -> LiveConnectionOut:
    with tenant_db(principal) as s:
        return _out(_store().get(s, connection_id))


@router.get("/connections/{connection_id}/browse", response_model=BrowseOut)
def browse(connection_id: UUID, principal=Depends(require("plant:read"))) -> BrowseOut:
    """What the collector browsed, and a role / machine suggestion for each name that reads like one. A
    suggestion is never used until a person confirms it in the map."""
    from rules import signals as sg

    with tenant_db(principal) as s:
        c = _store().get(s, connection_id)
        machines = _machines(s, c.line_id)
    names = {b["address"]: b.get("name") or b["address"] for b in c.browse}
    by_name: dict[str, str] = {}
    for a, n in names.items():
        by_name.setdefault(n, a)
    sugg = sg.suggest_roles(list(by_name), [(str(k), v) for k, v in machines.items()])
    return BrowseOut(
        items=[BrowseItem(address=a, name=n) for a, n in names.items()],
        suggestions=[LiveSuggestionOut(address=by_name[x.address], name=x.address, role=x.role,
                                   machine_id=UUID(x.machine_id) if x.machine_id else None,
                                   machine_name=machines.get(UUID(x.machine_id)) if x.machine_id else None,
                                   why=x.why) for x in sugg],
        machines=[{"id": str(k), "name": v} for k, v in machines.items()])


def _map_out(rows: list[Any]) -> MapOut:
    return MapOut(items=[MapItemOut(address=r.address, machine_id=r.machine_id, machine_name=r.machine_name,
                                    role=r.role, params=r.params, last_value=r.last_value, last_seen=r.last_seen,
                                    confirmed_at=r.confirmed_at) for r in rows])


@router.get("/connections/{connection_id}/map", response_model=MapOut)
def get_map(connection_id: UUID, principal=Depends(require("plant:read"))) -> MapOut:
    with tenant_db(principal) as s:
        return _map_out(_store().get_map(s, connection_id))


@router.put("/connections/{connection_id}/map", response_model=MapOut)
def put_map(connection_id: UUID, body: MapIn, principal=Depends(require("plant:write"))) -> MapOut:
    """Save the map a person confirmed: each address -> one machine of the line and one role."""
    st = _store()
    if any(i.role == "run_state" for i in body.items):
        from rules import signals as sg
        for i in body.items:
            if i.role == "run_state" and any(i.params.get(k) for k in ("running", "stopped", "faulted", "idle")):
                try:
                    sg.StateRule(**{k: tuple(i.params.get(k) or ()) for k in ("running", "stopped", "faulted", "idle")})
                except (ValueError, TypeError) as e:
                    raise _bad(str(e), field="params", address=i.address) from e
    with tenant_db(principal) as s:
        rows = st.save_map(s, connection_id, [st.MapIn(i.address, i.machine_id, i.role, i.params) for i in body.items])
    return _map_out(rows)


@router.get("/connections/{connection_id}/preview", response_model=LivePreviewOut)
def preview(connection_id: UUID, minutes: int = Query(default=DEFAULT_PREVIEW_MINUTES, ge=1, le=24 * 60),
            principal=Depends(require("plant:read"))) -> LivePreviewOut:
    """Events and KPIs of the last `minutes` from the raw values, before the connection is turned on. Nothing
    is saved."""
    from rules import signals as sg

    st = _store()
    end = _now()
    start = end - timedelta(minutes=minutes)
    with tenant_db(principal) as s:
        conn = st.get(s, connection_id)
        sigs, machines_cfg, shifts, gaps = _inputs(_corrected(st, s, connection_id), s, conn, start, end, speed=True)
        rep = sg.report(sigs, machines_cfg, start=start, end=end, shifts=shifts, gaps=gaps)
        names = _machines(s, conn.line_id)
    counts: dict[str, tuple[int, int]] = {}
    for c in rep.counts:
        g, r = counts.get(c.machine_id, (0, 0))
        counts[c.machine_id] = (g + c.good, r + c.reject)
    machines = []
    for m in rep.machines:
        rel = m.reliability
        i = m.oee.inputs
        machines.append(PreviewMachine(
            machine_id=UUID(m.machine_id), machine_name=names.get(UUID(m.machine_id)), availability=m.oee.availability,
            performance=m.oee.performance, quality=m.oee.quality, oee=m.oee.oee,
            good=counts.get(m.machine_id, (0, 0))[0], reject=counts.get(m.machine_id, (0, 0))[1],
            downtime_minutes=i.unplanned_downtime_minutes, planned_minutes=i.planned_downtime_minutes,
            mtbf_minutes=rel.mtbf_minutes if rel else None, mttr_minutes=rel.mttr_minutes if rel else None,
            failures=rel.failures if rel else 0, avg_speed=m.avg_speed, formula=m.oee.formula,
            downtime_by_reason=[p.model_dump() for p in m.downtime_by_reason]))
    return LivePreviewOut(
        start=start, end=end, window_minutes=minutes, signals=sum(1 for x in sigs if x.ts >= start),
        events=[PreviewEvent(machine_id=UUID(e.machine_id), machine_name=names.get(UUID(e.machine_id)), state=e.state,
                             start=e.start, end=e.end, minutes=e.minutes, reason_code=e.reason_code,
                             reason_text=e.reason_text, planned=e.planned, refs=e.refs) for e in rep.events],
        machines=machines, warnings=rep.warnings, source=rep.source)


@router.post("/connections/{connection_id}/status", response_model=LiveConnectionOut)
def set_status(connection_id: UUID, body: LiveStatusIn, principal=Depends(require("plant:write"))) -> LiveConnectionOut:
    """Turn the connection on (KPI rows are built from the raw values of the last 24 h and then from every
    upload) or off (rows already built stay; new uploads are kept but build nothing)."""
    st = _store()
    with tenant_db(principal) as s:
        conn = st.get(s, connection_id)
        if not body.on:
            return _out(st.set_status(s, connection_id, "off"))
        if conn.mapped == 0:
            raise _bad("map at least one signal (and confirm it) before turning the connection on", field="map")
        conn = st.set_status(s, connection_id, "on")
        now = _now()
        raw = st.signals_between(s, connection_id, now - TURN_ON_LOOKBACK, now + timedelta(days=1))
        if raw:
            # the hours it was switched off stay empty, past the lookback it always had
            _rebuild(st, s, conn, raw[0].ts, raw[-1].ts, quiet=CLOSE_BACK)
        return _out(st.get(s, connection_id))


@router.put("/connections/{connection_id}/automation", response_model=LiveConnectionOut)
def set_automation(connection_id: UUID, body: AutomationIn,
                   principal=Depends(require("plant:write"))) -> LiveConnectionOut:
    with tenant_db(principal) as s:
        return _out(_store().set_automation(s, connection_id, open_incident_on_fault=body.open_incident_on_fault))


@router.get("/connections/{connection_id}/events", response_model=LiveEventsOut)
def list_events(connection_id: UUID, limit: int = Query(default=50, ge=1, le=200),
                principal=Depends(require("plant:read"))) -> LiveEventsOut:
    with tenant_db(principal) as s:
        evs = _store().list_events(s, connection_id, limit=limit)
    return LiveEventsOut(items=[LiveEventOut(kind=e.kind, detail=e.detail, at=e.at) for e in evs])


@router.get("/connections/{connection_id}/health", response_model=HealthOut)
def health(connection_id: UUID, principal=Depends(require("plant:read"))) -> HealthOut:
    """Last value seen per mapped signal, stale signals, gaps in the last hour, collector clock drift, and the
    'connection down' alert text when the collector reports down or nothing arrived for too long."""
    from rules import signals as sg

    st = _store()
    now = _now()
    with tenant_db(principal) as s:
        conn = st.get(s, connection_id)
        rows = st.get_map(s, connection_id)
        stamps = st.timestamps_since(s, connection_id, now - HEALTH_GAP_WINDOW)
    mapped = {r.address for r in rows}
    last = {r.address: r.last_seen for r in rows if r.last_seen is not None}
    h = sg.assess_health(last_seen=last, timestamps={a: v for a, v in stamps.items() if a in mapped},
                         clock_drift_seconds=conn.health.get("clock_drift_seconds"), now=now)
    collector = conn.health.get("collector")
    status = "down" if collector == "down" else "degraded" if collector == "waiting" else h.status
    warnings = list(h.warnings)
    if collector == "waiting":
        warnings.insert(0, WAITING_WORDS)
    if collector == "down" and conn.health.get("error"):
        warnings.insert(0, f"the collector reports: {conn.health['error']}")
    alert = f"Connection down: {conn.endpoint_label} ({conn.line_name or 'line'})" if status == "down" else None
    warnings[:0] = _delivery_words(conn.health, now)
    edge = conn.health.get("edge") if isinstance(conn.health.get("edge"), dict) else None
    if edge:
        warnings += [w for w in edge.get("warnings") or [] if w not in warnings]
    return HealthOut(edge=edge, 
        status=status, collector=collector, last_seen=h.last_seen or conn.last_seen, stale=h.stale,
        gaps=[LiveGapOut(**g.model_dump()) for g in h.gaps], clock_drift_seconds=h.clock_drift_seconds,
        buffered=conn.health.get("buffered"), warnings=warnings, alert=alert,
        signals=[SignalHealth(address=r.address, role=r.role, machine_name=r.machine_name, last_value=r.last_value,
                              last_seen=r.last_seen, stale=r.address in h.stale or r.last_seen is None)
                 for r in rows])


def _delivery_words(health: Mapping[str, Any], now: datetime) -> list[str]:
    """Plain words for data health (brief 333): connected but nothing new, and a recent resubscribe."""
    def utc(iso: str) -> str:
        return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")

    out = []
    if health.get("collector") == "quiet" and health.get("quiet_since"):
        out.append(f"connected, no new values since {utc(health['quiet_since'])} UTC")
    again = health.get("resubscribed")
    if again and now - datetime.fromisoformat(again["at"]) < SHOW_RESUBSCRIBE:
        out.append(f"the collector subscribed again at {utc(again['at'])} UTC: {again['reason']}")
    return out


@router.get("/connections/{connection_id}/identity", response_model=sid.ConnectionIdentityOut)
def connection_identity(connection_id: UUID, principal=Depends(require("plant:read"))) -> sid.ConnectionIdentityOut:
    """What the source says about itself, with when it was first and last heard and the last change (brief 377)."""
    with tenant_db(principal) as s:
        _store().get(s, connection_id)
        return sid.out(s, connection_id)


# ---- collector ------------------------------------------------------------------------------------

@router.get("/collector/connections", response_model=CollectorConnectionPage)
def collector_connections(cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=200),
                          principal=Depends(require("ingest:write"))) -> CollectorConnectionPage:
    held = key_lines.lines(principal)
    with tenant_db(principal) as s:
        page = _store().list_connections(s, cursor=cursor, limit=limit,
                                         **({} if held is None else {"line_ids": sorted(held)}))
    return CollectorConnectionPage(items=[CollectorConnectionOut(
        id=c.id, kind=c.kind, endpoint_label=c.endpoint_label, line_name=c.line_name, status=c.status)
        for c in page.items], next_cursor=page.next_cursor)

@router.get("/connections/{connection_id}/collector/map", response_model=CollectorMapOut)
def collector_map(connection_id: UUID, principal=Depends(require("ingest:write"))) -> CollectorMapOut:
    st = _store()
    with tenant_db(principal) as s:
        key_lines.connection(st, s, principal, connection_id)
        conn = st.get(s, connection_id)
        rows = st.get_map(s, connection_id)
    items = [CollectorMapItem(address=r.address, machine_id=r.machine_id, role=r.role, params=r.params) for r in rows]
    if conn.candidates_until and conn.candidates_until > _now():      # someone is looking at the approval screen
        from rules import signal_groups as sg

        have = {r.address for r in rows}
        tags = [sg.Tag(str(conn.id), b["address"], b.get("name") or b["address"]) for b in conn.browse]
        items += [CollectorMapItem(address=t.address, machine_id=None, role=role, params={})
                  for t, role in sg.candidates(tags) if t.address not in have]
    return CollectorMapOut(status=conn.status, items=items)


@router.post("/connections/{connection_id}/collector/browse", response_model=LiveConnectionOut)
def collector_browse(connection_id: UUID, body: CollectorBrowseIn,
                     principal=Depends(require("ingest:write"))) -> LiveConnectionOut:
    """The collector's connection test: what it could browse, or the error it got (shown in the wizard)."""
    with tenant_db(principal) as s:
        key_lines.connection(_store(), s, principal, connection_id)
        st = _store()
        before = _counter_types(st, s, connection_id)
        conn = st.save_browse(s, connection_id, [i.model_dump() for i in body.items], ok=body.ok, error=body.error)
        if _counter_types(st, s, connection_id) != before:       # the type narrows the limits: count again (brief 382)
            _count_again(st, s, conn)
        return _out(conn)


def _counter_types(st: Any, s: Any, connection_id: UUID) -> dict[str, Optional[str]]:
    return {r.address: r.data_type for r in st.get_map(s, connection_id) if r.role in COUNTER_ROLES}


def _count_again(st: Any, s: Any, conn: Any) -> None:
    """Work the numbers out again as far back as the raw values are held, as after a clock correction. Nothing is paged
    and no incident is opened."""
    if conn.status != "on":
        return
    first, newest = st.first_signal_at(s, conn.id), st.last_signal_at(s, conn.id)
    if first is not None and newest is not None:
        _rebuild(st, s, conn, first, newest, in_order=True)


def _counter_out(st: Any, s: Any, cid: UUID, row: Any, ideal: Optional[float]) -> CounterOut:
    from rules import signals as sg

    rule = sg.CounterRule(data_type=row.data_type, limit=row.counter_limit, reset_by_hand=row.counter_reset_by_hand)
    limit, seen, last = sg.wraps_seen(st.counter_drops(s, cid, row.address), rule, ideal)
    return CounterOut(address=row.address, machine_id=row.machine_id, machine_name=row.machine_name, role=row.role,
                      data_type=row.data_type, set_limit=row.counter_limit, reset_by_hand=row.counter_reset_by_hand,
                      found_limit=limit, seen=seen, last_at=last)


def _ideals(rows: list[Any]) -> dict[UUID, Optional[float]]:
    """Each machine's ideal cycle time, kept on its good counter."""
    return {r.machine_id: float(r.params.get("ideal_cycle_seconds") or 0) or None
            for r in rows if r.role == "good_count"}


@router.get("/connections/{connection_id}/counters", response_model=CountersOut)
def counters(connection_id: UUID, principal=Depends(require("plant:read"))) -> CountersOut:
    """Each mapped counter: the limit it was found to start again after, how often the held values show it, and what a
    person set (brief 382)."""
    st = _store()
    with tenant_db(principal) as s:
        rows = st.get_map(s, connection_id)
        ideal = _ideals(rows)
        return CountersOut(items=[_counter_out(st, s, connection_id, r, ideal.get(r.machine_id))
                                  for r in rows if r.role in COUNTER_ROLES])


@router.put("/connections/{connection_id}/counters", response_model=CounterOut)
def set_counter(connection_id: UUID, body: CounterIn, principal=Depends(require("plant:write"))) -> CounterOut:
    """Set the limit a counter starts again after, or that it is reset by hand (or neither: the rule decides). It wins
    over the rule, is logged, and the numbers are worked out again as far back as the raw values are held."""
    st = _store()
    with tenant_db(principal) as s:
        row = st.set_counter(s, connection_id, body.address, limit=body.limit, reset_by_hand=body.reset_by_hand)
        _count_again(st, s, st.get(s, connection_id))
        return _counter_out(st, s, connection_id, row, _ideals(st.get_map(s, connection_id)).get(row.machine_id))


@router.post("/connections/{connection_id}/collector/signals", response_model=SignalsOut)
async def collector_signals(connection_id: UUID, body: SignalsIn,
                            principal=Depends(require("ingest:write"))) -> SignalsOut:
    if not body.late:
        return await run_in_threadpool(_signals_sync, principal, connection_id, body)
    async with cu.backlog_turn(str(principal.tenant_id)):
        return await run_in_threadpool(_signals_sync, principal, connection_id, body)


def _signals_sync(principal: Any, connection_id: UUID, body: SignalsIn) -> SignalsOut:
    st = _store()
    with tenant_db(principal) as s:
        key_lines.connection(st, s, principal, connection_id)
        key_lines.sent_for_connection(st, s, principal, connection_id)
        conn = st.get(s, connection_id)
        res = st.save_signals(s, connection_id, [st.SignalIn(i.address, i.ts, i.value) for i in body.items],
                              received_at=_now())
        # read again: the save holds this connection's row, and a live and a backlog upload can arrive together
        conn = st.get(s, connection_id)
        if body.edge is not None:
            _keep_edge(st, s, conn, body.edge, body.sent_at, len(body.items))
        conn = st.get(s, connection_id)
        health_ = dict(conn.health)
        _keeps_reading(health_, body.reading, older=True)
        if body.edge is None:                              # no report, no claim: nothing is held back for it
            health_.pop("holds_from", None)
        if health_ != conn.health:
            st.set_health(s, connection_id, health_)
            conn = st.get(s, connection_id)
        since = _take_reading(st, s, conn, body.reading)
        rebuilt, new, outage = _upload(st, s, conn, body, res)
        if not body.late:
            new = new + _reread(st, s, conn, since, body.edge)
        opened = _open_incidents(s, conn, new, outage)
    replayed = bool(res.received) and res.accepted == 0 and res.duplicates == res.received
    return SignalsOut(received=res.received, accepted=res.accepted, duplicates=res.duplicates,
                      unmapped=res.unmapped, batch_id=body.batch_id, replayed=replayed,
                      late=res.accepted if body.late else 0, rebuilt=rebuilt, incidents_opened=opened)


@router.post("/connections/{connection_id}/collector/gaps", response_model=GapsOut)
def collector_gaps(connection_id: UUID, body: GapsIn, principal=Depends(require("ingest:write"))) -> GapsOut:
    """Stretches nothing could be read for. The KPIs from the first of them on are worked out again without them."""
    st = _store()
    with tenant_db(principal) as s:
        key_lines.connection(st, s, principal, connection_id)
        conn = st.get(s, connection_id)
        gaps = [g for g in body.items if g.thinned is None]
        for g in body.items:
            if g.thinned is not None:
                st.log_thinned(s, connection_id, g.start, g.end, g.thinned, g.reason, g.addresses)
        saved = st.save_gaps(s, connection_id, [st.GapIn(g.start, g.end, g.reason, g.addresses) for g in gaps])
        saved += len(body.items) - len(gaps)
        rebuilt = None
        if gaps and conn.status == "on":
            first, last = min(g.start for g in gaps), max(g.end for g in gaps)
            behind = _behind_newer(st, s, connection_id, last) if _catch_up().open_row(s, connection_id) else None
            readings: list[datetime] = []
            if behind is not None:
                # the parts that passed are placed by the first counter reading after the gap (brief 383): it can
                # already be worked out, and holding back before it left them counted in that hour
                counters = [m.address for m in st.get_map(s, conn.id) if m.role in ("good_count", "reject_count")]
                readings = st.next_values_at(s, connection_id, counters, last)
                if readings:
                    behind = max(behind, _hour(readings[0]) + timedelta(hours=2))
            rebuilt, _new = _rebuild(st, s, conn, first, last, until=behind)
            # a counter read again only later has its parts there: that hour alone, not every hour up to it
            done = behind
            for reading in readings:
                if reading >= done:
                    done = _hour(reading) + timedelta(hours=2)
                    _rebuild(st, s, conn, reading, reading, until=done)
    return GapsOut(saved=saved, rebuilt=rebuilt)


def _heard(conn: Any, now: datetime) -> dict[str, str]:
    """Since when this collector has been heard without a break (its heartbeats come every minute). Only while it was
    heard does "no values" mean that nothing changed; a plant PC that was off read nothing."""
    last, since = conn.health.get("heard_at"), conn.health.get("heard_since")
    if not last or not since or now - datetime.fromisoformat(last) > READING_STILL:
        since = now.isoformat()
    return {"heard_at": now.isoformat(), "heard_since": since}


NOT_READ_WHY = {"power_off": "not read: the plant PC was off", "stopped": "not read: the collector was stopped",
                "source_down": "not read: the source could not be reached"}


def _clock_shift(conn: Any) -> timedelta:
    """How far the source's own times are behind the server's (negative: ahead), when that was judged (brief 366). The
    reading stretches are in server time and the values in the source's."""
    clock = (conn.health or {}).get("clock") or {}
    offset = clock.get("offset_s") if clock.get("verdict") in ("behind", "ahead") else None
    return timedelta(seconds=offset or 0.0)


def _read_since(st: Any, s: Any, conn: Any, at: datetime) -> Optional[datetime]:
    """Since when, up to `at`, the source was read without a break: `at` itself when it was not being read then, None
    when the collector had not yet said anything by then."""
    shift = timedelta(0) if isinstance(st, sck.Corrected) else _clock_shift(conn)     # corrected times are ours
    runs: list[list[datetime]] = []
    for r in sorted(st.reading_upto(s, conn.id, at + shift), key=lambda r: r.start):
        if runs and r.start <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], r.until)
        else:
            runs.append([r.start, r.until])
    if not runs:
        return None
    start, until = runs[-1]
    return at if until - shift < at - READING_STILL else start - shift


def _take_reading(st: Any, s: Any, conn: Any, stretches: Optional[list[ReadStretchIn]]) -> Optional[datetime]:
    """Keep what the collector says it read, and write what lies between two stretches as not read (the same gap a
    dropped link leaves). Returns from when the numbers have to be worked out again, or None."""
    if not stretches:
        return None
    before = st.save_reading(s, conn.id, [st.Reading(x.id, x.start, x.until, x.ended) for x in stretches])
    shift = _clock_shift(conn)
    changed: list[datetime] = []
    for x in sorted(stretches, key=lambda x: x.start):
        old = before.get(x.id)
        if old is not None:
            if x.until - old.until > READING_STILL or (x.ended and not old.ended):    # an outage, or it ended
                changed.append(old.until)
            elif old.until - old.start < READING_STILL <= x.until - old.start:        # a new one, now long enough
                changed.append(old.start)
            continue
        earlier = [r for r in st.reading_upto(s, conn.id, x.start) if r.id != x.id]
        last = max(earlier, key=lambda r: r.until, default=None)
        if last is not None and last.until < x.start:
            if last.ended is None:                        # no end was given: another plant PC is reading it too
                continue
            st.save_gaps(s, conn.id, [st.GapIn(last.until - shift, x.start - shift,
                                               NOT_READ_WHY.get(last.ended, "not read"))])
            changed.append(last.until)
        elif x.ended or x.until - x.start > READING_STILL:
            changed.append(x.start)
    return min(changed) - shift if changed else None


def _reread(st: Any, s: Any, conn: Any, since: Optional[datetime], edge: Any) -> list:
    """Work the numbers out again from `since`, unless a backlog is on its way: each of its batches does that."""
    if since is None or conn.status != "on" or _catch_up().open_row(s, conn.id) is not None:
        return []
    if cu.oldest_waiting(edge, _now(), cu.WAITING_HEARTBEAT) is not None:
        return []
    _rebuilt, new = _rebuild(st, s, conn, since, None)
    return new


def _keeps_reading(health: dict[str, Any], stretches: Optional[list[ReadStretchIn]], older: bool) -> None:
    """Remember whether this collector keeps reading stretches; an older one stays with today's rule (`_heard`)."""
    if stretches is not None:
        health["reading"] = True
    elif older:
        health.pop("reading", None)


def _keep_edge(st: Any, s: Any, conn: Any, edge: EdgeHealthIn, sent_at: Optional[datetime],
               in_this_upload: int) -> None:
    """Remember the newest edge health next to the heartbeat (merge: the heartbeat fields stay)."""
    doc = edge.model_dump()
    doc["reported_at"] = _now().isoformat()
    health_ = {**conn.health, "edge": doc, **_heard(conn, _now())}
    _keeps_holding(health_, edge, in_this_upload)
    st.set_health(s, conn.id, health_)


def _keeps_holding(health: dict[str, Any], edge: Optional[EdgeHealthIn], in_this_upload: int = 0) -> None:
    """The time of the oldest value the plant PC says it has still to send (brief 379): the daily job removes nothing
    from there on, in whatever order the values come. Kept only while it holds more than it is sending now, and only
    when the time reads as one."""
    oldest = None if cu.all_sent(edge, in_this_upload) else cu.oldest_held(edge)
    if oldest is None:
        health.pop("holds_from", None)
    else:
        health["holds_from"] = oldest.isoformat()


@router.post("/connections/{connection_id}/collector/health", response_model=LiveConnectionOut)
def collector_health(connection_id: UUID, body: HealthIn,
                     principal=Depends(require("ingest:write"))) -> LiveConnectionOut:
    """Collector heartbeat: up / down, buffered values, and its clock (drift = our clock - its clock)."""
    from rules import source_clock as source_clock_rule

    st = _store()
    now = _now()
    with tenant_db(principal) as s:
        key_lines.connection(st, s, principal, connection_id)
        if body.status in ("up", "quiet"):
            key_lines.sent_for_connection(st, s, principal, connection_id)
        conn = st.get(s, connection_id)
        before = conn.health.get("collector")
        if body.status == "waiting" and before in ("up", "quiet", "down") and (
                body.waiting_for == "setup" or now - datetime.fromisoformat(conn.health["reported_at"]) < READING_STILL):
            return _out(conn)
        drift = round((now - body.sent_at).total_seconds(), 1) if body.sent_at else conn.health.get("clock_drift_seconds")
        health_ = {"collector": body.status, "buffered": body.buffered, "error": body.error,
                   "clock_drift_seconds": drift, "reported_at": now.isoformat(), "status": body.status}
        if body.edge is not None:
            health_["edge"] = {**body.edge.model_dump(), "reported_at": now.isoformat()}
        elif isinstance(conn.health.get("edge"), dict):
            health_["edge"] = conn.health["edge"]
        if body.status != "waiting":
            health_.update(_heard(conn, now))
        elif "heard_at" in conn.health:
            health_.update({k: conn.health[k] for k in ("heard_at", "heard_since")})
        if conn.health.get("reading"):
            health_["reading"] = True
        if conn.health.get("holds_from") and (body.edge is not None or body.buffered):
            health_["holds_from"] = conn.health["holds_from"]
        if body.edge is not None:
            _keeps_holding(health_, body.edge)
        _keeps_reading(health_, body.reading, older=body.status in ("up", "quiet"))
        if body.status in ("up", "quiet"):                                  # brief 366
            health_["clock"] = source_clock_rule.judge(
                conn.health.get("clock"), None if body.source_clock is None else body.source_clock.model_dump(), now)
        elif "clock" in conn.health:                                         # not read: what was known stands
            health_["clock"] = conn.health["clock"]
        if body.waiting_nodes:           # heard, but readable only once they announce themselves again (brief 358)
            health_["waiting_nodes"] = body.waiting_nodes
        if body.status == "waiting":
            health_["waiting_for"] = body.waiting_for or "password"
        if body.status == "quiet" and body.quiet_for_s is not None:
            health_["quiet_since"] = (now - timedelta(seconds=body.quiet_for_s)).isoformat()
        last = conn.health.get("resubscribed")
        new_resubscribe = False
        if body.resubscribed is not None:
            at = now - timedelta(seconds=body.resubscribed.ago_s)
            new_resubscribe = (last is None or last["count"] != body.resubscribed.count
                               or abs(at - datetime.fromisoformat(last["at"])) > SAME_RESUBSCRIBE)
            health_["resubscribed"] = {"at": at.isoformat(), "reason": body.resubscribed.reason,
                                       "count": body.resubscribed.count} if new_resubscribe else last
        elif last:
            health_["resubscribed"] = last                                  # a restarted collector does not erase it
        event = None
        if body.status == "down" and before != "down":
            event = "down"
        elif body.status in ("up", "quiet") and before == "down":
            event = "up"
        if new_resubscribe and event is None:
            event = "degraded"
            health_["warnings"] = _delivery_words(health_, now)
        st.set_health(s, connection_id, health_, event=event)
        if body.identity is not None and body.status in ("up", "quiet"):     # brief 377
            sid.take(s, connection_id, body.identity, now)
        since = _take_reading(st, s, st.get(s, connection_id), body.reading)
        if event != "down":
            _open_incidents(s, conn, _reread(st, s, st.get(s, connection_id), since, body.edge))
        if conn.status == "on" and event == "down":               # take back what was built past the last value
            last = st.last_signal_at(s, connection_id)
            if last is not None:
                first = last if since is None else min(last, since)
                _rebuild(st, s, st.get(s, connection_id), first, last, live=False)
        if conn.status == "on" and body.status in ("up", "quiet"):
            st.touch_live(s, connection_id)
        _heartbeat_catch_up(st, s, st.get(s, connection_id), body, now)
        return _out(st.get(s, connection_id))


def _heartbeat_catch_up(st: Any, s: Any, conn: Any, body: HealthIn, now: datetime) -> None:
    """A heartbeat can be the first word after an outage, and the last one after it: nothing left to send, or no upload
    for a while with values stored that are not yet in the numbers."""
    repo = _catch_up()
    row = repo.open_row(s, conn.id)
    if row is None:
        waited = cu.oldest_waiting(body.edge, now, cu.WAITING_HEARTBEAT) if conn.status == "on" else None
        if waited is not None:
            repo.start(s, conn.id, from_ts=waited, reconnected_at=now)
        return
    finished = body.status != "waiting" and body.buffered == 0 and now - row.last_at > timedelta(seconds=30)
    if conn.status != "on" or not (finished or (row.pending_from is not None and now - row.last_at > cu.QUIET)):
        return
    row, _rebuilt, new = _work_out_pending(st, s, conn, row, final=finished)
    _open_incidents(s, conn, new, row)
    repo.save(s, replace(row, done_at=now) if finished else row)


__all__ = ["collector_config", "router"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
ConnectionOut = LiveConnectionOut
ConnectionPage = LiveConnectionPage
EventOut = LiveEventOut
EventsOut = LiveEventsOut
GapOut = LiveGapOut
PreviewOut = LivePreviewOut
StatusIn = LiveStatusIn
SuggestionOut = LiveSuggestionOut
