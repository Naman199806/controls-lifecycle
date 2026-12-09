"""Engineering projects (brief 124) against a real Postgres with RLS. Skipped when no database."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from store import StoreNotFound, lines, machines, plants
from store import projects as pj
from store import proposals as pr
from store.errors import StoreInvalidInput

TODAY = date(2026, 12, 8)


@pytest.fixture
def line(a):
    with a() as s:
        ln = lines.create(s, plants.create(s, "Projects plant").id, f"Filler {uuid.uuid4().hex[:6]}")
        m1 = machines.create(s, ln.id, "Filler", downtime_cost_per_hour=Decimal("400"))
        m2 = machines.create(s, ln.id, "Capper", downtime_cost_per_hour=Decimal("650"))
        m3 = machines.create(s, ln.id, "Labeller")
    return {"line": ln.id, "plant": ln.plant_id, "m1": m1.id, "m2": m2.id, "m3": m3.id}


def _new(s, line, **kw):
    base = dict(title="Servo capper retrofit", kind="retrofit", owner_name="Erin Walsh")
    return pj.create(s, line["line"], **{**base, **kw})


def test_create_get_list_and_roll_up(a, line):
    with a() as s:
        p = _new(s, line, sponsor="Olga Novak", budget=Decimal("25000"), kpi="oee", kpi_baseline=Decimal("70"),
                 kpi_target=Decimal("75"), start_date=date(2026, 12, 1), due_date=date(2027, 2, 1),
                 machine_ids=[line["m2"]])
        assert p.status == "idea" and p.kind == "retrofit" and p.machine_ids == [line["m2"]]
        assert pj.get(s, p.id).title == "Servo capper retrofit"
        q = _new(s, line, title="Guard fixture", kind="quick_fix")
        page = pj.list_projects(s, line_id=line["line"])
        assert {x.id for x in page.items} == {p.id, q.id} and page.items[0].line_name.startswith("Filler")
        assert [x.id for x in pj.list_projects(s, plant_id=line["plant"], status="idea").items] == sorted(
            [p.id, q.id])
        t = pj.totals(s, plant_id=line["plant"])
        assert t.by_status["idea"] == 2 and t.budget == Decimal("25000") and t.actual_cost == 0


def test_pagination(a, line):
    with a() as s:
        ids = [_new(s, line, title=f"P{i}").id for i in range(5)]
        first = pj.list_projects(s, line_id=line["line"], limit=2)
        second = pj.list_projects(s, line_id=line["line"], limit=2, cursor=first.next_cursor)
        assert len(first.items) == 2 and len(second.items) == 2 and first.next_cursor
        assert set(x.id for x in first.items + second.items) <= set(ids)


def test_validation(a, line):
    with a() as s:
        for bad in (dict(kind="hobby"), dict(title=""), dict(budget=Decimal("-1")), dict(kpi="mtbf"),
                    dict(start_date=date(2027, 1, 2), due_date=date(2027, 1, 1)), dict(owner_name=" "),
                    dict(kpi_target=Decimal("500"))):
            with pytest.raises(StoreInvalidInput):
                _new(s, line, **bad)
        with pytest.raises(StoreInvalidInput):                  # a machine of another line
            other = lines.create(s, line["plant"], "Other line")
            foreign = machines.create(s, other.id, "Foreign")
            _new(s, line, machine_ids=[foreign.id])
        with pytest.raises(StoreNotFound):
            pj.create(s, uuid.uuid4(), title="x", kind="retrofit", owner_name="E")


def test_status_flow_and_done_needs_a_day(a, line):
    with a() as s:
        p = _new(s, line)
        assert pj.set_status(s, p.id, "planned").status == "planned"
        assert pj.set_status(s, p.id, "in_progress").status == "in_progress"
        with pytest.raises(StoreInvalidInput):
            pj.set_status(s, p.id, "done")
        done = pj.set_status(s, p.id, "done", completed_on=TODAY)
        assert done.status == "done" and done.completed_on == TODAY
        res = pj.save_result(s, p.id, {"label": "improved"}, "project-impact-1")
        assert res.result == {"label": "improved"} and res.result_version == "project-impact-1"
        back = pj.set_status(s, p.id, "in_progress")            # reopening drops the old result
        assert back.completed_on is None and back.result is None
        with pytest.raises(StoreInvalidInput):
            pj.set_status(s, p.id, "finished")
        with pytest.raises(StoreInvalidInput):                  # a result belongs to a done project
            pj.save_result(s, p.id, {"label": "x"}, "v")


def test_update_fields(a, line):
    with a() as s:
        p = _new(s, line)
        u = pj.update(s, p.id, title="Capper retrofit", actual_cost=Decimal("18500"), sponsor=None,
                      machine_ids=[line["m1"], line["m2"]])
        assert u.title == "Capper retrofit" and u.actual_cost == Decimal("18500") and len(u.machine_ids) == 2
        assert pj.update(s, p.id, budget=None).budget is None
        with pytest.raises(StoreInvalidInput):
            pj.update(s, p.id, kind="nope")
        assert pj.delete(s, p.id) is True
        with pytest.raises(StoreNotFound):
            pj.get(s, p.id)


def test_links_are_references_not_copies(a, line):
    with a() as s:
        prop = pr.create(s, pr.ProposalIn(
            line_id=line["line"], machine_id=line["m2"], loss_key="m2|jam", loss_label="Capper jam",
            loss_minutes=600, loss_events=12, loss_window_days=28, horizon="long", category="retrofit",
            title="Servo capper", what="Replace the cam drive with a servo.", why="Jams", inputs={}, result={},
            calculator_version="payback-1"))
        p = _new(s, line)
        link = pj.add_link(s, p.id, "improvement_proposal", prop.id)
        assert link.title == "Servo capper" and link.kind == "improvement_proposal"
        assert pj.add_link(s, p.id, "improvement_proposal", prop.id).id == link.id          # once
        assert [x.ref_id for x in pj.list_links(s, p.id)] == [prop.id]
        with pytest.raises(StoreNotFound):
            pj.add_link(s, p.id, "roadmap_scenario", uuid.uuid4())
        with pytest.raises(StoreInvalidInput):
            pj.add_link(s, p.id, "poem", prop.id)
        count = s.conn.execute(text("select count(*) from improvement_proposal")).scalar_one()
        assert pj.remove_link(s, p.id, link.id) is True
        assert s.conn.execute(text("select count(*) from improvement_proposal")).scalar_one() == count
        assert pj.list_links(s, p.id) == []


def test_milestones_and_updates(a, line):
    with a() as s:
        p = _new(s, line)
        m2 = pj.add_milestone(s, p.id, "Install", date(2027, 1, 20))
        m1 = pj.add_milestone(s, p.id, "Order parts", date(2026, 12, 20))
        assert [m.title for m in pj.list_milestones(s, p.id)] == ["Order parts", "Install"]
        assert pj.update_milestone(s, m1.id, done_on=TODAY).done_on == TODAY
        assert pj.update_milestone(s, m1.id, done_on=None).done_on is None
        assert pj.update_milestone(s, m2.id, title="Install and test").title == "Install and test"
        assert pj.delete_milestone(s, m1.id) is True
        with pytest.raises(StoreInvalidInput):
            pj.add_milestone(s, p.id, "", date(2027, 1, 1))
        with pytest.raises(StoreNotFound):
            pj.add_milestone(s, uuid.uuid4(), "x", date(2027, 1, 1))
        pj.add_update(s, p.id, "note", "Parts ordered.")
        saved = pj.add_update(s, p.id, "summary", "Capper jams fell.", ai_drafted=True, ai_model="fake-model-1")
        assert saved.ai_drafted and saved.ai_model == "fake-model-1"
        assert [u.kind for u in pj.list_updates(s, p.id)] == ["summary", "note"]
        with pytest.raises(StoreInvalidInput):
            pj.add_update(s, p.id, "gossip", "x")


def test_line_downtime_cost_uses_linked_machines_else_the_line(a, line):
    with a() as s:
        assert pj.line_downtime_cost(s, line["line"], [line["m1"]]) == Decimal("400")
        assert pj.line_downtime_cost(s, line["line"], []) == Decimal("650")
        assert pj.line_downtime_cost(s, line["line"], [line["m3"]]) is None


def test_rls_hides_everything_from_other_tenants(a, b, line):
    with a() as s:
        p = _new(s, line)
        pj.add_milestone(s, p.id, "Install", date(2027, 1, 20))
        pj.add_update(s, p.id, "note", "secret")
    with b() as s:
        with pytest.raises(StoreNotFound):
            pj.get(s, p.id)
        assert pj.list_projects(s).items == []
        with pytest.raises(StoreNotFound):
            pj.add_milestone(s, p.id, "x", date(2027, 1, 1))
        with pytest.raises(StoreNotFound):
            pj.create(s, line["line"], title="x", kind="retrofit", owner_name="E")
        for table in ("project", "project_link", "project_milestone", "project_update"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
        with pytest.raises(Exception):                         # a write for tenant A's id is refused by RLS
            s.conn.execute(text("insert into project (id, tenant_id, line_id, title, kind, owner_name) values "
                                "(gen_random_uuid(), :t, :l, 'x', 'capex', 'E')"), {"t": uuid.uuid4(), "l": line["line"]})
