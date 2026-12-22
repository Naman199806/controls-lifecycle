"""E2E (brief 279): a pilot problem is seen by us before the plant calls.

One flow through the real API middleware stack (request id, metrics, error mapping), the real route and the real
synthetic checker (``ops/synthetic``), with no database and no network (the plant's tenant rows are synthetic):

1. the browser reports an error that carries a person's e-mail and a token: it is stored scrubbed, with its request id;
2. an API route crashes: a 5xx error report, with the same request id as the response header the user saw;
3. the plant's data goes stale: the synthetic checker fails the check, alerts the team (stub hook) and reports the run;
4. ``GET /admin/health`` shows the errors, the failing run and the plant as "bad", and none of the secrets.
"""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "synthetic"))
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

import checker  # noqa: E402
from alert_hook import StubEmailHook  # noqa: E402

from api.core import error_reports  # noqa: E402
from api.core.errors import ErrorMiddleware, install_error_handlers  # noqa: E402
from api.core.request_id import RequestIdMiddleware, tenant_id_var  # noqa: E402
from api.core.tenant_stats import TENANT_STATS  # noqa: E402
from api.core.telemetry import MetricsMiddleware  # noqa: E402
from api.routes import admin_health as routes  # noqa: E402
from v3_harness import TENANT_A, principal  # noqa: E402

LINE = "0198f2a4-7c3e-7b1a-8f00-000000001111"


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


ADMIN = principal(scopes=frozenset({"admin", "plant:read"}))
SECRETS = ("sam.ortiz@example.test", "hunter2", "abc123def456ghi789")


async def _tenant():
    tenant_id_var.set(TENANT_A)  # what the auth dependency does for a signed-in request


@pytest.fixture
def stack(monkeypatch):
    error_reports.reset_error_log()
    TENANT_STATS.clear()
    routes.reset_runs()
    stale = (NOW - timedelta(hours=2)).isoformat()
    rows = [{"tenant": {"id": TENANT_A, "name": "Synthetic Plant"}, "has_collector": True,
             "collector_last_seen": NOW - timedelta(hours=2),
             "connections": [{"status": "on", "last_seen": NOW - timedelta(hours=2)}]}]

    @contextmanager
    def session():
        yield object()

    monkeypatch.setattr(routes, "health_session", session)
    monkeypatch.setattr(routes, "tenant_rows", lambda s: rows)

    app = FastAPI(dependencies=[Depends(_tenant)])
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(RequestIdMiddleware)
    for route in routes.router.routes:
        for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
            if dep.name == "principal":
                app.dependency_overrides[dep.call] = lambda: ADMIN
    app.include_router(routes.router)

    @app.get("/me")
    def me():
        return {"user_id": "u1"}

    @app.get("/lines/{line_id}/live")
    def live(line_id: str):
        return {"machines": [{"last_seen": stale}]}  # the plant's data stopped two hours ago

    @app.get("/connections")
    def connections():
        return {"items": [{"status": "on", "last_seen": stale}]}

    @app.get("/alerts")
    def alerts():
        return {"items": []}

    @app.get("/plants")
    def plants():
        return {"items": []}

    @app.get("/lines/{line_id}/crash")
    def crash(line_id: str):
        raise RuntimeError("db password=hunter2 refused for sam.ortiz@example.test")

    return TestClient(app, raise_server_exceptions=False)


def test_a_pilot_problem_is_seen_before_the_plant_calls(stack, tmp_path):
    c = stack

    # 1. the browser reports an error full of secrets
    r = c.post("/telemetry/web", json={"errors": [{
        "name": "TypeError", "message": "x is undefined for sam.ortiz@example.test token=abc123def456ghi789",
        "path": f"/lines/{LINE}/trends?token=abc123def456ghi789", "request_id": "req-web-1"}],
        "timings": [{"path": f"/lines/{LINE}/trends", "ms": 4300}]})
    assert r.status_code == 202

    # 2. an API route crashes; the user sees a clean error with a request id, we get a report with the same id
    crash = c.get(f"/lines/{LINE}/crash", headers={"X-Request-ID": "req-api-1"})
    assert crash.status_code == 500 and crash.json()["error"]["request_id"] == "req-api-1"
    assert not any(s in crash.text for s in SECRETS)

    # 3. the checker finds the stale data, alerts, and reports the run to /admin/health
    def http(method, url, headers, body):
        if url.startswith("https://auth.test"):
            return 200, {"access_token": "tok-synthetic"}
        resp = c.request(method, url.replace("https://api.test", ""), headers=headers, json=body)
        return resp.status_code, (resp.json() if resp.content else None)

    cfg = checker.Config(api_url="https://api.test", auth_url="https://auth.test", anon_key="anon",
                         email="robot@example.test", password="pw", line_id=LINE, report_token="op-key",
                         state_path=str(tmp_path / "state.json"))
    hook = StubEmailHook(out=open(tmp_path / "out", "w"))
    results = checker.run_cycle(cfg, http, hook)
    failed = {r.name for r in results if not r.ok}
    assert {"Line live view: data is fresh", "Connections: data is fresh"} <= failed
    assert len(hook.sent) == 1 and "failing" in hook.sent[0][0]

    # 4. the admin page has all of it, worst first, and none of the secrets
    body = c.get("/admin/health").json()
    assert body["status"] == "bad"
    assert body["synthetic"][0]["ok"] is False and body["synthetic"][0]["alerted"] is True
    sources = {g["source"]: g for g in body["errors"]}
    assert sources["web"]["route"] == "/lines/:id/trends" and sources["web"]["request_ids"] == ["req-web-1"]
    assert sources["api"]["request_ids"] == ["req-api-1"] and sources["api"]["code"] == "INTERNAL"
    plant = body["tenants"][0]
    assert plant["status"] == "bad" and plant["error_reports"] >= 2
    assert plant["parts"]["collector"]["status"] == "bad" and plant["parts"]["connections"]["status"] == "bad"
    assert any(s["route"] == "/lines/:id/trends" and s["kind"] == "web" for s in plant["slowest"])
    blob = json.dumps(body)
    assert not any(s in blob for s in SECRETS), "a secret or an e-mail address reached the admin page"
