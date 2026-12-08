"""Shift handover repository (brief 93) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import incidents as inc
from store import lines, machines, plants
from store import shifts as sh
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

UTC = timezone.utc
START = datetime(2026, 12, 8, 6, tzinfo=UTC)
END = datetime(2026, 12, 8, 14, tzinfo=UTC)
SHIFTS = [{"name": "Early", "start": "06:00", "end": "14:00"}, {"name": "Late", "start": "14:00", "end": "22:00"}]


def line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Shift plant {tag}").id, "Filler line 1")
    return ln, machines.create(s, ln.id, f"Filler {tag}", oem="Krones", model="Modulfill")


def draft(s, ln, start=START, end=END, **kw):
    d = dict(shift_name="Early", shift_day=start.date(), start_at=start, end_at=end,
             sections={"facts": [{"id": "F1", "text": "Output 3600 of 4000"}]},
             narrative={"origin": "ai", "lines": [{"text": "Output was 3600 of 4000.", "cites": ["F1"]}]},
             narrative_status="ok", model="fake-1")
    d.update(kw)
    return sh.save_draft(s, ln.id, **d)


def test_calendar_set_get_and_rls(a, b):
    with a() as s:
        ln, _ = line(s)
        assert sh.get_calendar(s, ln.id) is None
        cal = sh.set_calendar(s, ln.id, tz="Europe/Berlin", shifts=SHIFTS, planned_output=4000,
                              thresholds={"max_scrap_rate": 0.02})
        assert (cal.tz, cal.planned_output, cal.shifts[0]["name"], cal.updated_by) == (
            "Europe/Berlin", 4000, "Early", s.user_id)
        again = sh.set_calendar(s, ln.id, tz="UTC", shifts=SHIFTS[:1], planned_output=None, thresholds={})
        assert again.tz == "UTC" and len(again.shifts) == 1 and again.planned_output is None
        assert sh.get_calendar(s, ln.id).tz == "UTC"
        with pytest.raises(StoreInvalidInput):
            sh.set_calendar(s, ln.id, tz="UTC", shifts=SHIFTS * 4, planned_output=None, thresholds={})
    with b() as s:
        with pytest.raises(StoreNotFound):
            sh.get_calendar(s, ln.id)
        with pytest.raises(StoreNotFound):
            sh.set_calendar(s, ln.id, tz="UTC", shifts=SHIFTS, planned_output=None, thresholds={})


def test_draft_upsert_edit_sign_acknowledge(a, engine, tenants):
    with a() as s:
        ln, _ = line(s)
        r = draft(s, ln)
        assert (r.status, r.shift_name, r.narrative["lines"][0]["cites"], r.built_by) == ("draft", "Early", ["F1"],
                                                                                         s.user_id)
        assert sh.find_report(s, ln.id, START).id == r.id
        r2 = draft(s, ln, sections={"facts": []})                       # rebuild replaces the built content
        assert r2.id == r.id and r2.sections == {"facts": []}
        e = sh.edit_report(s, r.id, lead_notes="Cam on order for line 1", safety_events=0, by_name="Ana")
        assert e.lead_notes == "Cam on order for line 1" and e.safety == {"events": 0}
        assert [x["field"] for x in e.edits] == ["lead_notes", "safety"] and e.edits[0]["by_name"] == "Ana"
        n = sh.edit_report(s, r.id, narrative_text="Ran 3600 of 4000.\nJam on the infeed.", by_name="Ana")
        assert n.narrative["origin"] == "person" and [x["text"] for x in n.narrative["lines"]] == [
            "Ran 3600 of 4000.", "Jam on the infeed."]
        assert draft(s, ln).narrative["origin"] == "person"             # a rebuild keeps a person's narrative
        with pytest.raises(StoreInvalidInput):
            sh.edit_report(s, r.id, safety_events=-1)
        with pytest.raises(StoreInvalidTransition):
            sh.acknowledge(s, r.id, "Raj")                              # not signed yet
        signed = sh.sign(s, r.id, "Ana")
        assert signed.status == "signed" and signed.signed_by == s.user_id and signed.signed_name == "Ana"
        for bad in (lambda: sh.edit_report(s, r.id, lead_notes="x"), lambda: draft(s, ln),
                    lambda: sh.sign(s, r.id, "Ana")):
            with pytest.raises(StoreInvalidTransition):
                bad()
        with pytest.raises(StoreInvalidTransition):
            sh.acknowledge(s, r.id, "Ana")                              # the incoming lead is someone else
        rid, tid = r.id, s.tenant_id
    raj = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": raj})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tid, "u": raj})
    from store import tenant_session

    with tenant_session(engine, tid, raj) as s:
        ack = sh.acknowledge(s, rid, "Raj")
        assert ack.status == "acknowledged" and ack.acknowledged_by == raj and ack.acknowledged_name == "Raj"
        with pytest.raises(StoreInvalidTransition):
            sh.acknowledge(s, rid, "Raj")
    with pytest.raises(DBAPIError, match="signed"):                    # frozen in the database too
        with engine.begin() as conn:
            conn.execute(text("update shift_report set lead_notes = 'changed' where id = :i"), {"i": rid})


def test_sign_needs_the_safety_count_and_reports_page_newest_first(a, b):
    with a() as s:
        ln, _ = line(s)
        r = draft(s, ln)
        with pytest.raises(StoreInvalidInput, match="safety"):
            sh.sign(s, r.id, "Ana")
        later = draft(s, ln, shift_name="Late", start=END, end=END + timedelta(hours=8))
        page = sh.list_reports(s, ln.id, limit=1)
        assert [x.id for x in page.items] == [later.id] and page.next_cursor
        assert [x.id for x in sh.list_reports(s, ln.id, cursor=page.next_cursor).items] == [r.id]
        sh.edit_report(s, r.id, safety_events=1)
        sh.sign(s, r.id, "Ana")
        assert sh.safety_by_day(s, ln.id, START - timedelta(days=1), END) == {START.date(): 1}
        rid = r.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            sh.get_report(s, rid)
        with pytest.raises(StoreNotFound):
            sh.list_reports(s, ln.id)


def test_window_facts_incidents_handover_parts_flags_and_actions(a):
    with a() as s:
        ln, m = line(s)
        other, om = line(s)
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code="F-231",
                                         started_at=datetime.now(UTC) - timedelta(hours=2)))
        inc.add_event(s, i.id, inc.EventIn(kind="handover", text="Cam looks worn, replace next",
                                           data={"from": "Ana", "to": "Raj"}))
        inc.add_event(s, i.id, inc.EventIn(kind="part_used", data={"catalog": "1756-if16", "qty": 2}))
        act = inc.add_action(s, i.id, inc.ActionIn(kind="corrective", title="Replace infeed cam",
                                                   due_on=date.today() + timedelta(days=2)))
        inc.create(s, inc.IncidentIn(title="Other line", machine_id=om.id))
        p = s.conn.execute(text("insert into process_parameter (id, tenant_id, machine_id, name, unit) values "
                                "(gen_random_uuid(), :t, :m, 'Fill temp', 'C') returning id"),
                           {"t": s.tenant_id, "m": m.id}).scalar_one()
        now = datetime.now(UTC)
        s.conn.execute(text(
            "insert into process_event (id, tenant_id, machine_id, parameter_id, kind, rule_id, title, start_ts, "
            "end_ts, sample_count, citation) values (gen_random_uuid(), :t, :m, :p, 'out_of_spec', 'above_usl', "
            "'Fill temp above USL', :a, :a, 3, 'AIAG SPC manual')"), {"t": s.tenant_id, "m": m.id, "p": p,
                                                                    "a": now - timedelta(minutes=30)})
        lo, hi = now - timedelta(hours=8), now + timedelta(minutes=1)
        incs = sh.incidents_in_window(s, ln.id, lo, hi)
        assert [x.title for x in incs] == ["Infeed jam"] and incs[0].machine_name == m.name
        notes = sh.handover_notes(s, ln.id, lo, hi)
        assert notes[0].text == "Cam looks worn, replace next" and notes[0].incident_title == "Infeed jam"
        parts = sh.parts_used(s, ln.id, lo, hi)
        assert (parts[0].catalog, parts[0].qty) == ("1756-IF16", 2)
        flags = sh.process_flags(s, ln.id, lo, hi)
        assert (flags[0].kind, flags[0].parameter_name, flags[0].machine_name) == ("out_of_spec", "Fill temp", m.name)
        assert [x.id for x in sh.open_incident_actions(s, ln.id)] == [act.id]
        later = sh.incidents_in_window(s, ln.id, now + timedelta(hours=1), now + timedelta(hours=2))
        assert [x.title for x in later] == ["Infeed jam"]                     # still open: still on the report
        assert sh.incidents_in_window(s, ln.id, now - timedelta(days=2), now - timedelta(days=1)) == []


def test_meeting_actions_link_incident_actions_and_carry_over(a, b):
    today = date(2026, 12, 8)
    with a() as s:
        ln, m = line(s)
        other, om = line(s)
        a1 = sh.add_action(s, ln.id, sh.MeetingActionIn(title="Fix label web sensor", category="quality",
                                                        owner_name="Raj", due_on=today - timedelta(days=1),
                                                        meeting_day=today - timedelta(days=1),
                                                        problem_key="M2|LBL"))
        assert (a1.status, a1.category, a1.owner_name, a1.linked) == ("open", "quality", "Raj", False)
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id))
        ia = inc.add_action(s, i.id, inc.ActionIn(kind="corrective", title="Replace infeed cam"))
        linked = sh.add_action(s, ln.id, sh.MeetingActionIn(title="", meeting_day=today, incident_action_id=ia.id,
                                                            due_on=today + timedelta(days=3), owner_name="Ana"))
        assert linked.title == "Replace infeed cam" and linked.linked and linked.incident_id == i.id
        assert inc.get_action(s, ia.id).due_on == today + timedelta(days=3)       # same action list
        with pytest.raises(StoreInvalidInput):                                    # one meeting row per action
            sh.add_action(s, ln.id, sh.MeetingActionIn(title="", meeting_day=today, incident_action_id=ia.id))
        oi = inc.create(s, inc.IncidentIn(title="Elsewhere", machine_id=om.id))
        oa = inc.add_action(s, oi.id, inc.ActionIn(kind="corrective", title="Other line item"))
        with pytest.raises(StoreInvalidInput, match="line"):
            sh.add_action(s, ln.id, sh.MeetingActionIn(title="", meeting_day=today, incident_action_id=oa.id))
        with pytest.raises(StoreInvalidInput):
            sh.add_action(s, ln.id, sh.MeetingActionIn(title=" ", meeting_day=today))
        with pytest.raises(StoreInvalidInput):
            sh.add_action(s, ln.id, sh.MeetingActionIn(title="x", category="vibes", meeting_day=today))

        done = sh.update_action(s, linked.id, status="done")
        assert done.status == "done" and inc.get_action(s, ia.id).status == "done"
        inc.update_action(s, ia.id, status="open")
        assert sh.get_action(s, linked.id).status == "open"                       # reads through the incident item
        moved = sh.update_action(s, a1.id, due_on=today + timedelta(days=1), owner_name="Lee", title="Fix sensor")
        assert (moved.due_on, moved.owner_name, moved.title) == (today + timedelta(days=1), "Lee", "Fix sensor")
        sh.update_action(s, a1.id, status="cancelled")
        assert {x.id for x in sh.list_actions(s, ln.id)} == {linked.id}
        assert {x.id for x in sh.list_actions(s, ln.id, closed_since=today - timedelta(days=1))} == {a1.id, linked.id}
        aid = a1.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            sh.get_action(s, aid)
        with pytest.raises(StoreNotFound):
            sh.list_actions(s, ln.id)
