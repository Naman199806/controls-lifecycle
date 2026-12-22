"""Coverage for store.loss_tree over a real Postgres: reading, the sample tree, direct edits before go-live, the fault map,
change requests after go-live (both teams approve), unmapped codes and tenant isolation. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import loss_tree as L
from store import loss_tree_rules as R
from store import lines, machines, plants, routing, tenant_session
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


def tag() -> str:
    return uuid.uuid4().hex[:6]


def member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


def world(s):
    t = tag()
    p = plants.create(s, f"Loss plant {t}")
    ln = lines.create(s, p.id, f"Loss line {t}")
    return p, ln, machines.create(s, ln.id, f"Loss machine {t}")


def code(fn, *args, **kw):
    with pytest.raises((StoreInvalidInput, StoreInvalidTransition)) as e:
        fn(*args, **kw)
    return e.value.details.get("loss_code")


def leaf(tree, name):
    return next(n for n in tree["nodes"] if n["name"] == name)


def stop(s, ln, m, minutes, *, reason_code=None, reason_text=None, planned=False, ago_days=2):
    start = NOW - timedelta(days=ago_days)
    s.conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned, "
                        "reason_code, reason_text) values (:i, :t, :l, :m, :k, :a, :b, :p, :rc, :rt)"),
                   {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id, "m": m.id, "k": uuid.uuid4().hex, "a": start,
                    "b": start + timedelta(minutes=minutes), "p": planned, "rc": reason_code, "rt": reason_text})


def test_a_plant_without_a_tree_reads_as_empty_and_unknown_plants_are_404(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        tree = L.read_tree(s, p.id)
        assert tree["exists"] is False and tree["nodes"] == [] and tree["reasons"] == [] and tree["version"] == 0
        assert L.read_fault_map(s, p.id) == [] and L.roll_up(s, p.id) == {}
        assert L.suggest_reason(s, p.id, m.id, "F1") is None
        assert L.unmapped(s, p.id)["items"] == [] and L.record_candidates(s, p.id) == []
        assert L.overview(s, p.id)["tree"]["exists"] is False
        for fn in (L.read_tree, L.read_fault_map, L.unmapped, L.record_candidates):
            with pytest.raises(StoreNotFound):
                fn(s, uuid.uuid4())
        with pytest.raises(StoreNotFound):
            L.start_sample(s, uuid.uuid4(), by)
        assert code(L.go_live, s, p.id, by) == R.TREE_INVALID                         # nothing to set live yet
    with b() as s:
        with pytest.raises(StoreNotFound):
            L.read_tree(s, p.id)


def test_the_sample_tree_is_edited_before_go_live_and_the_map_follows_retired_reasons(a):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        tree = L.start_sample(s, p.id, by)
        assert tree["sample"] and tree["version"] == 1 and tree["reasons"] and not tree["live"]
        assert code(L.start_sample, s, p.id, by) == R.TREE_INVALID
        jam, blocked = leaf(tree, "Jam at infeed")["id"], leaf(tree, "Blocked sensor")["id"]
        # fault map: a machine line and a model line, validated against the active leaves
        saved = L.save_map(s, p.id, [{"code": " f021 ", "reason_id": jam, "machine_id": m.id},
                                     {"code": "E7", "reason_id": blocked, "model": "Filler 9000"}], by)
        assert saved["lines"] == 2
        assert code(L.save_map, s, p.id, [{"code": "F1", "reason_id": "nope", "machine_id": m.id}], by) == R.ORPHAN
        assert code(L.save_map, s, p.id, [{"code": "F1", "reason_id": jam, "machine_id": uuid.uuid4()}], by) == R.MAP_INVALID
        L.save_map(s, p.id, [{"code": "f21", "reason_id": blocked, "machine_id": m.id}], by)       # same code: changed, not added
        L.save_map(s, p.id, [{"code": "E7", "reason_id": "", "model": "Filler 9000"}], by)       # empty reason removes it
        got = L.read_fault_map(s, p.id)
        assert [x["reason_id"] for x in got] == [blocked]
        sug = L.suggest_reason(s, p.id, m.id, "F021")
        assert sug["scope"] == "machine" and sug["name"] == "Blocked sensor" and sug["source"] == "fault_map"
        assert L.suggest_reason(s, p.id, m.id, "  ") is None and L.suggest_reason(s, p.id, m.id, "ZZ9") is None
        # the model scope: a machine record with that model
        s.conn.execute(text("insert into machine_record (machine_id, tenant_id, model) values (:m, :t, 'Filler 9000')"), {"m": m.id, "t": s.tenant_id})
        L.save_map(s, p.id, [{"code": "M5", "reason_id": jam, "model": "Filler 9000"}], by)
        assert L.suggest_reason(s, p.id, m.id, "M5")["scope"] == "model"
        assert L.suggest_reason(s, p.id, None, "M5") is None
        # retire a reason into another leaf: nothing is dropped and the map line moves with it
        clean = [{k: n[k] for k in ("id", "parent_id", "name", "big_loss", "retired_into")} for n in tree["nodes"]]
        next(n for n in clean if n["id"] == blocked)["retired_into"] = jam
        after = L.save_tree(s, p.id, clean, by, summary="Retire blocked sensor")
        assert after["version"] == tree["version"] + 1 and after["source"] == "editor" and not after["sample"]
        assert [x["reason_id"] for x in L.read_fault_map(s, p.id) if x["code"] == "f21"] == [jam]
        assert code(L.save_tree, s, p.id, clean, by) == R.NO_CHANGE
        assert code(L.save_tree, s, p.id, "not a list", by) == R.TREE_INVALID
        with pytest.raises(StoreNotFound):
            L.save_tree(s, uuid.uuid4(), clean, by)


def test_a_tree_can_be_built_from_a_csv_and_merged_again(a):
    csv1 = "level 1,level 2,level 3,big loss\nBreakdown,Filler,Seal,breakdowns\nSetup,Changeover,Format,setup_changeover\n"
    csv2 = csv1 + "Minor stop,Infeed,Jam,minor_stops\n"
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        t1 = L.import_tree_csv(s, p.id, csv1, by)
        assert t1["source"] == "csv" and len(t1["reasons"]) == 2
        t2 = L.import_tree_csv(s, p.id, csv2, by)
        assert len(t2["reasons"]) == 3 and t2["version"] == 2
        assert [n["id"] for n in t1["nodes"]] == [n["id"] for n in t2["nodes"] if n["id"] in {x["id"] for x in t1["nodes"]}]
        assert code(L.import_tree_csv, s, p.id, "a,b\n1,2\n", by) == R.CSV_INVALID
        assert len(L.merge_csv([], csv1)) == 6


def test_map_csv_is_checked_against_the_tree_and_machines(a):
    csv = "level 1,level 2,level 3,big loss\nBreak,Filler,Seal,breakdowns\nMinor,Infeed,Jam,minor_stops\n"
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        L.import_tree_csv(s, p.id, csv, by)
        text_csv = ("code,reason,machine,model\n"
                    f"F1,Break > Filler > Seal,{m.name},\n"
                    "F2,Minor > Infeed > Jam,,Model X\n"
                    "F3,Nowhere > Nothing,,Model X\n"
                    "F4,Break > Filler > Seal,Ghost machine,\n"
                    "F5,Break > Filler > Seal,,\n")
        got = L.resolve_map_csv(s, p.id, text_csv)
        assert [x["code"] for x in got["lines"]] == ["F1", "F2"] and got["lines"][0]["machine_id"] == str(m.id)
        assert got["lines"][0]["reason_label"] == "Break › Filler › Seal"
        assert {e["code"] for e in got["errors"]} == {"F3", "F4", "F5"}
        with pytest.raises(StoreInvalidInput):
            L.resolve_map_csv(s, p.id, "nope\n1\n")
        # a record's fault codes that no line covers yet are offered, and stop minutes with no reason are listed
        s.conn.execute(text("insert into machine_record_fault_code (id, tenant_id, machine_id, code, meaning, usual_fix) "
                            "values (:i, :t, :m, 'F9', 'Seal worn', 'Replace'), (:j, :t, :m, 'F1', 'Known', null)"),
                       {"i": uuid.uuid4(), "j": uuid.uuid4(), "t": s.tenant_id, "m": m.id})
        L.save_map(s, p.id, [{"code": e["code"], "reason_id": e["reason_id"], "machine_id": e["machine_id"]} for e in got["lines"][:1]], by)
        cands = L.record_candidates(s, p.id)
        assert [c["code"] for c in cands] == ["F9"] and cands[0]["machine_name"] == m.name
        stop(s, ln, m, 30, reason_code="F9")
        stop(s, ln, m, 10, reason_code="F9")
        stop(s, ln, m, 5, reason_text="Unknown thing")
        un = L.unmapped(s, p.id, days=30)
        assert un["items"][0]["code_key"] == "f9" and un["items"][0]["machine_name"] == m.name and un["items"][0]["meaning"] == "Seal worn"
        assert un["minutes"] > 0


def test_stops_for_the_roll_up_skip_open_ones_and_read_reason_ids(a):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        tree = L.start_sample(s, p.id, by)
        jam = leaf(tree, "Jam at infeed")["id"]
        stop(s, ln, m, 20, reason_code=jam)
        stop(s, ln, m, 15, reason_text="Operator wrote this", reason_code="  ")
        stop(s, ln, m, 12, planned=True)
        stop(s, ln, m, 99, ago_days=200)                                              # outside the window
        got = L.stops(s, p.id, now=NOW)
        assert sorted((x.minutes, x.reason, x.planned) for x in got) == [(12.0, None, True), (15.0, "Operator wrote this", False), (20.0, jam, False)]


def test_after_go_live_only_an_approved_change_request_edits_the_tree(engine, tenants, a, b):
    t = tenants[0].tenant_id
    prod_lead, qual_lead, stranger = member(engine, t), member(engine, t), member(engine, t)
    with a() as s:
        p, ln, m = world(s)
        ada = (s.user_id, "Ada Admin")
        tree = L.start_sample(s, p.id, ada)
        jam = leaf(tree, "Jam at infeed")["id"]
        stop(s, ln, m, 40, reason_code=jam)
    with tenant_session(engine, t, stranger) as s2:
        with pytest.raises(TenantForbidden):
            L.go_live(s2, p.id, (stranger, "Stu"))
    with a() as s:
        live = L.go_live(s, p.id, ada)
        assert live["live"] is True and L.go_live(s, p.id, ada)["live"]                  # twice changes nothing
        for fn, args in ((L.save_tree, (tree["nodes"], ada)), (L.import_tree_csv, ("level 1,big loss\nX,breakdowns\n", ada)),
                         (L.save_map, ([], ada))):
            with pytest.raises(StoreInvalidTransition):
                fn(s, p.id, *args)
        clean = [{k: n[k] for k in ("id", "parent_id", "name", "big_loss", "retired_into")} for n in tree["nodes"]]
        renamed = [dict(n) for n in clean]
        next(n for n in renamed if n["id"] == jam)["name"] = "Jam at the infeed"
        with pytest.raises(StoreInvalidInput):
            L.propose(s, p.id, ada, target="nope", proposed={}, title="x")
        assert code(L.propose, s, p.id, ada, target="tree", proposed={"nodes": renamed}, title="  ") == R.TREE_INVALID
        assert code(L.propose, s, p.id, ada, target="tree", proposed={"x": 1}, title="Rename") == R.TREE_INVALID
        assert code(L.propose, s, p.id, ada, target="fault_map", proposed={"ops": "bad"}, title="Map") == R.MAP_INVALID
        ch = L.propose(s, p.id, ada, target="tree", proposed={"nodes": renamed}, title="Rename the jam reason", reason="")
        assert ch["status"] == "draft" and ch["ref"].startswith("LT-") and ch["preview"]["days"] == L.HISTORY_DAYS
        assert code(L.submit_change, s, ch["id"], ada) == R.REASON_REQUIRED
        with pytest.raises(TenantForbidden):
            L.submit_change(s, ch["id"], (stranger, "Stu"))
        with pytest.raises(StoreNotFound):
            L.get_change(s, uuid.uuid4())
        s.conn.execute(text("update loss_change set reason = 'Clearer name' where id = :i"), {"i": ch["id"]})
        teams = {x["name"]: x["id"] for x in routing.config(s, p.id)["teams"]}
        s.conn.execute(text("update team set name = 'Quality control' where id = :i"), {"i": teams["Quality"]})
        assert code(L.submit_change, s, ch["id"], ada) == R.NO_APPROVERS                   # Quality team is missing
        prod = routing.save_team(s, p.id, name="Production", team_id=teams["Production"], lead=(prod_lead, "Pat Prod"))
        qual = routing.save_team(s, p.id, name="Quality", team_id=teams["Quality"], lead=(qual_lead, "Quinn Qual"))
        sent = L.submit_change(s, ch["id"], ada)
        assert sent["status"] == "in_review" and {x["name"] for x in sent["teams"]} == {"Production", "Quality"}
        with pytest.raises(StoreInvalidTransition):
            L.submit_change(s, ch["id"], ada)
        assert code(L.decide, s, ch["id"], prod, "maybe", ada) == R.TREE_INVALID
        assert code(L.decide, s, ch["id"], uuid.uuid4(), "approve", ada) == R.NOT_AN_APPROVER
        assert code(L.decide, s, ch["id"], prod, "reject", ada) == R.REASON_REQUIRED
        with pytest.raises(TenantForbidden):
            L.decide(s, ch["id"], prod, "approve", ada)                                   # the requester never decides
        with pytest.raises(TenantForbidden):
            L.decide(s, ch["id"], prod, "approve", (stranger, "Stu"))
        assert [c["id"] for c in L.list_changes(s, p.id, status="in_review")] == [ch["id"]]
        ov = L.overview(s, p.id)
        assert ov["open_changes"] == 1 and ov["is_admin"] and ov["map_lines"] == 0
        cid = ch["id"]
    with tenant_session(engine, t, prod_lead) as s2:
        mid = L.decide(s2, cid, prod, "approve", (prod_lead, "Pat Prod"))
        assert mid["status"] == "in_review" and "Quality" in mid["waiting_for"]
        assert L.my_team_ids(s2, p.id) == {str(prod)}
    with tenant_session(engine, t, qual_lead) as s2:
        done = L.decide(s2, cid, qual, "approve", (qual_lead, "Quinn Qual"), today=date.today())
        assert done["status"] == "published" and done["published_at"] is not None
    with a() as s:
        names = [n["name"] for n in L.read_tree(s, p.id)["nodes"]]
        assert "Jam at the infeed" in names and "Jam at infeed" not in names
        with pytest.raises(StoreInvalidTransition):
            L.decide(s, cid, prod, "approve", ada)                                         # a published change is closed
        with pytest.raises(StoreInvalidTransition):
            L.withdraw(s, cid, ada)
        # a map change that waits for its effective date, then publishes; one rejected; one needing changes; one withdrawn
        later = date.today() + timedelta(days=30)
        mp = L.propose(s, p.id, ada, target="fault_map", proposed={"ops": [{"code": "Z1", "reason_id": jam, "machine_id": m.id}]},
                       title="Map Z1", reason="New code", effective_on=later, submit=True)
        assert mp["status"] == "in_review" and mp["effective_on"] == later
        mp_id = mp["id"]
    for who, team, name in ((prod_lead, prod, "Pat Prod"), (qual_lead, qual, "Quinn Qual")):
        with tenant_session(engine, t, who) as s2:
            res = L.decide(s2, mp_id, team, "approve", (who, name), today=date.today())
    assert res["status"] == "approved"                                                  # waits for the effective date
    with a() as s:
        assert L.read_fault_map(s, p.id) == []
        assert L.publish_due(s, p.id, today=later) >= 1
        assert [x["code"] for x in L.read_fault_map(s, p.id)] == ["Z1"]
        assert [c["status"] for c in L.list_changes(s, p.id, limit=5)][:1] == ["published"]
        rej = L.propose(s, p.id, ada, target="fault_map", proposed={"ops": [{"code": "Z2", "reason_id": jam, "machine_id": m.id}]},
                        title="Map Z2", reason="Another", submit=True)
        rid = rej["id"]
    with tenant_session(engine, t, prod_lead) as s2:
        r1 = L.decide(s2, rid, prod, "changes", (prod_lead, "Pat Prod"), comment="Use Z3")
        assert r1["status"] == "changes_requested"
    with a() as s:
        again = L.submit_change(s, rid, ada)
        assert again["status"] == "in_review"
    with tenant_session(engine, t, qual_lead) as s2:
        r2 = L.decide(s2, rid, qual, "reject", (qual_lead, "Quinn Qual"), comment="No")
        assert r2["status"] == "rejected" and r2["closed_reason"] == "No"
    with a() as s:
        wd = L.propose(s, p.id, ada, target="fault_map", proposed={"ops": []}, title="Empty", reason="x")
        assert L.withdraw(s, wd["id"], ada, "changed my mind")["status"] == "withdrawn"
        with pytest.raises(StoreInvalidTransition):
            L.withdraw(s, wd["id"], ada)
        assert [c["status"] for c in L.list_changes(s, p.id, status="withdrawn")] == ["withdrawn"]
        wid = wd["id"]
    with tenant_session(engine, t, stranger) as s2:
        other = L.propose(s2, p.id, (stranger, "Stu"), target="fault_map", proposed={"ops": []}, title="Stu's", reason="x")
        with pytest.raises(TenantForbidden):
            L.withdraw(s2, wid, (stranger, "Stu"))                                          # not theirs and they are no admin
        assert L.withdraw(s2, other["id"], (stranger, "Stu"))["status"] == "withdrawn"
    with b() as s:
        with pytest.raises(StoreNotFound):
            L.get_change(s, cid)
        assert all(c["id"] != cid for c in L.list_changes(s, p.id))
