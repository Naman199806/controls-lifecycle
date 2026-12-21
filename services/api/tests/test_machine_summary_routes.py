"""Machine summary (brief 309): role trimming from the access matrix, the sections and the 5 s cache.

The role tests need no database. The route tests run on a real Postgres (all migrations, RLS) and skip without
STORE_TEST_DATABASE_URL. Synthetic sample data only."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from api.routes import machine_summary as routes

REPO = Path(__file__).resolve().parents[3]
FIRST = {"identity", "live", "stop", "what_to_do"}
TECH = FIRST | {"data_points", "alarms", "controls", "maintenance", "spares", "documents"}
FULL_FIRST = TECH | {"process"}


def _facts(department=None, level=None, persona=None, org=True, admin=False):
    return SimpleNamespace(department=department, level=level, persona=persona, org_configured=org, admin=admin,
                           has_reports=False, contribution_off=False)


@pytest.mark.parametrize("facts, member, role", [
    (_facts("production", "individual"), None, "operator"),
    (_facts("quality", "individual"), None, "operator"),
    (_facts(), None, "operator"),                                      # org chart, no position
    (_facts("maintenance", "individual"), None, "technician"),
    (_facts("controls", "lead"), None, "technician"),
    (_facts("production", "lead"), None, "engineer"),
    (_facts("process_engineering", "individual"), None, "engineer"),
    (_facts("maintenance", "manager"), None, "engineer"),
    (_facts("production", "individual", admin=True), None, "engineer"),
    (_facts("production", "individual"), "engineer", "operator"),      # the org chart wins over line membership
    (_facts(org=False), "operator", "operator"),
    (_facts(org=False), "maintenance", "technician"),
    (_facts(org=False), "owner", "engineer"),
    (_facts(org=False, persona="maintenance"), None, "technician"),
    (_facts(org=False), None, "engineer"),                             # nothing to derive from
])
def test_role_from_the_access_matrix(facts, member, role):
    assert routes.role_from(facts, member) == role


def test_each_role_gets_its_sections_only():
    assert set(routes.SECTIONS["operator"]) == FIRST
    assert set(routes.SECTIONS["technician"]) == TECH
    assert set(routes.SECTIONS["engineer"]) == FULL_FIRST | {"oee_trend", "losses"}


def test_cache_expires_after_its_ttl():
    now = [100.0]
    c = routes.TtlCache(ttl=5, clock=lambda: now[0], max_size=2)
    c.put(("a",), 1)
    now[0] += 4.9
    assert c.get(("a",)) == 1
    now[0] += 0.2
    assert c.get(("a",)) is None
    c.put(("b",), 2), c.put(("c",), 3), c.put(("d",), 4)
    assert c.get(("d",)) == 4                                          # full: emptied, never grows without bound


def test_day_start_is_clamped():
    now = datetime(2026, 12, 20, 15, tzinfo=timezone.utc)
    midnight = now.replace(hour=0)
    assert routes._day_start(None, now) == midnight
    assert routes._day_start(now - timedelta(days=30), now) == midnight
    assert routes._day_start(datetime(2026, 12, 19, 18, 30), now) == datetime(2026, 12, 19, 18, 30, tzinfo=timezone.utc)


# ---- on a database ------------------------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _seed(engine):
    """Two tenants, one with an operator, a technician and an engineer on a line with a stopped, fully known machine."""
    from store import lines, machines, plants, tenant_session

    ids: dict[str, str] = {}
    with engine.begin() as conn:
        for who in ("operator", "technician", "engineer", "stranger"):
            ids[who] = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": ids[who]})
        for key in ("t", "other"):
            ids[key] = str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                                        {"n": f"Card {key} {uuid.uuid4().hex[:6]}"}).scalar_one())
        for who, tenant, role in (("operator", "t", "member"), ("technician", "t", "member"),
                                  ("engineer", "t", "owner"), ("stranger", "other", "owner")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": ids[tenant], "u": ids[who], "r": role})
    with tenant_session(engine, ids["t"], ids["engineer"]) as s:
        plant = plants.create(s, "Sample plant")
        line = lines.create(s, plant.id, "Sample filler line")
        machine = machines.create(s, line.id, "Sample filler", criticality=1, oem="Sample OEM", model="F-100")
    ids.update(plant=str(plant.id), line=str(line.id), m=str(machine.id))
    now = datetime.now(timezone.utc)
    p = {"t": ids["t"], "m": ids["m"], "l": ids["line"], "p": ids["plant"], "now": now,
         "h1": now - timedelta(hours=1), "h3": now - timedelta(hours=3), "d2": now - timedelta(days=2),
         "d40": now - timedelta(days=40), "m10": now - timedelta(minutes=10)}
    statements = [
        "insert into line_member (id, tenant_id, line_id, user_id, role, display_name) values"
        f" (gen_random_uuid(), :t, :l, '{ids['operator']}', 'operator', 'Op'),"
        f" (gen_random_uuid(), :t, :l, '{ids['technician']}', 'maintenance', 'Tech')",
        "update machine set external_id = 'AS-0042', serial_number = 'SN-7', source_format = 'maximo' where id = :m",
        "insert into live_source (id, tenant_id, kind, machine_id, tag_map, last_seen, state, state_since,"
        " state_reason_code, state_reason_text) values (gen_random_uuid(), :t, 'opcua', :m,"
        " '{\"Line.Speed\": \"bpm\"}', :now, 'faulted', :m10, 'E-101', 'Infeed jam')",
        "insert into connection (id, tenant_id, line_id, kind, endpoint_label) values"
        " (cast(:m as uuid), :t, :l, 'opcua', 'Sample PLC')",
        "insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, last_value, last_seen) values"
        " (gen_random_uuid(), :t, :m, 'Line.Speed', :m, 'speed', '118.5', :now)",
        "insert into production_run (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, good_count,"
        " scrap_count, ideal_cycle_seconds) values (:t, :l, :m, 'today', :h3, :h1, 5000, 50, 1.0),"
        " (:t, :l, :m, 'before', :d2, :d2 + interval '1 hour', 3000, 10, 1.0)",
        "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code)"
        " values (:t, :l, :m, 'old', :d2, :d2 + interval '20 minutes', 'E-101')",
        "insert into incident (id, tenant_id, machine_id, line_id, title, status, fault_code, started_at, resolved_at,"
        " fix_text) values (gen_random_uuid(), :t, :m, :l, 'Jam', 'resolved', 'e-101', :d2, :d2,"
        " 'Cleared the infeed starwheel')",
        "insert into alarm_event (id, tenant_id, machine_id, event_id, source, alarm_key, kind, ts, alarm_text) values"
        " (gen_random_uuid(), :t, :m, 'event-0001', 'csv', 'A1', 'raised', :h3, 'Guard open'),"
        " (gen_random_uuid(), :t, :m, 'event-0002', 'csv', 'A1', 'cleared', :h1, 'Guard open'),"
        " (gen_random_uuid(), :t, :m, 'event-0003', 'csv', 'A2', 'raised', :m10, 'Jam at infeed')",
        "insert into device (tenant_id, machine_id, raw_catalog_number, name, firmware, slot, source, is_controller)"
        " values (:t, :m, '1756-L83E', 'PLC', '33.11', 0, 'manual', true)",
        "insert into work_order (tenant_id, machine_id, external_id, description, wo_type, opened_at) values"
        " (:t, :m, 'WO-9', 'Replace guide rail', 'corrective', :d2)",
        "insert into pm_task (id, tenant_id, machine_id, line_id, title, interval_days, source, last_done_at) values"
        " (gen_random_uuid(), :t, :m, :l, 'Grease starwheel', 30, 'person', :d40)",
        "insert into machine_part (id, tenant_id, machine_id, raw_catalog_number, catalog_number, qty_installed, critical)"
        " values (gen_random_uuid(), :t, :m, 'BRG-6204', 'BRG-6204', 2, true)",
        "insert into spare_stock (id, tenant_id, plant_id, raw_catalog_number, catalog_number, on_hand, min_qty) values"
        " (gen_random_uuid(), :t, :p, 'BRG-6204', 'BRG-6204', 1, 4)",
        "insert into machine_record_document (id, tenant_id, machine_id, kind, title, reference) values"
        " (gen_random_uuid(), :t, :m, 'manual', 'Sample filler manual', 'Cabinet 3')",
        "insert into machine_record_fault_code (id, tenant_id, machine_id, code, meaning, usual_fix) values"
        " (gen_random_uuid(), :t, :m, 'E-101', 'Infeed jam', 'Check the starwheel')",
        "insert into process_parameter (id, tenant_id, machine_id, name, unit, lsl, usl, last_value, last_ts) values"
        " (gen_random_uuid(), :t, :m, 'Fill weight', 'g', 495, 505, 510, :now)",
    ]
    with engine.begin() as conn:
        for sql in statements:
            conn.execute(text(sql), p)
    return ids


@pytest.fixture(scope="module")
def world(engine):
    return _seed(engine)


@pytest.fixture
def as_(engine, world, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    client, who = make_client(routes.router)
    routes.cache.clear(), routes.roles.clear(), routes.people.clear()

    def go(name, tenant="t"):
        who.current = principal(tenant=world[tenant], user=world[name], scopes=frozenset({"plant:read"}))
        return client

    return go


def _get(client, world, **params):
    r = client.get(f"/machines/{world['m']}/summary", params={"for": "card", **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_operator_never_receives_more_than_their_four_sections(as_, world):
    first = _get(as_("operator"), world)
    assert first["role"] == "operator" and set(first["sections"]) == FIRST and first["later"] == []
    assert "maintenance" not in first["sections"]
    assert _get(as_("operator"), world, part="later")["sections"] == {}
    s = first["sections"]
    assert s["identity"]["asset_number"] == "AS-0042" and s["identity"]["serial_number"] == "SN-7"
    assert s["identity"]["source"] == "CMMS asset import"
    assert s["live"]["state"] == "faulted" and s["live"]["speed"] == 118.5 and s["live"]["speed_unit"] == "bpm"
    assert s["live"]["stale"] is False and s["live"]["age_seconds"] < 120
    assert s["stop"]["active"] and s["stop"]["fault_code"] == "E-101" and s["stop"]["reason_text"] == "Infeed jam"
    assert s["what_to_do"]["fix"] == "Cleared the infeed starwheel" and s["what_to_do"]["fix_source"] == "incident"
    assert all(section["source"] for section in s.values())


def test_technician_gets_the_floor_detail_but_no_losses(as_, world):
    first = _get(as_("technician"), world)
    assert first["role"] == "technician" and set(first["sections"]) == TECH and first["later"] == []
    s = first["sections"]
    assert s["data_points"]["points"][0]["unit"] == "bpm"
    assert [a["code"] for a in s["alarms"]["active"]] == ["A2"]
    assert [a["code"] for a in s["alarms"]["recent"]] == ["A2", "A1"]
    assert s["controls"]["modules"][0]["firmware"] == "33.11"
    assert s["controls"]["modules"][0]["lifecycle"] == "unknown"       # nothing in the library: never guessed
    assert s["maintenance"]["open_count"] == 1 and s["maintenance"]["open"][0]["number"] == "WO-9"
    assert s["maintenance"]["next_pm"]["title"] == "Grease starwheel"
    assert s["spares"]["items"][0] == {"catalog_number": "BRG-6204", "installed": 2, "on_hand": 1, "min_qty": 4,
                                       "below_min": True, "description": None}
    assert s["documents"]["fault_code_count"] == 1 and s["documents"]["documents"][0]["kind"] == "manual"


def test_engineer_gets_everything_with_the_slow_part_second(as_, world):
    client = as_("engineer")
    first = _get(client, world)
    assert first["role"] == "engineer" and set(first["sections"]) == FULL_FIRST
    assert first["later"] == ["oee_trend", "losses"]
    assert first["sections"]["process"]["parameters"][0]["in_spec"] is False
    later = _get(client, world, part="later")
    assert set(later["sections"]) == {"oee_trend", "losses"} and later["later"] == []
    assert later["sections"]["losses"]["items"][0]["reason"] == "E-101"
    assert later["sections"]["oee_trend"]["days"]


def test_answers_are_cached_for_five_seconds(as_, world, engine, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(routes.cache, "clock", lambda: now[0])
    client = as_("technician")
    before = _get(client, world)["sections"]["maintenance"]["open_count"]
    with engine.begin() as conn:
        conn.execute(text("insert into work_order (tenant_id, machine_id, description, wo_type) "
                          "values (:t, :m, 'Another', 'other')"), {"t": world["t"], "m": world["m"]})
    assert _get(client, world)["sections"]["maintenance"]["open_count"] == before
    now[0] = 6.0
    assert _get(client, world)["sections"]["maintenance"]["open_count"] == before + 1


def test_another_tenant_gets_404_even_when_the_answer_is_cached(as_, world):
    _get(as_("engineer"), world)
    r = as_("stranger", "other").get(f"/machines/{world['m']}/summary")
    assert r.status_code == 404
    assert as_("engineer").get(f"/machines/{uuid.uuid4()}/summary").status_code == 404
    assert as_("engineer").get(f"/machines/{world['m']}/summary", params={"for": "tv"}).status_code == 422


def test_a_machine_with_nothing_known_still_has_a_card(as_, world, engine):
    from store import machines, tenant_session

    with tenant_session(engine, world["t"], world["engineer"]) as s:
        bare = machines.create(s, uuid.UUID(world["line"]), "Sample bare machine", criticality=3)
    r = as_("engineer").get(f"/machines/{bare.id}/summary")
    assert r.status_code == 200, r.text
    s = r.json()["sections"]
    assert s["live"]["state"] == "unknown" and s["live"]["stale"] is True
    assert s["stop"]["active"] is False and s["what_to_do"]["note"] == "The machine is not stopped."
    assert s["alarms"]["recent"] == [] and s["spares"]["items"] == [] and s["maintenance"]["open_count"] == 0
