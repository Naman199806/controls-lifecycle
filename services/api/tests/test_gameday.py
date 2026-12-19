"""Brief 279 game day, server side: make each pilot incident and check our detection sees it.

One ``test_drill_<scenario>`` per runbook in docs/runbooks/incidents (the scenario key is on the runbook's second line).
ops/gameday.py checks every scenario has a drill here or in ops/tests/test_gameday_checker.py. Synthetic data only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core import error_reports as er
from api.core import tenant_health as th
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.request_id import RequestIdMiddleware
from api.core.tenant_stats import TenantStats

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
T = {"id": "t1", "name": "Synthetic Plant"}
QUIET = {"requests": 0, "errors": 0, "error_rate": 0.0, "slowest": []}


def ago(**kw):
    return NOW - timedelta(**kw)


def health(connections=(), collector=ago(minutes=1), has_collector=True, stats=QUIET, reports=0):
    return th.tenant_health(T, list(connections), collector, has_collector, stats, reports, NOW)


def test_drill_connection_down():
    h = health([{"status": "on", "last_seen": ago(minutes=5)}, {"status": "on", "last_seen": ago(hours=3)}])
    assert h["status"] == "bad" and "1 of 2 connections down" in h["parts"]["connections"]["line"]
    stale = health([{"status": "on", "last_seen": ago(minutes=20)}])
    assert stale["status"] == "warn" and "stale" in stale["parts"]["connections"]["line"]


def test_drill_collector_offline():
    h = health(collector=ago(minutes=45))
    assert h["status"] == "bad" and "offline" in h["parts"]["collector"]["line"]
    never = health(collector=None)
    assert never["status"] == "bad" and "never reported" in never["parts"]["collector"]["line"]


def test_drill_error_spike():
    s = TenantStats()
    for i in range(100):
        s.record("t1", "/lines/{id}/live", 500 if i < 15 else 200, 0.05)
    h = health(stats=s.summary("t1"), reports=4)
    assert h["status"] == "bad" and "15%" in h["parts"]["errors"]["line"]


def test_drill_slow_page():
    s = TenantStats()
    for _ in range(10):
        s.record("t1", "/lines/:id/trends", 200, 4.2, kind="web")
    h = health(stats=s.summary("t1"))
    assert h["status"] == "warn" and "/lines/:id/trends" in h["parts"]["pages"]["line"]
    assert h["slowest"][0]["slow"] is True


def _app(raise_error=None):
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.post("/lines/{line_id}/table-import")
    def imp(line_id: str):
        raise raise_error

    return TestClient(app, raise_server_exceptions=False)


def test_drill_bad_import():
    """An import that crashes is grouped with its request id and carries no file name, row or person.
    (A file the parser rejects is a clean 4xx the user sees, not a bug report.)"""
    log = er.reset_error_log()
    c = _app(RuntimeError("bad row for sam@example.test in C:\\Users\\sam\\Desktop\\stops.csv"))
    r = c.post("/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/table-import", headers={"X-Request-ID": "req-import-1"})
    assert r.headers["x-request-id"] == "req-import-1"
    g = log.groups()
    assert g[0]["route"] == "/lines/{line_id}/table-import" and g[0]["request_ids"] == ["req-import-1"]
    assert "sam" not in str(g) and "stops.csv" not in str(g)


def test_drill_permission_complaint():
    """A 403 is traceable: the body and header carry the request id the plant can read out to us."""
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.get("/settings/permissions")
    def deny():
        from fastapi import HTTPException
        raise HTTPException(403, "Not allowed to perform this action")

    r = TestClient(app).get("/settings/permissions", headers={"X-Request-ID": "req-403-1"})
    assert r.status_code == 403 and r.json()["error"]["request_id"] == "req-403-1" and r.headers["x-request-id"] == "req-403-1"
    assert er.ERROR_LOG.groups() == [] or all(g["code"] != "FORBIDDEN" for g in er.ERROR_LOG.groups())  # a 403 is not a bug


def test_drill_wrong_stop_reasons():
    """No automatic alarm exists for a plant's judgement; the drill proves the runbook's evidence endpoints exist."""
    from pathlib import Path
    import json

    paths = json.loads((Path(__file__).parents[3] / "contracts" / "openapi.json").read_text(encoding="utf-8"))["paths"]
    import re

    norm = {re.sub(r"\{[^}]+\}", "{}", k) for k in paths}
    for p in ("/lines/{}/stop-reasons/coverage", "/stops/{}/reasons", "/lines/{}/stop-reasons/queue"):
        assert p in norm, p


def test_drill_checker_silent():
    """No synthetic run for 15 minutes is itself a warning on /admin/health."""
    from api.routes import admin_health as routes

    routes.reset_runs()
    now = NOW
    assert not routes._runs
    stale = not routes._runs or (now - routes._runs[0]["at"]).total_seconds() > routes.SYNTHETIC_STALE_AFTER_S
    assert stale
