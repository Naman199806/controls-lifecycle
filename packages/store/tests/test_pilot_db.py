"""Pilot repository (brief 107) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser import Device, StoreroomItem
from store import devices, documents, lines, machines, plants, storeroom, work_orders
from store import pilot as pl
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, SINCE
    NOW = datetime.now(timezone.utc)
    SINCE = NOW - timedelta(days=90)


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Pilot plant {tag}")
    return p, lines.create(s, p.id, f"Filler line {tag}")


def pilot(s, **kw):
    _, ln = a_line(s)
    d = dict(start_date=date(2026, 12, 1), cost_per_hour=25000, cost_source="Plant finance 2026",
             goals=["Find parts with no spare", "Cut repeat faults"])
    d.update(kw)
    return ln, pl.create_pilot(s, ln.id, **d)


def test_create_get_and_one_pilot_per_line(a):
    with a() as s:
        ln, p = pilot(s, baseline={"downtime_hours": 12.5, "mttr_hours": 1.5, "repeat_faults": 4})
        assert (p.line_id, p.cost_per_hour, p.status) == (ln.id, 25000.0, "active")
        assert p.goals == ["Find parts with no spare", "Cut repeat faults"]
        assert p.baseline["downtime_hours"] == 12.5 and p.created_by is not None
        assert pl.get_pilot(s, p.id) == p == pl.pilot_for_line(s, ln.id)
        with pytest.raises(StoreInvalidTransition):
            pl.create_pilot(s, ln.id, start_date=date(2026, 12, 2), cost_per_hour=1, cost_source="x")
        with pytest.raises(StoreNotFound):
            pl.get_pilot(s, uuid.uuid4())
        _, other = a_line(s)
        assert pl.pilot_for_line(s, other.id) is None


def test_create_validates_inputs(a):
    with a() as s:
        _, ln = a_line(s)
        base = dict(start_date=date(2026, 12, 1), cost_per_hour=25000, cost_source="Finance")
        for bad in ({"cost_per_hour": -1}, {"cost_per_hour": "lots"}, {"cost_source": " "},
                    {"goals": ["x" * 201]}, {"goals": ["g"] * 11}, {"goals": "one string"},
                    {"baseline": {"downtime_hours": -2}}, {"baseline": {"mood": "good"}}):
            with pytest.raises(StoreInvalidInput):
                pl.create_pilot(s, ln.id, **{**base, **bad})
        with pytest.raises(StoreNotFound):
            pl.create_pilot(s, uuid.uuid4(), **base)


def test_update_and_baseline_and_list(a):
    with a() as s:
        _, p = pilot(s)
        p2 = pl.update_pilot(s, p.id, cost_per_hour=18000, cost_source="Line 1 P&L", goals=["One goal"])
        assert (p2.cost_per_hour, p2.cost_source, p2.goals) == (18000.0, "Line 1 P&L", ["One goal"])
        with pytest.raises(StoreInvalidInput):
            pl.update_pilot(s, p.id, status="paused")
        p3 = pl.set_baseline(s, p.id, {"downtime_hours": 9.0, "mttr_hours": None, "repeat_faults": 2,
                                       "captured_at": NOW.isoformat(), "source": "work_orders"})
        assert p3.baseline["repeat_faults"] == 2
        _, newer = pilot(s)
        page = pl.list_pilots(s, limit=1)
        assert page.items[0].id == newer.id and page.next_cursor
        assert p.id in [x.id for x in pl.list_pilots(s, cursor=page.next_cursor, limit=200).items]


def test_results_need_a_person_to_confirm(a):
    with a() as s:
        _, p = pilot(s)
        r = pl.add_result(s, p.id, kind="parts_found", value=14, unit="parts",
                          summary="Found 14 discontinued parts with no spare", evidence_ids=["device:1", "device:1", "device:2"])
        assert (r.confirmed, r.evidence_ids, r.value) == (False, ["device:1", "device:2"], 14.0)
        assert pl.list_results(s, p.id, confirmed_only=True) == []
        c = pl.confirm_result(s, r.id)
        assert c.confirmed and c.confirmed_by is not None and c.confirmed_at is not None
        with pytest.raises(StoreInvalidTransition):
            pl.confirm_result(s, r.id)
        with pytest.raises(StoreInvalidTransition):
            pl.delete_result(s, r.id)
        r2 = pl.add_result(s, p.id, kind="stop_avoided", value=6, unit="hours", summary="Avoided a 6-hour stop")
        pl.delete_result(s, r2.id)
        assert [x.id for x in pl.list_results(s, p.id)] == [r.id]
        for bad in ({"kind": "vibes"}, {"unit": "smiles"}, {"value": -1}, {"summary": ""},
                    {"evidence_ids": [f"device:{i}" for i in range(201)]}):
            args = dict(kind="other", value=1, unit="count", summary="ok")
            with pytest.raises(StoreInvalidInput):
                pl.add_result(s, p.id, **{**args, **bad})


def test_rls_other_tenant_sees_nothing(a, b):
    with a() as s:
        ln, p = pilot(s)
        r = pl.add_result(s, p.id, kind="parts_found", value=3, unit="parts", summary="3 parts")
    with b() as s:
        with pytest.raises(StoreNotFound):
            pl.get_pilot(s, p.id)
        with pytest.raises(StoreNotFound):
            pl.get_result(s, r.id)
        with pytest.raises(StoreNotFound):
            pl.confirm_result(s, r.id)
        with pytest.raises(StoreNotFound):
            pl.create_pilot(s, ln.id, start_date=date(2026, 12, 1), cost_per_hour=1, cost_source="x")
        assert pl.pilot_for_line(s, ln.id) is None
        assert p.id not in [x.id for x in pl.list_pilots(s, limit=200).items]
        assert s.conn.execute(text("select count(*) from pilot_result")).scalar_one() == 0
    with a() as s:
        assert pl.get_result(s, r.id).confirmed is False


def test_result_cannot_point_at_another_tenants_pilot(a, b, svc):
    with a() as s:
        _, p = pilot(s)
    with b() as s:
        with pytest.raises(Exception):
            s.conn.execute(text("insert into pilot_result (id, tenant_id, pilot_id, kind, value, unit, summary) "
                                "values (:id, :t, :p, 'other', 1, 'count', 'x')"),
                           {"id": uuid.uuid4(), "t": s.tenant_id, "p": p.id})


def dev(name, cat, series, **kw):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=f"{cat}/{series}",
                  vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None, keying=None, **kw)


def _seed_line(s):
    p, ln = a_line(s)
    tag = ln.id.hex[:6]
    fill = machines.create(s, ln.id, f"Filler {tag}")
    cap = machines.create(s, ln.id, f"Capper {tag}")
    doc = documents.create(s, "l5x", "line1.L5X", uuid.uuid4().hex * 2, 10, f"ref-{uuid.uuid4().hex}")
    devices.upsert_from_ingest(s, fill.id, doc.id, [
        dev("ENBT", "1756-ENBT", "A"), dev("CPU", "1756-L61", "B", is_controller=True)])
    room = storeroom.create(s, "Crib", plant_id=p.id)
    storeroom.replace_items(s, room.id, [StoreroomItem(
        catalog_number="1756-L61", raw_catalog_number="1756-L61", series=None, description=None,
        manufacturer="Rockwell Automation", qty_on_hand=1, bin_location="A1", min_qty=None, unit_cost=None)])
    day = (NOW - timedelta(days=3)).strftime("%Y-%m-%d")
    old = (NOW - timedelta(days=200)).strftime("%Y-%m-%d")
    work_orders.import_csv(
        s, (f"Ticket,Opened,Machine,Kind,Minutes down,Code\n"
            f"T1-{ln.id.hex[:6]},{day},Filler {tag},repair,120,E-101\n"
            f"T2-{ln.id.hex[:6]},{day},Filler {tag},repair,60,E-101\n"
            f"T3-{ln.id.hex[:6]},{old},Filler {tag},repair,600,E-101\n"
            f"T4-{ln.id.hex[:6]},{day},Ghost press {ln.id.hex[:6]},repair,45,X\n").encode(), "cmms.csv",
        column_map={"external_id": "Ticket", "opened_at": "Opened", "asset_ref": "Machine", "type": "Kind",
                    "downtime_minutes": "Minutes down", "failure_code": "Code"})
    return p, ln, fill, cap


def test_line_facts_counts_orders_and_review_queue(a, b):
    with a() as s:
        p, ln, fill, cap = _seed_line(s)
        facts = {m.name.split()[0]: m for m in pl.line_machines(s, ln.id)}
        assert set(facts) == {"Filler", "Capper"}
        assert (facts["Filler"].pm_tasks, facts["Filler"].manuals, facts["Filler"].fault_codes) == (0, 0, 0)

        orders = pl.line_work_orders(s, ln.id, since=SINCE, until=NOW + timedelta(days=1))
        assert sorted((o.machine_id, o.failure_code, o.downtime_minutes) for o in orders) == [
            (fill.id, "E-101", 60), (fill.id, "E-101", 120)]
        assert all(o.type == "corrective" for o in orders)

        c = pl.onboarding_counts(s, ln.id)
        assert (c.machines, c.plc_devices, c.plc_files, c.storerooms, c.spare_items) == (2, 2, 1, 1, 1)
        assert c.work_orders == 3 and c.work_order_imports >= 1 and c.unmatched_work_orders >= 1
        assert (c.robot_files, c.hmi_alarms, c.manuals) == (0, 0, 0)

        q = pl.review_queue(s, ln.id, since=SINCE)
        ghost = [i for i in q if i.label == f"Ghost press {ln.id.hex[:6]}"]
        assert ghost and ghost[0].kind == "machine" and ghost[0].impact_minutes == 45
        assert [i.impact_minutes for i in q] == sorted((i.impact_minutes for i in q), reverse=True)
    with b() as s:
        with pytest.raises(StoreNotFound):
            pl.line_machines(s, ln.id)
        with pytest.raises(StoreNotFound):
            pl.onboarding_counts(s, ln.id)
        with pytest.raises(StoreNotFound):
            pl.review_queue(s, ln.id, since=SINCE)
