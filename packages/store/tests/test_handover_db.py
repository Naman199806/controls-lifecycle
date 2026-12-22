"""store.handover against a real Postgres with RLS (brief 289). Skipped when no database is available."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import handover as h
from store import incidents as inc
from store import lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.session import tenant_session


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global END, START
    END = datetime.now(timezone.utc).replace(microsecond=0)
    START = END - timedelta(hours=8)


def seed(s):
    tag = uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"HO plant {tag}").id, "Line 1")
    m = machines.create(s, ln.id, "Filler")
    t = lambda mins: START + timedelta(minutes=mins)  # noqa: E731
    for i, (why, a, b, planned) in enumerate([("Jam", 10, 40, False), ("Jam", 60, 70, False), ("Changeover", 100, 110, True),
                                              ("Sensor", 200, 205, False)]):
        s.conn.execute(text("""insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at,
                               reason_text, planned) values (:t, :l, :m, :k, :a, :b, :r, :p)"""),
                       {"t": s.tenant_id, "l": ln.id, "m": m.id, "k": f"{tag}-{i}", "a": t(a), "b": t(b), "r": why, "p": planned})
    s.conn.execute(text("""insert into alarm_event (id, tenant_id, machine_id, event_id, source, alarm_key, kind, ts, alarm_text, area)
                           values (:i, :t, :m, :e, 'csv', 'a1', 'raised', :ts, 'Guard door open', 'Zone 2'),
                                  (:i2, :t, :m, :e2, 'csv', 'a2', 'raised', :ts, 'Low glue', '')"""),
                   {"i": uuid.uuid4(), "i2": uuid.uuid4(), "t": s.tenant_id, "m": m.id, "e": "evt-guard-1", "e2": "evt-glue-1",
                    "ts": t(30)})
    s.conn.execute(text("insert into work_order (tenant_id, machine_id, opened_at, description) values (:t, :m, :a, 'Replace belt')"),
                   {"t": s.tenant_id, "m": m.id, "a": t(5)})
    down = inc.create(s, inc.IncidentIn(title="Capper fault", machine_id=m.id, started_at=t(300)))
    fixed = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, started_at=t(50)))
    inc.set_status(s, fixed.id, "resolved", fix_text="Replaced the photo-eye")
    s.conn.execute(text("update incident set resolved_at = :r where id = :i"), {"r": t(120), "i": fixed.id})
    return ln, m, down, fixed


def test_draft_is_built_from_the_shifts_records(a):
    with a() as s:
        ln, _, down, fixed = seed(s)
        d = h.build_draft(s, ln.id, shift_name="B", start_at=START, end_at=END)
        kinds = [i.kind for i in d.items]
        assert kinds == ["down", "safety", "loss", "loss", "work_order", "fix"]
        loss = [i for i in d.items if i.kind == "loss"]
        assert loss[0].text.startswith("Jam: 40 min in 2 stops") and loss[1].text.startswith("Sensor")   # planned excluded
        assert d.items[0].source_id == str(down.id) and d.items[-1].source_id == str(fixed.id)
        assert d.items[1].safety and "Guard door open" in d.items[1].text and d.numbers["alarms_raised"] == 2
        assert d.numbers["stop_minutes"] == 45 and d.status == "draft" and d.summary.startswith("Shift B: 3 unplanned stops")


def test_rebuild_keeps_the_notes_and_signed_is_frozen(a):
    with a() as s:
        ln, *_ = seed(s)
        d = h.build_draft(s, ln.id, shift_name="B", start_at=START, end_at=END)
        h.update_notes(s, d.id, lead_note="Watch the capper", voice_note="Belt is slipping")
        again = h.build_draft(s, ln.id, shift_name="B", start_at=START, end_at=END)
        assert again.id == d.id and again.lead_note == "Watch the capper" and again.voice_note == "Belt is slipping"
        signed = h.sign(s, d.id, "Ana Lead")
        assert signed.status == "signed" and signed.signed_name == "Ana Lead"
        with pytest.raises(StoreInvalidTransition):
            h.build_draft(s, ln.id, shift_name="B", start_at=START, end_at=END)
        with pytest.raises(StoreInvalidTransition):
            h.update_notes(s, d.id, lead_note="changed")
        with pytest.raises(StoreInvalidTransition):
            h.sign(s, d.id, "Ana Lead")
        with pytest.raises(DBAPIError):                                     # frozen for every role, even straight SQL
            with s.conn.begin_nested():
                s.conn.execute(text("update shift_handover set lead_note = 'x' where id = :i"), {"i": d.id})


def test_acknowledge_needs_a_different_person(a, engine, tenants):
    with a() as s:
        ln, *_ = seed(s)
        d = h.build_draft(s, ln.id, shift_name="B", start_at=START, end_at=END)
        with pytest.raises(StoreInvalidTransition):
            h.acknowledge(s, d.id, "Ana Lead")                              # still a draft
        h.sign(s, d.id, "Ana Lead")
        with pytest.raises(StoreInvalidTransition):
            h.acknowledge(s, d.id, "Ana Lead")                              # the signer
        w = h.waiting(s, ln.id, now=datetime.now(timezone.utc) + timedelta(minutes=31))
        assert [x.overdue for x in w] == [True]
        hid, line_id, tid = d.id, ln.id, s.tenant_id
    other = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"), {"t": tid, "u": other})
    with tenant_session(engine, tid, other) as s2:
        ack = h.acknowledge(s2, hid, "Ben Incoming")
        assert ack.status == "acknowledged" and ack.acknowledged_name == "Ben Incoming" and h.waiting(s2, line_id) == []


def test_history_is_searchable_paged_and_tenant_isolated(a, b):
    with a() as s:
        ln, *_ = seed(s)
        ids = []
        for k in range(3):
            st = START - timedelta(hours=8 * k)
            d = h.build_draft(s, ln.id, shift_name=f"S{k}", start_at=st, end_at=st + timedelta(hours=8))
            ids.append(d.id)
        h.update_notes(s, ids[1], lead_note="Conveyor gearbox noisy")
        p1 = h.search(s, ln.id, limit=2)
        assert [x.id for x in p1.items] == ids[:2] and p1.next_cursor
        assert [x.id for x in h.search(s, ln.id, limit=2, cursor=p1.next_cursor).items] == ids[2:]
        assert [x.id for x in h.search(s, ln.id, q="gearbox").items] == [ids[1]]
        assert h.search(s, ln.id, status="signed").items == []
        with pytest.raises(StoreInvalidInput):
            h.search(s, ln.id, status="nope")
        hid, line_id = ids[0], ln.id
    with b() as s2:
        with pytest.raises(StoreNotFound):
            h.get(s2, hid)
        with pytest.raises(StoreNotFound):
            h.search(s2, line_id)


def test_window_is_validated(a):
    with a() as s:
        ln, *_ = seed(s)
        with pytest.raises(StoreInvalidInput):
            h.build_draft(s, ln.id, shift_name="B", start_at=END, end_at=START)
        with pytest.raises(StoreInvalidInput):
            h.build_draft(s, ln.id, shift_name="B", start_at=END - timedelta(days=2), end_at=END)
        with pytest.raises(StoreInvalidInput):
            h.build_draft(s, ln.id, shift_name="B", start_at=datetime(2026, 1, 1), end_at=END)
