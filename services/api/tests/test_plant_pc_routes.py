"""Brief 367: the heartbeat's pc block, our one notice per problem, and the plant's own lines. No database."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from rules import plant_pc as rules

from api.core import telemetry_ops as ops
from api.routes import plant_pc as route
from plant_pc_fake import FakePcStore
from v3_harness import TENANT_A, TENANT_B, make_client, principal

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)      # 12:00 at the sample plant (UTC-6)
COLLECTOR = principal(scopes=frozenset({"ingest:write"}))
PLANT = principal(scopes=frozenset({"plant:read"}))
GB = 1024**3
ROOT = Path(__file__).resolve().parents[3]


class Sink:
    name = "sample"

    def __init__(self):
        self.events = []

    def send(self, event):
        self.events.append(event)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("OPS_MONITOR_INTERVAL_S", "0")
    ops.reset_ops()
    sink, pcs, clock = Sink(), FakePcStore(), {"now": NOW}
    ops.OPS.alerts.sinks = [sink]
    monkeypatch.setattr(ops, "pc_session", pcs.session)
    client, who = make_client(ops.router, route.router)
    who.current = COLLECTOR
    client.app.dependency_overrides[ops.get_ops_now] = lambda: clock["now"]
    client.app.dependency_overrides[route.get_now] = lambda: clock["now"]
    client.app.dependency_overrides[route.get_pc_rows] = lambda: pcs.list_rows(
        SimpleNamespace(tenant_id=str(who.current.tenant_id)))

    def beat(tenant=TENANT_A, site="Line 1", minutes=0, **pc):
        clock["now"] = NOW + timedelta(minutes=minutes)
        who.current = principal(tenant=tenant, scopes=frozenset({"ingest:write"}))
        body = {"site": site, "version": "1.5.0", "buffer_depth": 0, "buffer_capacity": 100}
        if pc:
            body["pc"] = {"utc_offset_min": -360, **pc}
        r = client.post("/collector/heartbeat", json=body)
        assert r.status_code == 200, r.text

    def mine(tenant=TENANT_A):
        who.current = principal(tenant=tenant, scopes=frozenset({"plant:read"}))
        return client.get("/plant-pc").json()["items"]

    yield SimpleNamespace(beat=beat, mine=mine, sink=sink, pcs=pcs, client=client, who=who, clock=clock)
    ops.reset_ops()


HEALTHY = {"disk_free_bytes": 80 * GB, "service_start": "delayed", "starts": []}


def test_one_notice_per_problem_to_us_and_one_when_it_is_fixed(env):
    env.beat(**HEALTHY)
    assert env.mine()[0]["state"] == "ok" and env.sink.events == []
    for m in (1, 2, 3):
        env.beat(minutes=m, **{**HEALTHY, "disk_free_bytes": 3 * GB})
    (line,) = env.mine()
    assert line["state"] == "problem" and line["problems"][0]["message"] == "Disk nearly full: 3.0 GB free."
    assert [(e["kind"], e["state"], e["severity"]) for e in env.sink.events] == [("plant_pc_disk", "firing", "warn")]
    env.beat(minutes=4, **HEALTHY)
    assert env.sink.events[-1]["state"] == "resolved" and env.mine()[0]["state"] == "ok"


def test_an_older_collector_is_not_reported_never_fine(env):
    env.beat()
    assert env.mine() == [] and env.pcs.rows == {}
    env.beat(**HEALTHY)
    env.beat(minutes=30)                                   # rolled back: heartbeats go on without the block
    assert env.mine()[0]["state"] == "not_reported"


def test_half_the_facts_are_not_fine_either(env):
    env.beat(disk_free_bytes=80 * GB)
    assert env.mine()[0]["state"] == "not_reported"


def test_tenants_stay_apart(env):
    env.beat(**{**HEALTHY, "service_start": "manual"})
    env.beat(tenant=TENANT_B, site="Line 9", **HEALTHY)
    assert [i["site"] for i in env.mine()] == ["Line 1"]
    assert [i["site"] for i in env.mine(TENANT_B)] == ["Line 9"]
    assert {e["tenant_id"] for e in env.sink.events} == {TENANT_A}


def test_an_unknown_field_is_refused_and_a_missing_database_never_costs_the_heartbeat(env, monkeypatch):
    env.who.current = COLLECTOR
    body = {"site": "Line 1", "version": "1", "buffer_depth": 0, "buffer_capacity": 1,
            "pc": {"user_name": "sample"}}
    assert env.client.post("/collector/heartbeat", json=body).status_code == 422

    def broken(_principal):
        raise RuntimeError("no database")

    monkeypatch.setattr(ops, "pc_session", broken)
    env.beat(**HEALTHY)


def test_a_reported_start_time_reaches_the_restart_rule(env):
    starts = [{"at": f"2026-12-{20 - i}T02:05:00-06:00", "why": "power"} for i in range(4)]
    env.beat(**{**HEALTHY, "starts": starts})
    assert "Restarted 4 times this week, always near 2:00" in env.mine()[0]["problems"][0]["message"]


def test_the_web_shows_the_same_steps_as_the_notice(env):
    for lang in ("en", "es"):
        words = json.loads((ROOT / f"apps/web/messages/connect/{lang}.json").read_text(encoding="utf-8"))
        for code, steps in rules.STEPS.items():
            keys = [f"plant_pc.step.{_group(code)}.1", f"plant_pc.step.{_group(code, 2)}.2",
                    f"plant_pc.step.{_group(code, 2)}.3"]
            got = [words[k].replace("{name}", "Controls Lifecycle Collector") for k in keys]
            if lang == "en":
                assert got == list(steps), code


def _group(code, n=1):
    if code.startswith("disk"):
        return "disk"
    if code.startswith("service") and n > 1:
        return "service"
    return code


def test_every_field_that_leaves_the_plant_is_in_the_security_pack():
    from api.plant_pc import PlantPcIn

    doc = (ROOT / "docs/security/data-flow.md").read_text(encoding="utf-8")
    for name in PlantPcIn.model_fields:
        assert f"`{name}`" in doc, name


def test_the_real_sessions_read_and_write_the_tenants_rows(monkeypatch):
    """The wiring under the overridable dependencies: a tenant session for the plant, a failure is "not reported"."""
    from contextlib import contextmanager

    import store.collector_pc as table

    from api import db
    from api.routes import collector_fleet as fleet

    row = table.PcRow(TENANT_A, "Line 1", NOW, {}, {})
    session = SimpleNamespace(tenant_id=TENANT_A)

    @contextmanager
    def tenant_db(_principal):
        yield session

    monkeypatch.setattr(db, "tenant_db", tenant_db)
    monkeypatch.setattr(route, "tenant_db", tenant_db)
    monkeypatch.setattr(fleet, "tenant_db", tenant_db)
    monkeypatch.setattr(table, "list_rows", lambda s: [row])
    with ops.pc_session(PLANT) as (module, got):
        assert module is table and got is session
    assert next(route.get_pc_rows(PLANT)) == [row]
    lines = fleet.get_pc_lines(PLANT, NOW)
    assert lines[(TENANT_A, "Line 1")].state == "not_reported"

    def broken(_s):
        raise RuntimeError("no table")

    monkeypatch.setattr(table, "list_rows", broken)
    assert fleet.get_pc_lines(PLANT, NOW) == {}
    assert route.get_now().tzinfo is not None
