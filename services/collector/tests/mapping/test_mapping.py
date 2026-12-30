"""collector.mapping (brief 113): local config, store-and-forward buffer, cloud uplink and the connection runner.

The API is an httpx MockTransport; the plant is a FakeSource. Nothing touches the network.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

import httpx
import pytest

from collector.errors import CollectorConfigError
from collector.mapping import (
    ConnectionConfig, SignalBuffer, SignalMap, Uplink, make_source, parse_connection_config, run_connection,
)
from collector.sources import Node, Source, SourceUnavailable, Value

CID = "0193a0b0-0000-7000-8000-000000000113"
UTC = timezone.utc
T0 = datetime(2026, 12, 1, 6, tzinfo=UTC)


# ---- config -------------------------------------------------------------------------------------

def raw(kind="opcua", **source):
    return {"api_url": "https://api.example.test", "api_key_env": "COLLECTOR_API_KEY", "connection_id": CID,
            "state_dir": "state", "source": {"kind": kind, **source}}


def test_config_per_kind_and_secrets_from_env(tmp_path):
    cfg = parse_connection_config(raw(endpoint="opc.tcp://10.0.0.5:4840", username="ro", password_env="OPC_PW"),
                                  base_dir=tmp_path)
    assert cfg.kind == "opcua" and cfg.connection_id == CID and cfg.state_dir == tmp_path / "state"
    src = make_source(cfg, env={"OPC_PW": "s3cret"})
    assert src.kind == "opcua"
    with pytest.raises(CollectorConfigError, match="OPC_PW"):
        make_source(cfg, env={})
    pi = parse_connection_config(raw("pi", base_url="https://pi.synth/piwebapi", username="ro", password_env="PI_PW"),
                                 base_dir=tmp_path)
    assert make_source(pi, env={"PI_PW": "x"}).kind == "pi"
    for kind, extra in [("mqtt", {"host": "broker.local", "topics": ["plant/#"]}),
                        ("canary", {"base_url": "https://canary/api/v2", "token_env": "CANARY_TOKEN"}),
                        ("mes_rest", {"base_url": "https://mes", "path": "/export", "profile": "ignition"})]:
        c = parse_connection_config(raw(kind, **extra), base_dir=tmp_path)
        assert make_source(c, env={"CANARY_TOKEN": "t"}).kind == kind


def test_config_refuses_unknown_keys_writes_and_inline_secrets(tmp_path):
    with pytest.raises(CollectorConfigError, match="unknown"):
        parse_connection_config(raw(endpoint="opc.tcp://x", write_back=True), base_dir=tmp_path)
    with pytest.raises(CollectorConfigError, match="password_env"):
        parse_connection_config(raw(endpoint="opc.tcp://x", password="inline"), base_dir=tmp_path)
    with pytest.raises(CollectorConfigError, match="kind"):
        parse_connection_config(raw("modbus", endpoint="x"), base_dir=tmp_path)
    with pytest.raises(CollectorConfigError, match="https"):
        parse_connection_config({**raw(endpoint="opc.tcp://x"), "api_url": "http://api.example.test"}, base_dir=tmp_path)
    with pytest.raises(CollectorConfigError, match="connection_id"):
        parse_connection_config({**raw(endpoint="opc.tcp://x"), "connection_id": "nope"}, base_dir=tmp_path)


# ---- buffer -------------------------------------------------------------------------------------

def test_buffer_keeps_values_across_restarts_and_caps(tmp_path):
    p = tmp_path / "buf.sqlite"
    b = SignalBuffer(p, max_rows=3)
    b.add([Value("A", 1, T0), Value("B", "F12", T0), Value("C", True, T0), Value("D", 2.5, T0)])
    assert b.count() == 4 and b.dropped == 0     # past the cap, but the only value of A is carried, not lost (358)
    b.close()
    b = SignalBuffer(p, max_rows=3)
    ids, items = b.batch(10)
    assert [i["address"] for i in items] == ["A", "B", "C", "D"] and items[2]["value"] is True
    assert items[0]["ts"] == "2026-12-01T06:00:00+00:00"
    b.delete(ids)
    assert b.count() == 0


# ---- uplink -------------------------------------------------------------------------------------

class FakeApi:
    def __init__(self, *, fail_signals: int = 0, map_items=None, reject: Optional[int] = None):
        self.fail_signals = fail_signals
        self.reject = reject
        self.map_items = map_items or []
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        self.calls.append((req.method, req.url.path, body))
        assert req.headers["X-API-Key"] == "k"
        path = req.url.path
        if path.endswith("/collector/map"):
            return httpx.Response(200, json={"status": "mapped", "items": self.map_items})
        if path.endswith("/collector/signals"):
            if self.reject:
                return httpx.Response(self.reject, json={"error": {"code": "X"}})
            if self.fail_signals > 0:
                self.fail_signals -= 1
                return httpx.Response(503)
            return httpx.Response(200, json={"received": len(body["items"]), "accepted": len(body["items"])})
        return httpx.Response(200, json={})

    def posted(self, suffix):
        return [b for m, p, b in self.calls if m == "POST" and p.endswith(suffix)]


def client(api):
    return httpx.Client(base_url="https://api.example.test", headers={"X-API-Key": "k"},
                        transport=httpx.MockTransport(api))


def test_uplink_forwards_and_keeps_values_while_the_api_is_down(tmp_path):
    api = FakeApi(fail_signals=1)
    clock = [100.0]
    up = Uplink(client(api), CID, clock=lambda: clock[0])
    b = SignalBuffer(":memory:")
    b.add([Value("A", 1, T0), Value("A", 0, T0 + timedelta(seconds=5))])
    r = up.flush(b)
    assert (r.sent, r.error is not None, b.count()) == (0, True, 2)          # 503: kept, back off
    assert up.flush(b).skipped                                                 # still backing off
    clock[0] += 10
    r = up.flush(b)
    assert (r.sent, b.count()) == (2, 0)
    (sent,) = api.posted("/collector/signals")[-1:]
    assert sent["items"][0] == {"address": "A", "ts": "2026-12-01T06:00:00+00:00", "value": 1} and sent["sent_at"]


def test_uplink_drops_a_permanently_rejected_batch(tmp_path):
    api = FakeApi(reject=422)
    up = Uplink(client(api), CID)
    b = SignalBuffer(":memory:")
    b.add([Value("A", 1, T0)])
    r = up.flush(b)
    assert (r.sent, r.dropped, b.count()) == (0, 1, 0)


def test_uplink_map_browse_and_health(tmp_path):
    api = FakeApi(map_items=[{"address": "S", "machine_id": "m1", "role": "run_state", "params": {}}])
    up = Uplink(client(api), CID)
    m = up.fetch_map()
    assert isinstance(m, SignalMap) and m.addresses == ["S"] and m.status == "mapped"
    up.send_browse([Node("S", "Filler3/State")], ok=True)
    up.send_browse([], ok=False, error="BadUserAccessDenied")
    up.send_health("up", buffered=3)
    assert api.posted("/collector/browse") == [
        {"ok": True, "error": None, "items": [{"address": "S", "name": "Filler3/State"}]},
        {"ok": False, "error": "BadUserAccessDenied", "items": []}]
    (h,) = api.posted("/collector/health")
    assert h["status"] == "up" and h["buffered"] == 3 and h["sent_at"]


# ---- runner -------------------------------------------------------------------------------------

class FakeSource(Source):
    kind = "opcua"

    def __init__(self, fail_connects: int = 0):
        super().__init__()
        self.fail_connects = fail_connects
        self.subscribed: list[list[str]] = []
        self.cb = None
        self.closed = 0

    async def connect(self):
        if self.fail_connects:
            self.fail_connects -= 1
            raise SourceUnavailable("PLC unreachable")

    async def close(self):
        self.closed += 1

    async def browse(self, path=None):
        return [Node("ns=2;s=Filler3.State", "Filler3/State"), Node("ns=2;s=Filler3.Good", "Filler3/GoodCount")]

    async def read(self, addresses: Sequence[str]):
        return [Value(a, 1, T0) for a in addresses]

    async def subscribe(self, addresses, callback, *, period_ms=1000):
        self.subscribed.append(list(addresses))
        self.cb = callback


def test_runner_tests_browses_subscribes_and_forwards(tmp_path):
    api = FakeApi(fail_signals=1, map_items=[
        {"address": "ns=2;s=Filler3.State", "machine_id": "m1", "role": "run_state", "params": {}},
        {"address": "ns=2;s=Filler3.Good", "machine_id": "m1", "role": "good_count",
         "params": {"ideal_cycle_seconds": 2}}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.1, reconnect_max_s=0.05)
    src = FakeSource(fail_connects=1)
    stats: dict = {}

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop, stats_out=stats))
        for _ in range(100):
            if src.cb:
                break
            await asyncio.sleep(0.02)
        src.cb(Value("ns=2;s=Filler3.State", 3, T0))
        src.cb(Value("ns=2;s=Filler3.Good", 1500, T0))
        src.cb(Value("ns=2;s=Filler3.Good", None, T0, good=False))            # bad quality: not sent
        for _ in range(100):
            if sum(len(b["items"]) for b in api.posted("/collector/signals")[1:]) >= 2:
                break
            await asyncio.sleep(0.02)
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))
    browse = api.posted("/collector/browse")
    assert browse[0]["ok"] is False and "PLC unreachable" in browse[0]["error"]   # first test failed, logged
    assert browse[-1]["ok"] is True and len(browse[-1]["items"]) == 2
    assert src.subscribed[0] == ["ns=2;s=Filler3.Good", "ns=2;s=Filler3.State"]
    sent = [i for b in api.posted("/collector/signals") for i in b["items"]]
    assert {(i["address"], i["value"]) for i in sent} >= {("ns=2;s=Filler3.State", 3), ("ns=2;s=Filler3.Good", 1500)}
    assert stats["buffered"] == 0 and stats["connected"] is False and stats["values"] == 2
    assert {h["status"] for h in api.posted("/collector/health")} >= {"up"}
    assert src.closed >= 1


class DyingSource(FakeSource):
    """A source whose link drops once (a data-change subscription goes silent, `check` is what notices)."""

    def __init__(self):
        super().__init__()
        self.connects = 0
        self.dead = False

    async def connect(self):
        self.connects += 1
        self.dead = False

    async def check(self):
        if self.dead:
            raise SourceUnavailable("server stopped answering")


def test_runner_notices_a_dropped_link_reconnects_and_resubscribes(tmp_path):
    """Brief 194 (found by the plant rig): a pulled cable never raised, so the collector sat on a dead subscription."""
    api = FakeApi(map_items=[{"address": "ns=2;s=Filler3.State", "machine_id": "m1", "role": "run_state", "params": {}}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.1, reconnect_max_s=0.05)
    src = DyingSource()
    stats: dict = {}

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop, stats_out=stats))
        for _ in range(100):
            if src.cb:
                break
            await asyncio.sleep(0.02)
        src.dead = True                                                      # the cable is pulled
        for _ in range(200):
            if src.connects >= 2 and len(src.subscribed) >= 2:
                break
            await asyncio.sleep(0.02)
        src.cb(Value("ns=2;s=Filler3.State", 3, T0))                         # data flows again on the new subscription
        await asyncio.sleep(0.3)
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))
    assert src.connects >= 2 and len(src.subscribed) >= 2 and src.closed >= 1
    assert "down" in {h["status"] for h in api.posted("/collector/health")}      # the page was told
    assert {i["value"] for b in api.posted("/collector/signals") for i in b["items"]} == {3}


def test_not_finite_readings_are_not_sent_and_do_not_stop_the_collector(tmp_path):
    """Brief 194 (found by the plant rig): a NaN reading made the JSON upload raise and killed the whole connection."""
    api = FakeApi(map_items=[{"address": "ns=2;s=Filler3.Good", "machine_id": "m1", "role": "speed", "params": {}}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.1, reconnect_max_s=0.05)
    src = FakeSource()
    stats: dict = {}

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop, stats_out=stats))
        for _ in range(100):
            if src.cb:
                break
            await asyncio.sleep(0.02)
        for v in (float("nan"), float("inf"), -5.0, 1e12, 7.0):
            src.cb(Value("ns=2;s=Filler3.Good", v, T0))
        await asyncio.sleep(0.4)
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))
    sent = [i["value"] for b in api.posted("/collector/signals") for i in b["items"]]
    assert sent == [-5.0, 1e12, 7.0] and stats["not_finite"] == 2 and stats["buffered"] == 0
    # a NaN already sitting in an old buffer is dropped at upload time, not sent
    from collector.mapping.buffer import SignalBuffer
    from collector.mapping.uplink import Uplink
    buf = SignalBuffer(tmp_path / "old.sqlite")
    buf.add([Value("a", float("nan"), T0), Value("a", 1.0, T0)])
    api2 = FakeApi()
    res = Uplink(client(api2), CID).flush(buf)
    assert res.sent == 1 and res.dropped == 1 and buf.count() == 0


def test_runner_follows_the_injected_clock_and_counts_this_runs_subscription(tmp_path, monkeypatch):
    """Brief 210: the map refresh follows the clock the caller hands in (the plant rig passes simulated time), and a restarted
    run does not report the previous run's subscription count as its own."""
    api = FakeApi(map_items=[{"address": "ns=2;s=Filler3.State", "machine_id": "m1", "role": "run_state", "params": {}}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.02, health_interval_s=0.05,
                           map_refresh_s=100.0, reconnect_max_s=0.05)
    import collector.mapping.runner as runner
    monkeypatch.setattr(runner, "CHECK_EVERY_S", 0.05)
    now = [0.0]

    def map_calls():
        return len([1 for m, p, _ in api.calls if m == "GET" and p.endswith("/collector/map")])
    stats: dict = {"subscribed": 7}                         # left over from an earlier run
    src = FakeSource()

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop, stats_out=stats,
                                                  clock=lambda: now[0]))
        for _ in range(100):
            if stats.get("subscribed") == 1:
                break
            await asyncio.sleep(0.02)
        assert stats["subscribed"] == 1                     # this run's own count, not the stale 7
        n = map_calls()
        await asyncio.sleep(0.5)                            # real time passes, the injected clock does not: no map refresh
        assert map_calls() == n
        now[0] += 101.0                                     # simulated time passes: the map is asked for again
        for _ in range(100):
            if map_calls() > n:
                break
            await asyncio.sleep(0.02)
        assert map_calls() > n
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))


