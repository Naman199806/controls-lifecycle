"""Problem-solving report routes (brief 89) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app. Brief 88's
store.incidents is not on main yet either: incidents_fake.FakeIncidents implements its contract.
The DB-backed repository is covered in packages/store/tests/test_problem_reports_db.py.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import store
from incidents_fake import FakeIncidents
from problem_reports_fake import FakeProblemReports

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import problem_reports as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(900, 200))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    inc = FakeIncidents()
    repo = FakeProblemReports(db)
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    monkeypatch.setattr(store, "problem_reports", repo, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot", oem="Acme Robotics", model="PX-9")
    i = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons", fault_code="E-101",
                started_at=T0, resolved_at=T0 + timedelta(minutes=40))
    ev = [inc.log(i, "observation", "Cartons fall at the place position", ts=T0 + timedelta(minutes=2)),
          inc.log(i, "check", "Vacuum at gripper 0.2 bar, expected 0.6", ts=T0 + timedelta(minutes=20),
                  result="worked", data={"value": 0.2, "unit": "bar"}),
          inc.log(i, "part_used", "Vacuum cup set VC-40 fitted", ts=T0 + timedelta(minutes=30),
                  data={"part_id": "VC-40"})]
    wrong = inc.log(i, "note", "Gripper valve replaced", ts=T0 + timedelta(minutes=31))
    inc.log(i, "note", "Correction: the valve was only checked, not replaced", ts=T0 + timedelta(minutes=32),
            corrects=wrong.id)
    inc.act(i, "containment", "Fit the spare cup set", status="done", source_event_id=ev[2].id)
    inc.act(i, "preventive", "Add cup swap to the 4-month PM", status="open")
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_problem_report_llm] = lambda: state["llm"]
    return client, who, inc, repo, state, {"line": line.id, "machine": m.id, "incident": i, "events": ev, "s": s}


def draft_llm(ids):
    ev = ids["events"]
    return FakeLLM([reply({"disciplines": {
        "D1": {"what": {"text": "Cartons fall at the place position", "cites": [f"ev:{ev[0].id}"]},
               "where": {"text": "Some other cell", "cites": []}},
        "D3": {"root_cause": {"text": "Suspected: low vacuum at the gripper", "cites": [f"ev:{ev[1].id}"]},
               "verification": {"text": "Vacuum reads 0.6 bar after the cup change", "cites": ["ev:nope"]}},
    }})])


def create(client, ids, kind="3d", **body):
    return client.post(f"/incidents/{ids['incident'].id}/reports", json={"kind": kind, **body})


def complete_3d(report, ids):
    ev = ids["events"]
    d = report["disciplines"]
    d["D2"]["text"]["containment"] = "Spare cup set fitted"
    d["D3"]["text"].update(root_cause="Worn vacuum cups", corrective_action="Cup swap on a 4-month PM",
                           verification="No drops in 2 weeks")
    for a in d["D3"]["actions"]:
        a.update(owner="M. Diaz", due_on="2026-12-15")
    rca = {"root_causes": [{"statement": "Vacuum cups worn past their life", "category": "material",
                            "evidence": [{"kind": "event", "ref": str(ev[1].id), "label": "Vacuum 0.2 bar"}]}],
           "five_why": {"problem": "Cartons drop", "whys": [
               {"text": "Vacuum too low", "evidence": [{"kind": "event", "ref": str(ev[1].id)}]},
               {"text": "Cups worn", "evidence": [{"kind": "part", "ref": "VC-40"}]}]}}
    return {"disciplines": d, "rca": rca}


def test_create_drafts_from_the_log_with_citations(env):
    client, _, _, repo, state, ids = env
    state["llm"] = llm = draft_llm(ids)
    r = create(client, ids)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "3d" and body["status"] == "draft" and body["machine_name"] == "Palletizing robot"
    d1 = body["disciplines"]["D1"]["text"]
    assert d1["what"] == "Cartons fall at the place position"
    assert d1["where"] == "Palletizing robot"                      # from the record, not the uncited AI line
    assert d1["when"].startswith("2026-11-20 02:10") and "40 min" in d1["how_much"]
    assert body["disciplines"]["D3"]["text"]["root_cause"] == "Suspected: low vacuum at the gripper"
    assert "verification" not in body["disciplines"]["D3"]["text"]           # cited an unknown id: left empty
    meta = body["draft"]
    assert meta["ai_status"] == "ok" and meta["label"].startswith("AI draft")
    assert meta["fields"]["D1.what"] == {"origin": "ai", "cites": [f"ev:{ids['events'][0].id}"],
                                         "text": "Cartons fall at the place position"}
    assert meta["fields"]["D1.where"]["origin"] == "record"
    assert {(x["discipline"], x["field"]) for x in meta["dropped"]} == {("D1", "where"), ("D3", "verification")}
    # actions come from the incident's own action items, tagged short / long term
    d2 = body["disciplines"]["D2"]["actions"]
    d3 = body["disciplines"]["D3"]["actions"]
    assert [(a["kind"], a["term"], a["status"]) for a in d2] == [("containment", "short", "done")]
    assert [(a["kind"], a["term"]) for a in d3] == [("preventive", "long")]
    assert not body["check"]["ready"]
    assert {i["code"] for i in body["check"]["issues"] if i["blocking"]} >= {"no_root_cause", "no_verification"}
    assert body["share_path"] == f"/incidents/{ids['incident'].id}/report?id={body['id']}"
    prompt = llm.calls[0]["messages"][0].text
    assert "Gripper valve replaced" not in prompt and "Correction" in prompt   # corrected events superseded
    assert [x["id"] for x in client.get(f"/incidents/{ids['incident'].id}/reports").json()["items"]] == [body["id"]]


def test_create_without_ai_keeps_the_record_prefill(env):
    client, _, _, _, _, ids = env
    r = create(client, ids, draft=False)
    assert r.status_code == 201
    body = r.json()
    assert body["draft"]["ai_status"] == "skipped"
    assert body["disciplines"]["D1"]["text"]["where"] == "Palletizing robot"
    r2 = create(client, ids, kind="8d")
    assert r2.status_code == 201 and r2.json()["draft"]["ai_status"] == "not_configured"
    assert [a["kind"] for a in r2.json()["disciplines"]["D3"]["actions"]] == ["containment"]
    assert [a["kind"] for a in r2.json()["disciplines"]["D5"]["actions"]] == ["preventive"]
    assert create(client, ids).status_code in (409, 422)                  # one 3D per incident


def test_recurrence_suggests_an_8d(env):
    client, _, inc, _, _, ids = env
    inc.add(ids["s"], machine_id=ids["machine"], line_id=ids["line"], title="Drops again", fault_code="e-101",
            started_at=T0 - timedelta(days=12))
    body = create(client, ids, draft=False).json()
    rec = body["recurrence"]
    assert rec["recurring"] and rec["suggest_kind"] == "8d" and rec["window_days"] == 90
    assert rec["matches"][0]["reason"] == "same machine and fault code"
    got = client.post(f"/problem-reports/{body['id']}/check", json={"window_days": 7}).json()
    assert not got["recurrence"]["recurring"]


def test_edit_review_approve_reopen_and_versions(env):
    client, who, _, _, _, ids = env
    rep = create(client, ids, draft=False).json()
    rid = rep["id"]
    bad = client.put(f"/problem-reports/{rid}", json={"disciplines": {"D9": {}}, "rca": {}})
    assert bad.status_code == 422
    r = client.post(f"/problem-reports/{rid}/status", json={"status": "in_review"})
    assert r.status_code == 422 and "root cause" in r.text.lower()
    r = client.put(f"/problem-reports/{rid}", json=complete_3d(rep, ids))
    assert r.status_code == 200, r.text
    assert r.json()["check"]["ready"], r.json()["check"]
    assert client.post(f"/problem-reports/{rid}/status", json={"status": "in_review"}).status_code == 200
    assert client.put(f"/problem-reports/{rid}", json=complete_3d(rep, ids)).status_code == 409
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.post(f"/problem-reports/{rid}/status", json={"status": "approved"}).status_code == 403
    who.current = principal(scopes=SCOPES)
    ok = client.post(f"/problem-reports/{rid}/status", json={"status": "approved"}).json()
    assert ok["status"] == "approved" and ok["approved_by"] == USER_A and ok["version"] == 1
    assert ok["root_cause"] == "Vacuum cups worn past their life" and ok["root_cause_category"] == "material"
    assert client.post(f"/problem-reports/{rid}/status", json={"status": "draft"}).status_code == 422  # needs why
    back = client.post(f"/problem-reports/{rid}/status", json={"status": "draft", "reason": "New evidence"}).json()
    assert back["version"] == 2 and back["status"] == "draft"
    assert [(h["to_status"], h["version"]) for h in back["history"]] == [
        ("draft", 1), ("in_review", 1), ("approved", 1), ("draft", 2)]
    pdf = client.get(f"/problem-reports/{rid}/export.pdf", params={"version": 1})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and b"attachment" not in pdf.content[:10]
    assert "3D" in pdf.headers["content-disposition"] and "v1" in pdf.headers["content-disposition"]
    assert client.get(f"/problem-reports/{rid}/export.pdf", params={"version": 2}).status_code == 404
    assert client.get(f"/problem-reports/{rid}/export.pdf").status_code == 200    # the current draft


def test_confirmed_knowledge_and_cause_suggestions(env):
    client, _, _, _, state, ids = env
    rep = create(client, ids, draft=False).json()
    rid = rep["id"]
    client.put(f"/problem-reports/{rid}", json=complete_3d(rep, ids))
    client.post(f"/problem-reports/{rid}/status", json={"status": "in_review"})
    client.post(f"/problem-reports/{rid}/status", json={"status": "approved"})
    k = client.get(f"/machines/{ids['machine']}/confirmed-knowledge", params={"fault_code": "E-101"}).json()
    assert k["items"][0]["root_cause"] == "Vacuum cups worn past their life"
    assert k["items"][0]["href"] == f"/incidents/{ids['incident'].id}/report?id={rid}"
    assert k["items"][0]["label"].startswith("Confirmed root cause")

    # a new incident on the same machine: confirmed causes first, then AI suggestions (cited) to accept or reject
    i2 = env[2].add(ids["s"], machine_id=ids["machine"], line_id=ids["line"], title="Drops at night",
                    fault_code="E-101", started_at=T0 + timedelta(days=5))
    e2 = env[2].log(i2, "observation", "Carton slips at the lift", ts=T0 + timedelta(days=5, minutes=3))
    r2 = client.post(f"/incidents/{i2.id}/reports", json={"kind": "3d", "draft": False}).json()
    assert r2["recurrence"]["recurring"]
    state["llm"] = FakeLLM([reply({"causes": [
        {"category": "machine", "text": "Clogged vacuum filter", "cites": [f"ev:{e2.id}"]},
        {"category": "material", "text": "Worn cups again", "cites": [f"report:{rid}"]},
        {"category": "method", "text": "Uncited idea", "cites": []}]})])
    got = client.post(f"/problem-reports/{r2['id']}/suggest-causes").json()
    assert got["confirmed"][0]["root_cause"] == "Vacuum cups worn past their life"
    assert [(c["category"], c["text"], c["status"], c["origin"]) for c in got["suggestions"]] == [
        ("machine", "Clogged vacuum filter", "suggested", "ai"), ("material", "Worn cups again", "suggested", "ai")]
    assert got["suggestions"][1]["evidence"][0] == {"kind": "report", "ref": rid,
                                                    "label": "Approved 3D v1: Palletizer drops cartons"}
    assert got["dropped"] == ["Uncited idea: cites no fact it was given"]
    assert got["label"].startswith("AI suggestion")
    prompt = state["llm"].calls[0]["messages"][0].text
    assert "Vacuum cups worn past their life" in prompt


def test_line_view_lists_open_long_term_actions_and_recurrences(env):
    client, _, inc, _, _, ids = env
    inc.add(ids["s"], machine_id=ids["machine"], line_id=ids["line"], title="Earlier", fault_code="E-101",
            started_at=T0 - timedelta(days=3))
    create(client, ids, draft=False)
    got = client.get(f"/lines/{ids['line']}/problem-solving").json()
    assert [a["title"] for a in got["open_long_term_actions"]] == ["Add cup swap to the 4-month PM"]
    assert got["open_long_term_actions"][0]["report_href"].startswith(f"/incidents/{ids['incident'].id}/report")
    assert got["recurrences"][0]["title"] == "Palletizer drops cartons"
    assert got["counts"] == {"draft": 1, "in_review": 0, "approved": 0}


def test_tenant_isolation_and_scopes(env):
    client, who, _, _, _, ids = env
    rid = create(client, ids, draft=False).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/problem-reports/{rid}").status_code == 404
    assert create(client, ids).status_code == 404
    # require(scope) is bypassed by the harness; these are the scope checks the handlers make themselves
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.get(f"/problem-reports/{rid}").status_code == 200
    r = create(client, ids, kind="8d")                       # no ai:use: created, but not drafted by the AI
    assert r.status_code == 201 and "ai:use" in r.json()["draft"]["message"]
    who.current = principal(scopes=frozenset({"ai:use"}))
    assert client.post(f"/problem-reports/{rid}/suggest-causes").status_code == 403


def test_incidents_module_missing_is_a_clean_503(env, monkeypatch):
    client, _, _, _, _, ids = env
    monkeypatch.delattr(store, "incidents")
    monkeypatch.setattr(routes, "_import_incidents", lambda: None)
    r = create(client, ids)
    assert r.status_code == 503 and "incident" in r.json()["error"]["message"].lower()


def test_layout_endpoint(env):
    client = env[0]
    got = client.get("/problem-reports/layout/8d").json()
    assert [d["key"] for d in got["disciplines"]][:2] == ["D0", "D1"] and got["policy_version"]
    assert client.get("/problem-reports/layout/5d").status_code == 422
