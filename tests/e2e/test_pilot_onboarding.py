"""E2E (brief 107): first line live in a day, and the pilot report that sells it.

Two scenarios:
  * always (CI): the plant's files, read by the real parsers (PLC project, storeroom CSV, Maximo work-order
    export), go through ``rules.line_health`` -> the report shows the discontinued / end-of-life parts with
    no spare and the repeat faults with their cost at the line's rate -> a person confirms a result -> the
    one-page pilot PDF carries it. Same files, same bytes.
  * with STORE_TEST_DATABASE_URL: the /onboard path through the API on Postgres with RLS (migration 0040):
    plant, line, machine -> the files through the existing importers (storeroom PUT, work-order import; the
    PLC project through the real L5X parser and the device store the ingest job uses) -> checklist ticks ->
    pilot with the line's cost of downtime -> review queue -> line health JSON / PDF / XLSX -> record and
    confirm a result -> pilot report PDF -> another tenant sees none of it.
Synthetic files only. No network, no LLM; nothing is written to a PLC, robot, HMI or CMMS.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

TODAY = date(2026, 12, 8)
SRC = "https://example.test/lifecycle/synthetic-pilot"
# What the synthetic lifecycle records say about the parts in sample_controller.L5X
LIFECYCLE = {"1756-ENBT": "discontinued", "1756-L61": "end_of_life", "1756-IB16": "active"}

# Storeroom: a spare CPU of the right series, no Ethernet bridge, input cards.
STOREROOM_CSV = (b"Part Number,Description,Mfr,On Hand,Bin\n"
                 b"1756-L61,ControlLogix CPU,Rockwell Automation,1,A-01-01\n"
                 b"1756-IB16/A,16pt DC input,Rockwell Automation,2,A-01-02\n")


def maximo(machine: str, tag: str = "") -> bytes:
    """CMMS export: a comms fault three times in the last 90 days, one older stop, one PM, one unknown asset."""
    return (
        "WONUM,DESCRIPTION,ASSETNUM,LOCATION,WORKTYPE,STATUS,REPORTDATE,ACTFINISH,FAILURECODE,ITEMNUM,DOWNTIME\n"
        f"WO{tag}-1,Comms loss on filler,{machine},L1,CM,CLOSE,2026-11-30 08:00,2026-11-30 10:00,COMMLOSS,,2\n"
        f"WO{tag}-2,Comms loss again,{machine},L1,CM,CLOSE,2026-11-12 14:00,2026-11-12 15:30,COMMLOSS,,1.5\n"
        f"WO{tag}-3,Comms loss,{machine},L1,CM,CLOSE,2026-10-02 06:00,2026-10-02 07:00,COMMLOSS,,1\n"
        f"WO{tag}-4,Lube PM,{machine},L1,PM,CLOSE,2026-11-20 07:00,2026-11-20 08:00,,,0\n"
        f"WO{tag}-5,Comms loss last spring,{machine},L1,CM,CLOSE,2026-05-02 06:00,2026-05-02 09:00,COMMLOSS,,3\n"
        f"WO{tag}-6,Jam,Ghost conveyor{tag},L1,CM,CLOSE,2026-11-29 06:00,2026-11-29 06:30,JAM,,0.5\n"
    ).encode()


# ---- always: the plant's files -> line health -> confirmed result -> pilot PDF --------------

def test_files_to_line_health_to_pilot_pdf():
    from parser import import_storeroom_csv, match_installed_base, parse_l5x
    from parser.workorders import import_work_orders_csv
    from rules import line_health as lh

    from api.reports.line_health import ResultRow, build_pilot_report, render_health_pdf, render_pilot_pdf

    plc = parse_l5x(L5X.read_bytes())
    machine = plc.controller_name or "Filler"
    items = import_storeroom_csv(STOREROOM_CSV).items
    matches = {m.device_name: m for m in match_installed_base(plc.devices, items)}
    parts = tuple(lh.PartIn(
        device_id=d.name, machine_id="m1", machine=machine, device_name=d.name, catalog_number=d.catalog_number,
        lifecycle_status=LIFECYCLE.get(d.catalog_number, "unknown"),
        lifecycle_source=SRC if d.catalog_number in LIFECYCLE else None,
        spares_on_shelf=matches[d.name].qty_available if matches[d.name].match_type == "exact" else 0)
        for d in plc.devices)
    wo = import_work_orders_csv(maximo(machine))
    assert wo.format == "maximo" and not wo.rejected
    orders = tuple(lh.WorkOrderIn(id=o.external_id, machine_id="m1" if o.asset_ref == machine else None,
                                  machine=o.asset_ref, opened_at=o.opened_at, closed_at=o.closed_at,
                                  failure_code=o.failure_code, description=o.description,
                                  downtime_minutes=o.downtime_minutes, type=o.type) for o in wo.orders)
    report = lh.line_health(lh.LineHealthInputs(
        line="Filler line 1", machines=(lh.MachineIn("m1", machine),), parts=parts, work_orders=orders,
        cost_per_hour=lh.DEFAULT_COST_PER_HOUR, cost_source=lh.DEFAULT_COST_SOURCE, as_of=TODAY,
        provided=frozenset({"plc", "spares", "work_orders"})))

    # parts with no spare: the discontinued Ethernet bridge (the EoL CPU has a spare on the shelf)
    assert (report.obsolete.installed, report.obsolete.no_spare) == (2, 1)
    assert report.obsolete.rows[0].catalog_number == "1756-ENBT" and report.obsolete.rows[0].spares_on_shelf == 0
    # repeat faults with cost: COMMLOSS 3 times in 90 days (the May stop is outside), 4.5 h x $25K
    f = report.faults.rows[0]
    assert (f.fault, f.occurrences, f.hours_lost, f.cost) == ("COMMLOSS", 3, 4.5, 112_500)
    assert f.evidence == ("work_order:WO-3", "work_order:WO-2", "work_order:WO-1")
    assert report.headline.text == ("1 discontinued or end-of-life part with no spare on a line that costs $25K an "
                                    "hour, and repeat faults cost 4.5 hours ($112.5K) in the last 90 days.")
    assert report.missing == ("robot_hmi", "manuals")
    pdf = render_health_pdf(report, plant="Akron", company="Pilot Plastics", labels={})
    assert pdf == render_health_pdf(report, plant="Akron", company="Pilot Plastics", labels={})

    # a person confirms "found 1 part"; the pilot PDF carries only confirmed results
    found = ResultRow(kind="parts_found", value=report.obsolete.no_spare, unit="parts",
                      summary="Found 1 discontinued part with no spare", confirmed=True, confirmed_on=TODAY,
                      evidence=report.obsolete.no_spare_evidence)
    waiting = ResultRow(kind="stop_avoided", value=6, unit="hours", summary="Avoided a 6-hour stop", confirmed=False,
                        confirmed_on=None, evidence=())
    rep = build_pilot_report(line="Filler line 1", plant="Akron", company="Pilot Plastics", start_date=date(2026, 9, 1),
                             goals=("Find parts with no spare",), cost_per_hour=25_000.0, cost_source="default",
                             baseline={"downtime_hours": 6.0, "mttr_hours": 2.0, "repeat_faults": 1},
                             now=report.kpis, results=(found, waiting), headline=report.headline.text,
                             report_date=TODAY)
    out = render_pilot_pdf(rep)
    assert out[:5] == b"%PDF-" and out == render_pilot_pdf(rep)
    assert b"Found 1 discontinued part with no spare" in out and b"Avoided a 6-hour stop" not in out


# ---- with a database: /onboard through the API ----------------------------------------------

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
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0040_pilot.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    from sqlalchemy import text

    out = []
    with engine.begin() as conn:
        for name in ("Design partner plant", "Other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def api(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import machines, pilot, plants, reports, storerooms_v3, work_orders

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plants.router, machines.router, storerooms_v3.router, work_orders.router, pilot.router)
    c.app.dependency_overrides[pilot.get_pilot_today] = lambda: TODAY
    c.app.dependency_overrides[reports.get_company_namer] = lambda: (lambda p: "Design Partner Foods")
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def test_onboard_a_line_through_the_api(api, engine, tenants):
    from parser import parse_l5x
    from store import catalog, devices, documents, service_session, tenant_session
    from v3_harness import principal

    c, who = api
    tag = uuid.uuid4().hex[:6]
    with service_session(engine) as s:
        for cat, status in LIFECYCLE.items():
            catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=cat, status=status,
                                     source_url=SRC)

    # 1. name the line (the cost of downtime comes with the pilot, below)
    plant = c.post("/plants", json={"name": f"Akron {tag}"}).json()["id"]
    line = c.post(f"/plants/{plant}/lines", json={"name": "Filler line 1"}).json()["id"]
    machine_name = f"Filler PLC {tag}"
    mid = c.post(f"/lines/{line}/machines", json={"name": machine_name}).json()["id"]
    ob = c.get(f"/lines/{line}/onboarding").json()
    assert ob["done"] == 0 and ob["ready_for_report"] is False and ob["cost_is_default"] is True

    # 2. drop files, one card each, through the existing importers
    plc = parse_l5x(L5X.read_bytes())               # what the ingest job does with the uploaded project
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        doc = documents.create(s, "l5x", "sample_controller.L5X", uuid.uuid4().hex * 2, 10, f"ref-{tag}")
        devices.upsert_from_ingest(s, uuid.UUID(mid), doc.id, plc.devices)
    room = c.post(f"/plants/{plant}/storerooms", json={"name": "Main crib"}).json()["id"]
    assert c.put(f"/storerooms/{room}/items", files={"file": ("crib.csv", STOREROOM_CSV, "text/csv")}).status_code == 200
    imp = c.post("/work-orders/import", files={"file": ("maximo.csv", maximo(machine_name, tag), "text/csv")})
    assert imp.status_code == 200, imp.text
    ob = c.get(f"/lines/{line}/onboarding").json()
    ticks = {x["key"]: x["done"] for x in ob["cards"]}
    assert ticks == {"plc": True, "robot_hmi": False, "manuals": False, "spares": True, "work_orders": True}
    assert ob["ready_for_report"] is True and ob["missing"] == ["robot_hmi", "manuals"]

    # pilot: the line's cost of downtime with its source, goals agreed up front, baseline captured
    p = c.post(f"/lines/{line}/pilot", json={"start_date": "2026-10-15", "cost_per_hour": 25000,
                                             "cost_source": "Plant controller, 2026 budget",
                                             "goals": ["Find parts with no spare", "Halve repeat comms faults"]})
    assert p.status_code == 201, p.text
    p = p.json()
    assert p["baseline"]["repeat_faults"] == 0 and p["baseline"]["downtime_hours"] == 1.0

    # 3. review queue: the asset the CMMS names that matches no machine, biggest impact first
    q = c.get(f"/lines/{line}/review-queue").json()["items"]
    assert any(i["kind"] == "machine" and i["label"] == f"Ghost conveyor{tag}" for i in q)

    # 4. line health: parts with no spare, repeat faults with their cost, every number cited
    h = c.get(f"/lines/{line}/health").json()
    assert (h["obsolete"]["installed"], h["obsolete"]["no_spare"]) == (2, 1)
    assert h["obsolete"]["rows"][0]["catalog_number"] == "1756-ENBT"
    assert h["obsolete"]["rows"][0]["lifecycle_source"] == SRC
    f = h["faults"]["rows"][0]
    assert (f["fault"], f["occurrences"], f["hours_lost"], f["cost"]) == ("COMMLOSS", 3, 4.5, 112500)
    assert sorted(h["labels"][e] for e in f["evidence"]) == [f"WO WO{tag}-1", f"WO WO{tag}-2", f"WO WO{tag}-3"]
    assert h["headline"]["template_id"] == "obsolete_no_spare_and_faults"
    assert "$112.5K" in h["headline"]["text"] and h["missing"] == ["robot_hmi", "manuals"]
    pdf = c.get(f"/lines/{line}/health", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content == c.get(f"/lines/{line}/health", params={"format": "pdf"}).content
    xlsx = c.get(f"/lines/{line}/health", params={"format": "xlsx"})
    assert xlsx.status_code == 200 and xlsx.content == c.get(f"/lines/{line}/health", params={"format": "xlsx"}).content

    # 5. pilot tracker: a person confirms "found 1 part"; it then counts in the pilot PDF
    r = c.post(f"/pilots/{p['id']}/results", json={
        "kind": "parts_found", "value": 1, "unit": "parts", "summary": "Found 1 discontinued part with no spare",
        "evidence_ids": h["obsolete"]["no_spare_evidence"]}).json()
    t = c.get(f"/pilots/{p['id']}/tracker").json()
    assert (t["confirmed"], t["waiting"]) == (0, 1)
    # rules.impact (brief 140): 15 Sep-14 Oct against 15 Oct-13 Nov. One comms stop each side (60 min, 90 min):
    # shown, but too few stops to compare, so no money line, and the check that says so travels with it.
    assert [(k["key"], k["baseline"], k["now"]) for k in t["compare"]] == [
        ("mttr_minutes", 60.0, 90.0), ("repeat_stops", 0.0, 0.0), ("downtime_minutes_per_month", 60.0, 90.0)]
    assert t["impact"]["status"] == "too_few_stops" and t["downtime_cost_change"] is None
    assert t["impact"]["cost"]["basis"] == "plant"
    before = c.get(f"/pilots/{p['id']}/report.pdf").content
    assert b"Found 1 discontinued part" not in before
    ok = c.post(f"/pilot-results/{r['id']}/confirm").json()
    assert ok["confirmed"] is True
    pdf = c.get(f"/pilots/{p['id']}/report.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert b"Found 1 discontinued part with no spare" in pdf.content
    assert pdf.content == c.get(f"/pilots/{p['id']}/report.pdf").content

    # another tenant sees none of it
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/lines/{line}/health").status_code == 404
    assert c.get(f"/pilots/{p['id']}/tracker").status_code == 404
    assert c.post(f"/pilot-results/{r['id']}/confirm").status_code == 404
