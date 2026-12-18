"""Coverage for api.routes.sandbox (brief 267): the public sandbox and the files-only trial on a real Postgres.
401 without a token, 410 for an unknown token, 404 for an unknown step, 429 limits, 422 bad questions, and a
sandbox token from one session never opens another."""
from __future__ import annotations

import cov_pg
import pytest

from api.routes import sandbox as routes
from store import sandbox as store_sandbox


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_sandbox")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    c.app.dependency_overrides[routes.get_limiter] = lambda: routes.SandboxLimiter(1000, 1000)
    cov_pg.act(who, tenants[0])
    return c, who


def _new(c):
    r = c.post("/public/sandbox")
    assert r.status_code == 201, r.text
    return r.json()["token"], r.json()


def test_parse_qty_variants():
    assert routes.parse_qty("") == (None, False)
    assert routes.parse_qty("6") == (6, True)
    assert routes.parse_qty("6 ") == (6, False)
    assert routes.parse_qty("~20") == (20, False)
    assert routes.parse_qty("two") == (2, False)
    assert routes.parse_qty("lots") == (None, False)


def test_limiter_disabled_and_enforced():
    off = routes.SandboxLimiter(0, 0)
    assert off.take("create", "1.2.3.4") == (True, 0.0)
    on = routes.SandboxLimiter(1, 1)
    assert on.take("read", "1.2.3.4")[0] is True
    assert on.take("read", "1.2.3.4")[0] is False
    assert on.take("read", "5.6.7.8")[0] is True


def test_get_limiter_and_template_helpers_are_cached(monkeypatch):
    routes.get_limiter.cache_clear()
    assert routes.get_limiter() is routes.get_limiter()
    routes.get_limiter.cache_clear()
    t = routes.get_template()
    assert t.spares and t.work_orders and t.plc_lines
    body, line = t.plc_rung(t.scenario["fix"]["plc"]["rung"])
    assert body[0].startswith("RUNG") and line >= 1
    assert t.on_hand("no-such-part") == 0 and t.spare_rows("no-such-part") == []
    monkeypatch.setenv("SANDBOX_DATA_DIR", str(t.root))
    assert routes.data_dir() == t.root


def test_answer_for_keywords_and_fallback():
    t = routes.get_template()
    kw = t.scenario["ask"][0]["keywords"][0]
    assert routes.answer_for(t, f"What about {kw.upper()}?") == t.scenario["ask"][0]["answer"]
    assert "only knows about" in routes.answer_for(t, "zzz qqq")


def test_create_session_path_steps_and_cockpit(api):
    c, _ = api
    token, created = _new(c)
    h = {"X-Sandbox-Token": token}
    assert created["synthetic"] is True and created["steps"] == list(routes.STEPS) and created["asks_left"] == 20
    s = c.get("/public/sandbox/session", headers=h)
    assert s.status_code == 200 and s.json()["token"] is None and s.json()["visited"] == []
    path = c.get("/public/sandbox/path", headers=h).json()
    assert [p["step"] for p in path] == list(routes.STEPS)
    for step in routes.STEPS:
        r = c.get(f"/public/sandbox/path/{step}", headers=h)
        assert r.status_code == 200 and r.json()["step"] == step
    assert c.get("/public/sandbox/path/no-spare", headers=h).json()["spare"]["lifecycle"]
    cockpit = c.get("/public/sandbox/cockpit", headers=h)
    assert cockpit.status_code == 200 and cockpit.json()["counts"]["spare_rows"] > 0
    visited = c.get("/public/sandbox/session", headers=h).json()["visited"]
    assert {"fault", "fix", "no-spare", "cockpit"} <= set(visited)


def test_errors_without_or_with_a_wrong_token(api):
    c, _ = api
    assert c.get("/public/sandbox/session").status_code == 401
    assert c.get("/public/sandbox/path").status_code == 401
    assert c.get("/public/sandbox/cockpit").status_code == 401
    bad = {"X-Sandbox-Token": "not-a-real-token"}
    r = c.get("/public/sandbox/session", headers=bad)
    assert r.status_code == 410 and "expired" in r.json()["detail"]
    assert c.get("/public/sandbox/path/fault", headers=bad).status_code == 410
    assert c.post("/public/sandbox/ask", json={"question": "spare?"}, headers=bad).status_code == 410
    token, _ = _new(c)
    assert c.get("/public/sandbox/path/bogus", headers={"X-Sandbox-Token": token}).status_code == 404


def test_ask_validates_and_runs_out_of_questions(api):
    c, _ = api
    token, _ = _new(c)
    h = {"X-Sandbox-Token": token}
    assert c.post("/public/sandbox/ask", json={"question": ""}, headers=h).status_code == 422
    assert c.post("/public/sandbox/ask", json={"question": "x" * 301}, headers=h).status_code == 422
    first = c.post("/public/sandbox/ask", json={"question": "tell me about the F004 fault"}, headers=h)
    assert first.status_code == 200 and first.json()["canned"] is True and first.json()["asks_left"] == 19
    for _ in range(19):
        assert c.post("/public/sandbox/ask", json={"question": "hello"}, headers=h).status_code == 200
    spent = c.post("/public/sandbox/ask", json={"question": "hello"}, headers=h)
    assert spent.status_code == 429 and "questions" in spent.json()["detail"]
    # another sandbox still has its own budget
    other, _ = _new(c)
    assert c.post("/public/sandbox/ask", json={"question": "hi"}, headers={"X-Sandbox-Token": other}).status_code == 200


def test_rate_limits_answer_429_with_retry_after(api):
    c, _ = api
    tight = routes.SandboxLimiter(1, 1)
    c.app.dependency_overrides[routes.get_limiter] = lambda: tight
    first = c.post("/public/sandbox")
    assert first.status_code == 201
    limited = c.post("/public/sandbox")
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) >= 1
    token = first.json()["token"]
    h = {"X-Sandbox-Token": token}
    assert c.get("/public/sandbox/session", headers=h).status_code == 200
    assert c.get("/public/sandbox/session", headers=h).status_code == 429


def test_demo_busy_is_503(api, monkeypatch):
    c, _ = api
    monkeypatch.setattr(store_sandbox, "MAX_ACTIVE", 0)
    r = c.post("/public/sandbox")
    assert r.status_code == 503 and r.headers["Retry-After"] == "300"


def test_files_only_statement_is_public(api):
    c, _ = api
    r = c.get("/public/sandbox/files-only")
    assert r.status_code == 200 and r.json()["collector_enabled"] is False and r.json()["network_access"] is False


def test_trial_files_only_needs_a_workspace_and_is_per_tenant(api, tenants):
    c, who = api
    cov_pg.act(who, tenants[0])
    assert c.get("/trial/files-only").status_code == 404
    started = c.post("/trial/files-only")
    assert started.status_code == 201 and started.json()["started_at"]
    again = c.post("/trial/files-only")
    assert again.status_code == 201 and again.json()["started_at"] == started.json()["started_at"]
    got = c.get("/trial/files-only")
    assert got.status_code == 200 and got.json()["collector_enabled"] is False
    # another tenant's workspace is not a trial
    cov_pg.act(who, tenants[1])
    assert c.get("/trial/files-only").status_code == 404
    # missing scope is refused
    cov_pg.act(who, tenants[1], scopes=frozenset({"plant:read"}))
    assert c.post("/trial/files-only").status_code == 403
    cov_pg.act(who, tenants[1], scopes=frozenset())
    assert c.get("/trial/files-only").status_code == 403
