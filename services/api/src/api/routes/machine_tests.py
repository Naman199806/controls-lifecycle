"""Test on one machine (brief 374): one guided run that ends with an honest pass or fail.

GET  /connections/{id}/machine-tests           the newest runs of a connection
POST /connections/{id}/machine-tests           start one, once values arrive: the machine, the person, how long
GET  /machine-tests/{machine_test_id}          the run, its written limits, the taps and the verdicts (so far, or final)
POST /machine-tests/{machine_test_id}/taps     what the person at the machine sees; never changes a measured value
POST /machine-tests/{machine_test_id}/stop     end it early

The run is stored, so it goes on after a closed laptop or a restart. Verdicts are worked out by
``rules.machine_test`` (fixed rules, no LLM) from the values the collector sent, on each read until the run has settled;
then the report is kept as it is, and nothing later (a clock correction, a changed map, raw values cleaned up) alters it. Read-only toward plant systems:
nothing here writes to a PLC, SCADA, historian or MES.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from rules import machine_test as mt
from rules import signals as sg

from ..db import tenant_db
from ..deps import require
from .. import source_clock as sck
from .. import source_identity as sid
from .connections import _bad, _clocks, _configs, _machines, _signals, _store
from .go_live import looks_simulated

router = APIRouter(tags=["connections"])

#: what our own simulator publishes, as the connection lists it (plantsim.servers): OPC UA object, Sparkplug group
SIMULATOR_MARKS = (";s=filler3.", "filler3/", "synthplant/line1edge/")
#: sources whose own tag list can show they are not our simulator
CAN_SHOW_REAL = ("opcua", "mqtt", "plc")

#: a tap can be this late (MachineTestTapIn.ago_s), and values held by the plant PC need a moment too
SETTLES = timedelta(hours=1)
#: kept by then even if the plant PC never came back
SETTLES_AT_LAST = timedelta(hours=24)

Source = Literal["simulator", "real", "unknown"]
Verdict = Literal["pass", "fail", "cannot_say", "not_tried"]
TapKind = Literal["stopped", "running", "counter_start", "counter_end", "cable_out", "cable_in", "cable_skip", "undo"]


def get_now() -> datetime:
    return datetime.now(timezone.utc)


class MachineTestStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: UUID
    person_name: str = Field(min_length=1, max_length=120)
    minutes: int = Field(default=mt.DEFAULT_MINUTES, ge=mt.MIN_MINUTES, le=mt.MAX_MINUTES)
    plc_cycle_s: Optional[float] = Field(default=None, gt=0, le=600)


class MachineTestTapIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID                                         # made by the phone, the same on every retry
    kind: TapKind
    value: Optional[int] = Field(default=None, ge=0, le=10**15)
    ago_s: float = Field(default=0, ge=0, le=3600)   # a tap held back by a poor signal

    @model_validator(mode="after")
    def _counter(self):
        if self.kind.startswith("counter_") != (self.value is not None):
            raise ValueError("a counter reading needs its number, and only a counter reading has one")
        return self


class MachineTestLimits(BaseModel):
    minutes: int
    stop_s: float
    counter_read_s: float
    clock_s: float
    late_p95_s: float
    read_share: float
    min_minutes: int
    pull_minutes: float


class MachineTestRun(BaseModel):
    id: UUID
    connection_id: UUID
    machine_id: UUID
    machine_name: Optional[str]
    person_name: str
    started_at: datetime
    ends_at: datetime
    stopped_at: Optional[datetime]
    running: bool
    source: Source
    limits: MachineTestLimits


class MachineTestPage(BaseModel):
    items: list[MachineTestRun]


class MachineTestTap(BaseModel):
    kind: TapKind
    at: datetime
    value: Optional[int]


class MachineTestLine(BaseModel):
    key: Literal["stops_seen", "stops_unseen", "parts", "outage", "clock", "lateness", "read_share"]
    verdict: Verdict
    theirs: Optional[float] = Field(description="What the person saw, or the limit")
    ours: Optional[float] = Field(description="What we measured")
    reason: Optional[str] = Field(description="Why it cannot say")
    cause: Optional[str] = Field(description="The likely cause of a failure, by fixed rules")


class MachineTestStop(BaseModel):
    theirs_start: Optional[datetime]
    theirs_end: Optional[datetime]
    ours_start: Optional[datetime]
    ours_end: Optional[datetime]
    ok: bool


class MachineTestReport(BaseModel):
    run: MachineTestRun
    as_of: datetime
    kept_at: Optional[datetime] = Field(default=None, description="Since when the result is kept as it is; none while it can still change")
    endpoint_label: str
    line_name: Optional[str]
    clock_corrected: bool
    identity: Optional[sid.SourceIdentityOut] = Field(default=None, description="As the source reports it; none when "
                                                      "the collector has sent nothing")
    simulator: Optional[sid.SimulatorOut] = None
    taps: list[MachineTestTap]
    overall: Verdict
    lines: list[MachineTestLine]
    stops: list[MachineTestStop]


def what_it_is(conn: Any, *, sample: bool, identity: Optional[dict[str, Any]] = None) -> Source:
    """Simulator or real machine, from the connection itself. Any sign of a simulator wins, a source that names itself
    as a known one first among them (rules.known_simulators); "real" needs a tag list the source gave the collector,
    without our simulator's marks. Everything else is "unknown", never "real". The page shows the source's own name."""
    listed = [str(x.get(k, "")).lower() for x in conn.browse for k in ("address", "name")]
    if (sample or sid.simulator_of(identity) is not None or looks_simulated(conn.endpoint_label)
            or any(m in v for v in listed for m in SIMULATOR_MARKS)):
        return "simulator"
    if listed and conn.kind in CAN_SHOW_REAL and conn.health.get("collector"):
        return "real"
    return "unknown"


def _source(s: Any, conn: Any) -> Source:
    import store

    row = sid.current(s, conn.id)
    return what_it_is(conn, sample=bool(store.line_setup.get_setup(s, conn.line_id).sample),
                      identity=None if row is None else row.identity)


def _worst(then: str, now: str) -> Source:
    if "simulator" in (then, now):
        return "simulator"
    return "real" if then == now == "real" else "unknown"


def _tests():
    from store import machine_tests
    return machine_tests


def _run_out(r: Any, names: dict[UUID, str], now: datetime, source: Optional[str] = None) -> MachineTestRun:
    return MachineTestRun(id=r.id, connection_id=r.connection_id, machine_id=r.machine_id,
                          machine_name=names.get(r.machine_id), person_name=r.person_name, started_at=r.started_at,
                          ends_at=r.ends_at, stopped_at=r.stopped_at, running=now < r.over_at(),
                          source=source or r.source, limits=MachineTestLimits(**r.limits))


def _merged(events: list[Any], gaps: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """The not-running stretches, one per stop, with the time that was not read cut out."""
    out: list[list[datetime]] = []
    for e in events:
        if not e.is_stop:
            continue
        if out and out[-1][1] == e.start:
            out[-1][1] = e.end
        else:
            out.append([e.start, e.end])
    return [(a, b) for x, y in out for a, b in sg.without_gaps(x, y, gaps)]


def observe(s: Any, conn: Any, machine_id: UUID, start: datetime, end: datetime) -> tuple[mt.Observed, bool]:
    """What was measured for this machine in [start, end), and whether a clock correction was applied. Reads only."""
    st, tests = _store(), _tests()
    row = _clocks().active(s, conn.id)
    fix = sck.of(row)
    seen_by = st if fix is None else sck.Corrected(st, fix)
    machines, addr = _configs([r for r in st.get_map(s, conn.id) if r.machine_id == machine_id], conn.line_id)
    addr = {a: m for a, m in addr.items() if m[1] in ("run_state", "good_count", "fault_code")}
    sigs = _signals(seen_by, s, conn.id, addr, start, end) if addr else []
    gaps = [(g.start, g.end) for g in seen_by.gaps_between(s, conn.id, start, end)]
    events = sg.build_events(sigs, machines, start=start, end=end) if machines else []
    rule = machines[0].state_rule if machines else sg.DEFAULT_STATE_RULE
    states = [(x.ts, rule.classify(x.value)) for x in sigs if x.role == "run_state"]
    counts = None
    if any(m[1] == "good_count" for m in addr.values()):
        counts = []
        for x in sigs:
            try:
                if x.role == "good_count" and x.value is not None:
                    counts.append((x.ts, float(x.value)))
            except (TypeError, ValueError):
                pass                                        # a text value on a counter counts nothing
    arrivals = tests.arrivals(s, conn.id, list(addr), start, end) if addr else []
    if fix is not None:
        arrivals = [(fix.apply(ts), got) for ts, got in arrivals]
    return mt.Observed(stops=_merged(events, gaps), states=states, counts=counts, gaps=gaps,
                       reading=tests.reading_stretches(s, conn.id, start, end), arrivals=arrivals), fix is not None


def _settled(s: Any, run: Any, now: datetime) -> bool:
    """The values up to the end of the run are in, and no tap can still arrive."""
    over = run.over_at()
    if now < over + SETTLES:
        return False
    last = _store().last_signal_at(s, run.connection_id)
    return now >= over + SETTLES_AT_LAST or (last is not None and last >= over - timedelta(minutes=1))


def _report(s: Any, run: Any, now: datetime) -> MachineTestReport:
    if run.result is None:
        out = _judged(s, run, now)
        if not _settled(s, run, now):
            return out
        run = _tests().keep_result(s, run.id, out.model_dump(mode="json"), now)
    return MachineTestReport.model_validate({**run.result, "kept_at": run.kept_at})


def _judged(s: Any, run: Any, now: datetime) -> MachineTestReport:
    conn = _store().get(s, run.connection_id)
    end = max(min(now, run.over_at()), run.started_at + timedelta(seconds=1))
    obs, corrected = observe(s, conn, run.machine_id, run.started_at, end)
    taps = _tests().taps(s, run.id)
    limits = mt.Limits(**run.limits)
    res = mt.judge(limits, run.started_at, end, [mt.Tap(t.kind, t.at, t.value) for t in taps], obs)
    who = sid.current(s, conn.id)
    return MachineTestReport(
        run=_run_out(run, _machines(s, conn.line_id), now, _worst(run.source, _source(s, conn))), as_of=end,
        endpoint_label=conn.endpoint_label, line_name=conn.line_name, clock_corrected=corrected,
        identity=None if who is None else sid.shown(who.identity),
        simulator=None if who is None else sid.simulator_of(who.identity),
        taps=[MachineTestTap(kind=t.kind, at=t.at, value=t.value) for t in taps], overall=res.overall,
        lines=[MachineTestLine(**vars(x)) for x in res.lines], stops=[MachineTestStop(**vars(p)) for p in res.stops])


@router.get("/connections/{connection_id}/machine-tests", response_model=MachineTestPage)
def list_machine_tests(connection_id: UUID, principal=Depends(require("plant:read")),
                       now: datetime = Depends(get_now)) -> MachineTestPage:
    with tenant_db(principal) as s:
        conn = _store().get(s, connection_id)
        runs = _tests().for_connection(s, connection_id)
        names = _machines(s, conn.line_id)
        return MachineTestPage(items=[_run_out(r, names, now) for r in runs])


@router.post("/connections/{connection_id}/machine-tests", response_model=MachineTestReport, status_code=201)
def start_machine_test(connection_id: UUID, body: MachineTestStartIn, principal=Depends(require("plant:write")),
                       now: datetime = Depends(get_now)) -> MachineTestReport:
    st = _store()
    with tenant_db(principal) as s:
        conn = st.get(s, connection_id)
        mapped = [r for r in st.get_map(s, connection_id) if r.machine_id == body.machine_id]
        if not any(r.role == "run_state" for r in mapped):
            raise _bad("map this machine's run state first: without it no stop can be seen", field="machine_id")
        if st.last_signal_at(s, connection_id) is None:
            raise _bad("no value has arrived from this connection yet", field="connection_id")
        limits = mt.limits_for(body.minutes, body.plc_cycle_s)
        run = _tests().start(s, connection_id, body.machine_id, body.person_name, started_at=now,
                             ends_at=now + timedelta(minutes=body.minutes), limits=vars(limits).copy(),
                             source=_source(s, conn))
        return _report(s, run, now)


@router.get("/machine-tests/{machine_test_id}", response_model=MachineTestReport)
def get_machine_test(machine_test_id: UUID, principal=Depends(require("plant:read")),
                     now: datetime = Depends(get_now)) -> MachineTestReport:
    with tenant_db(principal) as s:
        return _report(s, _tests().get(s, machine_test_id), now)


@router.post("/machine-tests/{machine_test_id}/taps", response_model=MachineTestReport)
def tap_machine_test(machine_test_id: UUID, body: MachineTestTapIn, principal=Depends(require("plant:write")),
                     now: datetime = Depends(get_now)) -> MachineTestReport:
    with tenant_db(principal) as s:
        run = _tests().get(s, machine_test_id)
        at = now - timedelta(seconds=body.ago_s)
        if not run.started_at <= at <= run.over_at():
            raise _bad("this test is over; a tap cannot be added to it", field="kind")
        _tests().add_tap(s, machine_test_id, body.id, body.kind, at, body.value)
        return _report(s, run, now)


@router.post("/machine-tests/{machine_test_id}/stop", response_model=MachineTestReport)
def stop_machine_test(machine_test_id: UUID, principal=Depends(require("plant:write")),
                      now: datetime = Depends(get_now)) -> MachineTestReport:
    with tenant_db(principal) as s:
        return _report(s, _tests().stop(s, machine_test_id, now), now)