class ListeningSource(FakeSource):
    """A source that only knows what it has heard: an MQTT node announces itself after the collector connected."""

    lists_by_listening = True

    def __init__(self):
        super().__init__()
        self.heard: list[Node] = []

    async def browse(self, path=None):
        return list(self.heard)


def test_a_signal_heard_after_the_first_listing_is_listed_too(tmp_path):
    """Brief 345: the list was taken once, so a node that announced itself late never appeared to be mapped."""
    api = FakeApi()
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="mqtt",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.05, reconnect_max_s=0.05)
    src = ListeningSource()

    async def until(n):
        for _ in range(200):
            if len(api.posted("/collector/browse")) >= n:
                return
            await asyncio.sleep(0.02)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop))
        await until(1)
        src.heard = [Node("spBv1.0/Line1/Filler/State", "Filler/State")]
        await until(2)
        await asyncio.sleep(0.3)                                      # several refreshes with nothing new
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))
    assert [len(b["items"]) for b in api.posted("/collector/browse")] == [0, 1]   # again only when it changed


class QuietBroker(ListeningSource):
    """Sends on change only, and nothing changes: the newest message of each tag was heard before anyone mapped it."""

    kind = "mqtt"
    _direct_read = False
    known = {"State": Value("State", 1, T0), "Good": Value("Good", 40, T0)}

    async def read(self, addresses):
        return [self.known.get(a) or Value(a, None, T0, good=False) for a in addresses]


