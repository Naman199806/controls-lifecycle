"""Incident timeline repository (brief 88) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import incidents as inc
from store import lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def now() -> datetime:
    return datetime.now(timezone.utc)


def filler(s, tag=None, *, oem="Krones", model="Modulfill VFS"):
    tag = tag or uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Incident plant {tag}").id, "Filler line 1")
    return ln, machines.create(s, ln.id, f"Filler {tag}", oem=oem, model=model)


def opened(s, m, **kw):
    d = dict(title="Filler stopped: infeed jam", machine_id=m.id, fault_code="f-231", severity=1)
    d.update(kw)
    return inc.create(s, inc.IncidentIn(**d))


def test_create_prefills_line_and_records_opened_event(a):
    with a() as s:
        ln, m = filler(s)
        i = opened(s, m)
        assert (i.status, i.severity, i.fault_code, i.line_id, i.machine_name) == ("open", 1, "F-231", ln.id, m.name)
        assert i.opened_by == s.user_id and i.owner_id == s.user_id and i.started_at <= now()
        ev = inc.list_events(s, i.id)
        assert [(e.kind, e.data.get("to")) for e in ev] == [("status_change", "open")]
        assert inc.get(s, i.id).id == i.id
        with pytest.raises(StoreInvalidInput):
            inc.create(s, inc.IncidentIn(title=" ", machine_id=m.id))
        with pytest.raises(StoreInvalidInput):
            inc.create(s, inc.IncidentIn(title="x", machine_id=m.id, severity=7))
        with pytest.raises(StoreInvalidInput):
            inc.create(s, inc.IncidentIn(title="x", machine_id=m.id, started_at=now() + timedelta(hours=1)))
        free = inc.create(s, inc.IncidentIn(title="Air pressure low on the line"))     # plain "New incident"
        assert free.machine_id is None and free.line_id is None


def test_create_from_downtime_event_takes_machine_start_and_code(a):
    with a() as s:
        ln, m = filler(s)
        started = now() - timedelta(minutes=50)
        dt = s.conn.execute(text(
            "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
            "reason_code, reason_text) values (:t, :l, :m, :k, :st, :en, 'JAM', 'Bottle jam') returning id"),
            {"t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex, "st": started,
             "en": started + timedelta(minutes=20)}).scalar_one()
        ref = inc.downtime_event(s, dt)
        assert (ref.machine_id, ref.reason_code) == (m.id, "JAM")
        i = inc.create(s, inc.IncidentIn(title="Jam", downtime_event_id=dt))
        assert (i.machine_id, i.fault_code, i.downtime_event_id) == (m.id, "JAM", dt)
        assert abs((i.started_at - started).total_seconds()) < 1


def test_events_server_time_backdating_kinds_and_corrections(a):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        chk = inc.add_event(s, i.id, inc.EventIn(kind="check", text="Infeed photo eye clean", result=None))
        assert chk.author_id == s.user_id and not chk.backdated and abs((chk.ts - now()).total_seconds()) < 60
        tried = inc.add_event(s, i.id, inc.EventIn(kind="action", text="Reset the star wheel clutch",
                                                   result="did_not_work"))
        assert tried.result == "did_not_work"
        with pytest.raises(StoreInvalidInput):               # backdating needs a reason
            inc.add_event(s, i.id, inc.EventIn(kind="note", text="Operator saw smoke", ts=now() - timedelta(hours=1)))
        back = inc.add_event(s, i.id, inc.EventIn(kind="observation", text="Operator saw smoke",
                                                  ts=now() - timedelta(minutes=30),
                                                  backdate_reason="Told me at the start of my shift"))
        assert back.backdated and back.backdate_reason.startswith("Told me")
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, i.id, inc.EventIn(kind="note", text="from the future", ts=now() + timedelta(hours=1)))
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, i.id, inc.EventIn(kind="status_change", text="sneaky"))
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, i.id, inc.EventIn(kind="note", text="x", result="worked"))   # result only on tries/checks
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, i.id, inc.EventIn(kind="measurement", data={"value": "high"}))
        meas = inc.add_event(s, i.id, inc.EventIn(kind="measurement", text="Air at the valve island",
                                                  data={"value": 4.2, "unit": "bar"}))
        assert meas.data == {"value": 4.2, "unit": "bar"}
        part = inc.add_event(s, i.id, inc.EventIn(kind="part_used", data={"catalog": "1756-if16 /b", "qty": 2}))
        assert (part.data["catalog"], part.data["series"], part.data["qty"]) == ("1756-IF16", "B", 2)
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, i.id, inc.EventIn(kind="handover", text="Next: check the cam", data={"to": "Night"}))
        fixed = inc.add_event(s, i.id, inc.EventIn(kind="check", text="Infeed photo eye dirty", corrects=chk.id))
        assert fixed.corrects == chk.id
        ev = inc.list_events(s, i.id)
        assert [e.id for e in ev][0] == back.id                        # ordered by ts: the backdated one first
        assert next(e for e in ev if e.id == chk.id).superseded_by == fixed.id
        assert [e.kind for e in inc.list_events(s, i.id, kinds=["part_used"])] == ["part_used"]
        other = opened(s, m)
        with pytest.raises(StoreInvalidInput):
            inc.add_event(s, other.id, inc.EventIn(kind="note", text="x", corrects=chk.id))


def test_events_are_append_only_in_the_database(a, svc):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        e = inc.add_event(s, i.id, inc.EventIn(kind="note", text="first"))
    with a() as s:            # a tenant user has no update/delete policy: nothing changes
        assert s.conn.execute(text("update incident_event set text = 'rewritten' where id = :id"),
                              {"id": e.id}).rowcount == 0
        assert s.conn.execute(text("delete from incident_event where id = :id"), {"id": e.id}).rowcount == 0
    with pytest.raises(DBAPIError, match="append-only"):
        with svc() as s:      # and the trigger refuses it for every role
            s.conn.execute(text("update incident_event set text = 'rewritten' where id = :id"), {"id": e.id})
    with pytest.raises(DBAPIError, match="append-only"):
        with svc() as s:      # even the service role cannot delete one event
            s.conn.execute(text("delete from incident_event where id = :id"), {"id": e.id})
    with svc() as s:          # removing the whole incident still cascades
        s.conn.execute(text("delete from incident where id = :id"), {"id": i.id})
        assert s.conn.execute(text("select count(*) from incident_event where incident_id = :id"),
                              {"id": i.id}).scalar_one() == 0


def test_handover_moves_owner_and_is_the_latest_card(a, tenants):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        h = inc.add_event(s, i.id, inc.EventIn(kind="handover", text="Clutch reset did not help. Next: check the cam.",
                                               data={"from": "Ana (day)", "to": "Raj (night)",
                                                     "to_user_id": str(tenants[0].user_id)}))
        assert h.data["to"] == "Raj (night)"
        f = inc.timeline_facts(inc.get(s, i.id), inc.list_events(s, i.id), now=now())
        assert f.handover is not None and f.handover.id == h.id


def test_status_flow_resolve_needs_fix_close_needs_containment(a):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        assert inc.set_status(s, i.id, "monitoring").status == "monitoring"
        with pytest.raises(StoreInvalidInput):
            inc.set_status(s, i.id, "resolved")                    # what fixed it?
        with pytest.raises(StoreInvalidTransition):
            inc.set_status(s, i.id, "closed")
        contain = inc.add_action(s, i.id, inc.ActionIn(kind="containment", title="100% check of caps"))
        later = inc.add_action(s, i.id, inc.ActionIn(kind="containment", title="Spare cam on the shelf"))
        inc.add_action(s, i.id, inc.ActionIn(kind="preventive", title="Add cam to the PM"))
        r = inc.set_status(s, i.id, "resolved", fix_text="Replaced the worn infeed cam")
        assert (r.status, r.fix_text) == ("resolved", "Replaced the worn infeed cam") and r.resolved_at
        with pytest.raises(StoreInvalidTransition) as e:
            inc.set_status(s, i.id, "closed")
        assert set(e.value.details["open_containment"]) == {str(contain.id), str(later.id)}
        inc.update_action(s, contain.id, status="done")
        with pytest.raises(StoreInvalidInput):
            inc.set_status(s, i.id, "closed", defer={later.id: " "})
        c = inc.set_status(s, i.id, "closed", defer={later.id: "Cam on order, 3 weeks"})
        assert c.status == "closed" and c.closed_at
        acts = {x.id: x for x in inc.list_actions(s, i.id)}
        assert acts[contain.id].status == "done" and acts[contain.id].done_at
        assert acts[later.id].deferred_reason == "Cam on order, 3 weeks"
        changes = [(e.data.get("from"), e.data.get("to")) for e in inc.list_events(s, i.id) if e.kind == "status_change"]
        assert changes == [(None, "open"), ("open", "monitoring"), ("monitoring", "resolved"), ("resolved", "closed")]
        with pytest.raises(StoreInvalidTransition):                 # closed is read-only
            inc.add_event(s, i.id, inc.EventIn(kind="note", text="late"))
        with pytest.raises(StoreInvalidInput):
            inc.set_status(s, i.id, "maybe")


def test_actions_owner_due_dashboard_and_work_order(a):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        ev = inc.add_event(s, i.id, inc.EventIn(kind="observation", text="Cam lobe worn"))
        act = inc.add_action(s, i.id, inc.ActionIn(kind="corrective", title="Replace the infeed cam", owner_id=s.user_id,
                                                   due_on=(now() + timedelta(days=2)).date(), source_event_id=ev.id))
        assert (act.status, act.source_event_id, act.incident_title) == ("open", ev.id, i.title)
        with pytest.raises(StoreInvalidInput):
            inc.add_action(s, i.id, inc.ActionIn(kind="later", title="x"))
        mine = inc.open_actions(s, machine_id=m.id)
        assert [x.id for x in mine] == [act.id]
        wo = inc.action_work_order(s, act.id)
        assert wo.work_order_id and wo.work_order_external_id.startswith("INC-")
        assert inc.action_work_order(s, act.id).work_order_id == wo.work_order_id     # once
        done = inc.update_action(s, act.id, status="done")
        assert done.done_at and inc.open_actions(s, machine_id=m.id) == []
        assert inc.update_action(s, act.id, status="open").done_at is None


def test_summary_versions_are_kept(a):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        e = inc.add_event(s, i.id, inc.EventIn(kind="note", text="Jam at the infeed"))
        body = {"sections": [{"key": "what_happened", "title": "What happened",
                              "lines": [{"text": "Jam at the infeed", "cites": [str(e.id)]}]}]}
        v1 = inc.save_summary(s, i.id, text="What happened: Jam at the infeed [1]", body=body, origin="ai",
                              model="fake-1")
        v2 = inc.save_summary(s, i.id, text="Jam at the infeed; cam worn.", body={}, origin="person")
        assert inc.get(s, i.id).summary == "Jam at the infeed; cam worn."
        got = inc.list_summaries(s, i.id)
        assert [(x.id, x.origin) for x in got] == [(v1.id, "ai"), (v2.id, "person")]
        assert got[0].body == body and got[0].model == "fake-1"
        with pytest.raises(StoreInvalidInput):
            inc.save_summary(s, i.id, text="", body={}, origin="person")


def test_list_similar_and_search_resolved(a):
    tag = uuid.uuid4().hex[:6]
    code, word = f"F-{tag}", f"zq{tag}"            # unique per run: other tests resolve incidents too
    with a() as s:
        _, m = filler(s, oem="Krones", model=f"Modulfill {tag}")
        _, twin = filler(s, oem="Krones", model=f"Modulfill {tag}")
        _, other = filler(s, oem="Sidel", model=f"Combi {tag}")
        old = opened(s, twin, title="Infeed jam, bottles falling", fault_code=code)
        inc.add_event(s, old.id, inc.EventIn(kind="observation", text=f"Worn cam {word} on the infeed star wheel"))
        inc.set_status(s, old.id, "resolved", fix_text="Replaced the infeed cam")
        unrelated = opened(s, other, title=f"Label glue too cold {word}x", fault_code="L-9")
        inc.set_status(s, unrelated.id, "resolved", fix_text="Heater element replaced")
        still_open = opened(s, m, title="Infeed jam again", fault_code=code)
        assert inc.get(s, old.id).status == "resolved"

        sim = inc.list_similar(s, m.id, code.lower().replace("-", ""), "", 5)
        assert [x.incident.id for x in sim] == [old.id]             # open incidents are not knowledge yet
        assert any("model" in r.lower() for r in sim[0].reasons) and any(code.upper() in r for r in sim[0].reasons)
        assert [x.incident.id for x in inc.list_similar(s, None, None, f"glue {word}x", 5)] == [unrelated.id]
        assert still_open.id not in [x.incident.id for x in inc.list_similar(s, m.id, code, "", 5)]
        found = inc.search_resolved(s, f"cam {word}", 5)
        assert [x.incident.id for x in found] == [old.id]
        assert "Similar words in the record" in found[0].reasons
        assert inc.search_resolved(s, "  ", 5) == []

def test_rls_isolates_incidents_events_actions(a, b):
    with a() as s:
        _, m = filler(s)
        i = opened(s, m)
        inc.add_event(s, i.id, inc.EventIn(kind="note", text="secret"))
        act = inc.add_action(s, i.id, inc.ActionIn(kind="containment", title="check"))
        inc.set_status(s, i.id, "resolved", fix_text="Tenant A fix secret cam")
    with b() as s:
        with pytest.raises(StoreNotFound):
            inc.get(s, i.id)
        with pytest.raises(StoreNotFound):
            inc.add_event(s, i.id, inc.EventIn(kind="note", text="x"))
        with pytest.raises(StoreNotFound):
            inc.update_action(s, act.id, status="done")
        assert inc.search_resolved(s, "secret cam", 5) == []
        assert s.conn.execute(text("select count(*) from incident_event where incident_id = :i"),
                              {"i": i.id}).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            inc.create(s, inc.IncidentIn(title="x", machine_id=m.id))


def test_list_incidents_filters_and_pages(a):
    with a() as s:
        _, m = filler(s)
        x = opened(s, m)
        y = opened(s, m)
        inc.set_status(s, y.id, "monitoring")
        page = inc.list_incidents(s, machine_id=m.id, limit=1)
        assert [p.id for p in page.items] == [y.id] and page.next_cursor      # newest first
        nxt = inc.list_incidents(s, machine_id=m.id, limit=1, cursor=page.next_cursor)
        assert [p.id for p in nxt.items] == [x.id]
        assert [p.id for p in inc.list_incidents(s, machine_id=m.id, status=["monitoring"]).items] == [y.id]


def test_timeline_facts_durations_people_parts():
    t0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
    u1, u2 = uuid.uuid4(), uuid.uuid4()
    i = inc.Incident(id=uuid.uuid4(), machine_id=None, machine_name=None, machine_oem=None, machine_model=None,
                     line_id=None, line_name=None, title="t", status="resolved", severity=1, fault_code=None,
                     started_at=t0, resolved_at=t0 + timedelta(minutes=90), closed_at=None, downtime_event_id=None,
                     opened_by=u1, owner_id=u2, summary=None, fix_text="cam", created_at=t0, updated_at=t0)

    def ev(minutes, kind, author, **kw):
        return inc.Event(id=uuid.uuid4(), incident_id=i.id, ts=t0 + timedelta(minutes=minutes), author_id=author,
                         kind=kind, text=kw.get("text", ""), result=kw.get("result"), data=kw.get("data", {}),
                         corrects=None, backdate_reason=None, backdated=False, created_at=t0, superseded_by=None)

    evs = [ev(0, "status_change", u1), ev(10, "action", u1, result="did_not_work"),
           ev(25, "part_used", u2, data={"catalog": "1756-IF16", "qty": 1}), ev(90, "status_change", u2)]
    f = inc.timeline_facts(i, evs, now=t0 + timedelta(hours=5))
    assert f.downtime_seconds == 90 * 60                             # started -> resolved, not "now"
    assert f.gaps == {evs[1].id: 600, evs[2].id: 900, evs[3].id: 65 * 60}
    assert f.people == [u1, u2] and [p["catalog"] for p in f.parts] == ["1756-IF16"]
    assert f.tries == {"worked": 0, "did_not_work": 1, "partial": 0}


def test_part_status_lifecycle_and_shelf(a, svc):
    tag = uuid.uuid4().hex[:6].upper()
    cat = f"1756-T{tag}"
    with svc() as s:
        mid = s.conn.execute(text("insert into manufacturer (name) values (:n) returning id"),
                             {"n": f"Rockwell Automation {tag}"}).scalar_one()
        pid = s.conn.execute(text("insert into catalog_part (manufacturer_id, catalog_number) values (:m, :c) "
                                  "returning id"), {"m": mid, "c": cat}).scalar_one()
        s.conn.execute(text("insert into lifecycle_record (catalog_part_id, status, source_url) values "
                            "(:p, 'discontinued', 'https://vendor.example.com/lifecycle')"), {"p": pid})
    with a() as s:
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity) values (:t, :c, 3)"),
                       {"t": s.tenant_id, "c": cat.lower()})
        got = inc.part_status(s, [cat, "NOPE-1"])
        assert (got[cat].lifecycle_status, got[cat].on_shelf) == ("discontinued", 3)
        assert got[cat].lifecycle_source.startswith("https://")
        assert (got["NOPE-1"].lifecycle_status, got["NOPE-1"].on_shelf) == (None, 0)
