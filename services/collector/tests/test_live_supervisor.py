"""The service runs every connection set up on this PC (brief 334): start, stop, restart, and one never stops another."""
from __future__ import annotations

import asyncio
import json
import threading
import time

import httpx

from collector.live.settings import ConnectionStore
from collector.live.supervisor import Supervisor

A = "0192e0aa-0000-7000-8000-00000000000a"
B = "0192e0aa-0000-7000-8000-00000000000b"
PASSWORD = "sample pass " + "word 7"


class Reversing:
    def protect(self, data: bytes) -> bytes:
        return data[::-1]

    def unprotect(self, blob: bytes) -> bytes:
        return blob[::-1]


class Cloud:
    def __init__(self, *ids: str) -> None:
        self.ids = list(ids)
        self.down = False
        self.health: list[tuple[str, dict]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no internet", request=req)
        path = req.url.path
        if path == "/collector/connections":
            return httpx.Response(200, json={"items": [
                {"id": i, "kind": "opcua", "endpoint_label": "Sample line", "line_name": "Line 1", "status": "mapped"}
                for i in self.ids], "next_cursor": None})
        if path.endswith("/collector/health"):
            self.health.append((path.split("/")[2], json.loads(req.content)))
        return httpx.Response(200, json={})


class Runs:
    """Stands in for run_connection: runs until told to stop, or breaks."""

    def __init__(self) -> None:
        self.started: list[tuple[str, str]] = []        # (connection, endpoint)
        self.live: set[str] = set()
        self.broken: dict[str, Exception] = {}

    async def __call__(self, cfg, *, source, http, stop, stats_out=None, scrub=None):
        self.started.append((cfg.connection_id, cfg.source["endpoint"]))
        if cfg.connection_id in self.broken:
            raise self.broken[cfg.connection_id]
        self.live.add(cfg.connection_id)
        try:
            await stop.wait()
        finally:
            self.live.discard(cfg.connection_id)


def build(tmp_path, cloud, runs, **kw):
    store = ConnectionStore(tmp_path / "data", Reversing())
    kw.setdefault("list_every_s", 0)
    kw.setdefault("health_every_s", 0)
    sup = Supervisor(store, api_url="https://api.example.test", state_dir=tmp_path / "state",
                     http=lambda: httpx.Client(base_url="https://api.example.test",
                                               transport=httpx.MockTransport(cloud)), run=runs, **kw)
    return store, sup


def until(what, seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "not in time"
        time.sleep(0.01)


def setup(store, cid, endpoint="opc.tcp://plc.example.test:4840", **source):
    store.save(cid, "opcua", {"endpoint": endpoint, **source})


def test_it_waits_for_setup_then_for_the_password_then_starts(tmp_path):
    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs)
    try:
        sup.tick()
        assert cloud.health[-1][1]["status"] == "waiting" and cloud.health[-1][1]["waiting_for"] == "setup"
        setup(store, A, username="reader")
        sup.tick()
        assert cloud.health[-1][1]["waiting_for"] == "password" and not runs.started
        store.set_secret(A, PASSWORD)
        sup.tick()
        until(lambda: A in runs.live)
        assert PASSWORD not in json.dumps(cloud.health)
    finally:
        sup.close()
    assert not runs.live


def test_changed_settings_restart_and_a_connection_deleted_in_the_cloud_stops(tmp_path):
    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs)
    try:
        setup(store, A)
        sup.tick()
        until(lambda: A in runs.live)
        sup.tick()
        assert len(runs.started) == 1                       # nothing changed: nothing restarted
        setup(store, A, endpoint="opc.tcp://new.example.test:4840")
        sup.tick()
        until(lambda: runs.started[-1] == (A, "opc.tcp://new.example.test:4840") and A in runs.live)
        cloud.ids.clear()
        sup.tick()
        until(lambda: not runs.live)
    finally:
        sup.close()


def test_removing_it_on_the_plant_pc_stops_it(tmp_path):
    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs)
    try:
        setup(store, A)
        sup.tick()
        until(lambda: A in runs.live)
        store.remove(A)
        sup.tick()
        until(lambda: not runs.live)
    finally:
        sup.close()


