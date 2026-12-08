"""SOP / OPL / skills-matrix routes (brief 95) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app with the incident
and problem-report fakes. The DB-backed repository is covered in packages/store/tests/test_sops_db.py.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import store
from incidents_fake import FakeIncidents
from problem_reports_fake import FakeProblemReports
from sops_fake import FakeFaultCodes, FakeSops

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import sops as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, make_client, install_fake_store, principal

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(900, 300))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    inc = FakeIncidents()
    repo = FakeSops(db, inc)
    reports = FakeProblemReports(db)
    faults = FakeFaultCodes()
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    monkeypatch.setattr(store, "sops", repo, raising=False)
    monkeypatch.setattr(store, "problem_reports", reports, raising=False)
    monkeypatch.setattr(store, "fault_codes", faults, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot")
    wrap = store.machines.create(s, line.id, "Stretch wrapper")
    faults.add(m.id, "E-101", "Low vacuum")
    i = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons", fault_code="E-101",
                started_at=T0, resolved_at=T0 + timedelta(minutes=40))
    ev = [inc.log(i, "observation", "Cartons fall at the place position", ts=T0 + timedelta(minutes=2)),
          inc.log(i, "check", "Locked out and bled the air before touching the gripper", ts=T0 + timedelta(minutes=10),
                  result="worked"),
          inc.log(i, "part_used", "Vacuum cup set fitted", ts=T0 + timedelta(minutes=30),
                  data={"catalog": "VC-40", "qty": 4}),
          inc.log(i, "photo", "Cracked cup lip", ts=T0 + timedelta(minutes=31), data={"photo_ref": "doc:1"}),
          inc.log(i, "check", "Vacuum 0.6 bar after the change", ts=T0 + timedelta(minutes=35), result="worked")]
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_sop_llm] = lambda: state["llm"]
    return client, who, inc, repo, reports, state, {"line": line, "m": m, "wrap": wrap, "i": i, "ev": ev, "s": s,
                                                     "db": db}


def draft_llm(ids, kind="sop"):
    ev = ids["ev"]
    body = {"title": {"text": "Change the gripper vacuum cups", "cites": [f"ev:{ev[2].id}"]},
            "hazards": [{"kind": "pneumatic", "text": "Stored air in the gripper", "cites": [f"ev:{ev[1].id}"]}],
            "ppe": [{"text": "Safety glasses", "cites": [f"ev:{ev[1].id}"]}],
            "tools": [{"text": "Cup removal tool", "cites": [f"ev:{ev[2].id}"]}],
            "steps": [{"kind": "isolate", "text": "Lock out the cell and bleed the air", "cites": [f"ev:{ev[1].id}"]},
                      {"kind": "hands_on", "text": "Fit four new cups", "cites": [f"ev:{ev[2].id}"],
                       "photo": f"photo:{ev[3].id}"},
                      {"kind": "hands_on", "text": "Bypass the light curtain to test", "cites": [f"ev:{ev[1].id}"]},
                      {"kind": "restore", "text": "Remove your lock, restore air", "cites": [f"ev:{ev[4].id}"]},
                      {"kind": "verify", "text": "Vacuum reads 0.6 bar", "cites": [f"ev:{ev[4].id}"]}],
            "key_point": {"text": "Change all four cups together", "cites": [f"ev:{ev[2].id}"]},
            "photo": f"photo:{ev[3].id}"}
    return FakeLLM([reply({"sop": body})])


def from_incident(client, ids, **body):
    return client.post(f"/incidents/{ids['i'].id}/sops", json={"kind": "sop", **body})


def test_one_click_from_a_resolved_incident_drafts_a_cited_sop(env):
    client, _, _, _, _, state, ids = env
    state["llm"] = llm = draft_llm(ids)
    r = from_incident(client, ids)
    assert r.status_code == 201, r.text
    x = r.json()
    assert (x["kind"], x["status"], x["line_id"], x["fault_code"]) == ("sop", "draft", str(ids["line"].id), "E-101")
    assert x["title"] == "Change the gripper vacuum cups" and x["machine_name"] == "Palletizing robot"
    doc = x["doc"]
    assert [s["kind"] for s in doc["steps"]] == ["isolate", "hands_on", "restore", "verify"]
    assert doc["steps"][1]["photo"] == {"incident_id": str(ids["i"].id), "event_id": str(ids["ev"][3].id),
                                        "caption": "Cracked cup lip"}
    assert doc["parts"] == [{"catalog": "VC-40", "description": "Vacuum cup set fitted", "qty": 4,
                             "cites": [f"ev:{ids['ev'][2].id}"]}]
    meta = x["draft"]
    assert meta["ai_status"] == "ok" and meta["label"].startswith("AI draft")
    assert meta["items"]["parts[0]"]["origin"] == "record" and meta["items"]["steps[1]"]["origin"] == "ai"
    assert any("guard" in d["reason"] for d in meta["dropped"])                 # the bypass line never shows
    assert x["check"]["ready"] and x["href"] == f"/lines/{ids['line'].id}/sops/{x['id']}"
    assert x["phone_href"].endswith("?view=phone") and x["history"][0]["to_status"] == "draft"
    prompt = llm.calls[0]["messages"][0].text
    assert f"[photo:{ids['ev'][3].id}]" in prompt and "VC-40" in prompt


def test_open_incident_and_no_ai(env):
    client, who, inc, _, _, state, ids = env
    open_ = inc.add(ids["s"], machine_id=ids["m"].id, line_id=ids["line"].id, title="Still down", status="open")
    assert client.post(f"/incidents/{open_.id}/sops", json={}).status_code == 409
    r = from_incident(client, ids)                     # no provider configured
    assert r.status_code == 201 and r.json()["draft"]["ai_status"] == "not_configured"
    assert r.json()["doc"]["steps"] == [] and r.json()["doc"]["parts"][0]["catalog"] == "VC-40"
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    state["llm"] = draft_llm(ids)
    r = from_incident(client, ids, kind="opl")
    assert r.json()["draft"]["ai_status"] == "skipped" and "ai:use" in r.json()["draft"]["message"]
    assert r.json()["title"].startswith("One-point lesson")


def test_opl_from_an_approved_report(env):
    client, _, _, _, reports, state, ids = env
    s = ids["s"]
    rep = reports.create(s, reports.ReportIn(incident_id=ids["i"].id, kind="3d", title="Cups worn",
                                             machine_id=ids["m"].id, line_id=ids["line"].id, fault_code="E-101"))
    assert client.post(f"/problem-reports/{rep.id}/sops", json={"kind": "opl"}).status_code == 409
    reports.set_status(s, rep.id, "in_review")
    reports.set_status(s, rep.id, "approved", knowledge={"root_cause": "Cups worn past their life",
                                                         "root_cause_category": "material",
                                                         "permanent_fixes": ["Cup swap every 4 months"]})
    state["llm"] = llm = draft_llm(ids, "opl")
    r = client.post(f"/problem-reports/{rep.id}/sops", json={"kind": "opl"})
    assert r.status_code == 201, r.text
    x = r.json()
    assert x["kind"] == "opl" and x["source_report_id"] == str(rep.id)
    assert x["doc"]["key_point"] == "Change all four cups together" and x["doc"]["photo"]["event_id"]
    assert f"[report:{rep.id}]" in llm.calls[0]["messages"][0].text
    assert "Cups worn past their life" in llm.calls[0]["messages"][0].text


def test_edit_rules_block_review_until_safe_then_approve_and_reopen(env):
    client, who, _, _, _, _, ids = env
    x = client.post(f"/lines/{ids['line'].id}/sops", json={"kind": "sop", "title": "Reset the wrapper",
                                                            "machine_id": str(ids["wrap"].id)}).json()
    assert not x["check"]["ready"]
    r = client.post(f"/sops/{x['id']}/status", json={"status": "in_review"})
    assert r.status_code == 422 and "hazards" in r.json()["detail"]
    unsafe = {"hazards": [{"kind": "crush", "text": "Film carriage moves"}], "ppe": ["Gloves"], "tools": ["None"],
              "steps": [{"id": "s1", "kind": "hands_on", "text": "Reach in and free the film"},
                        {"id": "s2", "kind": "isolate", "text": "Lock out"},
                        {"id": "s3", "kind": "verify", "text": "Cycle once"}]}
    got = client.put(f"/sops/{x['id']}", json={"doc": unsafe}).json()
    assert "hands_on_before_loto" in {i["code"] for i in got["check"]["issues"]}
    assert client.post(f"/sops/{x['id']}/status", json={"status": "in_review"}).status_code == 422
    bad = client.put(f"/sops/{x['id']}", json={"doc": {"steps": [{"id": "s1", "kind": "teleport", "text": "x"}]}})
    assert bad.status_code == 422
    safe = dict(unsafe, steps=[unsafe["steps"][1], unsafe["steps"][0],
                               {"id": "s4", "kind": "restore", "text": "Remove lock"}, unsafe["steps"][2]])
    got = client.put(f"/sops/{x['id']}", json={"doc": safe, "fault_code": "w-7"}).json()
    assert got["check"]["ready"] and got["fault_code"] == "W-7"
    assert client.post(f"/sops/{x['id']}/status", json={"status": "in_review"}).json()["status"] == "in_review"
    assert client.put(f"/sops/{x['id']}", json={"doc": safe}).status_code == 409        # frozen in review
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.post(f"/sops/{x['id']}/status", json={"status": "approved"}).status_code == 403
    who.current = principal(scopes=SCOPES)
    ok = client.post(f"/sops/{x['id']}/status", json={"status": "approved"}).json()
    assert ok["status"] == "approved" and ok["approved_at"]
    assert client.post(f"/sops/{x['id']}/status", json={"status": "draft"}).status_code == 422
    back = client.post(f"/sops/{x['id']}/status", json={"status": "draft", "reason": "New film"}).json()
    assert back["version"] == 2 and [h["to_status"] for h in back["history"]] == [
        "draft", "in_review", "approved", "draft"]
    pdf = client.get(f"/sops/{x['id']}/export.pdf?version=1")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "SOP-Reset-the-wrapper-v1.pdf" in pdf.headers["content-disposition"]
    draft_pdf = client.get(f"/sops/{x['id']}/export.pdf")
    assert "-v2-draft.pdf" in draft_pdf.headers["content-disposition"]
    assert client.get(f"/sops/{x['id']}/export.pdf?version=2").status_code == 404


def test_list_filters_and_machine_match_for_troubleshoot(env):
    client, _, _, repo, _, state, ids = env
    state["llm"] = draft_llm(ids)
    a = from_incident(client, ids).json()
    client.post(f"/sops/{a['id']}/status", json={"status": "in_review"})
    client.post(f"/sops/{a['id']}/status", json={"status": "approved"})
    client.post(f"/lines/{ids['line'].id}/sops", json={"kind": "opl", "title": "Film tension"})
    lst = client.get(f"/lines/{ids['line'].id}/sops").json()
    assert len(lst["items"]) == 2
    assert [x["kind"] for x in client.get(f"/lines/{ids['line'].id}/sops?kind=opl").json()["items"]] == ["opl"]
    assert [x["id"] for x in client.get(f"/lines/{ids['line'].id}/sops?status=approved").json()["items"]] == [a["id"]]
    got = client.get(f"/machines/{ids['m'].id}/sops?fault_code=e-101").json()["items"]
    assert [(g["id"], g["match"]) for g in got] == [(a["id"], "fault_code")]
    assert got[0]["phone_href"].endswith("?view=phone")
    assert client.get(f"/machines/{ids['wrap'].id}/sops").json()["items"] == []
    lay = client.get("/sops/layout").json()
    assert lay["fix_level"] == 2 and "isolate" in [k["key"] for k in lay["step_kinds"]]


def test_skills_matrix_evidence_gaps_and_supervisor_confirmation(env):
    client, who, _, repo, _, state, ids = env
    line = ids["line"].id
    ana = client.post(f"/lines/{line}/people", json={"name": "Ana", "shift": "Day"}).json()
    ben = client.post(f"/lines/{line}/people", json={"name": "Ben", "shift": "night"}).json()
    repo.people[UUID(ana["id"])] = (TENANT_A, repo.people[UUID(ana["id"])][1].__class__(
        **{**repo.people[UUID(ana["id"])][1].__dict__, "user_id": UUID(USER_A)}))      # Ana uses the app
    m = client.get(f"/lines/{line}/skills").json()
    keys = [k["key"] for k in m["skills"]]
    assert keys == [f"machine:{ids['m'].id}", f"fault:{ids['m'].id}:E-101", f"machine:{ids['wrap'].id}"]
    assert m["shifts"] == ["day", "night"] and all(k["id"] is None for k in m["skills"])
    cell = next(c for c in m["cells"] if c["person_id"] == ana["id"] and c["skill_key"] == keys[0])
    assert (cell["level"], cell["proposed_level"]) == (0, 2)                     # she fixed the incident
    assert cell["evidence"][0]["kind"] == "incident_fixed"
    gaps = {(g["skill_key"], g["shift"]): g["severity"] for g in m["gaps"]}
    assert gaps[(keys[0], "night")] == "nobody" and gaps[(keys[0], "day")] == "nobody"   # nothing confirmed yet
    assert "never" in m["note"].lower() or "nothing is promoted" in m["note"]

    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    body = {"person_id": ana["id"], "skill_key": keys[0], "level": 2}
    assert client.put(f"/lines/{line}/skills/levels", json=body).status_code == 403    # supervisors only
    who.current = principal(scopes=SCOPES)
    got = client.put(f"/lines/{line}/skills/levels", json={**body, "note": "Saw her do it"}).json()
    assert got["level"] == 2 and got["proposed_level"] is None and got["evidence"][0]["kind"] == "incident_fixed"
    assert client.put(f"/lines/{line}/skills/levels", json={**body, "skill_key": "machine:nope"}).status_code == 404
    assert client.put(f"/lines/{line}/skills/levels", json={**body, "level": 7}).status_code == 422

    # an approved SOP signed off by Ben with Ana as trainer: evidence for both
    state["llm"] = draft_llm(ids)
    x = from_incident(client, ids).json()
    assert client.post(f"/sops/{x['id']}/signoffs", json={"person_id": ben["id"]}).status_code == 409   # draft
    client.post(f"/sops/{x['id']}/status", json={"status": "in_review"})
    client.post(f"/sops/{x['id']}/status", json={"status": "approved"})
    so = client.post(f"/sops/{x['id']}/signoffs", json={"person_id": ben["id"], "trainer_person_id": ana["id"]})
    assert so.status_code == 201 and so.json()["trainer_name"] == "Ana"
    assert client.post(f"/sops/{x['id']}/signoffs", json={"person_id": ben["id"]}).status_code == 422
    assert len(client.get(f"/sops/{x['id']}/signoffs").json()["items"]) == 1
    m = client.get(f"/lines/{line}/skills").json()
    ben_cell = next(c for c in m["cells"] if c["person_id"] == ben["id"] and c["skill_key"] == keys[1])
    assert (ben_cell["level"], ben_cell["proposed_level"]) == (0, 2)              # proposed, never applied
    assert m["skills"][0]["id"] is not None and m["skills"][0]["sop_count"] == 1
    gaps = {(g["skill_key"], g["shift"]): g for g in m["gaps"]}
    assert gaps[(keys[0], "day")]["severity"] == "single" and gaps[(keys[0], "night")]["severity"] == "nobody"
    assert gaps[(keys[0], "night")]["sop_href"] == f"/lines/{line}/sops/{x['id']}"
    off = client.patch(f"/skill-people/{ben['id']}", json={"active": False}).json()
    assert off["active"] is False
    assert [p["name"] for p in client.get(f"/lines/{line}/skills").json()["people"]] == ["Ana"]


def test_tenant_isolation(env):
    client, who, _, _, _, state, ids = env
    x = client.post(f"/lines/{ids['line'].id}/sops", json={"kind": "sop", "title": "Mine"}).json()
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/sops/{x['id']}").status_code == 404
    assert client.get(f"/lines/{ids['line'].id}/sops").status_code == 404
    assert client.get(f"/lines/{ids['line'].id}/skills").status_code == 404
    assert client.post(f"/incidents/{ids['i'].id}/sops", json={}).status_code == 404
    assert client.get(f"/sops/{uuid4()}").status_code == 404
