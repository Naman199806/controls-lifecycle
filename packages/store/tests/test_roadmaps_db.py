"""Roadmap repository (brief 99) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, plants
from store import roadmaps as rm
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

INPUTS = {"name": "Base", "start_year": 2027, "years": 2, "budgets": [10000, 20000], "must_do": [], "excluded": []}
RESULT = {"risk_now": 300, "risk_end": 120, "total_spend": {"low": 9000, "high": 12000}}


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Roadmap plant {tag}")
    return p, lines.create(s, p.id, f"Line {tag}")


def test_one_roadmap_per_line_and_estimates_upsert(a):
    with a() as s:
        _, ln = a_line(s)
        assert rm.get_for_line(s, ln.id) is None
        r = rm.get_or_create(s, ln.id)
        assert rm.get_or_create(s, ln.id).id == r.id and r.line_id == ln.id
        e = rm.set_estimate(s, r.id, "pkg-abc", cost=(20000, 35000), note="OEM quote Q-17")
        assert (e.cost, e.extra_cost, e.downtime_hours, e.note) == ((20000, 35000), None, None, "OEM quote Q-17")
        e = rm.set_estimate(s, r.id, "pkg-abc", extra_cost=(1000, 2000), downtime_hours=(4, 8))
        assert (e.cost, e.extra_cost, e.downtime_hours, e.note) == (None, (1000, 2000), (4, 8), None)
        rm.set_estimate(s, r.id, "pkg-def", cost=(1, 2))
        assert [x.package_key for x in rm.estimates(s, r.id)] == ["pkg-abc", "pkg-def"]
        assert rm.clear_estimate(s, r.id, "pkg-def") is True
        assert [x.package_key for x in rm.estimates(s, r.id)] == ["pkg-abc"]
        with pytest.raises(StoreInvalidInput):
            rm.set_estimate(s, r.id, "pkg-abc", cost=(5, 1))
        with pytest.raises(StoreInvalidInput):
            rm.set_estimate(s, r.id, "pkg-abc", cost=(-1, 1))
        with pytest.raises(StoreInvalidInput):
            rm.set_estimate(s, r.id, "", cost=(1, 1))


def test_scenarios_status_flow_with_approvals(a):
    with a() as s:
        _, ln = a_line(s)
        r = rm.get_or_create(s, ln.id)
        sc = rm.create_scenario(s, r.id, name="Base", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        assert (sc.status, sc.name, sc.inputs, sc.result, sc.summary) == ("draft", "Base", INPUTS, RESULT, None)
        sc2 = rm.create_scenario(s, r.id, name="Lean", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        assert [x.id for x in rm.list_scenarios(s, r.id)] == [sc.id, sc2.id]
        up = rm.update_scenario(s, sc.id, name="Base v2", inputs=INPUTS, result={**RESULT, "risk_end": 100},
                                calculator_version="roadmap-1.0")
        assert up.name == "Base v2" and up.result["risk_end"] == 100
        sm = rm.set_summary(s, sc.id, text="Migrating three racks over two years ...", model="fake-model-1",
                            cites=[{"id": "F1", "label": "Total spend (high)", "value": "12,000"}])
        assert sm.summary.startswith("Migrating") and sm.summary_cites[0]["id"] == "F1"
        ok = rm.decide(s, sc.id, "approved", note="CFO sign-off")
        assert ok.status == "approved"
        with pytest.raises(StoreInvalidTransition):
            rm.update_scenario(s, sc.id, name="x", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        with pytest.raises(StoreInvalidTransition):
            rm.decide(s, sc.id, "approved")
        assert rm.decide(s, sc.id, "withdrawn", note="Budget cut").status == "draft"
        assert rm.decide(s, sc2.id, "rejected", note="Too slow").status == "rejected"
        h = rm.approvals(s, sc.id)
        assert [(x.decision, x.note) for x in h] == [("approved", "CFO sign-off"), ("withdrawn", "Budget cut")]
        assert h[0].decided_by is not None
        with pytest.raises(StoreInvalidInput):
            rm.decide(s, sc.id, "maybe")
        assert rm.delete_scenario(s, sc2.id) is True
        assert [x.id for x in rm.list_scenarios(s, r.id)] == [sc.id]


def test_plant_roadmaps_pick_the_approved_or_latest_scenario(a):
    with a() as s:
        p, l1 = a_line(s)
        l2 = lines.create(s, p.id, "Line two")
        l3 = lines.create(s, p.id, "Line three (no roadmap)")
        r1, r2 = rm.get_or_create(s, l1.id), rm.get_or_create(s, l2.id)
        x = rm.create_scenario(s, r1.id, name="Approved", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        rm.create_scenario(s, r1.id, name="Later draft", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        rm.decide(s, x.id, "approved")
        rm.create_scenario(s, r2.id, name="Only draft", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        got = rm.plant_lines(s, p.id)
        # lines created in one transaction share created_at, so compare without relying on order
        assert {g.line_id: (g.scenario.name if g.scenario else None) for g in got} == {
            l1.id: "Approved", l2.id: "Only draft", l3.id: None}
        assert next(g for g in got if g.line_id == l1.id).line_name == l1.name


def test_rls_isolates_tenants(a, b):
    with a() as s:
        p, ln = a_line(s)
        r = rm.get_or_create(s, ln.id)
        rm.set_estimate(s, r.id, "pkg-abc", cost=(1, 2))
        sc = rm.create_scenario(s, r.id, name="Base", inputs=INPUTS, result=RESULT, calculator_version="roadmap-1.0")
        rm.decide(s, sc.id, "approved")
    with b() as s:
        assert rm.get_for_line(s, ln.id) is None
        with pytest.raises(StoreNotFound):
            rm.get_or_create(s, ln.id)                  # another tenant's line
        with pytest.raises(StoreNotFound):
            rm.get_scenario(s, sc.id)
        with pytest.raises(StoreNotFound):
            rm.set_estimate(s, r.id, "pkg-x", cost=(1, 2))
        with pytest.raises(StoreNotFound):
            rm.decide(s, sc.id, "withdrawn")
        with pytest.raises(StoreNotFound):
            rm.plant_lines(s, p.id)
        assert rm.estimates(s, r.id) == []
        for table in ("roadmap", "roadmap_package", "roadmap_scenario", "roadmap_approval"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0


def test_successor_parts_read_catalog_links_with_their_source(a, engine):
    from store import catalog, service_session

    tag = f"{uuid.uuid4().int % 10000:04d}"
    with service_session(engine) as svc:
        old = catalog.ensure_part(svc, "Rockwell Automation", f"1756-L6{tag}")
        new = catalog.ensure_part(svc, "Rockwell Automation", f"1756-L8{tag}")
        catalog.link_successor(svc, from_part_id=old, to_part_id=new, kind="needs_migration",
                               source_url="https://example.test/migration-guide")
    with a() as s:
        got = rm.successor_parts(s, [old, new])
        assert list(got) == [old]
        link = got[old][0]
        assert (link.catalog_number, link.manufacturer, link.kind, link.source_url) == (
            f"1756-L8{tag}", "Rockwell Automation", "needs_migration", "https://example.test/migration-guide")
        assert rm.successor_parts(s, []) == {}
