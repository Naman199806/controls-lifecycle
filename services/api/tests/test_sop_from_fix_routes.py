"""SOP draft from a proven fix (brief 158) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it with brief 95's SOP router so the
whole path is covered: candidate -> draft -> an engineer edits and approves -> live SOP.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import store
from sop_from_fix_fakes import FakeAudit, FakeFaultCodePages, FakeWorkOrders, FixIncidents
from sops_fake import FakeSops

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import sop_from_fix as routes
from api.routes import sops as sop_routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})
ENGINEER = frozenset({*SCOPES, "review:write"})


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(700, 250))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    inc, wos, audit, pages = FixIncidents(), FakeWorkOrders(), FakeAudit(), FakeFaultCodePages()
    repo = FakeSops(db, inc)
    for name, mod in (("incidents", inc), ("sops", repo), ("work_orders", wos), ("audit", audit),
                      ("fault_codes", pages)):
        monkeypatch.setattr(store, name, mod, raising=False)
    monkeypatch.setattr(store, "job_notes", None, raising=False)
    client, who = make_client(routes.router, sop_routes.router)
    who.current = principal(scopes=SCOPES)
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_sop_from_fix_llm] = lambda: state["llm"]
    client.app.dependency_overrides[routes.get_now] = lambda: NOW
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot")
    other = store.machines.create(s, line.id, "Stretch wrapper")
    page = pages.add(m.id, "E-101", page=42, filename="palletizer-manual.pdf")
    fixes = []
    for n, days in enumerate((5, 40, 120), start=1):
        t = NOW - timedelta(days=days)
        i = inc.add(s, machine_id=m.id, line_id=line.id, title=f"Palletizer drops cartons ({n})", fault_code="E-101",
                    started_at=t - timedelta(minutes=30 + n * 5), resolved_at=t)
        inc.log(i, "check", "Vacuum low at the gripper", ts=t - timedelta(minutes=20), result="worked",
                data={"fault_code_id": str(page.id)})
        inc.log(i, "part_used", "Vacuum cup set fitted", ts=t - timedelta(minutes=10), data={"catalog": "VC-40", "qty": 4})
        inc.log(i, "check", "Vacuum 0.6 bar after the change", ts=t - timedelta(minutes=2), result="worked")
        fixes.append(i)
    # noise that must not count: an old fix, another machine, an open incident, a different part
    inc.add(s, machine_id=m.id, line_id=line.id, title="Old", fault_code="E-101", started_at=NOW - timedelta(days=300),
            resolved_at=NOW - timedelta(days=300))
    inc.add(s, machine_id=m.id, line_id=line.id, title="Still open", fault_code="E-101", status="open",
            started_at=NOW - timedelta(days=1))
    audit.put(m.id, [("electrical", "Main disconnect", "MCC-4 bucket 2"), ("pneumatic", "Air supply", "Valve V-12")])
    return {"client": client, "who": who, "inc": inc, "wos": wos, "audit": audit, "repo": repo, "state": state,
            "s": s, "line": line, "m": m, "other": other, "fixes": fixes, "page": page, "db": db}


def steps_reply(fix_ids):
    a, b, c = fix_ids
    return reply({"sop": {
        "title": {"text": "Change the palletizer vacuum cups", "cites": [a]},
        "tools": [{"text": "Vacuum gauge", "cites": [c]}],
        "steps": [{"kind": "inspect", "text": "Check the vacuum at the gripper", "cites": [a, b]},
                  {"kind": "hands_on", "text": "Fit a new VC-40 cup set (4 cups)", "cites": [a, b, c]},
                  {"kind": "hands_on", "text": "Re-teach the place position", "cites": []},
                  {"kind": "hands_on", "text": "Jumper the door interlock to test", "cites": [c]},
                  {"kind": "verify", "text": "Vacuum reads 0.6 bar", "cites": [c]}],
        "cautions": []}})


def ids_of(env):
    return [f"inc:{i.id}" for i in env["fixes"]]


def test_three_same_part_fixes_make_one_candidate_with_loto(env):
    r = env["client"].get(f"/machines/{env['m'].id}/sop-candidates")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["min_fixes"] == 3 and body["window_days"] == 183 and body["rule_id"] == "sop_from_fix.repeat_fix.v1"
    [c] = body["items"]
    assert (c["fault_code"], c["way"], c["way_value"], c["count"], c["has_loto"]) == ("E-101", "part", "VC-40", 3, True)
    assert {f["id"] for f in c["fixes"]} == set(ids_of(env))
    assert c["machine_name"] == "Palletizing robot" and "no SOP" in c["reason"]
    assert c["median_minutes"] == 40
    assert env["client"].get(f"/machines/{env['other'].id}/sop-candidates").json()["items"] == []


def test_line_main_lists_the_candidates_of_every_machine(env):
    s, wos = env["s"], env["wos"]
    for d in (3, 30, 60):
        wos.add(s, env["other"].id, closed_at=NOW - timedelta(days=d), failure_code="W-7", part="FILM-ROLLER-2",
                description="Replaced the film roller", minutes=25)
    wos.add(s, env["other"].id, closed_at=NOW - timedelta(days=4), failure_code="W-7", part="FILM-ROLLER-2",
            source_format="incident")                    # made from an incident action: not a second fix
    r = env["client"].get(f"/lines/{env['line'].id}/sop-candidates")
    assert r.status_code == 200, r.text
    got = {(c["machine_name"], c["fault_code"]): c for c in r.json()["items"]}
    assert set(got) == {("Palletizing robot", "E-101"), ("Stretch wrapper", "W-7")}
    wrap = got[("Stretch wrapper", "W-7")]
    assert wrap["count"] == 3 and wrap["has_loto"] is False and {f["source"] for f in wrap["fixes"]} == {"work_order"}


def test_two_fixes_are_not_a_candidate_and_cannot_be_drafted(env):
    env["inc"].incidents.pop(env["fixes"][2].id)
    c = env["client"]
    assert c.get(f"/machines/{env['m'].id}/sop-candidates").json()["items"] == []
    r = c.post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"})
    assert r.status_code == 409 and "3 times" in r.text
    assert env["repo"].rows == {}


def test_draft_puts_loto_first_and_every_step_cites_a_fix(env):
    env["state"]["llm"] = llm = FakeLLM([steps_reply(ids_of(env))])
    r = env["client"].post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "e101"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "draft" and out["has_loto"] is True and out["cited_fixes"] == 3
    assert out["href"] == f"/lines/{env['line'].id}/sops/{out['sop_id']}" and out["manual_pages"] == 1
    assert out["dropped"] == 2 and out["ai_status"] == "ok"
    assert len(llm.calls) == 1
    x = env["repo"].get(env["s"], out["sop_id"])
    assert x.status == "draft" and x.fault_code == "E-101" and str(x.machine_id) == str(env["m"].id)
    steps = x.content["steps"]
    assert steps[0]["kind"] == "isolate" and steps[0]["cites"][0].startswith("loto:")
    assert "MCC-4 bucket 2" in steps[0]["text"]
    for s in steps[1:]:
        assert s["cites"] and set(s["cites"]) <= set(ids_of(env)), s
    assert [s["text"] for s in steps[1:]] == ["Check the vacuum at the gripper", "Fit a new VC-40 cup set (4 cups)",
                                              "Vacuum reads 0.6 bar"]
    assert x.content["parts"][0]["catalog"] == "VC-40"
    meta = x.draft_meta
    assert meta["source"] == "sop_from_fix" and meta["proven"]["fix_count"] == 3
    assert meta["manual_pages"][0]["page"] == 42 and meta["manual_pages"][0]["filename"] == "palletizer-manual.pdf"
    assert {d["reason"] for d in meta["dropped"]} >= {"cites none of the fixes; a step no fix supports is left out"}
    # the SOP editor reads it like any brief 95 draft
    view = env["client"].get(f"/sops/{out['sop_id']}")
    assert view.status_code == 200 and view.json()["draft"]["items"]["steps[0]"]["origin"] == "record"


def test_nothing_is_live_until_an_engineer_approves(env):
    c, who = env["client"], env["who"]
    env["state"]["llm"] = FakeLLM([steps_reply(ids_of(env))])
    sop_id = c.post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"}).json()["sop_id"]
    live = f"/machines/{env['m'].id}/sops?fault_code=E-101"
    assert c.get(live).json()["items"] == []                                   # a draft is not a live SOP
    assert c.get(f"/machines/{env['m'].id}/sop-candidates").json()["items"] == []   # and no second draft is offered
    assert c.post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"}).status_code == 409
    # approval needs review:write and a document the rules accept
    assert c.post(f"/sops/{sop_id}/status", json={"status": "approved"}).status_code in (403, 422)
    who.current = principal(scopes=ENGINEER)
    assert c.post(f"/sops/{sop_id}/status", json={"status": "in_review"}).status_code == 422   # hazards, PPE missing
    doc = c.get(f"/sops/{sop_id}").json()["doc"]
    doc["hazards"] = [{"kind": "pneumatic", "text": "Stored air in the gripper", "cites": []}]
    doc["ppe"] = ["Safety glasses"]
    assert c.put(f"/sops/{sop_id}", json={"doc": doc}).status_code == 200
    assert c.post(f"/sops/{sop_id}/status", json={"status": "in_review"}).status_code == 200, \
        c.get(f"/sops/{sop_id}").json()["check"]
    assert c.post(f"/sops/{sop_id}/status", json={"status": "approved"}).status_code == 200
    assert [x["id"] for x in c.get(live).json()["items"]] == [sop_id]


def test_without_ai_use_the_draft_keeps_the_record_frame_only(env):
    env["state"]["llm"] = llm = FakeLLM([])
    env["who"].current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    r = env["client"].post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"})
    assert r.status_code == 201 and r.json()["ai_status"] == "skipped" and r.json()["steps"] == 1
    assert llm.calls == []


def test_no_loto_procedure_is_said_not_invented(env):
    env["audit"].templates.clear()
    r = env["client"].post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"})
    assert r.status_code == 201
    out = r.json()
    assert out["has_loto"] is False and out["steps"] == 0 and out["ai_status"] == "not_configured"
    assert "No LOTO procedure" in out["message"]


def test_another_tenant_sees_nothing(env):
    c, who = env["client"], env["who"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get(f"/machines/{env['m'].id}/sop-candidates").status_code == 404
    assert c.post(f"/machines/{env['m'].id}/sop-candidates/draft", json={"fault_code": "E-101"}).status_code == 404
