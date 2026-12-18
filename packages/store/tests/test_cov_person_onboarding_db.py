"""Coverage for store.person_onboarding database functions: templates, steps, evidence, requests, outbox, nudges, champions."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, org, plants, tenant_session, tickets
from store import person_onboarding as po
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def _tag():
    return uuid.uuid4().hex[:6]


def _user(engine, tenants):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    return uid


def _invite(engine, tenants, accepted=False):
    """A real tenant_invite row (onboarding_person.invite_id points at it)."""
    iid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into tenant_invite (id, tenant_id, email, role, token_hash, expires_at, accepted_at) "
                          "values (:i, :t, :e, 'member', :h, now() + interval '7 days', :a)"),
                     {"i": iid, "t": tenants[0].tenant_id, "e": f"{_tag()}@example.com", "h": uuid.uuid4().hex + uuid.uuid4().hex,
                      "a": datetime.now(timezone.utc) - timedelta(days=3) if accepted else None})
    return iid


@pytest.fixture
def plant(a):
    with a() as s:
        return plants.create(s, f"PO {_tag()}")


def sess(engine, tenants, uid):
    return tenant_session(engine, tenants[0].tenant_id, uid)


def test_templates_and_save_rules(engine, tenants, a, b, plant):
    champ, stranger = _user(engine, tenants), _user(engine, tenants)
    sections = [{"title": "Check", "items": ["one", " two ", ""]}]
    with a() as s:
        got = po.templates(s, plant.id)
        assert [t["key"] for t in got] == [t["key"] for t in po.TEMPLATES]
        assert po.templates(s, plant.id)[0]["title"] == got[0]["title"]                 # seeding is idempotent
        org.create_position(s, title="Maint", department="production", user_id=str(champ))
        po.set_champion(s, plant.id, "production", str(champ))
        saved = po.save_template(s, plant.id, "shift_handover", " Handover v2 ", sections)
        assert saved["title"] == "Handover v2" and saved["sections"] == [{"title": "Check", "items": ["one", "two"]}]
        with pytest.raises(StoreNotFound):
            po.save_template(s, plant.id, "nope", "T", sections)
        with pytest.raises(StoreInvalidInput):
            po.save_template(s, plant.id, "shift_handover", " ", sections)
        for bad in ([], [{"title": "", "items": []}], [{"title": "t", "items": ["x" * 201]}],
                    [{"title": "t", "items": ["x"] * 61}], [{"title": "t", "items": []}] * 13):
            with pytest.raises(StoreInvalidInput):
                po.save_template(s, plant.id, "shift_handover", "T", bad)
        with pytest.raises(StoreNotFound):
            po.templates(s, uuid.uuid4())
    with sess(engine, tenants, champ) as s:                                             # the department's champion may edit
        assert po.save_template(s, plant.id, "shift_handover", "By champion", sections)["title"] == "By champion"
        with pytest.raises(TenantForbidden):                                            # but not another department's
            po.save_template(s, plant.id, "pm_by_usage", "x", sections)
    with sess(engine, tenants, stranger) as s:
        with pytest.raises(TenantForbidden):
            po.save_template(s, plant.id, "shift_handover", "x", sections)
    with b() as s:
        with pytest.raises(StoreNotFound):
            po.templates(s, plant.id)
        with pytest.raises(StoreNotFound):
            po.save_template(s, plant.id, "shift_handover", "x", sections)


def test_sign_in_steps_and_step3(engine, tenants, a, b, plant):
    uid = _user(engine, tenants)
    now = datetime.now(timezone.utc)
    with sess(engine, tenants, uid) as s:
        assert po.sign_in(s) == {}                                                      # not in the chart yet
        assert po.record(s, str(uid)) is None
        with pytest.raises(StoreNotFound):
            po.request_change(s, kind="line", note="wrong")
    with a() as s:
        org.upsert_person(s, user_id=str(uid), name="Pat")
    with sess(engine, tenants, uid) as s:
        first = po.sign_in(s, now=now)
        assert first["signed_in_at"] == now and po.sign_in(s, now=now + timedelta(days=1))["signed_in_at"] == now
        po.confirm_patch(s, now=now)
        po.see_numbers(s, now=now)
        po.set_skipped(s, "goals", True)
        po.set_skipped(s, "goals", True)
        assert po.record(s, str(uid))["skipped"] == ["goals"]
        po.set_skipped(s, "goals", False)
        for bad in ("sign_in", "bogus"):
            with pytest.raises(StoreInvalidInput):
                po.set_skipped(s, bad, True)
        po.mark_step3(s, str(uid), sample=True, note="n" * 600, at=now)
        po.mark_step3(s, str(uid), at=now + timedelta(days=3))                           # the first time counts
        rec = po.record(s, str(uid))
        assert rec["step3_done_at"] == now and rec["step3_sample"] is True and len(rec["step3_note"]) == 500
        assert po.refresh_step3(s, str(uid), "production") == now
        assert po.refresh_step3(s, str(uuid.uuid4()), "production") is None
    with b() as s:
        assert po.sign_in(s) == {} and po.record(s, str(uid)) is None


def test_refresh_step3_reads_the_plants_own_records(engine, tenants, a, plant):
    uid = _user(engine, tenants)
    with a() as s:
        org.upsert_person(s, user_id=str(uid), name="Evi")
        ln = lines.create(s, plant.id, "L1")
        m = machines.create(s, ln.id, "M1")
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    with a() as s:
        po.record_invite(s, str(uid), invite_id=_invite(engine, tenants), reason="r" * 400, now=since)
        assert po.record(s, str(uid))["invite_reason"].startswith("r") and len(po.record(s, str(uid))["invite_reason"]) == 300
    with sess(engine, tenants, uid) as s:
        for dept in (*po.EVIDENCE, None, "npi"):
            assert po.refresh_step3(s, str(uid), dept) is None                           # nothing in the records yet
        t = tickets.create(s, plant.id, title="Quality hold", kind="quality_hold", by=(uid, "Evi"), owner=(uid, "Evi"))
        assert po.refresh_step3(s, str(uid), "quality") is not None                      # a hold made by the person
    uid2 = _user(engine, tenants)
    with a() as s:
        org.upsert_person(s, user_id=str(uid2), name="Walt")
        po.record_invite(s, str(uid2), invite_id=_invite(engine, tenants), reason="x", now=since)
    with sess(engine, tenants, uid2) as s:
        w = tickets.create(s, plant.id, title="Fix", by=(uid2, "Walt"), owner=(uid2, "Walt"))
        tickets.set_status(s, w["id"], (uid2, "Walt"), "done")
        assert po.refresh_step3(s, str(uid2), "maintenance") is not None
    uid3 = _user(engine, tenants)
    with a() as s:
        org.upsert_person(s, user_id=str(uid3), name="No Invite")
        po.mark_nudged(s, str(uid3), datetime.now(timezone.utc))                          # a row with no invite or sign-in
        assert po.refresh_step3(s, str(uid3), "production") is None


def test_data_and_goal_reads(engine, tenants, a, b, plant):
    uid = _user(engine, tenants)
    now = datetime.now(timezone.utc)
    with a() as s:
        ln = lines.create(s, plant.id, "L1")
        m = machines.create(s, ln.id, "M1")
        assert po.plant_has_data(s, str(plant.id)) is False
        assert po.untagged_stops(s, [], now) == 0
        s.conn.execute(text("insert into downtime_event (tenant_id, machine_id, line_id, natural_key, started_at, ended_at, planned) "
                            "values (:t, :m, :l, :k, :a, :b, false)"),
                       {"t": s.tenant_id, "m": m.id, "l": ln.id, "k": _tag(), "a": now - timedelta(hours=2), "b": now - timedelta(hours=1)})
        assert po.untagged_stops(s, [str(ln.id)], now - timedelta(days=1)) == 1
        assert po.plant_has_data(s, str(plant.id)) is True and po.plant_has_data(s, None) is True
        assert po.plant_has_data(s, str(uuid.uuid4())) is False
        assert po.goals_to_answer(s) == [] and po.goals_answered(s) is False
    with b() as s:
        assert po.untagged_stops(s, [str(ln.id)], now - timedelta(days=1)) == 0
        assert po.plant_has_data(s, None) is False


def test_change_requests_and_outbox(engine, tenants, a, b, plant):
    uid = _user(engine, tenants)
    with a() as s:
        org.upsert_person(s, user_id=str(uid), name="Req Uester")
    with sess(engine, tenants, uid) as s:
        po.sign_in(s)
        for kw in ({"kind": "bogus", "note": "x"}, {"kind": "line", "note": " "}, {"kind": "line", "note": "x" * 501}):
            with pytest.raises(StoreInvalidInput):
                po.request_change(s, **kw)
        rid = po.request_change(s, kind="line", note="Not my line", target_id="t" * 200, target_label="L" * 300)
        with pytest.raises(TenantForbidden):
            po.change_requests(s)
        with pytest.raises(TenantForbidden):
            po.resolve_change_request(s, uuid.UUID(rid), "done")
    with a() as s:
        got = po.change_requests(s)
        assert [r["id"] for r in got] == [rid] and got[0]["name"] == "Req Uester" and len(got[0]["target_label"]) == 200
        with pytest.raises(StoreInvalidInput):
            po.resolve_change_request(s, uuid.UUID(rid), "nope")
        po.resolve_change_request(s, uuid.UUID(rid), "done")
        with pytest.raises(StoreNotFound):
            po.resolve_change_request(s, uuid.UUID(rid), "done")
        assert po.change_requests(s) == []
        po.queue_email(s, "a@example.com", "S" * 300, "B" * 5000)
        po.queue_email(s, "b@example.com", "Two", "Body")
        due = po.due_emails(s, limit=10)
        by_email = {d["email"]: d for d in due}   # the order of two rows queued together is not defined
        assert len(due) == 2 and len(by_email["a@example.com"]["subject"]) == 200 and len(by_email["a@example.com"]["body"]) == 4000
        po.finish_email(s, due[0]["id"], True)
        po.finish_email(s, due[1]["id"], False)
        assert po.due_emails(s) == []
    with b() as s:
        assert po.change_requests(s) == []
        assert po.due_emails(s) == []


def test_status_nudges_and_champions(engine, tenants, a, b, plant):
    boss, rep, ghost = _user(engine, tenants), _user(engine, tenants), _user(engine, tenants)
    now = datetime.now(timezone.utc)
    with a() as s:
        org.create_position(s, title="Boss", department="production", user_id=str(boss), name="Boss", plant_id=str(plant.id))
        org.create_position(s, title="Guest", department=None, email=f"g{_tag()}@example.com", name="Gee")
        org.create_position(s, title="Vacant")
        org.create_position(s, title="Rep", department="maintenance", user_id=str(rep), name="Rep", plant_id=str(plant.id))
        po.record_invite(s, str(boss), invite_id=_invite(engine, tenants), reason="x", now=now - timedelta(days=5))
        s.conn.execute(text("update onboarding_person set signed_in_at = :n where person_id = :p"),
                       {"n": now - timedelta(days=4), "p": boss})
        status = {p["person_id"]: p for p in po.people_status(s)}
        assert status[str(boss)]["signed_in_at"] and status[str(boss)]["department_key"] == "production"
        assert status[str(rep)]["invited_at"] is None and status[str(rep)]["step3_done_at"] is None
        due = po.due_nudges(s, now)
        assert [p["person_id"] for p in due] == [str(boss)]
        assert po.mark_nudged(s, str(boss), now) is True
        assert po.mark_nudged(s, str(boss), now) is False                                # not twice in two days
        assert po.due_nudges(s, now) == []
        assert po.mark_nudged(s, str(boss), now + timedelta(days=3)) is True
        assert po.mark_nudged(s, str(boss), now + timedelta(days=9)) is False            # never past two
        funnel = po.funnel_counts(status.values())
        assert next(f for f in funnel if f["department_key"] == "production")["signed_in"] == 1
        # champions
        assert [c for c in po.champions(s) if c['plant_id'] == str(plant.id)] == []
        po.set_champion(s, plant.id, "production", str(boss))
        po.set_champion(s, plant.id, "production", str(rep))
        assert [(c["department_key"], c["person_id"]) for c in po.champions(s) if c["plant_id"] == str(plant.id)] == [("production", str(rep))]
        with pytest.raises(StoreNotFound):
            po.set_champion(s, plant.id, "bogus", str(rep))
        with pytest.raises(StoreNotFound):
            po.set_champion(s, plant.id, "production", str(ghost))
        with pytest.raises(StoreNotFound):
            po.set_champion(s, uuid.uuid4(), "production", str(rep))
        po.set_champion(s, plant.id, "production", None)
        assert [c for c in po.champions(s) if c["plant_id"] == str(plant.id)] == []
    with sess(engine, tenants, rep) as s:
        with pytest.raises(TenantForbidden):
            po.set_champion(s, plant.id, "production", None)
    with b() as s:
        assert po.people_status(s) == [] and po.champions(s) == []
        with pytest.raises(StoreNotFound):
            po.set_champion(s, plant.id, "production", None)


def test_pure_rules():
    assert po.steps_for("npi") == ["sign_in", "patch", "action", "numbers"]
    assert po.steps_for(None, goals_waiting=1)[-1] == "goals"
    f = po.flow(po.steps_for("npi"), ["sign_in"], ["patch"])
    assert [x["status"] for x in f] == ["done", "skipped", "current", "todo"] and po.current_step(f) == "action"
    assert po.current_step([]) is None
    assert "added you as" in po.invite_reason("Maria", "Tech", "Quality", [("line", "L1")])
    assert po.invite_reason("Maria", "Tech", None, []).endswith("as Tech")
    assert po.persona_for("quality") == "quality" and po.persona_for(None) == "engineer"
