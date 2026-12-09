"""Shared synthetic seed for the line owner cockpit tests (brief 123): API tests and the e2e scenario.

One company with a Filler line: a week of MES counts and stops, a severity 1 and a severity 3 incident, a safety-free
change waiting for the owner, two PMs (one overdue), a discontinued part with no spare, and a meeting action.
Everything is synthetic. Reads and writes only the test database.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[3]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
SRC = "https://example.test/lifecycle/synthetic-cockpit"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
STOREROOM_CSV = (b"Part Number,Description,Mfr,On Hand,Bin\n"
                 b"1756-L61,ControlLogix CPU,Rockwell Automation,1,A-01-01\n")


def database_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def migrated_engine():
    from store import make_engine

    eng = make_engine(database_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.change_request')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0053_line_hub.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng


def make_people(engine) -> dict[str, tuple[str, str]]:
    """Company A: owner, eng (writes changes), tech. Company B: one owner."""
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Cockpit Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Cockpit Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("eng", ta, "member"), ("tech", ta, "member"), ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


def seed_line(engine, people: dict[str, tuple[str, str]], *, full: bool = True) -> dict[str, str]:
    """A Filler line. ``full=False`` makes just the line and two machines (an empty cockpit)."""
    from datetime import date

    from parser import import_storeroom_csv, parse_l5x
    from store import catalog, devices, documents, incidents, lines, machines, plants, pm_plans, service_session, shifts
    from store import line_hub as hub
    from store import pilot as pilot_store
    from store import storeroom, tenant_session

    tid, owner = people["owner"]
    _, eng = people["eng"]
    tag = uuid.uuid4().hex[:6]
    with tenant_session(engine, tid, owner) as s:
        plant = plants.create(s, f"Akron {tag}")
        line = lines.create(s, plant.id, f"Filler line {tag}")
        filler = machines.create(s, line.id, f"Filler {tag}", criticality=5)
        capper = machines.create(s, line.id, f"Capper {tag}", criticality=3)
    ids = {"line": str(line.id), "plant": str(plant.id), "filler": str(filler.id), "capper": str(capper.id), "tag": tag,
           "filler_name": f"Filler {tag}", "capper_name": f"Capper {tag}"}
    if not full:
        return ids

    with service_session(engine) as s:
        for cat, status in {"1756-ENBT": "discontinued", "1756-L61": "end_of_life", "1756-IB16": "active"}.items():
            catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=cat, status=status, source_url=SRC)
    plc = parse_l5x(L5X.read_bytes())
    with tenant_session(engine, tid, owner) as s:
        doc = documents.create(s, "l5x", "sample_controller.L5X", uuid.uuid4().hex * 2, 10, f"ref-{tag}")
        devices.upsert_from_ingest(s, filler.id, doc.id, plc.devices)
        room = storeroom.create(s, "Main crib", plant.id)
        storeroom.replace_items(s, room.id, import_storeroom_csv(STOREROOM_CSV).items)
        pilot_store.create_pilot(s, line.id, start_date=date(2026, 11, 1), cost_per_hour=12000,
                                 cost_source="Plant controller, 2026 budget")
        incidents.create(s, incidents.IncidentIn(title="Filler stopped: E-101", machine_id=filler.id, severity=1,
                                                 started_at=NOW - timedelta(hours=2)))
        incidents.create(s, incidents.IncidentIn(title="Capper cap jam", machine_id=capper.id, severity=3,
                                                 started_at=NOW - timedelta(hours=30)))
        pm_plans.create_task(s, pm_plans.TaskIn(machine_id=capper.id, title="Lubricate chain", source="person",
                                                interval_days=30, last_done_at=NOW - timedelta(days=40)))
        pm_plans.create_task(s, pm_plans.TaskIn(machine_id=filler.id, title="Check guards", source="person",
                                                interval_days=7, last_done_at=NOW - timedelta(days=7)))
        shifts.add_action(s, line.id, shifts.MeetingActionIn(title="Replace guard switch", meeting_day=NOW.date(),
                                                             due_on=NOW.date() + timedelta(days=1), owner_name="Dana"))
        hub.set_stewards(s, line.id, [hub.StewardIn(user_id=uuid.UUID(owner), role="owner", display_name="Olga Owner")])
    with tenant_session(engine, tid, eng) as s:
        item = hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title="E-101 guide", line_id=line.id,
                                                 body="1. Check the filler valve.\n2. Reset E-101."))
        cr = hub.open_change_request(s, line.id, item_ids=[item.id], title="E-101 guide", reason="Techs keep asking",
                                     author_name="Erin Engineer", reviewers=[uuid.UUID(owner)])
    ids["cr"] = str(cr.id)
    ids["room"] = str(room.id)
    with engine.begin() as conn:
        conn.execute(text("update change_request set created_at = :t where id = :i"), {"t": NOW - timedelta(days=2), "i": cr.id})
        for d in range(1, 8):
            start = (NOW - timedelta(days=d)).replace(hour=6)
            conn.execute(text(
                "insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
                "scrap_count, ideal_cycle_seconds) values (:t, :l, :k, 'Early', :a, :b, 7600, 150, 3.0)"),
                {"t": tid, "l": line.id, "k": f"{tag}|{d}", "a": start, "b": start + timedelta(hours=8)})
        stops = [(1, filler.id, "E-101", "Jam", 90), (3, filler.id, "E-101", "Jam", 90), (5, filler.id, "E-101", "Jam", 90),
                 (2, capper.id, "S-02", "Starved", 30)]
        for d, mid, code, why, minutes in stops:
            start = (NOW - timedelta(days=d)).replace(hour=8)
            conn.execute(text(
                "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, "
                "reason_text, planned) values (:t, :l, :m, :k, :a, :b, :c, :r, false)"),
                {"t": tid, "l": line.id, "m": mid, "k": f"{tag}|s{d}", "a": start, "b": start + timedelta(minutes=minutes),
                 "c": code, "r": why})
    return ids
