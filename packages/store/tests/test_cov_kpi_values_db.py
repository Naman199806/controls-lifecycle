"""Coverage for store.kpi_values against a real database: save/read values, custom KPIs, worker targets, load_data."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text

from store import kpi_values as kv
from store import lines, machines, org, plants, tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def _tag():
    return uuid.uuid4().hex[:6]


def monday(offset_weeks=0):
    today = date.today()
    return today - timedelta(days=today.weekday()) - timedelta(weeks=offset_weeks)


def val(kpi, kind, owner, start, value, *, grain="week", plant=None, dept=None, status="live", parts=None):
    return NS(kpi_key=kpi, owner_kind=kind, owner_id=owner, plant_id=plant, department_key=dept, grain=grain,
              period_start=start, value=value, status=status if value is not None else "no_data",
              coverage_pct=100.0 if value is not None else 0.0, feed_hint="x" * 600, parts=parts or {"a": 1.0})


@pytest.fixture
def env(a, engine, tenants):
    with a() as s:
        p = plants.create(s, f"KV {_tag()}")
        ln = lines.create(s, p.id, "L1")
        m = machines.create(s, ln.id, "M1")
    return p, ln, m


def test_save_latest_series_and_computed_at(a, b, env):
    p, ln, m = env
    key = f"kpi_{_tag()}"
    with a() as s:
        values = [val(key, "line", ln.id, monday(2), 60.0), val(key, "line", ln.id, monday(1), 70.0),
                  val(key, "line", ln.id, monday(0), None),
                  val(key, "machine", m.id, monday(0), 55.0, parts={"b": 2}),
                  val(key, "department", p.id, monday(0), 50.0, plant=p.id, dept="quality"),
                  val(key, "line", ln.id, monday(0), None, grain="day"),            # an empty day is not stored
                  val(key, "line", ln.id, monday(0), 66.0, grain="day")]
        assert kv.save_values(s, values) == 6
        assert kv.save_values(s, values) == 6                                         # replaces, no duplicates
        assert kv.save_values(s, []) == 0
        got = {(v.owner_kind, v.owner_id): v for v in kv.latest(s, kpi_key=key)}
        assert got[("line", str(ln.id))].value == 70.0                               # this week empty -> last week
        assert got[("machine", str(m.id))].owner_name == "M1" and got[("machine", str(m.id))].parts == {"b": 2}
        assert got[("department", str(p.id))].owner_name == p.name or got[("department", str(p.id))].owner_name
        assert len(kv.latest(s, kpi_key=key, owners=[("line", str(ln.id))])) == 1
        assert len(kv.latest(s, kpi_key=key, department=("quality", str(p.id)))) == 1
        assert kv.latest(s, kpi_key=key, department=("quality", None)) == []
        assert kv.latest(s, kpi_key="nope") == []
        series = kv.kpi_series(s, key, "line", ln.id, weeks=2)
        assert [v.value for v in series] == [70.0, None]
        assert len(kv.kpi_series(s, key, "line", str(ln.id), weeks=999)) == 3
        assert kv.computed_at(s) is not None
    with b() as s:                                                                    # cross-tenant: nothing
        assert kv.latest(s, kpi_key=key) == []
        assert kv.kpi_series(s, key, "line", ln.id) == []
        assert kv.computed_at(s) is None


def test_kpis_for_what_a_person_owns(engine, tenants, a, env):
    p, ln, m = env
    key = f"own_{_tag()}"
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    with a() as s:
        pos = org.create_position(s, title="Line owner", department="quality", user_id=str(uid))
        dept = org.department_of(s, str(uid))
        org.set_ownership(s, pos, [("line", str(ln.id)), ("department", dept.id)])
        kv.save_values(s, [val(key, "line", ln.id, monday(0), 80.0),
                           val(key, "department", p.id, monday(0), 40.0, plant=None, dept="quality")])
        got = kv.kpis_for(s, uid)
        assert {v.kpi_key for v in got} >= {key}
        assert kv.kpis_for(s, uuid.uuid4()) == []
        assert kv.kpis_for(s, uid, org=NS(owned_by=lambda user: [])) == []
        assert kv.kpis_for(s, uid, org=NS(owned_by=lambda s, u: [NS(kind="department", target_id="x")],
                                          department_of=lambda s, u: None)) == []


def test_bug_goal_statuses_crashed_on_a_real_org_chart(engine, tenants, a, env):
    """The KPI refresh asked the goals module for a function only the Goals class has, so any company with a
    placed person failed with AttributeError."""
    p, ln, m = env
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    with a() as s:
        org.create_position(s, title="QA", department="quality", user_id=str(uid))
        statuses = kv.goal_statuses(s)
        assert statuses("quality", None) == []
        assert statuses("quality", str(p.id)) == []
        assert statuses("production", None) == []
        counts = kv.work_counts(s)
        out = counts("quality", p.id, datetime.now(timezone.utc) - timedelta(days=7))
        assert isinstance(out, dict)


def test_custom_kpis(engine, tenants, a, b):
    spec = dict(name="Scrap per unit", definition="Scrap kilos divided by units made.", department_key="quality",
                unit="kg", direction="down", owner_kind="line", op="per_unit", measures=("scrap", "units"))
    member = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": member})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": member})
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        with pytest.raises(TenantForbidden):
            kv.create_custom(s, **spec)
        with pytest.raises(TenantForbidden):
            kv.delete_custom(s, "custom_0123456789")
    with a() as s:
        key = kv.create_custom(s, **spec)
        assert key.startswith("custom_")
        got = [c for c in kv.custom_specs(s) if c["key"] == key][0]
        assert got["measures"] == ("scrap", "units") and got["direction"] == "down"
    with b() as s:
        assert kv.custom_specs(s) == []
        with pytest.raises(StoreNotFound):
            kv.delete_custom(s, key)
    with a() as s:
        kv.delete_custom(s, key)
        with pytest.raises(StoreNotFound):
            kv.delete_custom(s, key)
        for _ in range(kv.MAX_CUSTOM):
            kv.create_custom(s, **spec)
        with pytest.raises(StoreInvalidInput):
            kv.create_custom(s, **spec)
        s.conn.execute(text("delete from kpi_custom"))


def test_targets_and_load_data(engine, tenants, a, svc, env):
    p, ln, m = env
    with svc() as ss:
        assert len(kv.targets(ss, limit=0)) <= 1
        got = kv.targets(ss)
        assert tenants[0].tenant_id in {t for t, _ in got}
        assert tenants[0].user_id in {u for _, u in got}
    with a() as s:
        data = kv.load_data(s, now=datetime.now(timezone.utc), weeks=2)
        assert {"plants", "lines", "machines", "runs", "stops", "tickets", "work_orders", "plc_changes", "projects",
                "milestones", "parameters", "trust_inputs"} <= set(data)
        assert str(ln.id) in {str(x.id) for x in data["lines"]}
