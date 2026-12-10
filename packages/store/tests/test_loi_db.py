"""Design-partner LOI store (brief 135) against a real Postgres. Skipped without a DB.

A founder table: platform admins only, through the service role. A plant user (tenant session) sees nothing.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import loi, service_session
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)


def new(**kw) -> loi.LoiIn:
    base = dict(plant_name="Synthetic Plant", contact_name="Jordan Lee", contact_title="Plant manager",
                contact_email="jordan@example.test", line_name="Line 2", pilot_start=date(2027, 1, 11),
                price_after_pilot=6000,
                success_criteria=(loi.LoiCriterionIn("time_to_fix", 20), loi.LoiCriterionIn("oee_change", 2.5)))
    base.update(kw)
    return loi.LoiIn(**base)


@pytest.fixture
def svc(engine):
    return lambda: service_session(engine)


def test_create_get_update_draft(svc):
    with svc() as s:
        a = loi.create(s, new(notes="Good call"), created_by=None)
        assert a.status == "draft" and a.sent_at is None and a.notes == "Good call"
        assert [(c.key, c.target) for c in a.success_criteria] == [("time_to_fix", 20), ("oee_change", 2.5)]
        b = loi.update(s, a.id, new(line_name="Line 3", success_criteria=()))
        assert b.line_name == "Line 3" and b.success_criteria == () and b.notes == "Good call"
        assert loi.get(s, a.id).line_name == "Line 3"


def test_lifecycle_sent_signed_with_link_rotation(svc):
    with svc() as s:
        a = loi.create(s, new())
        sent = loi.mark_sent(s, a.id, NOW)
        assert sent.status == "sent" and sent.sent_at == NOW and sent.link_nonce
        assert sent.link_expires_at == NOW + timedelta(days=loi.LINK_DAYS)
        with pytest.raises(StoreInvalidTransition):
            loi.update(s, a.id, new(line_name="Changed after sending"))
        rotated = loi.new_link(s, a.id, NOW)
        assert rotated.link_nonce != sent.link_nonce
        assert loi.set_notes(s, a.id, "Asked their counsel").notes == "Asked their counsel"
        with pytest.raises(StoreInvalidInput):
            loi.mark_signed(s, a.id, signed_file_ref=" ", signed_on=date(2026, 12, 20), now=NOW)
        done = loi.mark_signed(s, a.id, signed_file_ref="drive:LOI-Synthetic-signed.pdf", signed_on=date(2026, 12, 20),
                               now=NOW)
        assert done.status == "signed" and done.signed_on == date(2026, 12, 20) and done.decided_at == NOW
        with pytest.raises(StoreInvalidTransition):
            loi.mark_declined(s, a.id, NOW)
        stopped = loi.stop_link(s, a.id)
        assert stopped.link_nonce is None and stopped.link_expires_at is None


def test_declined_and_expired_paths(svc):
    with svc() as s:
        d = loi.create(s, new())
        with pytest.raises(StoreInvalidTransition):
            loi.mark_signed(s, d.id, signed_file_ref="x", signed_on=date(2026, 12, 9), now=NOW)   # never sent
        with pytest.raises(StoreInvalidTransition):
            loi.mark_expired(s, d.id, NOW)
        assert loi.mark_declined(s, d.id, NOW).status == "declined"
        e = loi.create(s, new())
        loi.mark_sent(s, e.id, NOW - timedelta(days=40))
        assert loi.mark_expired(s, e.id, NOW).status == "expired"
        again = loi.mark_sent(s, e.id, NOW)                                                  # re-send an expired one
        assert again.status == "sent" and again.sent_at == NOW


def test_list_filters_by_status_and_pages(svc):
    with svc() as s:
        ids = [loi.create(s, new(plant_name=f"List plant {i}")).id for i in range(3)]
        loi.mark_sent(s, ids[0], NOW)
        sent = loi.list_lois(s, status="sent", limit=500).items
        assert ids[0] in [x.id for x in sent] and all(x.status == "sent" for x in sent)
        p1 = loi.list_lois(s, limit=1)
        assert len(p1.items) == 1 and p1.next_cursor
        with pytest.raises(StoreInvalidInput):
            loi.list_lois(s, status="lost")


def test_summary_counts_reminders_and_deck_line(engine):
    with service_session(engine) as s:
        s.conn.execute(text("delete from design_partner_loi"))
        a, b, c, d = (loi.create(s, new(plant_name=f"Sum {i}")) for i in range(4))
        loi.mark_sent(s, a.id, NOW - timedelta(days=9))          # sent 9 days ago: remind
        loi.mark_sent(s, b.id, NOW - timedelta(days=2))          # sent 2 days ago: not yet
        loi.mark_sent(s, c.id, NOW - timedelta(days=20))
        loi.mark_signed(s, c.id, signed_file_ref="drive:c.pdf", signed_on=date(2026, 12, 1), now=NOW)
        got = loi.summary(s, NOW)
        assert got.counts == {"draft": 1, "sent": 2, "signed": 1, "declined": 0, "expired": 0}
        assert got.signed == 1 and got.deck_line == "1 signed LOI"
        assert [r.id for r in got.reminders] == [a.id]
        assert d.status == "draft"


def test_link_target_by_id(svc):
    with svc() as s:
        a = loi.mark_sent(s, loi.create(s, new()).id, NOW)
        assert loi.link_target(s, a.id).link_nonce == a.link_nonce
        assert loi.link_target(s, loi.uuid7()) is None
        with pytest.raises(StoreNotFound):
            loi.get(s, loi.uuid7())


def test_plant_users_can_never_see_or_write_lois(svc, a):
    with svc() as s:
        loi.create(s, new(plant_name="Hidden from tenants"))
    with a() as s:
        assert s.conn.execute(text("select count(*) from design_partner_loi")).scalar_one() == 0
    with pytest.raises(DBAPIError):
        with a() as s:
            s.conn.execute(text(
                "insert into design_partner_loi (id, plant_name, contact_name, contact_email, line_name, pilot_start, "
                "price_after_pilot) values (gen_random_uuid(), 'x', 'x', 'x@x.x', 'x', current_date, 1)"))


def test_database_checks_back_the_rules(engine):
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text(
                "insert into design_partner_loi (id, plant_name, contact_name, contact_email, line_name, pilot_start, "
                "price_after_pilot, status) values (gen_random_uuid(), 'x', 'x', 'x@x.x', 'x', current_date, 1, "
                "'signed')"))
