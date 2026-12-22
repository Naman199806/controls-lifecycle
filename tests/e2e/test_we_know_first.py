"""E2E (brief 291): we know before the plant does.

One flow through the real API stack (request id, metrics middleware, error mapping, the real ops routes) and the real
collector ``Heartbeat``, with the plant simulated by plantsim and no database or network:

1. plantsim runs: the collector heartbeats every minute with the newest tag time; ``/admin/ops`` shows the site up, its
   data fresh, and the plant's public status page says "up";
2. the API starts failing: a burst of 5xx through the real middleware burns the error budget and pages;
3. plantsim STOPS: no tags, no heartbeats. After 5 minutes the silent-site alert fires once (one notification, not one per
   evaluation), the ops page shows the site down, and the public status page says "down" and nothing more;
4. plantsim starts again: the next heartbeat clears the alert (one "resolved" notification) and the status is no longer "down" (it stays "degraded" while the error burst is still in the 6-hour window).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))   # the pure simulator; the CI e2e job does not install plantsim

from plantsim import LineSpec, simulate  # noqa: E402

from api.core import telemetry_ops as ops  # noqa: E402
from api.core.errors import ErrorMiddleware, install_error_handlers  # noqa: E402
from api.core.request_id import RequestIdMiddleware  # noqa: E402
from api.core.telemetry import install_telemetry  # noqa: E402
from collector.heartbeat import Heartbeat, Snapshot, TagClock  # noqa: E402
from v3_harness import TENANT_A, principal  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global START
    START = datetime.now(timezone.utc).replace(microsecond=0)


ADMIN = principal(scopes=frozenset({"admin"}))
COLLECTOR = principal(scopes=frozenset({"ingest:write"}))


class Sim:
    """The one clock of the test: the API's `now` and the collector PC's wall clock move together."""

    def __init__(self) -> None:
        self.now = START

    def advance(self, **kw) -> None:
        self.now += timedelta(**kw)


class Recorder:
    name = "recorder"

    def __init__(self) -> None:
        self.events: list[dict] = []

    def send(self, event: dict) -> None:
        self.events.append(event)


@pytest.fixture
def stack(monkeypatch):
    monkeypatch.setenv("OPS_MONITOR_INTERVAL_S", "0")
    ops.reset_ops()
    rec = Recorder()
    ops.OPS.alerts.sinks = [rec]
    sim = Sim()
    who = {"p": COLLECTOR}

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)
    install_telemetry(app, include_metrics_route=False)       # the metrics middleware feeds the SLO tracker, as in production
    for route in ops.router.routes:
        for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
            if dep.name == "principal":
                app.dependency_overrides[dep.call] = lambda: who["p"]
    ops.OPS.clock = lambda: sim.now                          # request counts, heartbeats and alert rules share the simulated clock

    @app.get("/lines/{line_id}/live")
    def live(line_id: str):
        return {"ok": True}

    @app.get("/lines/{line_id}/broken")
    def broken(line_id: str):
        raise RuntimeError("database refused the connection")

    yield TestClient(app, raise_server_exceptions=False), sim, who, rec
    ops.reset_ops()


def test_a_stopped_plant_is_seen_before_the_plant_calls(stack):
    c, sim, who, rec = stack
    plant = simulate(LineSpec(start=START, hours=1.0))
    tags = [e.ts for e in plant.events]
    clock = TagClock()
    hb = Heartbeat(c, site="Plant 1 / Line 3", snapshot=lambda: Snapshot(25, 2_000_000, None), tag_clock=clock,
                   wall=lambda: sim.now.timestamp())

    def run_plantsim(minutes: int) -> None:
        """Each simulated minute: the line produces tags, the collector heartbeats."""
        for _ in range(minutes):
            sim.advance(minutes=1)
            seen = [t for t in tags if t <= sim.now]
            if seen:
                clock.note(max(seen))
            assert hb.send() is True

    def ops_page():
        who["p"] = ADMIN
        body = c.get("/admin/ops").json()
        who["p"] = COLLECTOR
        return body

    # 1. plantsim runs
    run_plantsim(10)
    body = ops_page()
    (site,) = body["sites"]
    assert site["site"] == "Plant 1 / Line 3" and site["status"] == "up" and site["data_age_s"] <= 4 * 60
    assert body["alerts"] == [] and body["status"] == "ok"
    pub = c.get(f"/public/status/{TENANT_A}")
    assert pub.status_code == 200 and pub.json()["status"] == "up"

    # 2. the API starts failing: 5xx through the real middleware burn the budget
    for _ in range(40):
        c.get("/lines/l1/live")
    for _ in range(30):
        assert c.get("/lines/l1/broken").status_code == 500
    body = ops_page()
    assert [a["kind"] for a in body["alerts"]] == ["slo_availability_burn"] and body["alerts"][0]["severity"] == "page"
    assert body["route_errors"][0]["route"] == "/lines/{line_id}/broken" and body["route_errors"][0]["server_errors"] == 30
    assert body["slo"]["availability_budget_left"] < 0
    assert [e["state"] for e in rec.events] == ["firing"]

    # 3. plantsim STOPS: no tags, no heartbeats. Four minutes is still quiet, five pages once.
    sim.advance(minutes=4)
    assert [a["kind"] for a in ops_page()["alerts"] if a["kind"] == "site_silent"] == []
    sim.advance(minutes=1, seconds=5)
    for _ in range(3):                                          # the monitor and the page both evaluate: still one notification
        body = ops_page()
    silent = [a for a in body["alerts"] if a["kind"] == "site_silent"]
    assert len(silent) == 1 and silent[0]["severity"] == "page" and silent[0]["site"] == "Plant 1 / Line 3"
    assert body["sites"][0]["status"] == "down" and body["status"] == "bad"
    assert [e["kind"] for e in rec.events if e["state"] == "firing"].count("site_silent") == 1
    pub = c.get(f"/public/status/{TENANT_A}")
    assert pub.json()["status"] == "down" and set(pub.json()) == {"status", "checked_at"}
    assert "Line 3" not in pub.text

    # 4. plantsim starts again: the next heartbeat clears it
    assert hb.send() is True
    body = ops_page()
    assert [a for a in body["alerts"] if a["kind"] == "site_silent"] == []
    assert any(e["state"] == "resolved" and e["kind"] == "site_silent" for e in rec.events)
    # the collector is back, but the API-error burst is still inside the 6 h window: "degraded" is the honest word, not "up"
    assert [a["kind"] for a in body["alerts"]] == ["slo_availability_burn"] and body["alerts"][0]["severity"] == "warn"
    assert c.get(f"/public/status/{TENANT_A}").json()["status"] == "degraded"
