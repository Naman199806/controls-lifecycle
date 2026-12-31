"""Brief 379: one plant's true history, sent in one piece and sent in pieces. SIMULATED plant, synthetic values.

A history is a list of (machine, tag, time, value), in the time of the server's clock. ``Plant`` puts it into a company
through the API and reads back what was worked out; ``expected_parts`` counts the parts on its own, from the history
alone. Used by tests/property/test_counted_once.py and by the smallest examples in test_zz_counted_once.py.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from test_zz_one_downtime_number import company, ok

SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "platform:admin"})
SHIFTS = [{"name": "Early", "start": "06:00", "end": "14:30"}, {"name": "Late", "start": "14:30", "end": "22:00"},
          {"name": "Night", "start": "22:00", "end": "06:00"}]
ZONE = "Europe/Berlin"                                   # summer time ends 2026-10-25 01:00 UTC
MACHINES = ("Filler", "Capper")
TAGS = {"State": ("run_state", {}), "Good": ("good_count", {"ideal_cycle_seconds": 2}),
        "Reject": ("reject_count", {}), "Code": ("fault_code", {"reasons": {"7": "Jam", "9": "Changeover"},
                                                                "planned_codes": ["9"]})}


def short(ts: datetime) -> str:
    return f"{ts.astimezone(timezone.utc):%d %H:%M:%S.%f}"


def utc(day: int, hour: int = 0, minute: int = 0, second: int = 0, micro: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, second, micro, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Value:
    machine: str
    tag: str
    ts: datetime                 # true time
    value: int

    @property
    def address(self) -> str:
        return f"{self.machine}.{self.tag}"

    def __repr__(self) -> str:
        return f"{self.address}={self.value}@{short(self.ts)}"


@dataclass(frozen=True)
class Upload:
    values: tuple                # of Value
    after: timedelta = timedelta(seconds=2)      # how long after its newest value (or the upload before) it arrives
    late: bool = False
    job: bool = False            # the daily job runs before this upload
    heartbeat: bool = False      # and a heartbeat comes after it
    gaps: tuple = ()             # (start, end) of stretches nothing was read, told after the values


@dataclass
class Sent:
    values: list                 # what had been sent by then, for edge numbers
    clock: datetime


@dataclass
class Plant:
    """One connection of one line."""
    client: object
    who: object
    clock: dict
    engine: object
    tid: str
    uid: str
    line_id: str = ""
    cid: str = ""
    machine_ids: dict = field(default_factory=dict)
    offset: timedelta = timedelta(0)             # how far the source's clock is behind ours
    told: bool = True                            # the collector says when it was reading
    stretch: str = ""

    def act(self) -> None:
        from v3_harness import principal

        self.who.current = principal(tenant=self.tid, user=self.uid, scopes=SCOPES)


def new_company(engine, client, who, clock, *, raw_days: int = 60) -> tuple[str, str]:
    from store import tenant_session
    from store.timeseries import set_retention

    tid, uid = company(engine, "Sample counted once")
    with tenant_session(engine, tid, uid) as s:
        set_retention(s, raw_days=raw_days)
    return tid, uid


def new_line(engine, tid: str, uid: str, *, calendar: bool = True) -> tuple[str, dict]:
    from store import lines, machines, plants, shifts, tenant_session

    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"Sample plant {uuid.uuid4().hex[:8]}").id, "Sample line")
        ids = {n: str(machines.create(s, line.id, n).id) for n in MACHINES}
        if calendar:
            shifts.set_calendar(s, line.id, tz=ZONE, shifts=SHIFTS, planned_output=None, thresholds={})
    return str(line.id), ids


def connect(engine, client, who, clock, tid, uid, line_id, ids, *, start: datetime, machines=MACHINES,
            offset: timedelta = timedelta(0), told: bool = True) -> Plant:
    p = Plant(client, who, clock, engine, tid, uid, line_id=line_id, machine_ids=ids, offset=offset, told=told,
              stretch=str(uuid.uuid4()))
    p.act()
    clock["now"] = start - timedelta(hours=1)
    p.cid = ok(client.post("/connections", json={"line_id": line_id, "kind": "opcua",
                                                 "endpoint_label": f"Sample PLC {uuid.uuid4().hex[:8]}"}))["id"]
    ok(client.put(f"/connections/{p.cid}/map", json={"items": [
        {"address": f"{m}.{tag}", "machine_id": ids[m], "role": role, "params": params}
        for m in machines for tag, (role, params) in TAGS.items()]}))
    ok(client.post(f"/connections/{p.cid}/status", json={"on": True}))
    if offset:
        ok(client.post(f"/connections/{p.cid}/clock-correction",
                       json={"seconds": offset.total_seconds(), "from": (start - timedelta(days=2)).isoformat()}))
    return p


def kept_alive(p: Plant, *, start: datetime) -> None:
    """A plant PC that is there sends a heartbeat a minute. Note what they leave behind without sending thousands: it
    has been heard, and reading, without a break since it began."""
    with p.engine.begin() as db:
        if p.told:
            db.execute(text("update connection_reading set until_at = greatest(until_at, :n) where connection_id = :c"),
                       {"c": p.cid, "n": p.clock["now"] - timedelta(minutes=1)})
            return
        db.execute(text("update connection set health = health || jsonb_build_object('heard_at', cast(:n as text), "
                        "'heard_since', cast(:s as text)) where id = :c"),
                   {"c": p.cid, "n": p.clock["now"].isoformat(), "s": (start - timedelta(hours=1)).isoformat()})


def post(p: Plant, values, *, start: datetime, late: bool = False, waiting=None, depth=None) -> dict:
    """One upload as the collector sends it, at the clock as it stands."""
    p.act()
    body = {"items": [{"address": v.address, "ts": (v.ts - p.offset).isoformat(), "value": v.value} for v in values]}
    if p.told:
        body["reading"] = [{"id": p.stretch, "start": (start - timedelta(hours=1)).isoformat(),
                            "until": p.clock["now"].isoformat()}]
    if late:
        body["late"] = True
    if depth is not None:
        body["edge"] = {"buffer_depth": depth, "oldest_buffered_ts": (waiting - p.offset).isoformat()}
    return ok(p.client.post(f"/connections/{p.cid}/collector/signals", json=body))


def not_read(p: Plant, gaps) -> None:
    """The collector says which stretches it could not read."""
    p.act()
    ok(p.client.post(f"/connections/{p.cid}/collector/gaps", json={"items": [
        {"start": (a - p.offset).isoformat(), "end": (b - p.offset).isoformat(), "reason": "not read: the plant PC was off"}
        for a, b in gaps]}))


def unread_rows(p: Plant, cutoff: datetime) -> list:
    """The parts not read, by machine name: (machine, role, from, to, parts, at_least)."""
    names = {v: k for k, v in p.machine_ids.items()}
    with p.engine.connect() as db:
        return sorted((names[str(r.machine_id)], r.role, r.from_ts, r.to_ts, r.parts, r.at_least) for r in db.execute(
            text("select machine_id, role, from_ts, to_ts, parts, at_least from parts_not_read "
                 "where connection_id = :c and to_ts <= :x"), {"c": p.cid, "x": cutoff}))


def heartbeat(p: Plant, *, start: datetime, waiting=None, depth: int = 0) -> None:
    p.act()
    body = {"status": "up", "buffered": depth, "sent_at": p.clock["now"].isoformat()}
    if p.told:
        body["reading"] = [{"id": p.stretch, "start": (start - timedelta(hours=1)).isoformat(),
                            "until": p.clock["now"].isoformat()}]
    if depth:
        body["edge"] = {"buffer_depth": depth, "oldest_buffered_ts": (waiting - p.offset).isoformat()}
    ok(p.client.post(f"/connections/{p.cid}/collector/health", json=body))


def deliver(plants_uploads: list, *, start: datetime, end: datetime) -> None:
    """Send several connections' uploads in turn. The plant PC says honestly what it still holds. The clock never goes
    back. ``end`` is the moment of each connection's last upload."""
    from worker.jobs_timeseries import maintain

    todo = [(p, list(u)) for p, u in plants_uploads]
    p0 = plants_uploads[0][0]
    clock = p0.clock
    clock["now"] = start
    while any(u for _p, u in todo):
        for p, uploads in todo:
            if not uploads:
                continue
            up = uploads.pop(0)
            newest = max((v.ts for v in up.values), default=clock["now"])
            clock["now"] = max(clock["now"], newest) + up.after
            # it cannot hold what it has not read yet: only values up to now count as waiting
            unsent = [v for x in [up, *uploads] for v in x.values if v.ts <= clock["now"]]
            kept_alive(p, start=start)
            if up.job:
                maintain(p.engine, now=clock["now"])
            post(p, up.values, start=start, late=up.late, depth=len(unsent),
                 waiting=min((v.ts for v in unsent), default=clock["now"]))
            if up.gaps:
                not_read(p, up.gaps)
            if up.heartbeat:
                left = [v for x in uploads for v in x.values if v.ts <= clock["now"]]
                heartbeat(p, start=start, depth=len(left), waiting=min((v.ts for v in left), default=None))
    clock["now"] = max(clock["now"], end)


