"""Coverage for api.routes.rollup (brief 267): line_facts over faked store reads (real rules), SqlSource, operations."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
import store
import store.data_quality as dq_store
import store.loss_tree as lt_store
import store.rollup as st
import store.weekly_review as sw
from rules import data_quality as dq
from rules import weekly_review as wr

from api.core.auth import DEV_USER_ID, Principal
from api.core.permissions import get_permission_resolver
from api.routes import rollup as ru
from api.routes import stop_reasons as stop_routes
from api import stop_reasons_rules as sr
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B

NOW = datetime(2027, 1, 13, 12, tzinfo=timezone.utc)
P1, P2 = str(uuid.uuid4()), str(uuid.uuid4())
LINE_ID = uuid.uuid4()
WEEK = wr.snapshot_week(NOW, "UTC")
NODES = [{"id": "n1", "parent_id": None, "name": "Jam", "big_loss": "breakdowns", "active": True, "retired_into": None}]


def _line(plant=None):
    return N(id=LINE_ID, name="Line 3", plant_id=uuid.UUID(plant or P1), tz="UTC", sample=False)


def _run(i, good=900):
    s = WEEK.start + timedelta(days=i, hours=6)
    return N(line_id=LINE_ID, machine_id=None, shift="A", started_at=s, ended_at=s + timedelta(hours=8), good=good, scrap=10,
             ideal_cycle_seconds=20.0, source_file="c.csv", source_row=i + 2)


def _event(start_h, mins, **kw):
    s = WEEK.start + timedelta(hours=start_h)
    d = dict(line_id=LINE_ID, machine_id=uuid.uuid4(), started_at=s, ended_at=s + timedelta(minutes=mins), planned=False,
             reason_code="n1", reason_text="Jam", source_file="s.csv", source_row=2)
    d.update(kw)
    return N(**d)


@pytest.fixture
def facts_env(monkeypatch):
    install_session(monkeypatch)
    inputs = {"runs": [_run(0), _run(1)],
              "events": [_event(7, 30), _event(10, 20, reason_code=None, reason_text=None), _event(20, 15, planned=True),
                         _event(30, 10, ended_at=None), _event(-40, 10)]}
    inputs["events"][3].ended_at = None
    real_stops = wr.stops_from
    # stored stops always end; the open one only exercises the route's own defensive skip
    monkeypatch.setattr(wr, "stops_from", lambda ev: real_stops([e for e in ev if e.ended_at is not None]))
    monkeypatch.setattr(sw, "read_inputs", lambda *a, **k: inputs)
    monkeypatch.setattr(wr, "from_store", lambda inp, week, generated_at=None: {
        "trust": {"reasons": ["gap on Tuesday"]}, "unplanned_minutes": 50, "fixes": {"week_minutes": 12},
        "projects": {"at_risk": [1]}})
    monkeypatch.setattr(dq_store, "line_inputs", lambda *a, **k: N(connection_ids=["c1"]))
    monkeypatch.setattr(dq, "assess_inputs", lambda *a, **k: N(kpis={"oee": N(status="check"), "quality": N(status="ok")}))
    monkeypatch.setattr(st, "machine_models", lambda s, lid: {})
    monkeypatch.setattr(st, "ticket_counts", lambda s, lid, today: (4, 1))

    class Src:
        def stops(self, *a, **k):
            return [N(stop=N(id="s1"), reasons=["r"], split_at=None), N(stop=N(id="s2"), reasons=[], split_at=NOW)]

    monkeypatch.setattr(stop_routes, "SqlSource", Src)
    monkeypatch.setattr(sr, "coverage", lambda *a, **k: [N(with_reason_minutes=20.0, pct=40.0)])
    return inputs


def test_line_facts_sorts_stops_into_losses_and_adds_data_health(facts_env):
    p = principal(scopes=READ)
    f = ru.line_facts(N(), p, _line(), "Akron", NOW, {"nodes": NODES, "entries": []})
    assert f.line_name == "Line 3" and f.plant_name == "Akron" and f.week == WEEK.label
    assert f.open_tickets == 4 and f.overdue_tickets == 1 and f.projects_at_risk == 1 and f.recovered_minutes == 12
    assert f.coverage_pct == 40.0 and f.downtime_minutes == 50 and f.has_data and not f.sample
    assert f.trust_reasons[0] == "gap on Tuesday" and "Data health says check this: oee" in f.trust_reasons[1]
    assert f.reasons_minutes["Jam"] == 30.0 and f.reasons_minutes["No reason recorded"] == 20.0     # planned and open ones left out
    assert sum(f.losses.values()) == pytest.approx(65.0)                                         # 30 + 20 + 15 planned
    assert len(f.weeks) == 5 and f.oee is not None and f.ppt_minutes > 0


def test_line_facts_with_no_runs_or_connection_files(facts_env, monkeypatch):
    facts_env["runs"] = []
    facts_env["events"] = []
    monkeypatch.setattr(dq_store, "line_inputs", lambda *a, **k: N(connection_ids=[]))
    f = ru.line_facts(N(), principal(scopes=READ), _line(), "Akron", NOW, {"nodes": NODES, "entries": []})
    assert f.oee is None and f.ppt_minutes == 0.0 and not f.has_data and f.trust_reasons == ("gap on Tuesday",)


# ---- SqlSource -------------------------------------------------------------------------------------

def test_sql_source_access_for_a_person_a_key_and_the_dev_user(monkeypatch):
    install_session(monkeypatch)
    ctx = N(tenant_admin=False, role="manager")
    monkeypatch.setattr("store.permissions.context", lambda s: ctx, raising=False)
    monkeypatch.setattr(st, "is_operations", lambda s: True)
    monkeypatch.setattr(st, "team_plants", lambda s: {P1})
    monkeypatch.setattr(st, "plants", lambda s: [(P1, "Akron")])
    src = ru.SqlSource()
    got = src.access(principal(scopes=READ))
    assert got == {"is_admin": False, "is_operations": True, "role": "manager", "team_plants": {P1}, "plants": [(P1, "Akron")]}
    key = src.access(Principal("service", None, TENANT_A, READ))
    assert key["is_admin"] is False and key["plants"] == [] and key["role"] is None
    monkeypatch.setenv("APP_ENV", "dev")
    from api.core import settings
    monkeypatch.setattr(settings, "get_settings", lambda: N(APP_ENV="dev"))
    assert src.access(principal(user=DEV_USER_ID, scopes=READ))["is_admin"] is True


def test_sql_source_facts_builds_trees_per_plant_and_truncates(monkeypatch):
    install_session(monkeypatch)
    monkeypatch.setattr(st, "plants", lambda s: [(P1, "Akron"), (P2, "Toledo")])
    lines = [_line(P1), _line(P1), _line(P2), N(**{**_line(P2).__dict__, "plant_id": uuid.uuid4()})]
    monkeypatch.setattr(sw, "lines_with_tz", lambda s: lines)
    reads = []
    monkeypatch.setattr(lt_store, "read_tree", lambda s, pid: reads.append(pid) or {"nodes": NODES})
    monkeypatch.setattr(lt_store, "read_fault_map", lambda s, pid: [])
    monkeypatch.setattr(ru, "line_facts", lambda s, p, line, name, now, tree: (line.plant_id, name))
    out, truncated = ru.SqlSource().facts(principal(), [P1, P2], NOW)
    assert [n for _, n in out] == ["Akron", "Akron", "Toledo"] and not truncated and len(reads) == 2
    monkeypatch.setattr(st, "MAX_LINES", 2)
    out, truncated = ru.SqlSource().facts(principal(), [P1, P2], NOW)
    assert len(out) == 2 and truncated


def test_sql_source_people_and_set_operations(monkeypatch):
    install_session(monkeypatch)
    calls = []
    monkeypatch.setattr(st, "operations_people", lambda s: [{"user_id": "u", "name": "A", "tenant_role": "member", "operations": False}])
    monkeypatch.setattr(st, "set_operations", lambda s, uid, on: calls.append((uid, on)))
    src = ru.SqlSource()
    assert src.people(principal())[0]["name"] == "A"
    uid = uuid.uuid4()
    src.set_operations(principal(), uid, True)
    assert calls == [(uid, True)] and isinstance(ru._source(), ru.SqlSource)
    assert ru._now().tzinfo is not None


# ---- operations routes -----------------------------------------------------------------------------

class Fake:
    def __init__(self):
        self.on, self.set = False, []

    def people(self, principal):
        return [{"user_id": "u1", "name": "Ana", "tenant_role": "member", "operations": self.on}]

    def set_operations(self, principal, user_id, on):
        self.on = on
        self.set.append((str(user_id), on))


def test_operations_list_give_and_take(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(ru, "_source", lambda: fake)
    c, who = client_for(ru.router, scopes=WRITE)
    uid = uuid.uuid4()
    assert c.get("/company/operations").json()["people"][0]["operations"] is False
    assert c.put(f"/company/operations/{uid}").json()["people"][0]["operations"] is True
    assert c.delete(f"/company/operations/{uid}").json()["people"][0]["operations"] is False
    assert fake.set == [(str(uid), True), (str(uid), False)]
    assert c.put("/company/operations/not-a-uuid").status_code == 422


def test_operations_write_needs_the_permission(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(ru, "_source", lambda: fake)
    from api.main import app
    from fastapi.testclient import TestClient

    class Deny:
        def allowed(self, principal, action):
            return False

    app.dependency_overrides[get_permission_resolver] = lambda: Deny()
    try:
        from api.deps import require
        c = TestClient(app, raise_server_exceptions=False)
        # no credentials at all: refused before the matrix is asked
        assert c.put(f"/company/operations/{uuid.uuid4()}").status_code in (401, 403)
        assert c.delete(f"/company/operations/{uuid.uuid4()}").status_code in (401, 403)
    finally:
        app.dependency_overrides.pop(get_permission_resolver, None)
    assert fake.set == []


def test_plant_overview_with_a_visible_plant_and_company_without_lines(monkeypatch):
    class Src(Fake):
        def access(self, principal):
            return {"is_admin": True, "is_operations": False, "role": "admin", "team_plants": set(), "plants": [(P1, "Akron"), (P2, "Toledo")]}

        def facts(self, principal, plant_ids, now):
            return [], False

    monkeypatch.setattr(ru, "_source", lambda: Src())
    c, _ = client_for(ru.router, scopes=READ)
    ok = c.get(f"/plants/{P1}/overview").json()
    assert ok["plant_name"] == "Akron" and ok["lines"] == [] and not ok["truncated"]
    co = c.get("/company/overview").json()
    assert [p["plant_name"] for p in co["plants"]] == ["Akron", "Toledo"] and co["plants"][0]["trust_reasons"] == ["No lines yet"]
    assert {p["plant_id"] for p in co["excluded_plants"]} == {P1, P2}
    # a plant of another company and a deleted plant look the same
    assert c.get(f"/plants/{uuid.uuid4()}/overview").status_code == 404
