"""Pilot routes (brief 107) on a real Postgres with RLS: onboarding checklist, pilot + baseline, review queue,
line health report (json / pdf / xlsx, stable bytes), results a person confirms, one-page pilot report.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Data is synthetic.
"""
from __future__ import annotations

import io
import os
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 8)
SRC = "https://example.test/lifecycle/synthetic"


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.pilot')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0040_pilot.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Pilot Tenant A", "Pilot Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


def _dev(name, cat, series, **kw):
    from parser import Device

    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=f"{cat}/{series}",
                  vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None, keying=None, **kw)


@pytest.fixture(scope="module")
def line(engine, tenants):
    """One line: a PLC with 3 parts (2 obsolete, 1 of them with a spare), a storeroom, work orders."""
    from parser import StoreroomItem
    from store import (catalog, devices, documents, lines, machines, plants, service_session, storeroom,
                       tenant_session, work_orders)

    tag = uuid.uuid4().hex[:6].upper()
    enbt, l61, ib16 = f"1756-EN{tag}", f"1756-L6{tag}", f"1756-IB{tag}"
    with service_session(engine) as s:
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=enbt, status="discontinued",
                                 source_url=SRC)
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=l61, status="end_of_life",
                                 source_url=SRC)
        catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=ib16, status="active",
                                 source_url=SRC)
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"Akron {tag}")
        ln = lines.create(s, p.id, "Filler line 1")
        fill = machines.create(s, ln.id, f"Filler {tag}")
        machines.create(s, ln.id, f"Capper {tag}")
        doc = documents.create(s, "l5x", "line1.L5X", uuid.uuid4().hex * 2, 10, f"ref-{uuid.uuid4().hex}")
        devices.upsert_from_ingest(s, fill.id, doc.id, [_dev("ENBT", enbt, "A"), _dev("CPU", l61, "B",
                                                                                         is_controller=True),
                                                        _dev("IN1", ib16, "C")])
        room = storeroom.create(s, "Crib", plant_id=p.id)
        storeroom.replace_items(s, room.id, [StoreroomItem(
            catalog_number=l61, raw_catalog_number=f"{l61}/B", series="B", description=None,
            manufacturer="Rockwell Automation", qty_on_hand=1, bin_location="A1", min_qty=None, unit_cost=None)])
        recent = [(TODAY - timedelta(days=d)).isoformat() for d in (3, 10, 20)]
        before = "2026-08-20"          # in the baseline window (30 days before the start), not in "now"
        csv = "Ticket,Opened,Machine,Kind,Minutes down,Code\n" + "".join(
            f"{tag}-{i},{d},Filler {tag},repair,{m},E-101\n" for i, (d, m) in enumerate(zip(recent, (120, 60, 30)))
        ) + f"{tag}-8,{before},Filler {tag},repair,300,E-101\n{tag}-9,{before},Filler {tag},repair,300,E-101\n" \
            f"{tag}-X,{recent[0]},Ghost {tag},repair,45,X\n"
        work_orders.import_csv(s, csv.encode(), "cmms.csv", column_map={
            "external_id": "Ticket", "opened_at": "Opened", "asset_ref": "Machine", "type": "Kind",
            "downtime_minutes": "Minutes down", "failure_code": "Code"})
    return {"line": str(ln.id), "plant": str(p.id), "tag": tag, "fill": str(fill.id)}


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import pilot, reports

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(pilot.router)
    c.app.dependency_overrides[pilot.get_pilot_today] = lambda: TODAY
    c.app.dependency_overrides[reports.get_company_namer] = lambda: (lambda p: "Pilot Plastics")
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def test_layout_lists_cards_and_says_we_never_write_back(client):
    c, _ = client
    lay = c.get("/pilot/layout").json()
    assert [x["key"] for x in lay["cards"]] == ["plc", "robot_hmi", "manuals", "spares", "work_orders"]
    assert all("never write" in x["never_writes"] for x in lay["cards"])
    assert lay["default_cost_per_hour"] == 25000 and lay["default_cost_source"]