def worked_out(p: Plant, cutoff: datetime) -> tuple[list, list]:
    """The finished hours as built: (stops, production periods), by machine name, cut at ``cutoff``."""
    names = {v: k for k, v in p.machine_ids.items()}
    with p.engine.connect() as db:
        stops = sorted((names[str(r.machine_id)], r.started_at, min(r.ended_at, cutoff), r.reason_code, r.planned)
                       for r in db.execute(text(
                           "select machine_id, started_at, ended_at, reason_code, planned from downtime_event "
                           "where connection_id = :c and started_at < :x"), {"c": p.cid, "x": cutoff}))
        runs = sorted((names[str(r.machine_id)], r.started_at, r.ended_at, r.good_count, r.scrap_count, r.shift)
                      for r in db.execute(text(
                          "select machine_id, started_at, ended_at, good_count, scrap_count, shift from production_run "
                          "where connection_id = :c and ended_at <= :x"), {"c": p.cid, "x": cutoff}))
    return stops, runs


def difference(got: list, want: list) -> str:
    """The rows only one of the two has, readably."""
    def show(rows):
        return ["(" + ", ".join(short(x) if isinstance(x, datetime) else str(x) for x in r) + ")" for r in rows]
    only = [r for r in got if r not in want]
    missing = [r for r in want if r not in got]
    return f"\n only in pieces: {show(only)[:8]}\n only in one piece: {show(missing)[:8]}"


