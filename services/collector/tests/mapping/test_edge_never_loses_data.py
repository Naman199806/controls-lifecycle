"""Brief 283: the edge never loses or duplicates a sample. Store and forward with frozen batches, trusted time,
state derivation with debounce, health, and chaos runs (network down an hour, restart mid-batch, clock 5 min off)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx

from collector.mapping import buffer as buffer_mod
from collector.mapping.buffer import SignalBuffer, plant_local_to_utc
from collector.mapping.edge_state import EdgeStateDeriver
from collector.mapping.uplink import Uplink
from collector.sources.base import Value

CID = "0192e0aa-0000-7000-8000-000000000001"
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


class Sim:
    """One simulated clock for the collector PC (wall and monotonic) so no test sleeps."""

    def __init__(self, start: datetime = T0, *, offset_s: float = 0.0) -> None:
        self.now = start.timestamp()
        self.offset_s = offset_s            # how far this PC's clock is from the true time (negative = behind)

    def wall(self) -> float:
        return self.now + self.offset_s

    def mono(self) -> float:
        return self.now

    def dt(self) -> datetime:
        return datetime.fromtimestamp(self.wall(), tz=timezone.utc)


class ChaosApi:
    """The API as the collector sees it: dedupes on (address, ts) like the real ingest, records batch ids and order."""

    def __init__(self, sim: Sim, *, server_offset_s: float = 0.0) -> None:
        self.sim = sim
        self.server_offset_s = server_offset_s       # server clock minus the collector's TRUE time
        self.down = False
        self.lose_response = 0                       # store the next N batches, then fail the answer
        self.stored: dict[tuple[str, str], object] = {}
        self.order: list[tuple[str, str]] = []
        self.batch_calls: list[tuple[str, bool, int]] = []     # (batch_id, late, items)
        self.health: list[dict] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("network down")
        server_now = datetime.fromtimestamp(self.sim.now + self.server_offset_s, tz=timezone.utc)
        date = {"Date": format_datetime(server_now, usegmt=True)}
        body = json.loads(req.content) if req.content else {}
        if req.url.path.endswith("/collector/health"):
            self.health.append(body)
            return httpx.Response(200, json={}, headers=date)
        if req.url.path.endswith("/collector/signals"):
            assert req.headers["Idempotency-Key"] == body["batch_id"]
            self.batch_calls.append((body["batch_id"], body["late"], len(body["items"])))
            acc = 0
            for it in body["items"]:
                key = (it["address"], it["ts"])
                if key not in self.stored:
                    self.stored[key] = it["value"]
                    self.order.append(key)
                    acc += 1
            if self.lose_response > 0:
                self.lose_response -= 1
                raise httpx.ReadTimeout("answer lost")
            return httpx.Response(200, json={"received": len(body["items"]), "accepted": acc}, headers=date)
        return httpx.Response(200, json={}, headers=date)


def http(api):
    return httpx.Client(base_url="https://api.example.test", headers={"X-API-Key": "k"},
                        transport=httpx.MockTransport(api))


def make_uplink(api, sim, **kw):
    return Uplink(http(api), CID, clock=sim.mono, wall=sim.wall, **kw)


# ---- buffer: frozen batches, retention ----------------------------------------------------------------

def test_a_batch_keeps_its_id_and_rows_until_acknowledged_even_across_a_restart(tmp_path):
    p = tmp_path / "b.sqlite"
    b = SignalBuffer(p)
    b.add([Value("A", i, T0 + timedelta(seconds=i)) for i in range(10)])
    first = b.next_batch(4)
    b.add([Value("A", 99, T0 + timedelta(seconds=99))])         # newer values must not join the open batch
    assert b.next_batch(4)["batch_id"] == first["batch_id"] and len(first["items"]) == 4
    b.close()
    b = SignalBuffer(p)
    again = b.next_batch(4)
    assert again["batch_id"] == first["batch_id"] and again["ids"] == first["ids"] and again["seq"] == first["seq"]
    b.ack(again["batch_id"])
    nxt = b.next_batch(4)
    assert nxt["batch_id"] != first["batch_id"] and nxt["seq"] == first["seq"] + 1
    assert [i["value"] for i in nxt["items"]] == [4, 5, 6, 7]      # oldest first, nothing skipped
    assert b.next_batch(4)["batch_id"] == nxt["batch_id"] and b.count() == 7


def test_an_empty_buffer_has_no_batch():
    assert SignalBuffer(":memory:").next_batch(10) is None


def test_eviction_warns_only_when_it_breaks_the_seven_day_promise():
    day = 86400.0
    b = SignalBuffer(":memory:", max_rows=3)
    assert buffer_mod.MIN_RETENTION_S == 7 * day
    b.add([Value("A", i, T0 + timedelta(seconds=i)) for i in range(3)], now=1_000_000)   # distinct times: (address, time) is one value
    later = [Value("A", 9, T0 + timedelta(seconds=9)), Value("A", 10, T0 + timedelta(seconds=10))]
    b.add(later[:1], now=1_000_000 + 8 * day)          # the first row over the cap is carried, nothing is lost yet (358)
    assert b.dropped == 0
    b.add(later[1:], now=1_000_000 + 8 * day + 60)     # now one is lost; it was 8 days old: allowed
    assert b.dropped == 1 and b.early_evictions == 0
    assert "evicted 1 old value(s)" in b.eviction_warning
    b.add([Value("A", 11 + i, T0 + timedelta(seconds=11 + i)) for i in range(3)], now=1_000_000 + 8 * day + 120)
    assert b.early_evictions >= 1 and "dropped oldest-first" in b.eviction_warning
    assert "7 days" not in b.eviction_warning          # brief 362: the measured hours, not a promise


def test_an_old_buffer_file_without_the_new_columns_still_opens(tmp_path):
    import sqlite3
    p = tmp_path / "old.sqlite"
    db = sqlite3.connect(p)
    db.executescript("CREATE TABLE signal (id INTEGER PRIMARY KEY AUTOINCREMENT, address TEXT NOT NULL, ts TEXT NOT NULL, "
                     "value TEXT NOT NULL); CREATE TABLE stats (name TEXT PRIMARY KEY, value INTEGER NOT NULL);"
                     "INSERT INTO signal (address, ts, value) VALUES ('A', '2026-12-01T06:00:00+00:00', '1');")
    db.commit()
    db.close()
    b = SignalBuffer(p)
    assert b.next_batch(10)["items"][0]["ts_source"] == "source" and b.count() == 1


def test_rate_per_minute_survives_sending_and_lag_is_the_oldest_wait():
    b = SignalBuffer(":memory:")
    for s in range(60):
        b.add([Value("A", s, T0), Value("B", s, T0)], now=2_000_000 + s)
    assert b.read_per_minute(2_000_059) == {"A": 60, "B": 60}
    nb = b.next_batch(1000)
    b.ack(nb["batch_id"])                                            # everything sent: the rate is still reported
    assert b.read_per_minute(2_000_059)["A"] == 60 and b.lag_seconds(2_000_059) == 0.0
    b.add([Value("A", 1, T0)], now=2_000_100)
    assert b.lag_seconds(2_000_160) == 60.0


# ---- time ---------------------------------------------------------------------------------------------

def test_plant_time_zone_and_daylight_saving():
    chi = "America/Chicago"
    L = datetime
    assert plant_local_to_utc(L(2026, 12, 1, 6, 0), chi) == datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)   # CST
    assert plant_local_to_utc(L(2026, 7, 1, 6, 0), chi) == datetime(2026, 7, 1, 11, 0, tzinfo=timezone.utc)     # CDT
    # fall back, 1:30 happens twice: the first (CDT) is taken, and 1:30 CST an hour later is its own instant
    assert plant_local_to_utc(L(2026, 11, 1, 1, 30), chi) == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)
    assert plant_local_to_utc(L(2026, 11, 1, 2, 30), chi) == datetime(2026, 11, 1, 8, 30, tzinfo=timezone.utc)
    # spring forward, 2:30 never happens: it lands after the gap, never before 1:59 local
    spring = plant_local_to_utc(L(2026, 3, 8, 2, 30), chi)
    assert spring == datetime(2026, 3, 8, 8, 30, tzinfo=timezone.utc)
    assert plant_local_to_utc(L(2026, 3, 8, 1, 59), chi) < spring
    # a zone with a half-hour offset and none at all
    assert plant_local_to_utc(L(2026, 12, 1, 12, 0), "Asia/Kolkata") == datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc)
    assert plant_local_to_utc(L(2026, 12, 1, 12, 0), "UTC") == datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def test_a_clock_five_minutes_behind_is_corrected_for_collector_stamps_only():
    sim = Sim(offset_s=-300)                                         # this PC says 05:55 when it is 06:00
    api = ChaosApi(sim)
    up = make_uplink(api, sim)
    b = SignalBuffer(":memory:")
    plc = Value("PLC.Count", 5, T0)                                   # the PLC's own time is right
    pc = Value("Poll.State", 1, sim.dt())                             # stamped by this PC: 05:55
    b.add([plc], ts_source="source")
    b.add([pc], ts_source="collector")
    up.send_health("up", buffered=2, buffer=b)                        # first contact measures the skew
    assert up.skew_s is not None and 299 <= up.skew_s <= 301
    up.send_health("up", buffered=2, buffer=b)                        # the next heartbeat carries the warning
    edge = api.health[-1]["edge"]
    assert any("behind the server" in w for w in edge["warnings"])
    assert up.flush(b).sent == 2
    stored = {k[0]: k[1] for k in api.stored}
    assert stored["PLC.Count"] == T0.isoformat()
    corrected = datetime.fromisoformat(stored["Poll.State"])
    assert abs((corrected - T0).total_seconds()) <= 1.5 and "ts_source" not in json.dumps(list(api.stored))


def test_ntp_offset_and_failure_are_visible_warnings():
    sim = Sim()
    up = make_uplink(ChaosApi(sim), sim, ntp_server="ntp.plant.example", ntp_query=lambda host: 240.0)
    h = up.edge_health(SignalBuffer(":memory:"))
    assert h["ntp_offset_s"] == 240.0 and any("off NTP time" in w for w in h["warnings"])

    def broken(host):
        raise OSError("unreachable")

    up2 = make_uplink(ChaosApi(sim), sim, ntp_server="ntp.plant.example", ntp_query=broken)
    assert any("NTP check" in w for w in up2.edge_health()["warnings"])


# ---- chaos: nothing lost, nothing twice ------------------------------------------------------------------

def run_plant(sim, b, up, seconds, *, every=5, addresses=("A", "B", "C"), counter=None, flush=True):
    """One value per address per second; the uplink tries every `every` seconds."""
    counter = counter if counter is not None else [0]
    for _ in range(seconds):
        sim.now += 1
        counter[0] += 1
        b.add([Value(a, counter[0], sim.dt()) for a in addresses], ts_source="source", now=sim.wall())
        if flush and counter[0] % every == 0:
            up.flush(b)
    return counter


def expected(n, addresses=("A", "B", "C")):
    return {(a, (T0 + timedelta(seconds=i)).isoformat()) for a in addresses for i in range(1, n + 1)}


def test_the_network_is_dead_for_an_hour_and_every_sample_arrives_once_in_order(tmp_path):
    sim = Sim()
    api = ChaosApi(sim)
    b = SignalBuffer(tmp_path / "b.sqlite")
    up = make_uplink(api, sim, backoff_base=5)
    n = run_plant(sim, b, up, 600)                                    # ten normal minutes
    api.down = True
    run_plant(sim, b, up, 3600, counter=n)                            # an hour with no network
    assert b.count() == 3 * 3600 and up.last_error == "ConnectError"
    api.down = False
    run_plant(sim, b, up, 1200, counter=n)                            # the network is back (and 20 more minutes pass)
    up.flush(b)
    total = n[0]
    assert b.count() == 0
    assert set(api.stored) == expected(total) and len(api.order) == len(api.stored) == 3 * total   # zero lost, zero twice
    for a in "ABC":                                                    # in order, per address
        ts = [k[1] for k in api.order if k[0] == a]
        assert ts == sorted(ts)
    assert any(late for _bid, late, _n in api.batch_calls)            # the backfill is marked late ...
    assert not api.batch_calls[-1][1]                                  # ... and live data after it is not
    assert up.edge_health(b)["buffer_depth"] == 0


def test_a_restart_in_the_middle_of_a_batch_resends_the_same_batch_without_duplicates(tmp_path):
    sim = Sim()
    api = ChaosApi(sim)
    p = tmp_path / "b.sqlite"
    b = SignalBuffer(p)
    up = make_uplink(api, sim, backoff_base=1)
    n = run_plant(sim, b, up, 60, flush=False)
    api.lose_response = 1                                              # the server stores the batch, the answer never comes
    assert up.flush(b).error == "ReadTimeout" and b.count() == 3 * 60
    b.close()                                                          # the PC restarts
    b = SignalBuffer(p)
    up = make_uplink(api, sim, backoff_base=1)
    n = run_plant(sim, b, up, 30, counter=n, flush=False)              # more values arrive before the resend
    r = up.flush(b)
    assert r.error is None and b.count() == 0
    ids = [bid for bid, _l, _n in api.batch_calls]
    assert ids[0] == ids[1] and len(set(ids)) == len(ids) - 1          # the resend used the SAME batch id
    assert set(api.stored) == expected(n[0]) and len(api.order) == 3 * n[0]


def test_a_server_error_halfway_through_a_flush_keeps_order(tmp_path):
    sim = Sim()
    api = ChaosApi(sim)
    b = SignalBuffer(":memory:")
    up = make_uplink(api, sim, backoff_base=1)
    n = run_plant(sim, b, up, 2000, addresses=("A", "B", "C", "D"), flush=False)   # 8000 values: two batches
    calls = {"n": 0}
    inner = api.__call__

    def flaky(req):
        if req.url.path.endswith("/signals"):
            calls["n"] += 1
            if calls["n"] == 2:
                return httpx.Response(503)
        return inner(req)

    up._http = http(flaky)
    first = up.flush(b)
    assert first.sent == 5000 and first.error == "HTTP 503"
    sim.now += 60
    assert up.flush(b).sent == 3000 and b.count() == 0
    assert len(api.order) == 8000 == len(set(api.order))
    keys = [k for k in api.order if k[0] == "A"]
    assert [k[1] for k in keys] == sorted(k[1] for k in keys)


def test_after_a_long_outage_the_next_try_is_at_most_half_a_minute_away():
    sim = Sim()
    api = ChaosApi(sim)
    b = SignalBuffer(":memory:")
    up = make_uplink(api, sim)
    run_plant(sim, b, up, 5, flush=False)
    api.down = True
    for _ in range(3600):                       # an hour without the server, asked every second
        sim.now += 1
        up.flush(b)
    api.down = False
    for waited in range(1, 32):
        sim.now += 1
        if up.flush(b).sent:
            break
    assert waited <= 30 and b.count() == 0


def test_health_is_sent_with_each_batch_rate_per_machine_lag_depth_and_last_error(tmp_path):
    sim = Sim()
    api = ChaosApi(sim)
    seen = []
    inner = api.__call__

    def spy(req):
        if req.url.path.endswith("/signals"):
            seen.append(json.loads(req.content)["edge"])
        return inner(req)

    b = SignalBuffer(":memory:")
    up = Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(spy)), CID,
                clock=sim.mono, wall=sim.wall)
    up._machine_of = {"A": "m1", "B": "m1", "C": "m2"}
    run_plant(sim, b, up, 59, flush=False)
    api.down = True
    up.flush(b)
    api.down = False
    sim.now += 6
    up.flush(b)
    edge = seen[-1]
    assert edge["samples_per_minute"]["m1"] > edge["samples_per_minute"]["m2"] > 0     # A+B vs C
    assert edge["buffer_depth"] == 3 * 59 and edge["lag_seconds"] > 60
    assert edge["last_error"] == "ConnectError"                       # the failure that kept this data waiting
    assert up.edge_health(b)["buffer_depth"] == 0 and up.last_error is None


# ---- derivation at the edge ---------------------------------------------------------------------------------

def sec(n):
    return T0 + timedelta(seconds=n)


def test_states_follow_fixed_rules_with_debounce_and_back_dated_stamps():
    d = EdgeStateDeriver("filler", debounce_s=5)
    assert [(v.value, v.ts) for v in d.update(sec(0), running=True)] == [("running", sec(0))]
    assert d.update(sec(10), running=False, starved=True) == []       # not confirmed yet
    assert d.update(sec(12), running=False, starved=True) == []
    out = d.update(sec(16), running=False, starved=True)              # held 6 s: confirmed, stamped when it began
    assert [(v.address, v.value, v.ts) for v in out] == [("edge/filler/state", "starved", sec(10))]
    out = d.update(sec(30), running=False, blocked=True)
    assert out == [] and d.tick(sec(36))[0].value == "blocked"        # time passing with no reading also confirms
    out = d.update(sec(40), running=False, fault=True)
    assert d.tick(sec(46))[0].value == "stopped"
    assert d.update(sec(50), running=True, fault=False) == []
    assert [v.value for v in d.tick(sec(56))] == ["running"]


def test_micro_stops_are_counted_not_lost():
    d = EdgeStateDeriver("capper", debounce_s=5)
    d.update(sec(0), running=True)
    d.update(sec(100), running=False)                                  # a 2 s jam ...
    out = d.update(sec(102), running=True)                             # ... clears before the debounce
    assert d.state == "running" and d.micro_stops == 1 and d.micro_stop_seconds == 2
    assert [(v.address, v.value) for v in out] == [("edge/capper/micro_stops", 1), ("edge/capper/micro_stop_seconds", 2.0)]
    d.update(sec(200), running=False)
    d.update(sec(201), running=False, starved=True)                    # flickers between kinds, still one stop
    out = d.update(sec(203), running=True)
    assert d.micro_stops == 2 and d.micro_stop_seconds == 5 and d.state == "running"
    d.update(sec(300), running=False)                                  # a long stop is a state change, not a micro-stop
    assert d.update(sec(310), running=False)[0].value == "stopped" and d.micro_stops == 2


def test_derived_values_flow_through_the_buffer_like_any_signal():
    d = EdgeStateDeriver("filler", debounce_s=0)
    b = SignalBuffer(":memory:")
    b.add(d.update(sec(0), running=True) + d.update(sec(60), running=False, blocked=True), ts_source="source")
    items = b.next_batch(10)["items"]
    assert [(i["address"], i["value"]) for i in items] == [("edge/filler/state", "running"), ("edge/filler/state", "blocked")]


def test_the_edge_code_has_no_way_to_write_to_a_plant():
    root = Path(buffer_mod.__file__).parent
    for name in ("buffer.py", "uplink.py", "edge_state.py"):
        text = (root / name).read_text(encoding="utf8").lower()
        for banned in (".write_", "write_tag", "write_value", "set_value", "ack_alarm", "acknowledge_alarm", "download_program", "publish("):
            assert banned not in text, (name, banned)
    # the only outbound HTTP verbs are GET and POST to our own API
    assert "http.put" not in (root / "uplink.py").read_text(encoding="utf8")
