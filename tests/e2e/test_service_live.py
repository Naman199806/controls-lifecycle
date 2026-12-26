"""E2E (brief 334): the installed service's code reads a connection made on the web. SIMULATED line, sample data.

``collector.service.run_service`` (what the Windows service runs) is started on a fresh configuration with no folder and
no connection. The web makes a connection; the plant PC says it is waiting; its address is typed with
``collector connection set``; a person confirms the map; plantsim's values reach the line's KPIs. Then the PLC is
stopped, the PC is restarted with the internet down, and the map is changed: nothing already read is lost.

The API runs on the in-memory store stand-ins; the cloud is reached through an httpx transport that can be cut.
"""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))        # CI does not install it

from plantsim.servers.opcua import OpcuaPlc  # noqa: E402

KEY = "e2e-service-key"


class Reversing:
    """Stands in for Windows DPAPI."""

    def protect(self, data: bytes) -> bytes:
        return data[::-1]

    def unprotect(self, blob: bytes) -> bytes:
        return blob[::-1]


class Cloud(httpx.BaseTransport):
    """The internet between the plant PC and the API."""

    def __init__(self, client) -> None:
        self.client, self.up, self.lock = client, True, threading.Lock()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if not self.up:
            raise httpx.ConnectError("no internet", request=request)
        with self.lock:
            r = self.client.request(request.method, request.url.raw_path.decode(), content=request.read(),
                                    headers=dict(request.headers))
        return httpx.Response(r.status_code, content=r.content,
                              headers={"content-type": r.headers.get("content-type", "application/json")})


