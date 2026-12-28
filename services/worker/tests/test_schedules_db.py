"""Notification tick over the real store and Postgres (RLS on): a shift ends, the line owner and the next shift
get the report, an admin-configured email channel is used, the voice entries are counted, and a spare below its
minimum raises an alert. Fake sinks: no network. Skipped without a database."""
from __future__ import annotations

import importlib.util
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[3]
UTC = timezone.utc
END = datetime(2026, 12, 8, 14, 0, tzinfo=UTC)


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
        if raw.execute("select to_regclass('public.notification_delivery')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
                raw.execute(c.GRANTS)
        raw.execute("alter table auth.users add column if not exists email text")
    yield eng
    eng.dispose()


def _user(conn, tid, role, email):
    uid = uuid.uuid4()
    conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": email})
    conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                 {"t": tid, "u": uid, "r": role})
    return uid


def test_shift_end_tick_on_real_store(engine):
    import store
    from store import notifications as n
    from store import personas, shifts
    from worker.schedules import MemorySinks, tick_all

    tag = uuid.uuid4().hex[:6]
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Notify {tag}"}).scalar_one()
        owner = _user(conn, tid, "owner", f"owner-{tag}@example.test")
        tech = _user(conn, tid, "member", f"tech-{tag}@example.test")
    with store.tenant_session(engine, tid, owner) as s:
        plant = store.plants.create(s, f"Plant {tag}")
        line = store.lines.create(s, plant.id, "Filler line 1")
        shifts.set_calendar(s, line.id, tz="UTC", shifts=[{"name": "Early", "start": "06:00", "end": "14:00"},
                                                          {"name": "Late", "start": "14:00", "end": "22:00"}],
                            planned_output=4000, thresholds={})
        personas.set_profile(s, owner, persona="engineer")
        personas.assign_line(s, line.id, owner, "owner")
        personas.assign_line(s, line.id, tech, "member")
        personas.set_profile(s, tech, persona="maintenance")
        n.set_channel(s, "email", {"host": "smtp.example.com", "sender": "plant@example.com"})
        s.conn.execute(text("update notification_channel set tested_at = now() where tenant_id = :t"), {"t": tid})
        n.set_channel_enabled(s, "email", True)          # saved off until its test message worked
        iid = uuid.uuid4()
        s.conn.execute(text("insert into incident (id, tenant_id, line_id, title, severity, started_at) "
                            "values (:i, :t, :l, 'Infeed jam', 2, :sa)"),
                       {"i": iid, "t": tid, "l": line.id, "sa": END - timedelta(hours=5)})
        ts = END - timedelta(hours=4)
        s.conn.execute(text("insert into incident_event (id, tenant_id, incident_id, ts, kind, text, data, created_at) "
                            "values (:e, :t, :i, :ts, 'note', 'cam worn', cast(:d as jsonb), :ts)"),
                       {"e": uuid.uuid4(), "t": tid, "i": iid, "ts": ts, "d": json.dumps({"via": "voice"})})
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity, min_qty) "
                            "values (:t, '1756-L73/B', 0, 1)"), {"t": tid})

    sinks = MemorySinks()
    out = tick_all(engine, at=END + timedelta(minutes=3), sink_factory=sinks, llm=None)
    assert out["tenants"] >= 1 and out.get("tenant_errors", 0) == 0
    mails = [m for m in sinks.by_channel["email"].sent if m.to == f"owner-{tag}@example.test"]
    report = next(m for m in mails if m.subject == "End of shift: Filler line 1, Early")
    for want in ("No production counts imported", "Incidents opened 1, resolved 0, open now 1", "Voice entries 1"):
        assert want in report.text
    with store.tenant_session(engine, tid, tech) as s:
        box = n.inbox(s)
        assert {d.kind for d in box} >= {"shift_end", "alert"}                         # the next shift, in-app
        assert next(d for d in box if d.kind == "alert").subject == "Spare below minimum: 1756-L73/B"
    with store.tenant_session(engine, tid, owner) as s:
        log = n.list_deliveries(s, limit=100).items
        assert {(d.kind, d.channel, d.status) for d in log} >= {("shift_end", "email", "sent"),
                                                              ("shift_end", "in_app", "sent")}
    again = tick_all(engine, at=END + timedelta(minutes=8), sink_factory=sinks, llm=None)
    assert again.get("duplicate", 0) >= 4
    assert [m for m in sinks.by_channel["email"].sent if m.to == f"owner-{tag}@example.test"] == mails
