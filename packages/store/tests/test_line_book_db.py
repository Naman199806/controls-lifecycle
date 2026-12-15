"""store.line_book against a real Postgres with RLS (brief 202): pages and templates, General saves, Controlled change
requests through the team matrix, the Management of change mirror, effective dates, acknowledgements, search, audit."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, moc, plants, routing, tenant_session
from store import line_book as lb
from store import line_book_rules as R
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden

SETPOINTS = {"columns": [{"key": "name", "label": "Setpoint", "unit": ""}, {"key": "value", "label": "Value", "unit": "ml"},
                         {"key": "min", "label": "Min", "unit": "ml"}, {"key": "max", "label": "Max", "unit": "ml"}],
             "rows": [{"id": "fill", "cells": {"name": "Fill volume", "value": "500", "min": "490", "max": "510"}}]}


def _user(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant_id, "u": uid, "r": role})
    return uid


@pytest.fixture
def world(engine, tenants):
    """A plant with a line and a filler; Controls, Production and Quality each have a lead; an operator on Production."""
    t = tenants[0]
    admin = (t.user_id, "Erin Admin")
    ctl, prod, qual, op, req = (_user(engine, t.tenant_id) for _ in range(5))
    names = {ctl: "Dev Controls", prod: "Pat Production", qual: "Quinn Quality", op: "Olive Operator", req: "Rae Requester"}
    with tenant_session(engine, t.tenant_id, t.user_id) as s:
        plant = plants.create(s, f"Book plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, plant.id, "Line 2")
        m = machines.create(s, ln.id, "Filler 2")
        cfg = routing.config(s, plant.id)
        team = {x["name"]: x["id"] for x in cfg["teams"]}
        routing.save_team(s, plant.id, name="Controls", team_id=team["Controls"], lead=(ctl, names[ctl]))
        routing.save_team(s, plant.id, name="Production", team_id=team["Production"], lead=(prod, names[prod]), members=[(op, names[op])])
        routing.save_team(s, plant.id, name="Quality", team_id=team["Quality"], lead=(qual, names[qual]))
    w = {"engine": engine, "tenant": t.tenant_id, "plant": plant.id, "line": ln.id, "machine": m.id, "admin": admin,
         "ctl": (ctl, names[ctl]), "prod": (prod, names[prod]), "qual": (qual, names[qual]), "op": (op, names[op]),
         "req": (req, names[req]), "team": team}

    def as_(person):
        return tenant_session(engine, t.tenant_id, person[0])
    w["as"] = as_
    return w


def _settings_section(w):
    with w["as"](w["admin"]) as s:
        pid = lb.ensure_page(s, w["admin"], line_id=w["line"])
        page = lb.get_page(s, pid)
        sec = next(x for x in page["sections"] if x["type"] == "settings")
        return pid, sec["id"]


def test_line_page_comes_from_the_template_once_and_other_tenants_see_nothing(world, engine, tenants):
    w = world
    with w["as"](w["admin"]) as s:
        pid = lb.ensure_page(s, w["admin"], line_id=w["line"])
        assert lb.ensure_page(s, w["admin"], line_id=w["line"]) == pid
        page = lb.get_page(s, pid)
        assert page["kind"] == "line" and page["title"] == "Line 2 line book" and [p["kind"] for p in page["path"]] == ["plant", "line"]
        types = [x["type"] for x in page["sections"]]
        assert types[:3] == ["announcements", "contacts", "shift_pattern"] and "settings" in types and "links" in types
        links = next(x for x in page["sections"] if x["type"] == "links")
        assert any(i["url"].endswith("/setup") for i in links["content"]["items"])     # live links, not copied data
        assert next(x for x in page["sections"] if x["type"] == "settings")["controlled"] is True
        assert next(x for x in page["sections"] if x["type"] == "contacts")["controlled"] is False
        mp = lb.ensure_page(s, w["admin"], machine_id=w["machine"])
        assert lb.get_page(s, mp)["path"][-1]["name"] == "Filler 2"
        plant_page = lb.ensure_page(s, w["admin"], plant_id=w["plant"])
        free = lb.create_free_page(s, w["plant"], "Night shift handbook", w["admin"])
        assert {p["kind"] for p in lb.list_pages(s, w["plant"])} == {"plant", "line", "machine", "free"} and plant_page and free
    other = tenants[1]
    with tenant_session(engine, other.tenant_id, other.user_id) as s:
        assert s.conn.execute(text("select count(*) from book_page")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            lb.get_page(s, pid)


def test_general_section_saves_at_once_with_history_and_anyone_can_revert(world):
    w = world
    with w["as"](w["admin"]) as s:
        pid = lb.ensure_page(s, w["admin"], line_id=w["line"])
        sec = next(x for x in lb.get_page(s, pid)["sections"] if x["type"] == "how_to")
    with w["as"](w["op"]) as s:
        got = lb.save_general(s, sec["id"], {"text": "Wipe the capper sensor weekly"}, w["op"], summary="First tip")
        assert got["version"] == 1 and got["content"]["text"].startswith("Wipe") and got["updated_by_name"] == "Olive Operator"
    with w["as"](w["req"]) as s:
        lb.save_general(s, sec["id"], {"text": "Wipe the capper sensor every shift"}, w["req"], base_version=1)
        with pytest.raises(StoreInvalidTransition) as e:
            lb.save_general(s, sec["id"], {"text": "late"}, w["req"], base_version=1)       # someone saved first
        assert e.value.details["book_code"] == R.VERSION_CONFLICT
        back = lb.revert(s, sec["id"], 1, w["req"])
        assert back["version"] == 3 and back["content"]["text"] == "Wipe the capper sensor weekly"
        hist = lb.versions(s, sec["id"])
        assert [h["version"] for h in hist] == [3, 2, 1] and hist[0]["reverted_to"] == 1 and hist[1]["by_name"] == "Rae Requester"
        d = lb.diff_versions(s, sec["id"], 2, 1)
        assert d["changed"] and d["from_version"] == 1
        assert lb.save_general(s, sec["id"], {"text": "Wipe the capper sensor weekly"}, w["req"])["version"] == 3     # no empty versions


def test_controlled_section_refuses_a_direct_edit(world):
    w = world
    _, sid = _settings_section(w)
    with w["as"](w["req"]) as s:
        with pytest.raises(StoreInvalidTransition) as e:
            lb.save_general(s, sid, SETPOINTS, w["req"])
        assert e.value.details["book_code"] == R.CONTROLLED and e.value.details["teams"]
        with pytest.raises(StoreInvalidTransition):
            lb.revert(s, sid, 1, w["req"])
        sec = next(x for x in lb.get_page(s, lb.ensure_page(s, w["req"], line_id=w["line"]))["sections"] if x["id"] == sid)
        assert sec["version"] == 0 and sorted(sec["team_names"]) == ["Controls", "Production", "Quality"]
        # a General section refuses a change request
        notes = next(x for x in lb.get_page(s, lb.ensure_page(s, w["req"], line_id=w["line"]))["sections"] if x["type"] == "lessons")
        with pytest.raises(StoreInvalidTransition) as e:
            lb.create_change(s, notes["id"], w["req"], content={"text": "x"}, reason="r")
        assert e.value.details["book_code"] == R.GENERAL


def test_setpoint_change_three_teams_approve_then_published_and_operators_acknowledge(world):
    w = world
    pid, sid = _settings_section(w)
    with w["as"](w["req"]) as s:
        c = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="Product spec moved to 500 ml",
                             impact={"lines": ["Line 2"], "machines": ["Filler 2"], "shifts": ["night"]})
        assert c["status"] == "draft" and c["ref"].startswith("LB-") and c["moc_id"] is None
        cid = c["id"]
        with pytest.raises(StoreInvalidInput) as e:
            lb.update_change(s, cid, w["req"], reason="")
            lb.submit_change(s, cid, w["req"])
        assert e.value.details["book_code"] == R.REASON_REQUIRED
        lb.update_change(s, cid, w["req"], reason="Product spec moved to 500 ml")
        c = lb.submit_change(s, cid, w["req"])
        assert c["status"] == "in_review" and [t["name"] for t in c["teams"]] == ["Controls", "Production", "Quality"]
        assert c["moc_ref"] and c["moc_status"] == "review"           # mirrored in the Management of change register
        assert c["diff"]["rows"][0]["status"] == "added"
    # the approved version is still the old one (nothing approved yet) until all three teams have approved
    with w["as"](w["admin"]) as s:
        assert lb.get_section(s, sid)["version"] == 0
    with w["as"](w["req"]) as s:                                       # the requester cannot approve their own change
        with pytest.raises((StoreInvalidTransition, TenantForbidden)):
            lb.decide(s, cid, w["team"]["Controls"], "approve", w["req"])
    with w["as"](w["op"]) as s:                                        # an operator is not on Controls
        with pytest.raises(TenantForbidden):
            lb.decide(s, cid, w["team"]["Controls"], "approve", w["op"])
        assert [x["id"] for x in lb.list_changes(s, w["plant"], waiting_for_me=True)] == [cid]   # members of Production decide for it too
    with w["as"](w["ctl"]) as s:
        assert [x["id"] for x in lb.list_changes(s, w["plant"], waiting_for_me=True)] == [cid]
        c = lb.decide(s, cid, w["team"]["Controls"], "approve", w["ctl"], comment="Setpoint matches the recipe")
        assert c["status"] == "in_review" and c["pending"] == ["Production", "Quality"] and c["waiting_for_me"] is False
        with pytest.raises(TenantForbidden):                           # a Controls lead cannot answer for Quality
            lb.decide(s, cid, w["team"]["Quality"], "approve", w["ctl"])
    with w["as"](w["prod"]) as s:
        assert lb.decide(s, cid, w["team"]["Production"], "approve", w["prod"])["status"] == "in_review"
    with w["as"](w["qual"]) as s:
        c = lb.decide(s, cid, w["team"]["Quality"], "approve", w["qual"])
    assert c["status"] == "published" and c["published_version"] == 1 and c["moc_status"] == "approved"
    with w["as"](w["op"]) as s:
        sec = lb.get_section(s, sid)
        assert sec["version"] == 1 and sec["content"]["rows"][0]["cells"]["value"] == "500"
        mine = lb.my_acks(s)
        assert len(mine) == 1 and mine[0]["required"] is True and mine[0]["headline"].startswith("Changed: Line 2")
        assert lb.unacknowledged(s, line_id=w["line"])["count"] >= 1
        done = lb.acknowledge(s, mine[0]["id"])
        assert done["acked_at"] is not None and lb.my_acks(s) == []
    with w["as"](w["ctl"]) as s:
        theirs = s.conn.execute(text("select id from book_ack where user_id = :u"), {"u": w["prod"][0]}).scalar_one()
        with pytest.raises(StoreNotFound):                                    # an acknowledgement is only ever your own
            lb.acknowledge(s, theirs)
    with w["as"](w["admin"]) as s:
        un = lb.unacknowledged(s, line_id=w["line"])
        assert un["count"] >= 1 and "Olive Operator" not in un["people"]
        assert lb.get_page(s, pid)["unacknowledged"] == un["count"]


def test_reject_and_changes_requested_paths(world):
    w = world
    _, sid = _settings_section(w)
    with w["as"](w["req"]) as s:
        c = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="Tighten the limits", submit=True)
        cid = c["id"]
    with w["as"](w["qual"]) as s:
        with pytest.raises(StoreInvalidInput) as e:
            lb.decide(s, cid, w["team"]["Quality"], "reject", w["qual"])        # a reason is required
        assert e.value.details["book_code"] == R.REASON_REQUIRED
        c = lb.decide(s, cid, w["team"]["Quality"], "changes", w["qual"], comment="Add the unit")
        assert c["status"] == "changes_requested" and c["teams"][2]["state"] == "changes"
    with w["as"](w["req"]) as s:
        lb.comment(s, cid, w["req"], "Unit added")
        lb.update_change(s, cid, w["req"], reason="Tighten the limits, units added")
        c = lb.submit_change(s, cid, w["req"])
        assert c["status"] == "in_review" and c["round"] == 2 and all(t["state"] == "pending" for t in c["teams"])
        assert [e["body"] for e in c["events"] if e["kind"] == "comment"] == ["Unit added"]
    with w["as"](w["prod"]) as s:
        c = lb.decide(s, cid, w["team"]["Production"], "reject", w["prod"], comment="Not before the audit")
        assert c["status"] == "rejected" and c["closed_reason"] == "Not before the audit" and c["moc_status"] == "rejected"
        with pytest.raises(StoreInvalidTransition):
            lb.decide(s, cid, w["team"]["Controls"], "approve", w["prod"])
    with w["as"](w["admin"]) as s:
        assert lb.get_section(s, sid)["version"] == 0                           # nothing was published


def test_effective_date_publishes_on_the_day(world):
    w = world
    _, sid = _settings_section(w)
    day = date(2027, 3, 1)
    with w["as"](w["req"]) as s:
        c = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="Start of the new product", effective_on=day, submit=True)
    for key in ("ctl", "prod", "qual"):
        with w["as"](w[key]) as s:
            c = lb.decide(s, c["id"], w["team"][{"ctl": "Controls", "prod": "Production", "qual": "Quality"}[key]], "approve", w[key],
                          today=date(2027, 2, 20))
    assert c["status"] == "approved"                                             # waiting for its date
    with w["as"](w["admin"]) as s:
        assert lb.get_section(s, sid)["version"] == 0
        assert lb.publish_due(s, w["plant"], today=date(2027, 2, 28)) == 0
        assert lb.publish_due(s, w["plant"], today=day) == 1
        assert lb.get_section(s, sid)["version"] == 1 and lb.get_change(s, c["id"])["status"] == "published"
        assert lb.publish_due(s, w["plant"], today=day) == 0


def test_a_change_made_stale_goes_back_instead_of_overwriting(world):
    w = world
    _, sid = _settings_section(w)
    other = {**SETPOINTS, "rows": [{"id": "fill", "cells": {"name": "Fill volume", "value": "480", "min": "470", "max": "490"}}]}
    with w["as"](w["req"]) as s:
        first = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="A", submit=True)
        second = lb.create_change(s, sid, w["req"], content=other, reason="B", submit=True)
    for cid in (first["id"], second["id"]):
        for key, team in (("ctl", "Controls"), ("prod", "Production"), ("qual", "Quality")):
            with w["as"](w[key]) as s:
                lb.decide(s, cid, w["team"][team], "approve", w[key])
    with w["as"](w["admin"]) as s:
        assert lb.get_change(s, first["id"])["status"] == "published"
        later = lb.get_change(s, second["id"])
        assert later["status"] == "changes_requested" and "published while this was in review" in later["events"][-1]["body"]
        assert lb.get_section(s, sid)["content"]["rows"][0]["cells"]["value"] == "500"


def test_make_general_needs_the_same_approval_and_admin_matrix_edits(world):
    w = world
    with w["as"](w["admin"]) as s:
        with pytest.raises(StoreInvalidTransition) as e:
            lb.set_type(s, w["plant"], "settings", controlled=False)
        assert e.value.details["book_code"] == R.NEEDS_APPROVAL
        st = lb.set_type(s, w["plant"], "notes", controlled=True, team_ids=[w["team"]["Quality"]])
        assert next(t for t in st["types"] if t["key"] == "notes")["controlled"] is True
        with pytest.raises(StoreInvalidInput):
            lb.set_type(s, w["plant"], "faq", controlled=True, team_ids=[])
        c = lb.request_make_general(s, w["plant"], "settings", w["admin"], "Moved to the MES recipe system")
        assert c["status"] == "in_review" and c["kind"] == "make_general" and len(c["teams"]) == 3
        assert lb.request_make_general(s, w["plant"], "settings", w["admin"], "again")["id"] == c["id"]
    with w["as"](w["req"]) as s:
        with pytest.raises(TenantForbidden):
            lb.set_type(s, w["plant"], "faq", controlled=True)                  # not an admin
    for key, team in (("ctl", "Controls"), ("prod", "Production"), ("qual", "Quality")):
        with w["as"](w[key]) as s:
            c = lb.decide(s, c["id"], w["team"][team], "approve", w[key])
    assert c["status"] == "published"
    with w["as"](w["admin"]) as s:
        assert next(t for t in lb.settings(s, w["plant"])["types"] if t["key"] == "settings")["controlled"] is False


def test_restricted_free_page_is_hidden_from_others(world):
    w = world
    with w["as"](w["prod"]) as s:
        pid = lb.create_free_page(s, w["plant"], "Contract notes", w["prod"], restricted=True, viewers=[w["qual"][0]])
    with w["as"](w["qual"]) as s:
        assert lb.get_page(s, pid)["title"] == "Contract notes"
    with w["as"](w["op"]) as s:
        assert "Contract notes" not in [p["title"] for p in lb.list_pages(s, w["plant"])]
        with pytest.raises(StoreNotFound):
            lb.get_page(s, pid)
    with w["as"](w["admin"]) as s:
        assert lb.get_page(s, pid)["restricted"] is True
        with pytest.raises(StoreInvalidInput):
            lb.update_page(s, lb.ensure_page(s, w["admin"], line_id=w["line"]), restricted=True)


def test_search_overview_key_facts_audit_and_reminders(world):
    w = world
    pid, sid = _settings_section(w)
    with w["as"](w["admin"]) as s:
        contacts = next(x for x in lb.get_page(s, pid)["sections"] if x["type"] == "contacts")
        lb.save_general(s, contacts["id"], {"people": [{"name": "Dev Patel", "role": "Controls", "shift": "night", "phone": "555-0100"}]}, w["admin"])
        ann = next(x for x in lb.get_page(s, pid)["sections"] if x["type"] == "announcements")
        lb.save_general(s, ann["id"], {"text": "Changeover moved to Tuesday"}, w["admin"])
    with w["as"](w["req"]) as s:
        c = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="New spec", submit=True)
    with w["as"](w["op"]) as s:
        hits = lb.search(s, w["plant"], "tuesday")
        assert hits and hits[0]["section_title"] == "Announcements" and "Tuesday" in hits[0]["snippet"]
        assert [h for h in lb.search(s, w["plant"], "Line 2") if h["type"] == "page"]
        assert lb.search(s, w["plant"], "Fill volume") == []                       # a proposal is not searchable until approved
        assert lb.search(s, w["plant"], "x") == []
    with w["as"](w["ctl"]) as s:
        ov = lb.overview(s, w["plant"], now=datetime.now(timezone.utc) + timedelta(hours=80))
        assert [x["id"] for x in ov["waiting_for_you"]] == [c["id"]]
        assert ov["announcements"][0]["text"].startswith("Changeover") and ov["recent"][0]["section_title"]
        assert ov["reminders"][0]["level"] == "escalate" and set(ov["reminders"][0]["waiting_teams"]) == {"Controls", "Production", "Quality"}
        kf = lb.key_facts(s, pid)
        by = {f["key"]: f["value"] for f in kf["facts"]}
        assert by["shift_contacts"] == "Dev Patel (night)" and by["open_changes"] == "1" and by["owner"]
    for key, team in (("ctl", "Controls"), ("prod", "Production"), ("qual", "Quality")):
        with w["as"](w[key]) as s:
            lb.decide(s, c["id"], w["team"][team], "approve", w[key], comment="ok")
    with w["as"](w["admin"]) as s:
        assert lb.search(s, w["plant"], "Fill volume")
        rows = lb.audit_rows(s, w["plant"])
        events = [r["event"] for r in rows]
        assert "Saved (general edit)" in events and "Published (approved change)" in events and "Change request" in events
        assert any("Controls approved" in r["detail"] for r in rows)
        assert all(r["page"] == "Line 2 line book" for r in lb.audit_rows(s, w["plant"], page_id=pid))
        fm = lb.key_facts(s, pid)
        assert {f["key"]: f["value"] for f in fm["facts"]}["settings"].startswith("Fill volume")


def test_moc_mirror_records_each_team_and_skips_pages_without_machines(world):
    w = world
    _, sid = _settings_section(w)
    with w["as"](w["req"]) as s:
        c = lb.create_change(s, sid, w["req"], content=SETPOINTS, reason="New spec", submit=True)
        m = moc.get_request(s, c["moc_id"])
        assert m.kind == "parameter" and m.machine_ids == [w["machine"]] and "version 0" in m.rollback_plan
    with w["as"](w["ctl"]) as s:
        lb.decide(s, c["id"], w["team"]["Controls"], "approve", w["ctl"], comment="fine")
        assert [a.approver_name for a in moc.get_request(s, c["moc_id"]).approvals] == ["Dev Controls"]
    with w["as"](w["admin"]) as s:                       # a plant page has no line: no MOC entry, the approvals are the record
        pp = lb.ensure_page(s, w["admin"], plant_id=w["plant"])
        safety = next(x for x in lb.get_page(s, pp)["sections"] if x["type"] == "safety")
    with w["as"](w["req"]) as s:
        c2 = lb.create_change(s, safety["id"], w["req"], content={"items": [{"text": "Lock out before guarding is opened"}]},
                              reason="Audit finding", submit=True)
        assert c2["moc_id"] is None and any("no Management of change" in e["body"] for e in c2["events"])
        assert [t["name"] for t in c2["teams"]] == ["Production", "EHS"] or [t["name"] for t in c2["teams"]] == ["EHS", "Production"]