class Plc:
    """plantsim's OPC UA server on its own event loop."""

    def __init__(self) -> None:
        self.plc = OpcuaPlc()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def do(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(30)

    def put(self, name, value) -> None:
        self.do(self.plc.put(name, value, datetime.now(timezone.utc)))

    def close(self) -> None:
        self.do(self.plc.stop())
        self.loop.call_soon_threadsafe(self.loop.stop)


def until(what, seconds: float = 30.0, why: str = "") -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, f"not in time: {why}"
        time.sleep(0.1)


@pytest.fixture
def web(monkeypatch):
    import store
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import connections, kpis, machines, plants
    from connections_fake import install_fake_connections
    from kpis_fake import FakeRiskScores
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    conns, _, _ = install_fake_connections(monkeypatch, db)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    engineer, _ = make_client(plants.router, machines.router, connections.router, kpis.router)
    pid = engineer.post("/plants", json={"name": "Sample plant"}).json()["id"]
    lid = engineer.post(f"/plants/{pid}/lines", json={"name": "Sample line 1"}).json()["id"]
    mid = engineer.post(f"/lines/{lid}/machines", json={"name": "Filler3"}).json()["id"]

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write", "jobs:read"}),
                               name="plant PC", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(connections.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    cloud = Cloud(TestClient(app, base_url="https://api.example.test", raise_server_exceptions=False))
    return engineer, cloud, conns, lid, mid


def test_the_installed_service_reads_what_the_web_set_up(web, tmp_path, monkeypatch):
    from collector import service

    engineer, cloud, conns, lid, mid = web
    monkeypatch.setattr(service, "_transport", lambda: cloud)
    monkeypatch.delenv("COLLECTOR_API_KEY", raising=False)   # another module's key must not replace the stored one
    monkeypatch.setitem(service.LIVE_TIMING, "list_every_s", 0.3)
    monkeypatch.setitem(service.LIVE_TIMING, "check_every_s", 0.1)
    monkeypatch.setitem(service.LIVE_TIMING, "health_every_s", 0.5)
    paths = service.InstallPaths(tmp_path / "program", tmp_path / "data")
    protector = Reversing()
    service.first_run(paths, protector, api_url="https://api.example.test", api_key=KEY, folders=[])

    class Pc:
        """One boot of the plant PC."""

        def __init__(self) -> None:
            self.stop = threading.Event()
            self.thread = threading.Thread(target=service.run_service,
                                           args=(paths.config_file, paths.key_file, protector, self.stop))
            self.thread.start()

        def off(self) -> None:
            self.stop.set()
            self.thread.join(40)
            assert not self.thread.is_alive(), "the service did not stop"

    plc = Plc()
    plc.put("State", 1)
    plc.do(plc.plc.start())
    pc = Pc()
    try:
        # 1. Made on the web: the plant PC says what it is waiting for
        cid = engineer.post("/connections", json={"line_id": lid, "kind": "opcua",
                                                  "endpoint_label": "Line 1 PLC"}).json()["id"]
        until(lambda: engineer.get(f"/connections/{cid}").json()["health"].get("collector") == "waiting", why="waiting")
        assert engineer.get(f"/connections/{cid}/health").json()["warnings"][0] == \
            "waiting for its password on the plant PC"

        # 2. Its address is typed on the plant PC; the running service picks it up and tests it
        args = service._parser().parse_args([
            "connection", "set", cid, "--set", f"endpoint={plc.plc.endpoint}", "--set", "flush_interval_s=0.2",
            "--set", "health_interval_s=0.3", "--set", "map_refresh_s=0.3", "--set", "period_ms=100",
            "--set", "reconnect_max_s=1"])
        said: list[str] = []
        from collector.live.cli import connection_command
        from collector.live.settings import ConnectionStore

        code = connection_command(
            args, ConnectionStore(paths.data_dir, protector), emit=said.append, ask_secret=lambda _p: "",
            http=lambda: httpx.Client(base_url="https://api.example.test", transport=cloud,
                                      headers={"X-API-Key": KEY}))
        assert code == 0, said
        until(lambda: engineer.get(f"/connections/{cid}").json()["status"] == "tested", why="tested")

        # 3. A person confirms the map and turns it on
        found = {x["name"]: x for x in engineer.get(f"/connections/{cid}/browse").json()["suggestions"]}
        params = {"good_count": {"ideal_cycle_seconds": 0.05}, "run_state": {"running": [1], "stopped": [0]}}
        items = [{"address": found[n]["address"], "machine_id": mid, "role": found[n]["role"],
                  "params": params[found[n]["role"]]} for n in ("Filler3/State", "Filler3/GoodCount")]
        assert engineer.put(f"/connections/{cid}/map", json={"items": items}).status_code == 200
        assert engineer.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
        good = found["Filler3/GoodCount"]["address"]

        def stored(address: str) -> set[int]:
            return {int(float(v)) for (a, _), v in conns.signals.get(__import__("uuid").UUID(cid), {}).items()
                    if a == address}

        count = 0

        def make(n: int) -> list[int]:
            nonlocal count
            made = []
            for _ in range(n):
                count += 1
                plc.put("GoodCount", count)
                made.append(count)
                time.sleep(0.4)
            return made

        # What the PLC counted before the collector subscribed is not the collector's to report: wait until it reads.
        until(lambda: stored(good), why="reading has started")
        first = make(5)
        until(lambda: set(first) <= stored(good), why="first values")

        # 4. The PLC stops: said so; it starts again: read again
        plc.do(plc.plc.stop())
        until(lambda: engineer.get(f"/connections/{cid}").json()["health"].get("collector") == "down", why="down")
        plc.do(plc.plc.start())
        until(lambda: engineer.get(f"/connections/{cid}").json()["health"].get("collector") in ("up", "quiet"),
              why="up again")
        after = make(3)
        until(lambda: set(after) <= stored(good), why="after the PLC restart")

        # 5. The internet goes, values are read, the PC restarts while it is still gone
        cloud.up = False
        offline = make(6)
        time.sleep(1.0)
        pc.off()
        assert not set(offline) & stored(good)
        pc = Pc()                                          # no cloud: the list and the map come from disk
        restarted = make(5)
        time.sleep(1.5)
        cloud.up = True
        until(lambda: set(offline + restarted) <= stored(good), 60, why="backfill")
        assert set(first + after + offline + restarted) <= stored(good)

        # 6. The map changes on the web: the service follows without a restart
        reject = found.get("Filler3/RejectCount") or {"address": plc.plc.node_id("RejectCount")}
        items.append({"address": reject["address"], "machine_id": mid, "role": "reject_count", "params": {}})
        assert engineer.put(f"/connections/{cid}/map", json={"items": items}).status_code == 200
        plc.put("RejectCount", 7)
        until(lambda: 7 in stored(reject["address"]), why="the new signal")

        # 7. The line's page
        end = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        k = engineer.get(f"/lines/{lid}/kpis", params={"days": 1, "end": end}).json()
        (m,) = [x for x in k["by_machine"] if x["key"] == mid]
        # Every reading is stored (above). The parts counted across a stretch nobody could read (the PLC restart, the PC
        # restart) are not put in any period, and each such stretch is shown with the numbers (brief 336).
        gaps = k["gaps"]
        assert len(gaps) <= 2, gaps
        assert count - 1 - len(gaps) <= m["inputs"]["good_count"] <= count, gaps
        assert plc.plc.write_attempts == []
    finally:
        pc.off()
        plc.close()
