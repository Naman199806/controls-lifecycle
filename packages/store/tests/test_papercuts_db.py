"""Papercuts and my wins (brief 264). The pure checks run anywhere; the rest needs a real Postgres (RLS, own rows)."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import papercuts as pc
from store import plants, tenant_session, tickets, wins
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden

PNG = "data:image/png;base64,aGVsbG8="


# ---- pure ------------------------------------------------------------------------------------------------

def test_a_papercut_is_one_clean_line():
    c = pc.check_new(pc.PapercutIn("  too   many\nclicks ", "/tickets", "Engineer"))
    assert c.text == "too many clicks"
    for bad in (pc.PapercutIn("", "/x", "r"), pc.PapercutIn("x" * 501, "/x", "r"), pc.PapercutIn("a", "", "r"),
                pc.PapercutIn("a", "/x", ""), pc.PapercutIn("a", "/x", "r", "data:text/html;base64,AA==")):
        with pytest.raises(StoreInvalidInput):
            pc.check_new(bad)


def test_no_screenshot_survives_on_a_customer_data_page():
    assert pc.check_new(pc.PapercutIn("a", "/x", "r", PNG)).screenshot == PNG
    assert pc.check_new(pc.PapercutIn("a", "/customer-data/acme", "r", PNG)).screenshot is None


def test_a_response_needs_a_valid_status_or_a_reply():
    assert pc.check_response("fixed", None) == ("fixed", None)
    assert pc.check_response(None, "  Done  today ") == (None, "Done today")
    for args in ((None, None), ("bogus", None), (None, "x" * 1001)):
        with pytest.raises(StoreInvalidInput):
            pc.check_response(*args)


def test_weeks_are_iso_weeks():
    assert wins.parse_week("2026-W51", date(2026, 12, 18)) == ("2026-W51", date(2026, 12, 14), date(2026, 12, 20))
    assert wins.parse_week(None, date(2026, 12, 18))[0] == "2026-W51"
    for bad in ("2026-51", "2026-W54", "2026-W00", "abc"):
        with pytest.raises(StoreInvalidInput):
            wins.parse_week(bad, date(2026, 12, 18))


def test_the_wins_sentence_is_counted_words_and_a_quiet_week_is_kind():
    quiet = wins.compose("2026-W51", date(2026, 12, 14), date(2026, 12, 20), 0, 0, 0, 0, [])
    assert "Nothing closed yet" in quiet.sentence and quiet.recovered_minutes_per_month is None
    w = wins.compose("2026-W51", date(2026, 12, 14), date(2026, 12, 20), 5, 2, 1, 0, [("Fix", "/projects/1", 90.0), ("B", "/projects/2", 30.5)])
    assert {i.key: i.count for i in w.items} == {"tickets": 3, "pm": 2, "rounds": 1, "fixes": 0}   # a PM is not counted twice
    assert w.recovered_minutes_per_month == 120.5
    assert "3 tickets closed" in w.sentence and "120.5 minutes a month" in w.sentence


# ---- database --------------------------------------------------------------------------------------------

def add_member(engine, tenant_id):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenant_id, "u": uid})
    return uid


@pytest.fixture
def cast(engine, tenants):
    t = tenants[0]
    reporter, other = add_member(engine, t.tenant_id), add_member(engine, t.tenant_id)
    return (lambda uid: tenant_session(engine, t.tenant_id, uid)), t.user_id, reporter, other


def test_a_reporter_reads_only_their_own_and_an_admin_reads_all(cast):
    session, admin, reporter, other = cast
    with session(reporter) as s:
        mine = pc.create(s, pc.PapercutIn("Four clicks to save", "/tickets", "Controls engineer", PNG))
        assert mine.has_screenshot and mine.status == "new"
    with session(other) as s:
        pc.create(s, pc.PapercutIn("Someone else's", "/spares", "Planner"))
        assert [p.text for p in pc.list_mine(s)] == ["Someone else's"]
        with pytest.raises(TenantForbidden):
            pc.list_all(s)
        with pytest.raises(TenantForbidden):
            pc.get_screenshot(s, mine.id)
        with pytest.raises(TenantForbidden):
            pc.respond(s, mine.id, "fixed", None)
    with session(admin) as s:
        texts = {p.text for p in pc.list_all(s)}
        assert {"Four clicks to save", "Someone else's"} <= texts
        assert pc.get_screenshot(s, mine.id) == PNG
        assert [p.id for p in pc.list_all(s, status="fixed")] == []
        assert len(pc.list_all(s, limit=1)) == 1
    with session(reporter) as s:
        assert pc.get_screenshot(s, mine.id) == PNG


def test_a_reply_is_seen_by_its_reporter_until_they_read_it(cast):
    session, admin, reporter, _ = cast
    with session(reporter) as s:
        p = pc.create(s, pc.PapercutIn("Slow list", "/tickets", "Planner"))
    with session(admin) as s:
        r = pc.respond(s, p.id, "planned", "Next sprint.")
        assert r.status == "planned" and r.reply == "Next sprint." and not r.reply_seen
    with session(reporter) as s:
        got = next(x for x in pc.list_mine(s) if x.id == p.id)
        assert got.reply == "Next sprint." and not got.reply_seen
        assert pc.mark_replies_seen(s) >= 1
        assert next(x for x in pc.list_mine(s) if x.id == p.id).reply_seen
    with session(admin) as s:
        with pytest.raises(StoreNotFound):
            pc.respond(s, uuid.uuid4(), "seen", None)


def test_another_company_sees_none_of_it(cast, b):
    session, _, reporter, _ = cast
    with session(reporter) as s:
        pc.create(s, pc.PapercutIn("Company A only", "/x", "Planner"))
    with b() as s:
        assert pc.list_all(s) == [] and pc.list_mine(s) == []


def test_my_wins_count_my_closed_tickets_and_nobody_elses(cast, a):
    session, admin, reporter, other = cast
    with a() as s:
        plant = plants.create(s, f"Wins {uuid.uuid4().hex[:6]}")
        for who, name, labels in ((reporter, "Reporter", []), (reporter, "Reporter", ["PM"]), (other, "Other", [])):
            t = tickets.create(s, plant.id, title=f"job {uuid.uuid4().hex[:4]}", by=(admin, "Admin"), owner=(who, name),
                               labels=labels)
            tickets.set_status(s, t["id"], (who, name), "in_progress")
            tickets.set_status(s, t["id"], (who, name), "done", close_reason="fixed")
    with session(reporter) as s:
        got = wins.for_me(s)
        counts = {i.key: i.count for i in got.items}
        assert counts["tickets"] == 1 and counts["pm"] == 1
        assert wins.for_me(s, "2020-W10").sentence.startswith("Nothing closed")
    with session(other) as s:
        assert {i.key: i.count for i in wins.for_me(s).items}["tickets"] == 1
