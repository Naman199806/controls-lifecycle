"""Brief 279: the per-tenant health rules are fixed thresholds over counts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api.core import tenant_health as th
from api.core.tenant_stats import TenantStats

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
QUIET = {"requests": 0, "errors": 0, "error_rate": 0.0, "slowest": []}


def test_connection_states():
    f = lambda s, m: th.connection_state(s, None if m is None else NOW - timedelta(minutes=m), NOW)
    assert f("on", 1) == "fresh" and f("on", 20) == "stale" and f("on", 90) == "down"
    assert f("on", None) == "down" and f("off", 1) == "idle" and f("draft", None) == "idle"


def test_status_is_the_worst_part():
    t = {"id": "t1", "name": "Synthetic Plant"}
    ok = th.tenant_health(t, [{"status": "on", "last_seen": NOW}], NOW, True, QUIET, 0, NOW)
    assert ok["status"] == "ok"
    stale = th.tenant_health(t, [{"status": "on", "last_seen": NOW - timedelta(minutes=20)}], NOW, True, QUIET, 0, NOW)
    assert stale["status"] == "warn"
    off = th.tenant_health(t, [{"status": "on", "last_seen": NOW}], NOW - timedelta(hours=1), True, QUIET, 0, NOW)
    assert off["status"] == "bad" and "offline" in off["parts"]["collector"]["line"]


def test_nothing_connected_is_not_a_failure():
    h = th.tenant_health({"id": "t", "name": "n"}, [], None, False, QUIET, 0, NOW)
    assert h["status"] == "ok" and h["parts"]["connections"]["status"] == "unknown"


def test_error_rate_needs_enough_requests():
    few = {"requests": 5, "errors": 5, "error_rate": 1.0, "slowest": []}
    assert th.errors_part(few, 0).status == "ok"
    many = {"requests": 100, "errors": 15, "error_rate": 0.15, "slowest": []}
    assert th.errors_part(many, 0).status == "bad"
    assert th.errors_part({"requests": 100, "errors": 3, "error_rate": 0.03, "slowest": []}, 0).status == "warn"


def test_stats_error_rate_and_slowest():
    s = TenantStats()
    for _ in range(18):
        s.record("t", "/lines", 200, 0.1)
    s.record("t", "/lines", 500, 0.1)
    s.record("t", "/lines", 500, 0.1)
    s.record("t", "/trends", 200, 2.0)
    s.record(None, "/health", 200, 0.1)  # no tenant: not recorded
    out = s.summary("t")
    assert out["requests"] == 21 and out["errors"] == 2 and out["slowest"][0]["route"] == "/trends"
    assert out["slowest"][0]["slow"] is True
    assert s.tenants() == ["t"]


def test_stats_are_bounded():
    s = TenantStats()
    for i in range(600):
        s.record(f"t{i}", "/r", 200, 0.1)
    assert len(s.tenants()) == 500
    for i in range(200):
        s.record("t0", f"/r{i}", 200, 0.1)
    assert len(s._tenants["t0"]) <= 100


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def one(self):
        return self._rows[0]


class _Conn:
    """Answers the three reads load_rows makes, in order of the SQL text."""

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "from tenant" in sql:
            return _Result([{"id": "t1", "name": "Synthetic Plant"}])
        if "from connection" in sql:
            return _Result([{"status": "on", "last_seen": NOW}])
        return _Result([{"n": 1, "seen": NOW}])


def test_load_rows_reads_only(monkeypatch):
    held = {"tenant_id": "t1", "raw_days": 30, "oldest": NOW, "default_rows": 0}
    monkeypatch.setattr(th, "retention_health", lambda s: [held])
    class S:
        conn = _Conn()

    rows = th.load_rows(S())
    assert rows == [{"tenant": {"id": "t1", "name": "Synthetic Plant"}, "connections": [{"status": "on", "last_seen": NOW}],
                     "collector_last_seen": NOW, "has_collector": True, "retention": held}]
