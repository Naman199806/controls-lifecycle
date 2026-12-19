"""Brief 279: /admin/health, synthetic run reporting and web telemetry. Synthetic tenants, no database."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from api.core import error_reports as er
from api.core.tenant_stats import TENANT_STATS
from api.routes import admin_health as routes
from v3_harness import TENANT_A, TENANT_B, make_client, principal

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
ADMIN = principal(scopes=frozenset({"admin"}))
PLANT = principal(scopes=frozenset({"plant:read", "plant:write"}))


def ago(**kw):
    return NOW - timedelta(**kw)


@pytest.fixture
def env(monkeypatch):
    er.reset_error_log()
    TENANT_STATS.clear()
    routes.reset_runs()
    rows = [
        {"tenant": {"id": TENANT_A, "name": "Synthetic Plant A"}, "has_collector": True, "collector_last_seen": ago(minutes=2),
         "connections": [{"status": "on", "last_seen": ago(minutes=1)}]},
        {"tenant": {"id": TENANT_B, "name": "Synthetic Plant B"}, "has_collector": True, "collector_last_seen": ago(hours=3),
         "connections": [{"status": "on", "last_seen": ago(hours=2)}]},
    ]

    @contextmanager
    def session():
        yield object()

    monkeypatch.setattr(routes, "health_session", session)
    monkeypatch.setattr(routes, "tenant_rows", lambda s: rows)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_health_now] = lambda: NOW
    who.current = ADMIN
    return c, who


def test_only_platform_admins(env):
    c, who = env
    who.current = PLANT
    assert c.get("/admin/health").status_code == 403
    assert c.post("/admin/health/synthetic", json={"checks": []}).status_code == 403


def test_tenants_worst_first_with_reasons(env):
    c, _ = env
    body = c.get("/admin/health").json()
    names = [t["name"] for t in body["tenants"]]
    assert names == ["Synthetic Plant B", "Synthetic Plant A"]
    b = body["tenants"][0]
    assert b["status"] == "bad" and b["parts"]["collector"]["status"] == "bad"
    assert "down" in b["parts"]["connections"]["line"] and b["connections"]["down"] == 1
    assert body["tenants"][1]["status"] == "ok"
    assert body["status"] == "bad"


def test_no_synthetic_run_is_a_warning_on_its_own(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(routes, "tenant_rows", lambda s: [])
    body = c.get("/admin/health").json()
    assert body["synthetic_stale"] is True and body["status"] == "warn"


def test_synthetic_run_roundtrip_scrubbed_and_stale_rule(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(routes, "tenant_rows", lambda s: [])
    r = c.post("/admin/health/synthetic", json={"checks": [
        {"name": "sign in", "ok": True, "detail": "ok", "ms": 120},
        {"name": "line page", "ok": False, "detail": "stale for sam@example.test password=hunter2", "ms": 900}]})
    assert r.status_code == 201 and r.json()["ok"] is False
    body = c.get("/admin/health").json()
    assert body["synthetic_stale"] is False and body["status"] == "bad"
    assert "hunter2" not in str(body) and "sam@example.test" not in str(body)
    c.app.dependency_overrides[routes.get_health_now] = lambda: NOW + timedelta(minutes=20)
    assert c.get("/admin/health").json()["synthetic_stale"] is True


def test_synthetic_run_needs_a_check_to_pass(env):
    c, _ = env
    assert c.post("/admin/health/synthetic", json={"checks": []}).json()["ok"] is False


def test_synthetic_runs_are_bounded(env):
    c, _ = env
    for _ in range(routes.MAX_SYNTHETIC_RUNS + 5):
        c.post("/admin/health/synthetic", json={"checks": [{"name": "a", "ok": True, "ms": 1}]})
    assert len(routes._runs) == routes.MAX_SYNTHETIC_RUNS
    assert len(c.get("/admin/health").json()["synthetic"]) == routes.SHOWN_RUNS


def test_web_errors_are_captured_scrubbed_and_shown(env):
    c, who = env
    who.current = PLANT
    r = c.post("/telemetry/web", json={"errors": [
        {"name": "TypeError", "message": "x is undefined for sam@example.test token=abc123def456",
         "path": "/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/hub?token=zzz", "request_id": "req-9",
         "stack": "ignored extra field", "cookie": "ignored"}]})
    assert r.status_code == 202 and r.json()["accepted"] == 1
    who.current = ADMIN
    g = c.get("/admin/health").json()["errors"]
    assert len(g) == 1 and g[0]["source"] == "web" and g[0]["route"] == "/lines/:id/hub" and g[0]["request_ids"] == ["req-9"]
    blob = str(c.get("/admin/health").json())
    assert "sam@example.test" not in blob and "abc123def456" not in blob and "zzz" not in blob
    assert next(t for t in c.get("/admin/health").json()["tenants"] if t["tenant_id"] == TENANT_A)["error_reports"] == 1


def test_web_telemetry_limits(env):
    c, who = env
    who.current = PLANT
    assert c.post("/telemetry/web", json={"errors": [{"name": "E", "message": "m", "path": "/"}] * 11}).status_code == 422
    assert c.post("/telemetry/web", json={"timings": [{"path": "/", "ms": -1}]}).status_code == 422


def test_slowest_pages_per_tenant(env):
    c, who = env
    who.current = PLANT
    c.post("/telemetry/web", json={"timings": [{"path": "/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/trends?x=1", "ms": 4200},
                                               {"path": "/lines", "ms": 300}]})
    who.current = ADMIN
    a = next(t for t in c.get("/admin/health").json()["tenants"] if t["tenant_id"] == TENANT_A)
    assert a["slowest"][0] == {"route": "/lines/:id/trends", "kind": "web", "p95_ms": 4200.0, "samples": 1, "slow": True}
    assert a["parts"]["pages"]["status"] == "warn"
    b = next(t for t in c.get("/admin/health").json()["tenants"] if t["tenant_id"] == TENANT_B)
    assert b["slowest"] == []