def test_onboarding_checklist_ticks_what_arrived(client, line):
    c, _ = client
    ob = c.get(f"/lines/{line['line']}/onboarding").json()
    done = {x["key"]: x["done"] for x in ob["cards"]}
    assert done == {"plc": True, "robot_hmi": False, "manuals": False, "spares": True, "work_orders": True}
    assert ob["missing"] == ["robot_hmi", "manuals"] and ob["ready_for_report"] is True
    assert ob["cost_is_default"] is True and ob["cost_per_hour"] == 25000 and ob["machines"] == 2


def test_pilot_lifecycle_report_and_results(client, line, tenants):
    from v3_harness import principal

    c, who = client
    lid = line["line"]
    r = c.post(f"/lines/{lid}/pilot", json={"start_date": "2026-09-15", "cost_per_hour": 30000,
                                            "cost_source": "Akron finance, 2026 budget",
                                            "goals": ["Find parts with no spare", "Cut repeat faults"]})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["baseline"]["downtime_hours"] == 10.0 and p["baseline"]["repeat_faults"] == 1
    assert c.post(f"/lines/{lid}/pilot", json={}).status_code == 409
    assert c.get(f"/lines/{lid}/pilot").json()["id"] == p["id"]
    assert c.patch(f"/pilots/{p['id']}", json={"cost_per_hour": -5}).status_code == 422

    h = c.get(f"/lines/{lid}/health").json()
    assert (h["obsolete"]["installed"], h["obsolete"]["no_spare"]) == (2, 1)
    assert h["obsolete"]["rows"][0]["device_name"] == "ENBT" and h["obsolete"]["rows"][0]["lifecycle_source"] == SRC
    fault = h["faults"]["rows"][0]
    assert (fault["fault"], fault["occurrences"], fault["hours_lost"], fault["cost"]) == ("E101", 3, 3.5, 105000)
    assert all(h["labels"][e].startswith("WO ") for e in fault["evidence"])
    assert h["headline"]["template_id"] == "obsolete_no_spare_and_faults"
    assert h["headline"]["text"].startswith("1 discontinued or end-of-life part with no spare on a line that costs $30K")
    assert h["cost_source"] == "Akron finance, 2026 budget"
    assert [g["machine"] for g in h["pm_gaps"]] == [f"Filler {line['tag']}"]

    pdf1, pdf2 = (c.get(f"/lines/{lid}/health", params={"format": "pdf"}) for _ in range(2))
    assert pdf1.headers["content-type"] == "application/pdf" and pdf1.content == pdf2.content
    assert "racklore-line-health-" in pdf1.headers["content-disposition"]
    x1, x2 = (c.get(f"/lines/{lid}/health", params={"format": "xlsx"}).content for _ in range(2))
    assert x1 == x2 and x1[:2] == b"PK"

    q = c.get(f"/lines/{lid}/review-queue").json()
    ghost = next(i for i in q["items"] if i["label"] == f"Ghost {line['tag']}")
    assert ghost["kind"] == "machine" and ghost["impact_hours"] == 0.75 and ghost["impact_cost"] == 22500

    res = c.post(f"/pilots/{p['id']}/results", json={
        "kind": "parts_found", "value": 1, "unit": "parts", "summary": "Found 1 discontinued part with no spare",
        "evidence_ids": h["obsolete"]["no_spare_evidence"]}).json()
    assert res["confirmed"] is False
    t = c.get(f"/pilots/{p['id']}/tracker").json()
    assert (t["confirmed"], t["waiting"]) == (0, 1)
    # rules.impact (brief 140): 16 Aug-14 Sep against 15 Sep-14 Oct. Two stops in the baseline (300 min each, same
    # fault on the same machine the same day = 1 repeat), none in the pilot: too few to compare, so no money line.
    assert [x["key"] for x in t["compare"]] == ["mttr_minutes", "repeat_stops", "downtime_minutes_per_month"]
    assert [(x["baseline"], x["now"]) for x in t["compare"]] == [(300.0, None), (1.0, 0.0), (600.0, 0.0)]
    assert t["downtime_cost_change"] is None
    im = t["impact"]
    assert im["status"] == "too_few_stops" and im["source"] == "work_orders"
    assert (im["baseline"]["start"], im["pilot"]["end"]) == ("2026-08-16", "2026-10-14")
    assert im["cost"]["basis"] == "plant" and im["cost"]["citation"] == "Akron finance, 2026 budget"
    assert any(c["key"] == "min_sample" and not c["ok"] for c in im["checks"])

    ok = c.post(f"/pilot-results/{res['id']}/confirm").json()
    assert ok["confirmed"] is True and ok["confirmed_by"] == tenants[0][1]
    assert c.post(f"/pilot-results/{res['id']}/confirm").status_code == 409
    assert c.delete(f"/pilot-results/{res['id']}").status_code == 409

    a = c.get(f"/pilots/{p['id']}/report.pdf")
    assert a.status_code == 200 and a.content[:5] == b"%PDF-" and a.content == c.get(f"/pilots/{p['id']}/report.pdf").content
    assert b"Found 1 discontinued part with no spare" in a.content

    # Another tenant sees none of it
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    for url in (f"/lines/{lid}/onboarding", f"/lines/{lid}/health", f"/lines/{lid}/pilot", f"/pilots/{p['id']}/tracker",
                f"/pilots/{p['id']}/report.pdf", f"/lines/{lid}/review-queue"):
        assert c.get(url).status_code == 404, url
    assert c.post(f"/pilot-results/{res['id']}/confirm").status_code == 404
    assert c.get("/pilots").json()["items"] == []


