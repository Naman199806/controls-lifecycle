"""Coverage for store.report_pack_data over a real Postgres: what the four report packs read, as the recipient, through
the org chart, with the real rule functions from ``rules``. Another company's rows never reach a pack."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from rules import data_quality as dq
from rules import goals as goal_rules
from rules import my_lines, my_team, pilot_ready
from rules.project_impact import Impact, Side
from sqlalchemy import text

from store import connections, lines, machines, org, plants, projects, tenant_session
from store import report_pack_data as D


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, TODAY, PERIOD
    NOW = datetime.now(timezone.utc).replace(microsecond=0)
    TODAY = NOW.date()
    PERIOD = {"start": (TODAY - timedelta(days=7)).isoformat(), "end": TODAY.isoformat()}


def tag() -> str:
    return uuid.uuid4().hex[:6]


def rules(trust=None):
    return D.Rules(card=my_lines.card, result_facts=my_team.result_facts, pilot_check=pilot_ready.check,
                   pilot_input=pilot_ready.PilotReadyInput, pilot_status=pilot_ready.line_status,
                   trust=trust or (lambda s, line_id, now: D.pilot_trust(s, line_id, now, dq.assess_inputs)), goal_rules=goal_rules)


def new_tenant(engine, name):
    with engine.begin() as conn:
        t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        u = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": u})
    return t, u


def impact_json():
    side = Side(start=TODAY - timedelta(days=60), end=TODAY - timedelta(days=30), production_days=20, value=60.0,
                planned_production_minutes=9000.0, planned_downtime_minutes=100.0, periods=4)
    return Impact(kpi="oee", kpi_label="OEE", label="improved", delta_points=8.0, threshold_points=2.0, confidence="high", reason=None,
                  before=side, after=side, shifts=[], warnings=[], target_reached=True, formula={}, data_sources=[], source="test").model_dump_json()


@pytest.fixture
def plant(engine):
    """A company with an owner in Maintenance who owns one line, a second line nobody owns, and a pilot on the owned one."""
    t, boss = new_tenant(engine, f"Pack co {tag()}")
    with tenant_session(engine, t, boss) as s:
        p = plants.create(s, f"Pack plant {tag()}")
        ln = lines.create(s, p.id, f"Owned line {tag()}")
        other = lines.create(s, p.id, f"Unowned line {tag()}")
        m = machines.create(s, ln.id, "Filler")
        seat = org.create_position(s, title="Maintenance lead", level="lead", department="maintenance", user_id=str(boss), name="Mia Maint")
        org.set_ownership(s, seat, [("line", str(ln.id))])
        done = projects.create(s, ln.id, title="Fixed the guard", kind="improvement", owner_name="Mia", owner_id=boss, status="planned")
        s.conn.execute(text("update project set status = 'done', completed_on = :d, result = cast(:r as jsonb) where id = :i"),
                       {"d": TODAY - timedelta(days=2), "r": impact_json(), "i": done.id})
        old = projects.create(s, ln.id, title="Old win", kind="improvement", owner_name="Mia", owner_id=boss, status="planned")
        s.conn.execute(text("update project set status = 'done', completed_on = :d, result = cast(:r as jsonb) where id = :i"),
                       {"d": TODAY - timedelta(days=200), "r": impact_json(), "i": old.id})
        late = projects.create(s, ln.id, title="Late project", kind="improvement", owner_name="Mia", owner_id=boss, status="in_progress",
                               start_date=TODAY - timedelta(days=60), due_date=TODAY - timedelta(days=10))
        # a stop with a reason, a shift, a baseline lock, a connection with a signal, a pilot with a confirmed win
        start = NOW - timedelta(days=3)
        s.conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text, planned) "
                            "values (:i, :t, :l, :m, :k, :a, :b, 'Jam', false), (:j, :t, :l, :m, :k2, :a, :b, null, false)"),
                       {"i": uuid.uuid4(), "j": uuid.uuid4(), "t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex, "k2": uuid.uuid4().hex,
                        "a": start, "b": start + timedelta(minutes=20)})
        s.conn.execute(text("insert into line_shift_calendar (tenant_id, line_id, tz, shifts) values (:t, :l, 'UTC', cast(:s as jsonb))"),
                       {"t": s.tenant_id, "l": ln.id, "s": '[{"name": "Day", "start": "06:00", "end": "14:00"}]'})
        s.conn.execute(text("insert into pilot_baseline_lock (line_id, tenant_id, window_start, window_end, stops, downtime_minutes, locked_by) "
                            "values (:l, :t, :a, :b, 3, 40, :u)"),
                       {"l": ln.id, "t": s.tenant_id, "a": TODAY - timedelta(days=30), "b": TODAY - timedelta(days=20), "u": boss})
        c = connections.create(s, ln.id, "mes_rest", "MES")
        s.conn.execute(text("update connection set status = 'on' where id = :i"), {"i": c.id})
        s.conn.execute(text("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num) values (:i, :t, :c, 'A', :ts, 1)"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "c": c.id, "ts": NOW - timedelta(days=5)})
        pilot = uuid.uuid4()
        s.conn.execute(text("insert into pilot (id, tenant_id, line_id, start_date, cost_per_hour, cost_source, created_by) "
                            "values (:i, :t, :l, :d, 100, 'finance', :u)"), {"i": pilot, "t": s.tenant_id, "l": ln.id, "d": TODAY - timedelta(days=30), "u": boss})
        s.conn.execute(text("insert into pilot_result (id, tenant_id, pilot_id, kind, value, unit, summary, confirmed_by, confirmed_at) "
                            "values (:i, :t, :p, 'stop_avoided', 3, 'count', 'Avoided three jams', :u, :c)"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "p": pilot, "u": boss, "c": NOW - timedelta(days=1)})
        # a department goal and KPI values for Maintenance, company wide and for the plant
        per = uuid.uuid4()
        s.conn.execute(text("insert into goal_period (id, tenant_id, name, starts_on, ends_on) values (:i, :t, :n, :a, :b)"),
                       {"i": per, "t": s.tenant_id, "n": f"P{tag()}", "a": TODAY - timedelta(days=30), "b": TODAY + timedelta(days=60)})
        dept = org.department_id(s.tenant_id, "maintenance")
        for title, kpi, owner in (("Raise OEE", "oee", dept), ("No KPI yet", None, dept), ("Someone else's", "oee", str(uuid.uuid4()))):
            s.conn.execute(text(
                "insert into goal (id, tenant_id, kpi_key, project_id, owner_kind, owner_id, target, baseline, due, status, title, direction, period_id, "
                "person_id, person_name, agreement, proposed_by, start_on) values (:i, :t, :k, :pj, 'department', :o, 90, 70, :d, 'on_track', :ti, 'up', :p, "
                ":u, 'X', 'accepted', :u, :st)"),
                {"i": uuid.uuid4(), "t": s.tenant_id, "k": kpi, "pj": late.id if kpi is None else None, "o": owner, "d": TODAY + timedelta(days=30),
                 "ti": title, "p": per, "u": boss, "st": TODAY - timedelta(days=10)})
        week = TODAY - timedelta(days=TODAY.weekday())
        for kpi, val, plant_id in (("oee", 77.0, None), ("downtime_minutes", 120.0, p.id), ("mttr", 30.0, None)):
            s.conn.execute(text("insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, plant_id, department_key, grain, period_start, value, status, coverage_pct) "
                                "values (:t, :k, 'department', :o, :p, 'maintenance', 'week', :w, :v, 'live', 100)"),
                           {"t": s.tenant_id, "k": kpi, "o": uuid.uuid4(), "p": plant_id, "w": week, "v": val})
        # work for Maintenance: an open work order ticket
        from store import tickets
        tickets.create(s, p.id, title="Fix belt", by=(boss, "Mia"), owner=(boss, "Mia"))
        ids = SimpleLike(p=p, ln=ln, other=other, m=m, dept=dept)
    return engine, t, boss, ids


class SimpleLike:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_scope_inputs_and_recipient(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        chart = org.Org(s).snapshot
        lines_, people = D.scope_inputs(s, chart)
        assert {i for i, _ in lines_} == {str(w.ln.id), str(w.other.id)}
        owners = dict(lines_)
        assert owners[str(w.ln.id)] == [str(boss)] and owners[str(w.other.id)] == []
        assert str(boss) in people
        assert D.recipient(chart, str(boss)) == {"user_id": str(boss), "name": "Mia Maint"}
        assert D.recipient(chart, "someone-else") == {"user_id": "someone-else", "name": ""}
        assert D.recipient(object(), str(boss))["name"] == ""


def test_line_owner_pack_ranks_the_owned_lines(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        chart = org.Org(s).snapshot
        cards = D.payload(s, chart, str(boss), "line_owner_weekly", NOW, PERIOD, rules(), line_ok=lambda i: True)
        assert [c["line_id"] for c in cards] == [str(w.ln.id)]
        both = D.line_cards(s, chart, [str(w.ln.id), str(w.other.id), str(uuid.uuid4())], NOW, rules())
        assert {c["line_id"] for c in both} == {str(w.ln.id), str(w.other.id)}
        assert [c["score"] for c in both] == sorted((c["score"] for c in both), reverse=True)
        assert D.line_cards(s, chart, [], NOW, rules()) == [] and D.owner_data(s, chart, str(uuid.uuid4()), NOW, rules()) == []
        assert D.line_cards(s, chart, [str(w.ln.id)] * 3, NOW, rules())[0]["line_id"] == str(w.ln.id)


def test_department_pack_has_goals_queue_and_projects_at_risk(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        chart = org.Org(s).snapshot
        got = D.payload(s, chart, str(boss), "department_weekly", NOW, PERIOD, rules(), line_ok=lambda i: True)
        assert got["department"] == {"key": "maintenance", "name": got["department"]["name"]}
        titles = {g["title"]: g for g in got["goals"]}
        assert set(titles) == {"Raise OEE", "No KPI yet"}                              # another department's goal is not shown
        assert titles["Raise OEE"]["value"] == 77.0 and titles["Raise OEE"]["data_status"] == "live"
        assert titles["No KPI yet"]["kpi"] is None and titles["No KPI yet"]["value"] is None
        assert got["queue"]["open"] >= 1 and set(got["queue"]) == {"opened", "closed", "open", "breached"}
        assert all(set(r) == {"title", "detail", "href", "line_id"} for r in got["projects_at_risk"])
        # a person with no seat gets nothing
        assert D.department_data(s, chart, str(uuid.uuid4()), NOW, rules(), period_start=TODAY) == {}


def test_plant_pack_has_departments_wins_and_the_cost_note(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        org.set_department(s, "quality", hidden=True)
        chart = org.Org(s).snapshot
        got = D.payload(s, chart, str(boss), "plant_monthly", NOW, {"start": (TODAY - timedelta(days=10)).isoformat(), "end": TODAY.isoformat()},
                        rules(), line_ok=lambda i: True)
        assert got["plant"] == {"id": str(w.p.id), "name": w.p.name}
        assert "quality" not in {d["key"] for d in got["departments"]}                  # a hidden department is left out
        dep = next(d for d in got["departments"] if d["key"] == "maintenance")
        assert [c["kpi"] for c in dep["kpis"]] == ["oee", "downtime_minutes"] and dep["kpis"][0]["value"] == 77.0
        assert [x["title"] for x in got["wins"]] == ["Fixed the guard"]                # only this period's improved projects
        assert got["wins"][0]["href"].startswith("/projects/") and got["wins"][0]["line_id"] == str(w.ln.id)
        assert got["cost_of_downtime"]["value"] is None and "downtime cost per hour" in got["cost_of_downtime"]["note"]
        assert [c["kpi"] for c in got["plant_kpis"]] == ["oee", "downtime_minutes"]
        named = D.plant_data(s, chart, NOW, rules(), period_start=TODAY - timedelta(days=10), period_end=TODAY, plant_id=str(w.p.id))
        assert named["plant"]["id"] == str(w.p.id)
        fallback = D.plant_data(s, chart, NOW, rules(), period_start=TODAY, period_end=TODAY, plant_id=str(uuid.uuid4()))
        assert fallback["plant"]["id"] == str(w.p.id) and fallback["wins"] == []


def test_a_company_without_plants_reads_as_a_blank_plant_pack(engine):
    t, u = new_tenant(engine, f"Blank co {tag()}")
    with tenant_session(engine, t, u) as s:
        chart = org.Org(s).snapshot
        got = D.plant_data(s, chart, NOW, rules(), period_start=TODAY, period_end=TODAY)
        assert got["plant"] == {"id": None, "name": "Plant"} and got["wins"] == [] and got["plant_kpis"][0]["value"] is None
        assert D.pilot_data(s, chart, [], NOW, rules()) == {"lines": []}
        assert D.pilot_line_ids(s, chart, lambda i: True) == []


def test_pilot_pack_judges_each_line_from_its_own_data(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        chart = org.Org(s).snapshot
        ids = D.pilot_line_ids(s, chart, lambda i: True)
        assert ids == [str(w.ln.id)]                                                    # the unowned line has no pilot data
        assert D.pilot_line_ids(s, chart, lambda i: False) == []
        got = D.payload(s, chart, str(boss), "pilot_weekly", NOW, PERIOD, rules(), line_ok=lambda i: True)["lines"]
        row = got[0]
        assert row["line_id"] == str(w.ln.id) and row["total"] >= 1 and 0 <= row["passed"] <= row["total"]
        assert row["first_win"] == "Avoided three jams" and row["first_win_at"] == (NOW - timedelta(days=1)).date().isoformat()
        assert row["days_since_first_data"] >= 3 and row["items"] and set(row["items"][0]) == {"title", "passed", "number", "fix"}
        assert any(i["passed"] for i in row["items"])
        # a line with no data at all has no first data day; an unknown id is skipped; the list is capped
        quiet = D.pilot_data(s, chart, [str(w.other.id), str(uuid.uuid4())], NOW, rules(trust=lambda s_, l, n: (0, 0)))["lines"]
        assert len(quiet) == 1 and quiet[0]["days_since_first_data"] is None and quiet[0]["first_win"] is None
        assert len(D.pilot_data(s, chart, [str(w.ln.id)] * (D.MAX_LINES + 5), NOW, rules())["lines"]) == D.MAX_LINES
        with pytest.raises(ValueError):
            D.payload(s, chart, str(boss), "nope", NOW, PERIOD, rules(), line_ok=lambda i: True)


def test_pilot_trust_is_zero_without_a_monitored_connection_and_counts_trusted_kpis_with_one(plant):
    engine, t, boss, w = plant
    with tenant_session(engine, t, boss) as s:
        assert D.pilot_trust(s, w.other.id, NOW, dq.assess_inputs) == (0, 0)
        trusted, total = D.pilot_trust(s, w.ln.id, NOW, dq.assess_inputs)
        assert 0 <= trusted <= total and total >= 1


def test_another_company_reads_nothing_from_these_lines(plant, engine):
    _, t, boss, w = plant
    t2, u2 = new_tenant(engine, f"Rival co {tag()}")
    with tenant_session(engine, t2, u2) as s:
        chart = org.Org(s).snapshot
        assert D.line_cards(s, chart, [str(w.ln.id)], NOW, rules()) == []
        assert D.pilot_data(s, chart, [str(w.ln.id)], NOW, rules())["lines"] == []
        assert D.pilot_line_ids(s, chart, lambda i: True) == []
        assert D.department_data(s, chart, str(u2), NOW, rules(), period_start=TODAY) == {}
