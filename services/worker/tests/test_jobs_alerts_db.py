"""Alert scan + digest over the real store and Postgres (RLS on). Skipped without a database.

Set STORE_TEST_DATABASE_URL to a throwaway database (see packages/store/tests/conftest.py).
"""
from __future__ import annotations

import importlib.util
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[3]
SRC = "https://vendor.example/notices/1756-L73"


def _store_conftest():
    spec = importlib.util.spec_from_file_location("store_conftest", ROOT / "packages" / "store" / "tests" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine():
    import store

    c = _store_conftest()
    eng = store.make_engine(c._psycopg_url(URL))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.alert')").fetchone()[0] is None:
            raw.execute(c.SUPABASE_SHIM)
            for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
        raw.execute("alter table auth.users add column if not exists email text")
    yield eng
    eng.dispose()


def test_scan_then_digest_on_real_store(engine):
    import store
    from parser import Device, StoreroomItem
    from worker import jobs_alerts as ja

    uid = uuid.uuid4()
    cat = f"1756-L{uuid.uuid4().int % 90 + 10}X"           # a catalog number only this test uses
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": "planner@example.test"})
        tid = conn.execute(text("insert into tenant (name) values ('Alert Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    with store.service_session(engine) as s:
        store.catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=f"{cat}/B",
                                       status="active", source_url=SRC)
    with store.tenant_session(engine, tid, uid) as s:
        p = store.plants.create(s, "Plant")
        ln = store.lines.create(s, p.id, "Line")
        m = store.machines.create(s, ln.id, "Press", criticality=5)
        store.devices.upsert_from_ingest(s, m.id, None, [Device(
            name="PLC", catalog_number=cat, series="B", raw_catalog_number=f"{cat}/B",
            vendor="Rockwell Automation", firmware=None, parent=None, slot=0, address=None, keying=None)])
        room = store.storeroom.create(s, "Main", plant_id=p.id)
        item = StoreroomItem(catalog_number=cat, raw_catalog_number=f"{cat}/B", series="B", description=None,
                             manufacturer="Rockwell Automation", qty_on_hand=2, bin_location=None, min_qty=None,
                             unit_cost=None)
        store.storeroom.replace_items(s, room.id, [item])
        assert ja.scan(s)["baseline"] is True
    with store.service_session(engine) as s:
        s.conn.execute(text("update lifecycle_record set checked_on = current_date - 1 where catalog_part_id in "
                            "(select id from catalog_part where catalog_number = :c)"), {"c": cat})
        store.catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=f"{cat}/B",
                                       status="discontinued", source_url=SRC)
    with store.tenant_session(engine, tid, uid) as s:
        store.storeroom.replace_items(s, room.id, [item.__class__(**{**item.__dict__, "qty_on_hand": 0})])
        out = ja.scan(s)
        assert out["by_kind"] == {"lifecycle_change": 1, "risk_threshold": 1, "spare_zero": 1}, out
        assert ja.scan(s)["alerts_created"] == 0
        listed = store.alerts.list(s).items
        assert {a.kind for a in listed} == {"lifecycle_change", "risk_threshold", "spare_zero"}
        lc = next(a for a in listed if a.kind == "lifecycle_change")
        assert lc.source_url == SRC and lc.new_value == "discontinued"
        assert store.alerts.unread_count(s) == 3
    box = ja.MemoryEmailProvider()
    at = datetime.now(timezone.utc) + timedelta(minutes=1)
    r = ja.send_digests(engine, str(tid), "Alert Co", provider=box, at=at)
    assert r["sent"] == 1 and box.outbox[0].to == "planner@example.test"
    assert box.outbox[0].subject == "Alert Co: 3 alerts this week"
    assert ja.send_digests(engine, str(tid), "Alert Co", provider=box, at=at)["already_sent"] == 1
    with store.tenant_session(engine, tid, uid) as s:
        store.alerts.set_preferences(s, digest_opt_out=True)
    with store.service_session(engine) as s:
        assert uid not in {x.user_id for x in store.alerts.digest_recipients(s, tid)}
