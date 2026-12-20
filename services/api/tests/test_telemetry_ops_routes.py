"""Brief 291: heartbeat intake, /admin/ops and the public status page. Synthetic tenants, no database."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from api.core import telemetry_ops as ops
from v3_harness import TENANT_A, TENANT_B, make_client, principal

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
ADMIN = principal(scopes=frozenset({"admin"}))
COLLECTOR = principal(scopes=frozenset({"ingest:write"}))
PLANT = principal(scopes=frozenset({"plant:read"}))
clock = {"now": NOW}


def hb(**kw):
    body = {"site": "Line 1", "version": "1.4.0", "buffer_depth": 10, "buffer_capacity": 1000,
            "last_tag_time": (clock["now"] - timedelta(seconds=3)).isoformat(), "clock_offset_s": 0.3}
    body.update(kw)
    return body


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("OPS_MONITOR_INTERVAL_S", "0")
    clock["now"] = NOW
    ops.reset_ops()

    @contextmanager
    def session():
        yield object()

    monkeypatch.setattr(ops, "ops_session", session)
    monkeypatch.setattr(ops, "tenant_names", lambda s: {TENANT_A: "Sample Plant A", TENANT_B: "Sample Plant B"})
    c, who = make_client(ops.router)
    c.app.dependency_overrides[ops.get_ops_now] = lambda: clock["now"]
    who.current = COLLECTOR
    yield c, who
    ops.reset_ops()


def as_admin(env):
    c, who = env
    who.current = ADMIN
    return c


def test_a_heartbeat_is_accepted_and_shows_on_the_ops_page(env):
    c, who = env
    assert c.post("/collector/heartbeat", json=hb()).status_code == 200
    who.current = ADMIN
    body = c.get("/admin/ops").json()
    (site,) = body["sites"]
    assert (site["tenant"], site["site"], site["status"], site["version"]) == ("Sample Plant A", "Line 1", "up", "1.4.0")
    assert site["data_age_s"] == 3 and site["buffer_fraction"] == 0.01
    assert body["status"] == "ok" and body["alerts"] == []


def test_a_heartbeat_needs_ingest_scope_and_unknown_fields_are_rejected(env):
    c, who = env
    who.current = PLANT
    assert c.post("/collector/heartbeat", json=hb()).status_code == 403
    who.current = COLLECTOR
    assert c.post("/collector/heartbeat", json=hb(secret="x")).status_code == 422
    assert c.post("/collector/heartbeat", json=hb(buffer_capacity=0)).status_code == 422
    assert c.post("/collector/heartbeat", json=hb(site="a<b>")).status_code == 422


def test_the_tenant_is_the_keys_tenant_not_the_bodys(env):
    c, who = env
    c.post("/collector/heartbeat", json=hb())
    who.current = principal(tenant=TENANT_B, scopes=frozenset({"ingest:write"}))
    c.post("/collector/heartbeat", json=hb(site="Line 9"))
    body = as_admin(env).get("/admin/ops").json()
    assert {(s["tenant"], s["site"]) for s in body["sites"]} == {("Sample Plant A", "Line 1"), ("Sample Plant B", "Line 9")}


def test_only_platform_admins_see_the_ops_page(env):
    c, who = env
    for p in (PLANT, COLLECTOR):
        who.current = p
        assert c.get("/admin/ops").status_code == 403


def test_a_site_going_quiet_pages_then_recovers(env):
    c, who = env
    c.post("/collector/heartbeat", json=hb())
    clock["now"] = NOW + timedelta(minutes=6)
    who.current = ADMIN
    body = c.get("/admin/ops").json()
    assert body["status"] == "bad" and body["sites"][0]["status"] == "down"
    assert [(a["kind"], a["severity"]) for a in body["alerts"]] == [("site_silent", "page")]
    assert ops.OPS.alerts.deliveries[-1]["state"] == "firing"
    who.current = COLLECTOR
    c.post("/collector/heartbeat", json=hb())
    who.current = ADMIN
    assert c.get("/admin/ops").json()["alerts"] == []
    assert [e["state"] for e in ops.OPS.alerts.deliveries] == ["firing", "resolved"]


def test_a_full_buffer_and_a_drifting_clock_raise_alerts(env):
    c, _ = env
    c.post("/collector/heartbeat", json=hb(buffer_depth=700, clock_offset_s=5.5))
    body = as_admin(env).get("/admin/ops").json()
    assert sorted(a["kind"] for a in body["alerts"]) == ["buffer_high", "clock_drift"]
    assert body["sites"][0]["status"] == "degraded" and body["status"] == "bad"


def test_clock_offset_falls_back_to_the_sent_at_difference(env):
    c, _ = env
    c.post("/collector/heartbeat", json=hb(clock_offset_s=None, sent_at=(NOW - timedelta(seconds=9)).isoformat()))
    (site,) = as_admin(env).get("/admin/ops").json()["sites"]
    assert site["clock_offset_s"] == 9.0 and site["alerts"] == ["clock_drift"]


def test_the_ops_page_shows_the_slo_and_errors_per_route(env):
    c, _ = env
    for i in range(100):
        ops.OPS.slo.record("/lines/{id}", 500 if i < 2 else 200, 0.02, NOW)
    body = as_admin(env).get("/admin/ops").json()
    assert body["slo"]["requests"] == 100 and body["slo"]["availability"] == 0.98
    assert body["slo"]["availability_budget_left"] < 0
    assert body["route_errors"][0] == {"route": "/lines/{id}", "requests": 100, "client_errors": 0, "server_errors": 2}
    assert body["sinks"] == ["log"]


def test_a_burning_budget_pages_from_the_ops_page(env):
    for i in range(200):
        ops.OPS.slo.record("/x", 500 if i < 60 else 200, 0.02, NOW)
    body = as_admin(env).get("/admin/ops").json()
    assert body["status"] == "bad" and body["alerts"][0]["kind"] == "slo_availability_burn"


def test_public_status_says_only_up_degraded_or_down(env):
    c, who = env
    c.post("/collector/heartbeat", json=hb())
    who.current = None                                        # no sign-in on the public route
    r = c.get(f"/public/status/{TENANT_A}")
    assert r.status_code == 200 and r.json() == {"status": "up", "checked_at": NOW.isoformat().replace("+00:00", "Z")}
    assert "max-age" in r.headers["cache-control"]
    clock["now"] = NOW + timedelta(minutes=6)
    assert c.get(f"/public/status/{TENANT_A}").json()["status"] == "down"


def test_public_status_degraded_and_never_leaks_names_or_numbers(env):
    c, _ = env
    c.post("/collector/heartbeat", json=hb(buffer_depth=900))
    r = c.get(f"/public/status/{TENANT_A}")
    assert set(r.json()) == {"status", "checked_at"} and r.json()["status"] == "degraded"
    text = r.text
    for secret in ("Line 1", "Sample Plant", "1.4.0", "buffer", "900"):
        assert secret not in text


def test_public_status_for_an_unknown_tenant_is_a_404_not_a_false_down(env):
    c, _ = env
    assert c.get(f"/public/status/{TENANT_B}").status_code == 404
    assert c.get("/public/status/not-a-uuid").status_code == 422


def test_the_monitor_thread_only_starts_when_enabled(env, monkeypatch):
    c, _ = env
    c.post("/collector/heartbeat", json=hb())
    assert ops.OPS._thread is None                            # OPS_MONITOR_INTERVAL_S=0
    monkeypatch.setenv("OPS_MONITOR_INTERVAL_S", "3600")
    c.post("/collector/heartbeat", json=hb())
    assert ops.OPS._thread is not None and ops.OPS._thread.daemon
    ops.OPS.stop()
