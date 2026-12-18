"""Coverage for api.routes.go_live (brief 267): the real SQL source on Postgres. A plant with a class A machine, a
station, a mapped connection and signals, a team and an active pilot plan is read back as facts, rehearsal setup
and pilot health. 403 without scope, 404/422 for unknown or mismatched plants, other tenants see nothing."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import cov_pg
import pytest
from sqlalchemy import text

from api.routes import go_live as routes

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
ADMIN = cov_pg.SCOPES | {"admin"}


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_golive")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def seeded(engine, tenants):
    """Tenant A: plant with one line, a class A machine in a station, a mapped simulated connection with signals,
    a team that owns the machine, one routed ticket, one downtime and an active pilot plan. Tenant B: a bare plant."""
    a = tenants[0]
    plant, line = cov_pg.plant_line(engine, a, "GL plant", "GL line")
    pb, lb = cov_pg.plant_line(engine, tenants[1], "Other GL plant", "Other line")
    ids = {k: str(uuid.uuid4()) for k in ("machine", "station", "conn", "team", "ticket", "plan")}
    with engine.begin() as c:
        def run(sql, **p):
            c.execute(text(sql), p)
        t = a.tid
        run("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 5)",
            m=ids["machine"], t=t, l=line)
        run("insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck) values (:s, :t, :l, 'Fill', 0, true)",
            s=ids["station"], t=t, l=line)
        run("insert into station_machine (machine_id, tenant_id, station_id) values (:m, :t, :s)",
            m=ids["machine"], t=t, s=ids["station"])
        run("insert into line_setup (line_id, tenant_id, finished_at, sample) values (:l, :t, now(), true)", l=line, t=t)
        run("insert into line_shift_calendar (line_id, tenant_id, shifts) values (:l, :t, cast('[{},{},{}]' as jsonb))", l=line, t=t)
        run("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) "
            "values (:c, :t, :l, 'opcua', 'Plant in a box simulator', 'mapped', now())", c=ids["conn"], t=t, l=line)
        run("insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, last_seen) "
            "values (gen_random_uuid(), :t, :c, 'ns=2;s=Run', :m, 'run_state', now())", t=t, c=ids["conn"], m=ids["machine"])
        for h in range(0, 30):
            run("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num) "
                "values (gen_random_uuid(), :t, :c, 'ns=2;s=Run', :ts, 1)", t=t, c=ids["conn"],
                ts=datetime.now(timezone.utc) - timedelta(hours=h))
        run("insert into team (id, tenant_id, plant_id, name) values (:team, :t, :p, 'Maintenance')", team=ids["team"], t=t, p=plant)
        run("insert into machine_owner (id, tenant_id, plant_id, machine_id, team_id, owner_name) "
            "values (gen_random_uuid(), :t, :p, :m, :team, 'Dana')", t=t, p=plant, m=ids["machine"], team=ids["team"])
        run("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned) "
            "values (:t, :l, :m, 'k1', now() - interval '2 days', now() - interval '2 days' + interval '30 minutes', false)",
            t=t, l=line, m=ids["machine"])
        run("insert into ticket (id, tenant_id, plant_id, number, title, owner_id, owner_name, created_by_name, team_id) "
            "values (:k, :t, :p, 1001, 'Jam', :u, 'Dana', 'Dana', :team)", k=ids["ticket"], t=t, p=plant, u=a.owner, team=ids["team"])
        run("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, calculator_version) "
            "values (:pl, :t, :p, :l, 'pilot', 1, '2026-11-01', '2027-02-01', 'active', 0, 'v1')",
            pl=ids["plan"], t=t, p=plant, l=line)
        # a second, quiet pilot: nothing ever arrived
        run("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, calculator_version) "
            "values (gen_random_uuid(), :t, :p, :l, 'pilot', 1, '2026-11-01', '2027-02-01', 'active', 0, 'v1')",
            t=tenants[1].tid, p=pb, l=lb)
    return {"plant": plant, "line": line, "plant_b": pb, **ids}


@pytest.fixture
def api(engine, tenants, seeded, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    c.app.dependency_overrides[routes.get_now] = lambda: NOW
    cov_pg.act(who, tenants[0], scopes=ADMIN)
    return c, who


def _report(plant, **kw):
    base = {"label": "SIMULATED rehearsal", "simulated": True, "generated_at": "2026-12-10T10:00:00Z", "plant_id": plant,
            "stations": [{"name": "Fill", "tags": 3, "ok": True, "detail": "ok"}],
            "checks": [{"name": "a", "ok": True, "detail": ""}, {"name": "b", "ok": False, "detail": "late"}],
            "passed": 1, "total": 2, "shift": {"hours": 8, "stops": 1, "downtime_minutes": 5, "good_count": 100}}
    return {**base, **kw}


def test_pure_rules():
    assert routes.shift_seconds(0) == 8 * 3600 and routes.shift_seconds(3) == 8 * 3600 and routes.shift_seconds(24) == 3600
    assert routes.quiet_reason(None, 0) is None
    assert routes.quiet_reason(None, 3) == "No data has ever arrived"
    assert routes.quiet_reason(1, 9) is None
    assert routes.quiet_reason(2, 9) == "No data for 2 days" and routes.quiet_reason(3, 9) == "No data for 3 days"
    assert routes.looks_simulated("Plant in a Box") and not routes.looks_simulated("Line PLC")


def test_facts_read_the_plant_from_real_tables(api, seeded):
    c, _ = api
    r = c.get(f"/go-live/plants/{seeded['plant']}/facts")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["plant_name"] == "GL plant" and f["line_id"] == seeded["line"]
    assert f["shift_count"] == 3 and f["lines_total"] == 1 and f["lines_set_up"] == 1
    assert f["class_a_total"] == 1 and f["class_a_with_owner"] == 1 and f["class_a_ready"] == 0
    assert f["teams_total"] == 1 and f["connections_mapped"] == 1 and f["signals_mapped"] == 1 and f["signals_live"] == 1
    assert f["shifts_with_data"] >= 1 and f["first_downtime_minutes"] == 30
    assert f["tickets_routed"] == 1 and f["book_bottleneck_set"] is True and f["data_simulated"] is True
    assert f["people_invited"] >= 0 and f["roles_in_use"] >= 0


def test_rehearsal_setup_lists_stations_machines_and_tags(api, seeded):
    c, _ = api
    r = c.get(f"/go-live/plants/{seeded['plant']}/rehearsal-setup")
    assert r.status_code == 200, r.text
    st = r.json()["stations"]
    assert st[0]["name"] == "Fill" and st[0]["machines"] == ["Filler"]
    assert st[0]["tags"] == [{"address": "ns=2;s=Run", "role": "run_state", "machine": "Filler"}]


def test_rehearsal_save_and_read_back_with_validation(api, seeded):
    c, _ = api
    plant = seeded["plant"]
    assert c.get(f"/go-live/plants/{plant}/rehearsal").json() == {"report": None}
    saved = c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant))
    assert saved.status_code == 201, saved.text
    got = c.get(f"/go-live/plants/{plant}/rehearsal").json()["report"]
    assert got["passed"] == 1 and got["label"] == "SIMULATED rehearsal"
    # a rehearsal must say it is simulated, add up, and be for this plant
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant, simulated=False)).status_code == 422
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant, label="real run")).status_code == 422
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant, passed=2)).status_code == 422
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant, total=5)).status_code == 422
    other = str(uuid.uuid4())
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(other)).status_code == 422
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json={"label": "x"}).status_code == 422
    # an unknown plant: the report names it, but there is no such plant in this tenant
    assert c.post(f"/go-live/plants/{other}/rehearsal", json=_report(other)).status_code == 404


def test_unknown_plant_is_404_and_other_tenants_see_nothing(api, seeded, tenants):
    c, who = api
    ghost = str(uuid.uuid4())
    assert c.get(f"/go-live/plants/{ghost}/facts").status_code == 404
    assert c.get(f"/go-live/plants/{ghost}/rehearsal-setup").status_code == 404
    plant = seeded["plant"]
    c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant))
    cov_pg.act(who, tenants[1], scopes=ADMIN)
    assert c.get(f"/go-live/plants/{plant}/facts").status_code == 404
    assert c.get(f"/go-live/plants/{plant}/rehearsal-setup").status_code == 404
    assert c.get(f"/go-live/plants/{plant}/rehearsal").json() == {"report": None}
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant)).status_code == 404
    # tenant B's own plant is readable by B and empty
    own = c.get(f"/go-live/plants/{seeded['plant_b']}/facts").json()
    assert own["class_a_total"] == 0 and own["line_id"] is not None and own["connections_mapped"] == 0
    assert own["first_downtime_minutes"] is None


def test_missing_scope_is_403(api, seeded, tenants):
    c, who = api
    plant = seeded["plant"]
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get(f"/go-live/plants/{plant}/facts").status_code == 403
    assert c.get(f"/go-live/plants/{plant}/rehearsal").status_code == 403
    assert c.get("/admin/pilot-health").status_code == 403
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.post(f"/go-live/plants/{plant}/rehearsal", json=_report(plant)).status_code == 403
    assert c.get("/admin/pilot-health").status_code == 403


def test_pilot_health_marks_quiet_pilots_first(api, seeded):
    c, _ = api
    r = c.get("/admin/pilot-health")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["generated_at"].startswith("2026-12-10T12:00:00")
    by_plant = {p["plant"]: p for p in body["pilots"]}
    mine, theirs = by_plant["GL plant"], by_plant["Other GL plant"]
    assert mine["simulated"] is True and mine["quiet"] is False and mine["days_since_data"] is not None
    assert theirs["days_since_data"] is None and theirs["quiet"] is True and theirs["quiet_reason"] == "No data has ever arrived"
    assert body["pilots"][0]["quiet"] is True