def test_a_quiet_tag_added_to_the_map_sends_the_value_heard_before(tmp_path):
    """Brief 365: a tag approved while its value stands still showed nothing until it changed."""
    row = {"machine_id": "m1", "role": "run_state", "params": {}}
    api = FakeApi(map_items=[{**row, "address": "State"}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="mqtt",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.05, reconnect_max_s=0.05)

    def sent():
        return [(i["address"], i["value"], datetime.fromisoformat(i["ts"].replace("Z", "+00:00")))
                for b in api.posted("/collector/signals") for i in b["items"]]

    async def until(n):
        for _ in range(200):
            if len(sent()) >= n:
                return
            await asyncio.sleep(0.02)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=QuietBroker(), http=client(api), stop=stop))
        await until(1)
        assert sent() == [("State", 1, T0)]
        api.map_items = [*api.map_items, {**row, "role": "good_count", "address": "Good"},
                         {**row, "role": "speed", "address": "NeverHeard"}]
        await until(2)
        await asyncio.sleep(0.3)                                      # several refreshes: nothing is sent twice
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 15))
    assert sent() == [("State", 1, T0), ("Good", 40, T0)]


@pytest.mark.parametrize("answer", ["says", "raises", "late"])
def test_runner_sends_who_the_source_is_and_reads_on_whatever_it_answers(tmp_path, monkeypatch, answer):
    """Brief 377."""
    from collector.mapping import runner

    monkeypatch.setattr(runner, "IDENTIFY_TIMEOUT_S", 0.1)

    class Says(FakeSource):
        async def identify(self):
            if answer == "raises":
                raise ValueError("<html>rubbish</html>")
            if answer == "late":
                await asyncio.sleep(30)
            return {"product": "Sample PLC", "serial": "SAMPLE-1"}

    api = FakeApi(map_items=[{"address": "ns=2;s=Filler3.State", "machine_id": "m1", "role": "run_state", "params": {}}])
    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=0.05,
                           map_refresh_s=0.1, reconnect_max_s=0.05)
    src = Says()

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(run_connection(cfg, source=src, http=client(api), stop=stop, stats_out={}))
        for _ in range(200):
            if src.cb:
                break
            await asyncio.sleep(0.02)
        src.cb(Value("ns=2;s=Filler3.State", 3, T0))
        for _ in range(200):
            if api.posted("/collector/signals") and any("identity" in h for h in api.posted("/collector/health")):
                break
            await asyncio.sleep(0.02)
        stop.set()
        await task

    asyncio.run(asyncio.wait_for(scenario(), 20))
    assert api.posted("/collector/signals")[0]["items"][0]["value"] == 3
    said = [h["identity"] for h in api.posted("/collector/health") if "identity" in h]
    assert said[-1] == ({"product": "Sample PLC", "serial": "SAMPLE-1"} if answer == "says" else {})