def parts(runs: list, machine: str) -> tuple[int, int]:
    return (sum(r[3] for r in runs if r[0] == machine), sum(r[4] for r in runs if r[0] == machine))


def expected_parts(history, machine: str, tag: str, cutoff: datetime) -> int:
    """Counted here from the readings alone: the differences up to ``cutoff``. A reading lower than the one before is a
    counter that rolled over at 999 when the last was within a tenth of it and the parts fit 2 s a part (brief 382);
    otherwise it was reset, and the new reading is the count. Rejects have no ideal cycle of their own here: the good
    counter's is the machine's."""
    readings = [(v.ts, v.value) for v in sorted(history, key=lambda v: v.ts)
                if v.machine == machine and v.tag == tag and v.ts <= cutoff]
    total = 0
    for (then, a), (now, b) in zip(readings, readings[1:]):
        wrapped = 999 - a + 1 + b
        fits = 900 <= a <= 999 and b <= 999 and wrapped <= (now - then).total_seconds() / 2 * 1.25 + 2
        total += b - a if b >= a else wrapped if fits else b
    return total


def floor_hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def closing(history, end: datetime) -> list:
    """The plant PC's last reading of every address, at ``end``: the same value as before."""
    last = {v.address: v for v in sorted(history, key=lambda v: v.ts)}
    return [Value(v.machine, v.tag, end, v.value) for v in last.values()]