def test_one_broken_connection_never_stops_the_others(tmp_path):
    cloud, runs = Cloud(A, B), Runs()
    runs.broken[A] = RuntimeError(f"bad login with password={PASSWORD}")
    now = [0.0]
    store, sup = build(tmp_path, cloud, runs, clock=lambda: now[0])
    try:
        setup(store, A, username="reader")
        store.set_secret(A, PASSWORD)
        setup(store, B)
        store_bad = tmp_path / "data" / "connections" / "0192e0aa-0000-7000-8000-00000000000c.toml"
        store_bad.write_text("this is not toml [", encoding="utf-8")
        sup.tick()
        until(lambda: B in runs.live and not sup.alive(A))
        sup.tick()
        down = [h for c, h in cloud.health if c == A and h["status"] == "down"]
        assert down and "bad login" in down[-1]["error"] and PASSWORD not in json.dumps(cloud.health)
        assert [c for c, _ in runs.started].count(A) == 1    # not restarted in a tight loop
        now[0] += 120.0
        del runs.broken[A]
        sup.tick()
        until(lambda: {A, B} <= runs.live)
        assert [c for c, _ in runs.started].count(B) == 1
    finally:
        sup.close()


def test_after_a_restart_with_no_internet_the_local_connections_still_run(tmp_path):
    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs)
    setup(store, A)
    sup.tick()
    until(lambda: A in runs.live)
    sup.close()
    cloud.down = True
    _, sup2 = build(tmp_path, cloud, runs)
    try:
        sup2.tick()
        until(lambda: A in runs.live)
    finally:
        sup2.close()


def test_a_connection_the_cloud_no_longer_has_stays_stopped_offline_after_a_restart(tmp_path):
    cloud, runs = Cloud(), Runs()
    store, sup = build(tmp_path, cloud, runs)
    setup(store, A)
    sup.tick()                                            # the cloud says it has no such connection
    sup.close()
    cloud.down = True
    _, sup2 = build(tmp_path, cloud, runs)
    sup2.tick()
    sup2.close()
    assert not runs.started


def test_a_config_pushed_from_the_fleet_page_restarts_and_applies(tmp_path):
    from collector.updates.remote_config import apply_config

    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs)
    seen = []

    async def run(cfg, **kw):
        seen.append((cfg.period_ms, cfg.signal_map_file))
        await kw["stop"].wait()

    sup.run_connection = run
    try:
        setup(store, A)
        sup.tick()
        until(lambda: len(seen) == 1)
        apply_config(tmp_path / "state", 2, {"read": {"period_ms": 500}, "signals": {A: []}})
        sup.tick()
        until(lambda: len(seen) == 2)
        assert seen[1][0] == 500 and seen[1][1] is not None
    finally:
        sup.close()


def test_run_stops_every_connection_when_the_service_stops(tmp_path):
    cloud, runs = Cloud(A), Runs()
    store, sup = build(tmp_path, cloud, runs, check_every_s=0.05)
    setup(store, A)
    stop = threading.Event()
    t = threading.Thread(target=sup.run, args=(stop,))
    t.start()
    until(lambda: A in runs.live)
    stop.set()
    t.join(5)
    assert not t.is_alive() and not runs.live


def test_the_map_is_kept_on_disk_so_a_restart_without_internet_still_subscribes(tmp_path):
    """run_connection itself: the second start cannot fetch the map and still subscribes the last one."""
    from collector.mapping.config import ConnectionConfig
    from collector.mapping.runner import run_connection
    from collector.sources.base import Source, Value, now

    class One(Source):
        kind = "sample"
        subscribed: list = []

        async def connect(self):
            pass

        async def close(self):
            pass

        async def check(self):
            pass

        async def browse(self, path=None):
            return []

        async def read(self, addresses):
            return [Value(a, 1, now()) for a in addresses]

        async def subscribe(self, addresses, callback, *, period_ms=1000):
            One.subscribed.append(list(addresses))

        async def unsubscribe(self):
            pass

    online = [True]

    def api(req):
        if not online[0]:
            raise httpx.ConnectError("no internet", request=req)
        if req.url.path.endswith("/collector/map"):
            return httpx.Response(200, json={"status": "on", "items": [
                {"address": "a1", "machine_id": "m", "role": "speed", "params": {}}]})
        return httpx.Response(200, json={})

    cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="", connection_id=A, kind="opcua",
                           source={}, state_dir=tmp_path, flush_interval_s=0.05, health_interval_s=1)

    async def once():
        stop = asyncio.Event()
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        task = asyncio.create_task(run_connection(cfg, source=One(), http=http, stop=stop))
        for _ in range(200):
            if One.subscribed:
                break
            await asyncio.sleep(0.01)
        stop.set()
        await task

    asyncio.run(once())
    online[0], One.subscribed = False, []
    asyncio.run(once())
    assert One.subscribed == [["a1"]]
