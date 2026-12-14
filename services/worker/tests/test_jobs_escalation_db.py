"""The escalation job on a real Postgres with row-level security (brief 203). Skipped without a database.

Set STORE_TEST_DATABASE_URL to a throwaway database (give this module a fresh one).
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
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute(c.SUPABASE_SHIM)
            for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


def make_plant(engine, label):
    """A tenant with an admin, a line owner and a team lead; one plant with routing set up and the lead on the default team."""
    from store import plants, routing, tenant_session

    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Esc {label} {uuid.uuid4().hex[:6]}"}).scalar_one()
        users = {}
        for key, role in (("admin", "owner"), ("owner", "member"), ("lead", "member")):
            users[key] = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": users[key]})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tid, "u": users[key], "r": role})
    with tenant_session(engine, tid, users["admin"]) as s:
        plant = plants.create(s, "Plant 1").id
        cfg = routing.config(s, plant)
        team = next(t for t in cfg["teams"] if t["name"] == "Maintenance") if any(t["name"] == "Maintenance" for t in cfg["teams"]) else cfg["teams"][0]
        routing.save_team(s, plant, name=team["name"], team_id=team["id"], lead=(users["lead"], "Lena Lead"), members=[(users["lead"], "Lena Lead")])
    return tid, plant, users


def new_ticket(engine, tid, plant, users, *, priority="urgent", title="Capper down"):
    """A routed ticket: offered to the lead at T0. The line owner (its owner) is the last step of the chain."""
    from store import routing, tenant_session, tickets

    with tenant_session(engine, tid, users["admin"]) as s:
        t = tickets.create(s, plant, title=title, by=(users["admin"], "Admin"), owner=(users["owner"], "Olly Owner"), priority=priority)
        routing.route_ticket(s, t["id"], (users["admin"], "Admin"), now=T0)
        return t["id"]


def history(engine, tid, users, ticket):
    from store import tenant_session, tickets

    with tenant_session(engine, tid, users["admin"]) as s:
        t = tickets.get(s, ticket)
        return [e["text"] for e in t["events"]], t["routing"]


def notices(engine, tid, users, who):
    with engine.begin() as conn:
        return conn.execute(text("select text from ticket_notice where tenant_id = :t and user_id = :u order by created_at"), {"t": tid, "u": users[who]}).scalars().all()


def test_escalates_once_writes_history_and_a_notice_and_is_idempotent(engine):
    from worker.jobs_escalation import escalate_all

    tid, plant, users = make_plant(engine, "a")
    tk = new_ticket(engine, tid, plant, users)
    assert escalate_all(engine, now=T0 + timedelta(minutes=10))["escalated"] == 0           # inside the window
    first = escalate_all(engine, now=T0 + timedelta(minutes=31))
    assert first["escalated"] == 1 and first["failed"] == 0
    events, routing = history(engine, tid, users, tk)
    assert events[-1].startswith("Not accepted in 30 minutes: escalated to the line owner, Olly Owner")
    assert routing["escalation_level"] == 1 and routing["target"][1] == "Olly Owner" and "escalated to the line owner" in routing["reason"]
    assert [n for n in notices(engine, tid, users, "owner") if n.startswith("Escalated to you")]
    before = (events, routing, notices(engine, tid, users, "owner"))
    # the same minute again, a minute later, and much later: nothing more happens
    for later in (31, 32, 240):
        assert escalate_all(engine, now=T0 + timedelta(minutes=later))["escalated"] == 0
    assert (*history(engine, tid, users, tk), notices(engine, tid, users, "owner")) == before


def test_accepted_closed_and_ordinary_items_never_escalate(engine):
    from store import routing, tenant_session, tickets
    from worker.jobs_escalation import escalate_all

    tid, plant, users = make_plant(engine, "b")
    accepted = new_ticket(engine, tid, plant, users, title="Taken")
    low = new_ticket(engine, tid, plant, users, priority="normal", title="Ordinary")
    closed = new_ticket(engine, tid, plant, users, title="Closed")
    with tenant_session(engine, tid, users["lead"]) as s:
        routing.take(s, accepted, (users["lead"], "Lena Lead"), now=T0 + timedelta(minutes=5))
    with tenant_session(engine, tid, users["admin"]) as s:
        tickets.set_status(s, closed, (users["admin"], "Admin"), "done", close_reason="fixed")
    assert escalate_all(engine, now=T0 + timedelta(hours=3))["escalated"] == 0


def test_plants_of_two_tenants_are_worked_separately(engine):
    from worker.jobs_escalation import escalate_all

    a = make_plant(engine, "one")
    b = make_plant(engine, "two")
    ta, tb = new_ticket(engine, a[0], a[1], a[2]), new_ticket(engine, b[0], b[1], b[2])
    out = escalate_all(engine, now=T0 + timedelta(minutes=45))
    assert out["escalated"] == 2 and out["plants"] >= 2
    # each tenant's notice went to its own person only
    assert len(notices(engine, a[0], a[2], "owner")) == 1 and len(notices(engine, b[0], b[2], "owner")) == 1
    assert notices(engine, a[0], b[2], "owner") == []
    for t, p in ((ta, a), (tb, b)):
        assert history(engine, p[0], p[2], t)[1]["escalation_level"] == 1


def test_a_plant_another_run_is_working_is_skipped_not_doubled(engine):
    from sqlalchemy import text as sql
    from worker.jobs_escalation import escalate_all

    tid, plant, users = make_plant(engine, "lock")
    tk = new_ticket(engine, tid, plant, users)
    holder = engine.connect()
    try:
        holder.execute(sql("select pg_advisory_lock(hashtextextended(:p, 203))"), {"p": str(plant)})   # another run holds the plant (session lock)
        holder.execute(sql("select 1"))
        # a transaction-level try-lock on the same key from another connection is refused while the session lock is held
        out = escalate_all(engine, now=T0 + timedelta(minutes=45))
        assert out["skipped"] >= 1 and history(engine, tid, users, tk)[1]["escalation_level"] == 0
    finally:
        holder.execute(sql("select pg_advisory_unlock_all()"))
        holder.close()
    assert escalate_all(engine, now=T0 + timedelta(minutes=45))["escalated"] == 1


def test_the_task_is_registered_on_a_one_minute_beat():
    from worker.app import app

    entry = app.conf.beat_schedule["ticket-escalation"]
    assert entry["task"] == "worker.escalate_tickets" and entry["schedule"].minute == set(range(60))
    assert "worker.escalate_tickets" in app.tasks
