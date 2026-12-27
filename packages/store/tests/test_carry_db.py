"""store.carry and store.repairs (brief 359) against a real Postgres with RLS. Skipped without a DB. Sample data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import carry, fault_history, incidents, lines, machines, plants, repairs, tenant_session, tickets
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

UTC = timezone.utc


def a_line(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Carry plant {tag}")
    ln = lines.create(s, p.id, f"Sample line {tag}")
    return p, ln, machines.create(s, ln.id, "Sample filler")


def a_ticket(s, plant, machine, title, **kw):
    return tickets.create(s, plant.id, title=title, by=(s.user_id, "Sample Sam"), owner=(s.user_id, "Sample Sam"), machine_id=machine.id, **kw)["id"]


def test_open_items_and_saved_repairs_of_one_line(a, b):
    with a() as s:
        plant, ln, m = a_line(s)
        inc = incidents.create(s, incidents.IncidentIn(title="Guard switch bridged", machine_id=m.id,
                                                       started_at=datetime.now(UTC) - timedelta(hours=3)))
        incidents.add_action(s, inc.id, incidents.ActionIn(kind="corrective", title="Fit a new switch"))
        a_ticket(s, plant, m, "Infeed belt frays", priority="urgent")
        a_ticket(s, plant, m, "Private matter", restricted=True)
        done = incidents.create(s, incidents.IncidentIn(title="Drive tripped", machine_id=m.id))
        incidents.set_status(s, done.id, "resolved", fix_text="Reset the drive")
        fixed = a_ticket(s, plant, m, "Sensor loose")
        tickets.set_status(s, fixed, (s.user_id, "Sample Sam"), "done")
        fault_history.record_fix(s, fixed, (s.user_id, "Sample Sam"), cause="Loose", fix_text="Cable tie")
        repairs.answer(s, "ticket", fixed, "temporary", name="Sample Sam")
        s.conn.execute(text("insert into work_order (tenant_id, machine_id, opened_on, description) "
                            "values (:t, :m, current_date - 2, 'Grease the chain')"), {"t": s.tenant_id, "m": m.id})
        s.conn.execute(text("insert into meeting_action (id, tenant_id, line_id, title, meeting_day) "
                            "values (:i, :t, :l, 'Order spare belt', current_date)"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id})
        later = datetime.now(UTC) + timedelta(hours=1)

        got = carry.open_items(s, ln.id, later)
        assert {i.kind for i in got} == {"incident", "action", "ticket", "work_order", "repair"}
        assert [i.opened_at for i in got] == sorted(i.opened_at for i in got)
        assert not any("Private matter" in i.text for i in got)
        assert [i.stops_line for i in got if i.kind == "ticket" and "Infeed" in i.text] == [True]
        saved = carry.saved_fixes(s, ln.id, later - timedelta(days=1), later)
        assert sorted((f.source_kind, f.text) for f in saved) == [("incident", "Reset the drive"), ("ticket", "Cable tie")]
    with b() as s:
        with pytest.raises(StoreNotFound):
            carry.open_items(s, ln.id, later)


def test_a_temporary_answer_stands_until_a_person_closes_it(a, b):
    with a() as s:
        plant, ln, m = a_line(s)
        tid = a_ticket(s, plant, m, "Chuck slips")
        assert repairs.find(s, "ticket", tid) is None and repairs.answers_for(s, [("ticket", tid)]) == {}
        assert repairs.answers_for(s, []) == {}
        assert repairs.answer(s, "ticket", tid, "lasting", name="Sample Sam").open is False
        held = repairs.answer(s, "ticket", tid, "temporary", name="Sample Sam")
        assert held.open and held.href == f"/tickets/{tid}" and held.what == "Chuck slips"
        assert repairs.answer(s, "ticket", tid, "temporary", name="Somebody else").answered_name == "Sample Sam"
        with pytest.raises(StoreInvalidTransition):
            repairs.answer(s, "ticket", tid, "lasting", name="Sample Sam")
        for bad in (("alarm", "lasting"), ("ticket", "forever")):
            with pytest.raises(StoreInvalidInput):
                repairs.answer(s, bad[0], tid, bad[1], name="x")
        with pytest.raises(StoreNotFound):
            repairs.answer(s, "incident", uuid.uuid4(), "temporary", name="x")
        assert [r.id for r in repairs.open_temporary(s, line_id=ln.id)] == [held.id]
        assert [r.id for r in repairs.open_temporary(s, machine_id=m.id)] == [held.id]
        for how, reason, name in (("ignored", "x", "y"), ("accepted", "", "y"), ("accepted", "x", " ")):
            with pytest.raises(StoreInvalidInput):
                repairs.close(s, held.id, how, reason=reason, name=name)
    with b() as s:
        with pytest.raises(StoreNotFound):
            repairs.get(s, held.id)
        with pytest.raises(StoreNotFound):
            repairs.answer(s, "ticket", tid, "temporary", name="x")
    with a() as s:
        closed = repairs.close(s, held.id, "replaced", reason="New chuck fitted", name="Sample Ana")
        assert (closed.closed_how, closed.closed_name, closed.open) == ("replaced", "Sample Ana", False)
        assert repairs.open_temporary(s, line_id=ln.id) == []
        with pytest.raises(StoreInvalidTransition):
            repairs.close(s, held.id, "accepted", reason="again", name="Sample Ana")


def test_safety_and_picks_are_a_persons_and_signing_freezes_them(a):
    hid = uuid.uuid4()
    with a() as s:
        _, ln, _ = a_line(s)
        assert carry.get(s, "handover", hid) is None
        for none, note in ((False, ""), (True, "and a note"), (False, "x" * 1001)):
            with pytest.raises(StoreInvalidInput):
                carry.set_safety(s, "handover", hid, ln.id, none=none, note=note, name="Sample Ana")
        with pytest.raises(StoreInvalidInput):
            carry.set_safety(s, "email", hid, ln.id, none=True, note=None, name="")
        carry.set_safety(s, "handover", hid, ln.id, none=False, note=" Slippery floor ", name="Sample Ana")
        pick = {"ref": "incident:1", "text": "Jam", "who": "Sample Raj"}
        for bad in ([pick] * 4, [pick, pick], [{**pick, "who": " "}]):
            with pytest.raises(StoreInvalidInput):
                carry.set_picks(s, "handover", hid, ln.id, bad)
        carry.set_picks(s, "handover", hid, ln.id, [pick])
        got = carry.get(s, "handover", hid)
        assert (got.safety_none, got.safety_note, got.picks, got.snapshot) == (False, "Slippery floor", [pick], None)
        carry.freeze(s, "handover", hid, ln.id, {"signed": True})
        assert carry.get(s, "handover", hid).snapshot == {"signed": True}
        with pytest.raises(StoreInvalidTransition):
            carry.set_picks(s, "handover", hid, ln.id, [])
    with pytest.raises(DBAPIError, match="signed"):
        with a() as s:
            s.conn.execute(text("update handover_carry set picks = '[]' where handover_id = :i"), {"i": hid})


def test_a_restricted_tickets_repair_is_not_read_by_others_and_never_on_a_handover(engine, tenants, a):
    other = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": other})
    with a() as s:
        plant, ln, m = a_line(s)
        tid = a_ticket(s, plant, m, "Private matter", restricted=True)
        held = repairs.answer(s, "ticket", tid, "temporary", name="Sample Sam")
        later = datetime.now(UTC) + timedelta(hours=1)
        assert [r.id for r in repairs.open_temporary(s, line_id=ln.id)] == [held.id]     # the owner reads it
        assert carry.open_items(s, ln.id, later) == []                                  # a handover is read by everyone
    with tenant_session(engine, tenants[0].tenant_id, other) as s:
        assert repairs.open_temporary(s, line_id=ln.id) == [] and repairs.open_temporary(s, machine_id=m.id) == []
        assert repairs.find(s, "ticket", tid) is None and repairs.answers_for(s, [("ticket", tid)]) == {}
        assert carry.open_items(s, ln.id, later) == []
        with pytest.raises(StoreNotFound):
            repairs.get(s, held.id)
