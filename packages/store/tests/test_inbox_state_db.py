"""Inbox Done/Snooze (brief 258) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import inbox_state as st
from store import tenant_session
from store.errors import StoreInvalidInput

UTC = timezone.utc


def add_member(engine, tenant_id):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenant_id, "u": uid})
    return uid


@pytest.fixture
def me(engine, tenants):
    t = tenants[0]
    uid = add_member(engine, t.tenant_id)
    return (lambda: tenant_session(engine, t.tenant_id, uid)), t, uid


def now():
    return datetime.now(UTC)


def test_done_and_snooze_round_trip(me):
    session, _, _ = me
    with session() as s:
        got = st.put_state(s, [st.EntryIn("alert:1", "done", snapshot={"text": "Line 3 jam"}),
                               st.EntryIn("alert:2", "snoozed", until=now() + timedelta(hours=1))])
    by = {e.item_id: e for e in got}
    assert by["alert:1"].state == "done" and by["alert:1"].snapshot == {"text": "Line 3 jam"}
    assert by["alert:2"].state == "snoozed" and by["alert:2"].until is not None


def test_a_second_put_replaces_and_open_deletes(me):
    session, _, _ = me
    with session() as s:
        st.put_state(s, [st.EntryIn("alert:1", "done", snapshot={"text": "keep"})])
        got = st.put_state(s, [st.EntryIn("alert:1", "snoozed", until=now() + timedelta(hours=2))])
        assert got[0].state == "snoozed" and got[0].snapshot == {"text": "keep"}
        assert st.put_state(s, [st.EntryIn("alert:1", "open")]) == []


def test_ended_snoozes_and_old_done_are_not_listed_and_get_pruned(me, engine):
    session, t, uid = me
    with engine.begin() as conn:
        for item, state, until, age in (("old-done", "done", None, 31), ("gone-snooze", "snoozed", now() - timedelta(hours=1), 0)):
            conn.execute(text("insert into inbox_item_state (id, tenant_id, user_id, item_id, state, until, updated_at) "
                              "values (gen_random_uuid(), :t, :u, :i, :s, :until, now() - make_interval(days => :d))"),
                         {"t": t.tenant_id, "u": uid, "i": item, "s": state, "until": until, "d": age})
    with session() as s:
        assert st.list_state(s) == []
        st.put_state(s, [st.EntryIn("alert:9", "done")])
    with engine.begin() as conn:
        left = [r[0] for r in conn.execute(text("select item_id from inbox_item_state where user_id = :u"), {"u": uid})]
    assert left == ["alert:9"]


def test_rows_are_per_person_and_per_tenant(engine, tenants, me):
    session, _, _ = me
    with session() as s:
        st.put_state(s, [st.EntryIn("alert:1", "done")])
    other = add_member(engine, tenants[0].tenant_id)
    with tenant_session(engine, tenants[0].tenant_id, other) as s:
        assert st.list_state(s) == []
    if len(tenants) > 1:
        stranger = add_member(engine, tenants[1].tenant_id)
        with tenant_session(engine, tenants[1].tenant_id, stranger) as s:
            assert st.list_state(s) == []
            with pytest.raises(Exception):      # the row is tenant A's: RLS refuses a write for a foreign tenant id
                s.conn.execute(text("insert into inbox_item_state (id, tenant_id, user_id, item_id, state) "
                                    "values (gen_random_uuid(), :t, :u, 'x', 'done')"), {"t": tenants[0].tenant_id, "u": stranger})


@pytest.mark.parametrize("entry", [
    st.EntryIn("", "done"),
    st.EntryIn("x" * 201, "done"),
    st.EntryIn("a", "gone"),
    st.EntryIn("a", "snoozed"),
    st.EntryIn("a", "snoozed", until=datetime(2020, 1, 1, tzinfo=UTC)),
    st.EntryIn("a", "snoozed", until=datetime(9999, 1, 1, tzinfo=UTC)),       # far past the longest snooze
    st.EntryIn("a", "done", snapshot={"text": "x" * 3000}),
])
def test_bad_entries_are_refused(me, entry):
    session, _, _ = me
    with session() as s, pytest.raises(StoreInvalidInput):
        st.put_state(s, [entry])