def test_health_xlsx_has_every_section(client, line):
    from openpyxl import load_workbook

    c, _ = client
    wb = load_workbook(io.BytesIO(c.get(f"/lines/{line['line']}/health", params={"format": "xlsx"}).content))
    assert wb.sheetnames == ["Summary", "Obsolete parts", "Repeat faults", "PM gaps", "Knowledge gaps", "Method"]


def test_confirmed_result_fills_the_plan_criterion_and_a_referral_cobrands(engine, client, line, tenants):
    """Briefs 107 + 115: the tracker's confirmed result becomes evidence on the line's active pilot plan;
    a plant referred by its integrator gets a co-branded line health report."""
    from store import plans, tenant_session

    c, _ = client
    lid = line["line"]
    got = c.get(f"/lines/{lid}/pilot")
    p = got.json() if got.status_code == 200 else c.post(f"/lines/{lid}/pilot", json={"cost_per_hour": 30000}).json()
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        plan = plans.create_plan(s, plant_id=uuid.UUID(line["plant"]), line_id=uuid.UUID(lid), kind="pilot", lines=1,
                                 start_date=date(2027, 1, 4), end_date=date(2027, 2, 2), amount=0, currency="USD",
                                 calculator_version="test")
        plans.set_criteria(s, plan.id, [("discontinued_no_spare", 1.0), ("stop_hours_avoided", 4.0)])
        plans.set_status(s, plan.id, "active")
    res = c.post(f"/pilots/{p['id']}/results", json={"kind": "stop_avoided", "value": 6, "unit": "hours",
                                                     "summary": "Avoided a 6-hour stop"}).json()
    assert c.post(f"/pilot-results/{res['id']}/confirm").status_code == 200
    with tenant_session(engine, tid, uid) as s:
        crit = {x.criterion: x for x in plans.criteria(s, plan.id)}
    hours = crit["stop_hours_avoided"]
    assert hours.observed == 6.0 and hours.met is None
    assert [(e["text"], e["ref"]) for e in hours.evidence] == [
        ("Pilot tracker, confirmed result: Avoided a 6-hour stop", f"pilot_result:{res['id']}")]
    assert crit["discontinued_no_spare"].evidence == []

    plain = c.get(f"/lines/{lid}/health", params={"format": "pdf"}).content
    assert b"Prepared with" not in plain
    with tenant_session(engine, tid, uid) as s:
        plans.set_referral(s, uuid.UUID(line["plant"]), integrator="Northwind Controls")
    co = c.get(f"/lines/{lid}/health", params={"format": "pdf"}).content
    assert b"Prepared with Northwind Controls, your system integrator, and Racklore" in co
