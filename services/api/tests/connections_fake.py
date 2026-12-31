"""In-memory stand-in for store.connections (brief 113). Derived rows go into a FakeKpis (kpis_fake), so the
KPI routes read them like imported rows. Shared by route and e2e tests; the real store is covered by
packages/store/tests/test_connections_db.py and tests/test_connections_db.py."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import store
from kpis_fake import FakeEvent, FakeKpis, FakeRun
from store import connections as real, source_identity
from store.catch_up import CatchUp
from store.connections import QUIET_UP_TO
from store.connections import (  # noqa: F401  (the route reads these names from the module)
    DEFAULT_AUTOMATION, ConnectionGap, GapIn, KINDS, ROLES, ConnEvent, Connection, DerivedRun, DerivedStop, DerivedUnread, LiveStateIn, MapIn, MapRow, RawSignal,
    Reading, SaveSignalsResult, SignalIn, check_label,
)
from store.source_clock import CorrectionRow, SourceClock
from store.errors import StoreInvalidInput, StoreNotFound


@dataclass
class _Conn:
    id: UUID
    tenant: str
    line_id: UUID
    kind: str
    endpoint_label: str
    status: str = "draft"
    last_seen: datetime | None = None
    health: dict = field(default_factory=dict)
    browse: list = field(default_factory=list)
    automation: dict = field(default_factory=lambda: dict(DEFAULT_AUTOMATION))
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    candidates_until: datetime | None = None


class FakeConnections:
    MapIn, SignalIn, DerivedStop, DerivedRun, DerivedUnread = MapIn, SignalIn, DerivedStop, DerivedRun, DerivedUnread
    LiveStateIn = LiveStateIn
    GapIn = GapIn
    Reading = Reading
    KINDS, ROLES = KINDS, ROLES

    def __init__(self, db, kpis: FakeKpis):
        self.db = db
        self.kpis = kpis
        kpis.gap_source = self.line_gaps
        kpis.unread_source = self.unread_now
        kpis.machines_source = self.unread_machines
        self.conns: dict[UUID, _Conn] = {}
        self.maps: dict[UUID, list[MapRow]] = {}
        self.events: dict[UUID, list[ConnEvent]] = {}
        self.signals: dict[UUID, dict[tuple[str, datetime], Any]] = {}
        self.gaps: dict[UUID, dict[datetime, ConnectionGap]] = {}
        self.readings: dict[UUID, dict[UUID, Reading]] = {}
        self.live: dict[UUID, LiveStateIn] = {}
        self.touched = 0
        self.arrived: dict[tuple, datetime] = {}

    # ---- connection
    def _c(self, s, cid) -> _Conn:
        c = self.conns.get(UUID(str(cid)))
        if c is None or c.tenant != s.tenant_id:
            raise StoreNotFound(f"connection {cid} not found")
        return c

    def _out(self, c: _Conn) -> Connection:
        line = next((ln for ln in self.db.visible(type("S", (), {"tenant_id": c.tenant})(), "line")
                     if ln.id == c.line_id), None)
        return Connection(id=c.id, line_id=c.line_id, line_name=line.name if line else None, kind=c.kind,
                          endpoint_label=c.endpoint_label, status=c.status, last_seen=c.last_seen, health=c.health,
                          browse=c.browse, automation={**DEFAULT_AUTOMATION, **c.automation},
                          mapped=len(self.maps.get(c.id, [])), created_at=c.created_at, updated_at=c.created_at,
                          candidates_until=c.candidates_until)

    def log_event(self, s, cid, kind, detail=None):
        self.events.setdefault(UUID(str(cid)), []).insert(
            0, ConnEvent(id=uuid4(), kind=kind, detail=dict(detail or {}), at=datetime.now(timezone.utc)))

    def create(self, s, line_id, kind, endpoint_label):
        if kind not in KINDS:
            raise StoreInvalidInput("bad kind")
        label = check_label(endpoint_label)
        self.db.get(s, "line", line_id)
        c = _Conn(id=uuid4(), tenant=s.tenant_id, line_id=UUID(str(line_id)), kind=kind, endpoint_label=label)
        self.conns[c.id] = c
        self.log_event(s, c.id, "created", {"kind": kind})
        return self._out(c)

    def get(self, s, cid):
        return self._out(self._c(s, cid))

    def list_connections(self, s, *, line_id=None, cursor=None, limit=None):
        items = [self._out(c) for c in self.conns.values() if c.tenant == s.tenant_id
                 and (line_id is None or c.line_id == UUID(str(line_id)))]
        return store.Page(items=items, next_cursor=None)

    def set_status(self, s, cid, status):
        c = self._c(s, cid)
        c.status = status
        if status in ("on", "off"):
            self.log_event(s, cid, status)
        return self._out(c)

    def set_automation(self, s, cid, *, open_incident_on_fault):
        c = self._c(s, cid)
        c.automation = {"open_incident_on_fault": bool(open_incident_on_fault)}
        self.log_event(s, cid, "automation", c.automation)
        return self._out(c)

    def set_health(self, s, cid, health, *, event=None):
        self._c(s, cid).health = dict(health)
        if event:
            self.log_event(s, cid, event, {k: health[k] for k in ("status", "warnings") if k in health})

    def list_events(self, s, cid, *, limit=50):
        self._c(s, cid)
        return self.events.get(UUID(str(cid)), [])[:limit]

    def save_browse(self, s, cid, items, *, ok, error=None):
        c = self._c(s, cid)
        if not ok:
            self.log_event(s, cid, "test_failed", {"error": error})
            return self._out(c)
        c.browse = [{"address": i["address"], "name": i.get("name") or i["address"]} for i in items]
        c.status = "tested" if c.status == "draft" else c.status
        self.log_event(s, cid, "tested", {"browsed": len(c.browse)})
        return self._out(c)

    # ---- map
    def get_map(self, s, cid):
        self._c(s, cid)
        return sorted(self.maps.get(UUID(str(cid)), []), key=lambda r: r.address)

    def save_map(self, s, cid, items):
        c = self._c(s, cid)
        on_line = {m.id for m in self.db.visible(s, "machine") if str(m.line_id) == str(c.line_id)}
        names = {m.id: m.name for m in self.db.visible(s, "machine")}
        rows = []
        for it in items:
            if it.role not in ROLES:
                raise StoreInvalidInput("bad role")
            if it.machine_id not in on_line:
                raise StoreInvalidInput("each mapped machine must be on the connection's line")
            if it.role == "good_count" and not (it.params or {}).get("ideal_cycle_seconds"):
                raise StoreInvalidInput("a good-count signal needs the machine's ideal cycle time")
            rows.append(MapRow(id=uuid4(), address=it.address, machine_id=it.machine_id,
                               machine_name=names.get(it.machine_id), role=it.role, params=dict(it.params or {}),
                               confirmed_by=None, confirmed_at=datetime.now(timezone.utc), last_value=None,
                               last_seen=None))
        self.maps[c.id] = rows
        if c.status in ("draft", "tested") and rows:
            c.status = "mapped"
        self.log_event(s, cid, "mapped", {"signals": len(rows)})
        return self.get_map(s, cid)

    # ---- approving in groups (brief 365)
    def approve_signals(self, s, cid, approval_id, items):
        c = self._c(s, cid)
        old = self.maps.get(c.id, [])
        names = {m.id: m.name for m in self.db.visible(s, "machine")}
        new = []
        for it in items:
            if it.role == "good_count" and not (it.params or {}).get("ideal_cycle_seconds"):
                raise StoreInvalidInput("a good-count signal needs the machine's ideal cycle time")
            if any(r.address == it.address or (r.machine_id, r.role) == (it.machine_id, it.role) for r in old + new):
                raise StoreInvalidInput("already approved")
            new.append(MapRow(id=uuid4(), address=it.address, machine_id=it.machine_id,
                              machine_name=names.get(it.machine_id), role=it.role, params=dict(it.params or {}),
                              confirmed_by=s.user_id, confirmed_at=datetime.now(timezone.utc), last_value=None,
                              last_seen=None, approval_id=approval_id))
        self.maps[c.id] = old + new
        if c.status in ("draft", "tested") and new:
            c.status = "mapped"
        return new

    def remove_approved(self, s, cid, approval_id, machine_id=None):
        c = self._c(s, cid)
        old = self.maps.get(c.id, [])
        gone = [r for r in old if r.approval_id == approval_id and (machine_id is None or r.machine_id == machine_id)]
        self.maps[c.id] = [r for r in old if r not in gone]
        if gone and not self.maps[c.id] and c.status == "mapped":
            c.status = "tested"
        return gone

    def read_candidates(self, s, cid, until):
        self._c(s, cid).candidates_until = until

    def latest_values(self, s, cid, addresses):
        c = self._c(s, cid)
        out = {}
        for address in addresses:
            seen = sorted((ts, v) for (a, ts), v in self.signals.get(c.id, {}).items() if a == address)
            if not seen:
                continue
            came = [self.arrived[(c.id, address, ts)] for ts, _v in seen]
            start = len(seen) - 1
            while start and seen[start - 1][1] == seen[-1][1]:
                start -= 1
            v = seen[-1][1]
            text = None if v is None else f"{v:.15g}" if isinstance(v, float) else str(v)
            out[address] = real.LatestValue(text, came[-1], came[start], came[0])
        return out

    # ---- signals
    def save_signals(self, s, cid, items, *, received_at):
        c = self._c(s, cid)
        bucket = self.signals.setdefault(c.id, {})
        mapped = {r.address for r in self.maps.get(c.id, [])}
        acc = dup = un = 0
        for it in items:
            if it.ts.tzinfo is None:
                raise StoreInvalidInput("ts must be aware")
            key = (it.address, it.ts)
            if key in bucket:
                dup += 1
            else:
                self.arrived[(c.id, *key)] = received_at
                v = it.value
                bucket[key] = float(v) if isinstance(v, (int, float)) and not isinstance(v, str) else v
                acc += 1
            un += it.address not in mapped
        for i, r in enumerate(self.maps.get(c.id, [])):
            mine = [it for it in items if it.address == r.address]
            if mine:
                last = max(mine, key=lambda it: it.ts)
                self.maps[c.id][i] = replace(r, last_value=str(last.value), last_seen=last.ts)
        ts = [it.ts for it in items]
        if ts:
            c.last_seen = max([c.last_seen or min(ts), *ts])
        return SaveSignalsResult(received=len(items), accepted=acc, duplicates=dup, unmapped=un,
                                 first_ts=min(ts) if ts else None, last_ts=max(ts) if ts else None)

    def source_lag(self, s, cid, since, enough=None):
        c = self._c(s, cid)
        got = [(at_, (at_ - ts).total_seconds()) for (who, _a, ts), at_ in self.arrived.items()
               if who == c.id and ts >= since]
        low = min(lag for _a, lag in got) if len({a for a, _l in got}) >= 10 else None
        return None if low is None or (enough is not None and low <= enough) else low

    def last_signal_at(self, s, cid):
        c = self._c(s, cid)
        return max((ts for _a, ts in self.signals.get(c.id, {})), default=None)

    def save_reading(self, s, cid, stretches):
        kept = self.readings.setdefault(self._c(s, cid).id, {})
        before = {x.id: kept[x.id] for x in stretches if x.id in kept}
        for x in stretches:
            old = kept.get(x.id)
            kept[x.id] = x if old is None else replace(old, until=max(old.until, x.until), ended=old.ended or x.ended)
        return before

    def reading_upto(self, s, cid, at_):
        got = self.readings.get(self._c(s, cid).id, {}).values()
        return sorted((r for r in got if r.start <= at_), key=lambda r: r.start, reverse=True)

    def reading_until(self, s, cid):
        return max((r.until for r in self.readings.get(self._c(s, cid).id, {}).values()), default=None)

    def unread_now(self, s, line_id):
        down = [c for c in self.conns.values() if c.tenant == s.tenant_id and c.line_id == line_id
                and c.status == "on" and c.health.get("status") == "down"]
        return [(c.endpoint_label, max([ts for _a, ts in self.signals[c.id]]
                                       + [r.until for r in self.readings.get(c.id, {}).values()]))
                for c in down if self.signals.get(c.id)]

    def unread_machines(self, s, line_id, start, end):
        names = {str(m.id): m.name for m in self.db.visible(s, "machine")}
        out = set()
        for c in self.conns.values():
            if c.tenant != s.tenant_id or c.line_id != line_id or c.status != "on":
                continue
            if self.gaps_between(s, c.id, start, end) or c.health.get("status") == "down":
                out |= {names[str(r.machine_id)] for r in self.maps.get(c.id, []) if str(r.machine_id) in names}
        return sorted(out)

    def signals_between(self, s, cid, start, end, *, addresses=None):
        self._c(s, cid)
        got = [RawSignal(a, t, v) for (a, t), v in self.signals.get(UUID(str(cid)), {}).items()
               if start <= t < end and (addresses is None or a in addresses)]
        return sorted(got, key=lambda r: (r.ts, r.address))

    def last_before(self, s, cid, at_, addresses):
        out = {}
        for (a, t), v in self.signals.get(UUID(str(cid)), {}).items():
            if a in addresses and t < at_ and (a not in out or t > out[a].ts):
                out[a] = RawSignal(a, t, v)
        return sorted(out.values(), key=lambda r: (r.ts, r.address))

    def timestamps_since(self, s, cid, since):
        out: dict[str, list] = {}
        for (a, t) in sorted(self.signals.get(UUID(str(cid)), {}), key=lambda k: (k[0], k[1])):
            if t >= since:
                out.setdefault(a, []).append(t)
        return out

    # ---- live state
    def move_stops(self, s, cid, since, moved, not_before=None):
        tag = f"conn:{cid}:"
        n = 0
        for i, e in enumerate(self.kpis.events):
            if e.source_file == tag.rstrip(":") and e.ended_at >= since and (not_before is None or e.started_at >= not_before):
                a = moved(e.started_at)
                self.kpis.events[i] = replace(e, started_at=a, ended_at=max(a, moved(e.ended_at)))
                n += 1
        return n

    def set_live_states(self, s, cid, states):
        self._c(s, cid)
        self.live.update({x.machine_id: x for x in states})

    def touch_live(self, s, cid):
        self._c(s, cid)
        self.touched += 1

    # ---- derived rows
    def save_gaps(self, s, cid, gaps):
        c = self._c(s, cid)
        kept = self.gaps.setdefault(c.id, {})
        for g in gaps:
            end = max(g.end, kept[g.start].end) if g.start in kept else g.end
            kept[g.start] = ConnectionGap(c.id, g.start, end, g.reason)
        return len(gaps)

    def gaps_between(self, s, cid, start, end):
        got = self.gaps.get(self._c(s, cid).id, {})
        return [g for _a, g in sorted(got.items()) if g.end > start and g.start < end]

    def line_gaps(self, s, line_id, start, end):
        return [g for c in self.conns.values() if c.tenant == s.tenant_id and c.line_id == line_id and c.status == "on"
                for g in self.gaps_between(s, c.id, start, end)]

    def next_signal_at(self, s, cid, after):
        c = self._c(s, cid)
        return min((ts for _a, ts in self.signals.get(c.id, {}) if ts > after), default=None)

    def next_values_at(self, s, cid, addresses, at):
        c = self._c(s, cid)
        found = [min((ts for a, ts in self.signals.get(c.id, {}) if a == x and ts >= at), default=None) for x in addresses]
        return sorted({ts for ts in found if ts is not None})

    def _stops(self, cid):
        return [e for e in self.kpis.events if getattr(e, "source_file", None) == f"conn:{cid}" and e.machine_id]

    def newest_stops(self, s, cid, at_):
        out = {}
        for e in sorted(self._stops(cid), key=lambda e: e.started_at):
            if e.started_at < at_:
                out[e.machine_id] = (e.started_at, e.ended_at)
        return out

    def any_signal_between(self, s, cid, start, end):
        return any(start <= t < end for _a, t in self.signals.get(self._c(s, cid).id, {}))

    def periods_until(self, s, cid, at_, back=QUIET_UP_TO):
        return max((r.ended_at for r in self.kpis.runs if r.source_file == f"conn:{cid}"
                    and at_ - back <= r.started_at < at_), default=None)

    def stops_crossing(self, s, cid, at_):
        out = {}
        for e in self._stops(cid):
            if e.started_at < at_ < e.ended_at:
                out[e.machine_id] = max(out.get(e.machine_id, e.ended_at), e.ended_at)
        return out

    def log_thinned(self, s, cid, start, end, removed, reason, addresses):
        detail = {"thinned_from": start.isoformat(), "thinned_to": end.isoformat(), "values_removed": removed,
                  "reason": reason, "addresses": list(addresses)}
        if all(e.detail != detail for e in self.events.get(UUID(str(cid)), [])):
            self.log_event(s, cid, "degraded", detail)

    def replace_derived(self, s, cid, start, end, stops, runs, running=None, unread=()):
        c = self._c(s, cid)
        tag = f"conn:{cid}"
        since = running or {}

        def replaced(e):
            return e.source_file == tag and since.get(e.machine_id, start) <= e.started_at < end

        before = {(e.machine_id, e.started_at) for e in self.kpis.events if replaced(e)}
        ids = {(e.machine_id, e.started_at): e.id for e in self.kpis.events if replaced(e)}
        self.kpis.events = [e for e in self.kpis.events if not replaced(e)]
        self.kpis.runs = [r for r in self.kpis.runs if not (r.source_file == tag and start <= r.started_at < end)]
        names = {m.id: m.name for m in self.db.visible(s, "machine")}
        new = []
        for st in stops:
            self.kpis.events.append(FakeEvent(
                id=ids.get((st.machine_id, st.start)) or uuid4(), tenant=s.tenant_id, line_id=c.line_id,
                machine_id=st.machine_id,
                machine_name=names.get(st.machine_id), line_ref=None, machine_ref=None, started_at=st.start,
                ended_at=st.end, reason_code=st.reason_code, reason_text=st.reason_text, planned=st.planned,
                source_file=tag, source_row=1, match_method="connection"))
            if (st.machine_id, st.start) not in before and st.state == "faulted":
                new.append(st)
        for rn in runs:
            if rn.ideal_cycle_seconds:
                self.kpis.runs.append(FakeRun(
                    id=uuid4(), tenant=s.tenant_id, line_id=c.line_id, machine_id=rn.machine_id, line_ref=None,
                    machine_ref=None, shift=rn.shift, started_at=rn.start, ended_at=rn.end, good=rn.good,
                    scrap=rn.reject, ideal_cycle_seconds=rn.ideal_cycle_seconds, source_file=tag, source_row=1))
        return new


class FakeCatchUp:
    """store.catch_up in memory (brief 363). Times and rows as the real one keeps them."""
    CatchUp = CatchUp

    def __init__(self, conns: "FakeConnections"):
        self.conns, self.rows = conns, []

    def open_row(self, s, cid):
        self.conns._c(s, cid)
        return next((r for r in self.rows if r.connection_id == UUID(str(cid)) and r.done_at is None), None)

    def start(self, s, cid, *, from_ts, reconnected_at):
        if self.open_row(s, cid) is None:
            self.rows.append(CatchUp(id=uuid4(), connection_id=UUID(str(cid)), from_ts=from_ts,
                                     reconnected_at=reconnected_at, last_at=reconnected_at))
        return self.open_row(s, cid)

    def save(self, s, row):
        self.rows = [row if r.id == row.id else r for r in self.rows]

    def open_for_line(self, s, line_id):
        mine = {c.id for c in self.conns.conns.values()
                if c.tenant == s.tenant_id and c.line_id == UUID(str(line_id)) and c.status == "on"}
        return [r for r in self.rows if r.connection_id in mine and r.done_at is None]

    def not_known(self, s, machine_ids):
        out = set()
        for row in self.rows:
            c = self.conns.conns[row.connection_id]
            if row.done_at is not None or c.tenant != s.tenant_id or c.status != "on":
                continue
            for m in self.conns.maps.get(c.id, []):
                if m.role == "run_state" and m.machine_id in machine_ids and not any(
                        a == m.address and ts >= row.reconnected_at for a, ts in self.conns.signals.get(c.id, {})):
                    out.add(m.machine_id)
        return out


class FakeChangeovers:
    """What a rebuild tells store.changeovers (brief 380)."""

    def __init__(self):
        self.redone: list[tuple] = []

    def redo(self, s, line_id, since):
        self.redone.append((line_id, since))


class FakeSourceIdentity:
    """store.source_identity in memory (brief 377). Without it every heartbeat of the plant rig was answered with 500."""
    Identity, Changed = source_identity.Identity, source_identity.Changed

    def __init__(self, conns: "FakeConnections"):
        self.conns, self.rows = conns, {}

    def get(self, s, cid):
        self.conns._c(s, cid)
        return self.rows.get(UUID(str(cid)))

    def save(self, s, x):
        self.conns._c(s, x.connection_id)
        self.rows[UUID(str(x.connection_id))] = x

    def changed_since(self, s, since):
        return []


class FakeSourceClock:
    """store.source_clock in memory (brief 366)."""

    def __init__(self, conns: "FakeConnections"):
        self.conns, self.rows, self.audit = conns, [], []

    def active(self, s, cid):
        return next((r for c, r in self.rows if c == UUID(str(cid))), None)

    def accept(self, s, cid, seconds, from_ts):
        self.conns._c(s, cid)
        if self.active(s, cid) is not None:
            raise StoreInvalidInput("this source already has a correction: undo it first")
        row = CorrectionRow(uuid4(), UUID(str(cid)), seconds, from_ts, None, s.user_id, datetime.now(timezone.utc))
        self.rows.append((row.connection_id, row))
        self.audit.append(("accepted", row))
        return row

    def _take(self, s, cid):
        self.conns._c(s, cid)
        row = self.active(s, cid)
        if row is None:
            raise StoreNotFound("no clock correction")
        self.rows = [(c, r) for c, r in self.rows if r is not row]
        return row

    def end(self, s, cid, until_ts):
        row = self._take(s, cid)
        if until_ts <= row.from_ts:
            self.rows.append((row.connection_id, row))
            raise StoreInvalidInput("the correction cannot end before it starts")
        done = replace(row, until_ts=until_ts)
        self.rows.append((done.connection_id, done))
        self.audit.append(("ended", done))
        return done

    def undo(self, s, cid):
        row = self._take(s, cid)
        self.audit.append(("undone", row))
        return row

    def clocks(self, s, *, line_id=None, machine_id=None):
        out = []
        for c in self.conns.conns.values():
            maps = self.conns.maps.get(c.id, [])
            if c.tenant != s.tenant_id:
                continue
            if line_id is not None and c.line_id != UUID(str(line_id)):
                continue
            if machine_id is not None and not any(m.machine_id == UUID(str(machine_id)) for m in maps):
                continue
            machines = tuple(sorted({(m.machine_id, m.machine_name) for m in maps}, key=lambda x: str(x[1])))
            out.append(SourceClock(c.id, c.endpoint_label, c.line_id, c.health.get("clock"), machines,
                                   self.active(s, c.id)))
        return out


class FakeShifts:
    """Only get_calendar (the route reads a line's shift calendar for periods)."""

    def __init__(self, calendars=None):
        self.calendars = dict(calendars or {})

    def get_calendar(self, s, line_id):
        return self.calendars.get(UUID(str(line_id)))


class FakeIncidents:
    IncidentIn = None

    def __init__(self):
        from store.incidents import EventIn, IncidentIn
        self.IncidentIn, self.EventIn = IncidentIn, EventIn
        self.notes: list[tuple] = []
        self.opened: list[Any] = []

    def create(self, s, p):
        inc = type("Incident", (), {"id": uuid4(), "title": p.title, "machine_id": p.machine_id,
                                    "fault_code": p.fault_code, "started_at": p.started_at})()
        self.opened.append(inc)
        return inc

    EventIn = None

    def add_event(self, s, incident_id, e):
        self.notes.append((incident_id, e.text))


def install_fake_connections(monkeypatch, db, kpis: FakeKpis | None = None, *, calendars=None):
    kpis = kpis or FakeKpis(db)
    conns = FakeConnections(db, kpis)
    incidents = FakeIncidents()
    monkeypatch.setattr(store, "kpis", kpis, raising=False)
    monkeypatch.setattr(store, "connections", conns, raising=False)
    monkeypatch.setattr(store, "shifts", FakeShifts(calendars), raising=False)
    monkeypatch.setattr(store, "incidents", incidents, raising=False)
    conns.catch_up = FakeCatchUp(conns)
    monkeypatch.setattr(store, "catch_up", conns.catch_up, raising=False)
    conns.clocks = FakeSourceClock(conns)
    monkeypatch.setattr(store, "source_clock", conns.clocks, raising=False)
    conns.identities = FakeSourceIdentity(conns)
    monkeypatch.setattr(store, "source_identity", conns.identities, raising=False)
    conns.changeovers = FakeChangeovers()
    monkeypatch.setattr(store, "changeovers", conns.changeovers, raising=False)
    return conns, kpis, incidents


__all__ = ["FakeConnections", "FakeIncidents", "FakeShifts", "install_fake_connections", "real"]
