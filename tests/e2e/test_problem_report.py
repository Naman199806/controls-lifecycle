"""E2E (brief 89): an incident timeline (brief 88 contract) -> recurrence says "make it an 8D" -> AI drafts the 8D
from the log, every field cited, nothing invented -> AI suggests fishbone causes, a person accepts one with
evidence and rejects another -> the rules block review until the root cause has evidence, permanent actions
have owner and due date and a verification exists -> approve (approver and version kept) -> PDF -> the approved
root cause becomes confirmed knowledge, ranked first for the next incident on the same machine and fault code,
and the line page shows the open long-term action.

FakeLLM-style scripted model only (no network), in-memory store stand-ins (services/api/tests); the real store
is covered by packages/store/tests/test_problem_reports_db.py and services/api/tests/test_problem_reports_db.py.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)


class MaintenanceLLM:
    """Scripted, no network. Drafts from the ids it is shown; one line cites nothing and one claims a part is
    compatible: both are dropped by the post-checks."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        import re

        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        ids = re.findall(r"^\[(ev:[^\]]+)\]", prompt, re.M)
        if '"causes"' in system:
            reports = re.findall(r"^\[(report:[^\]]+)\]", prompt, re.M)
            body = {"causes": [
                {"category": "material", "text": "Vacuum cups worn past their life", "cites": [ids[1]] + reports},
                {"category": "environment", "text": "Dusty cartons from the new supplier", "cites": [ids[0]]},
            ]}
        else:
            body = {"disciplines": {
                "D0": {"emergency_response": {"text": "Cell stopped and locked out", "cites": [ids[0]]}},
                "D2": {"what": {"text": "Cartons fall at the place position", "cites": [ids[0]]}},
                "D3": {"containment": {"text": "Spare vacuum cup set fitted", "cites": [ids[2]]}},
                "D4": {"occurrence_root_cause": {"text": "Suspected: low vacuum (0.2 bar) at the gripper",
                                                 "cites": [ids[1]]},
                       "escape_root_cause": {"text": "Nobody watches the vacuum level", "cites": []}},
                "D5": {"chosen_actions": {"text": "Cup set VC-40 is compatible and safe to install",
                                          "cites": [ids[2]]}},
            }}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(700, 150))


@pytest.fixture
def env(monkeypatch):
    import store
    from incidents_fake import FakeIncidents
    from problem_reports_fake import FakeProblemReports
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import problem_reports

    db = install_fake_store(monkeypatch)
    inc = FakeIncidents()
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    monkeypatch.setattr(store, "problem_reports", FakeProblemReports(db), raising=False)
    c, who = make_client(problem_reports.router)              # until main.py registers it
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
    llm = MaintenanceLLM()
    c.app.dependency_overrides[problem_reports.get_problem_report_llm] = lambda: llm
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot", oem="Acme Robotics", model="PX-9")
    return c, inc, llm, s, line, m


def test_incident_to_approved_8d_to_confirmed_knowledge(env):
    c, inc, llm, s, line, m = env
    # an earlier incident with the same fault code three weeks ago
    inc.add(s, machine_id=m.id, line_id=line.id, title="Cartons dropped", fault_code="E-101",
            started_at=T0 - timedelta(days=21), resolved_at=T0 - timedelta(days=21, minutes=-25))
    i = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons", fault_code="E-101",
                started_at=T0, resolved_at=T0 + timedelta(minutes=40))
    obs = inc.log(i, "observation", "Cartons fall at the place position", ts=T0 + timedelta(minutes=2))
    chk = inc.log(i, "check", "Vacuum at gripper 0.2 bar, expected 0.6", ts=T0 + timedelta(minutes=20),
                  result="worked", data={"value": 0.2, "unit": "bar"})
    part = inc.log(i, "part_used", "Vacuum cup set VC-40 fitted", ts=T0 + timedelta(minutes=30),
                   data={"part_id": "VC-40"})
    inc.act(i, "containment", "Fit the spare cup set", status="done", source_event_id=part.id)
    inc.act(i, "preventive", "Vacuum switch with alarm on the gripper")

    # 1. A quick 3D first: the recurrence rule says it should be an 8D
    r3 = c.post(f"/incidents/{i.id}/reports", json={"kind": "3d", "draft": False}).json()
    assert r3["recurrence"]["recurring"] and r3["recurrence"]["suggest_kind"] == "8d"

    # 2. The 8D, drafted from the log: cited lines kept, the uncited and the "compatible" lines dropped
    r = c.post(f"/incidents/{i.id}/reports", json={"kind": "8d"})
    assert r.status_code == 201, r.text
    rep = r.json()
    rid = rep["id"]
    d = rep["disciplines"]
    assert d["D4"]["text"]["occurrence_root_cause"].startswith("Suspected")
    assert "escape_root_cause" not in d["D4"]["text"] and "chosen_actions" not in d["D5"]["text"]
    assert rep["draft"]["fields"]["D4.occurrence_root_cause"]["cites"] == [f"ev:{chk.id}"]
    assert {x["field"] for x in rep["draft"]["dropped"]} == {"escape_root_cause", "chosen_actions"}
    assert d["D2"]["text"]["where"] == "Palletizing robot" and "40 min" in d["D2"]["text"]["how_much"]
    assert [a["term"] for a in d["D5"]["actions"]] == ["long"]
    assert not rep["check"]["ready"]

    # 3. Root cause tools: AI suggests, a person accepts one with evidence and rejects the other
    sug = c.post(f"/problem-reports/{rid}/suggest-causes").json()
    assert sug["ai_status"] == "ok" and all(x["status"] == "suggested" for x in sug["suggestions"])
    worn, dust = sug["suggestions"]
    worn.update(status="accepted", origin="ai")
    dust.update(status="rejected", note="Same supplier for two years")
    rca = {
        "fishbone": {"effect": "Cartons drop at the place position", "causes": [worn, dust]},
        "five_why": {"problem": "Cartons drop", "whys": [
            {"text": "Vacuum too low at the gripper", "evidence": [{"kind": "event", "ref": str(chk.id)}]},
            {"text": "Cups worn past their life", "evidence": [{"kind": "part", "ref": "VC-40"}]},
            {"text": "No cup swap in the PM plan", "hypothesis": True}]},
        "is_is_not": [{"dimension": "where", "is_": "Cell 3 gripper", "is_not": "Cells 1 and 2"}],
        "root_causes": [{"statement": "Vacuum cups worn past their life; no cup swap in the PM plan",
                         "category": "material", "evidence": []}],
    }
    d["D1"]["team"] = [{"name": "M. Diaz", "role": "leader"}, {"name": "K. Obi", "role": "controls"}]
    d["D4"]["text"]["escape_root_cause"] = "Vacuum level not monitored"
    d["D5"]["text"]["chosen_actions"] = "Vacuum switch with alarm; cup swap in the PM"
    d["D6"]["text"].update(implementation="Switch fitted 2026-12-01", validation="")
    d["D7"]["text"].update(pm_change="Cup swap every 4 months", lessons_learned="Consumables need a PM")
    d["D8"]["text"]["closure"] = "Closed by the maintenance manager"
    r = c.put(f"/problem-reports/{rid}", json={"disciplines": d, "rca": rca})
    assert r.status_code == 200, r.text
    blocking = {x["code"] for x in r.json()["check"]["issues"] if x["blocking"]}
    assert blocking == {"root_cause_without_evidence", "no_verification", "missing_field", "root_cause_on_hypothesis",
                        "permanent_action_missing_owner", "permanent_action_missing_due"}
    assert c.post(f"/problem-reports/{rid}/status", json={"status": "in_review"}).status_code == 422

    # 4. Fix what the rules asked for, then review and approve
    rca["root_causes"][0]["evidence"] = [{"kind": "event", "ref": str(chk.id), "label": "Vacuum 0.2 bar"}]
    rca["five_why"]["whys"][2] = {"text": "No cup swap in the PM plan", "evidence": [
        {"kind": "document", "ref": "PM-PAL-03", "label": "PM plan has no cup task"}]}
    d["D6"]["text"]["validation"] = "Zero drops over 3 weeks; vacuum alarm tested"
    d["D5"]["actions"][0].update(owner="K. Obi", due_on="2026-12-20")
    r = c.put(f"/problem-reports/{rid}", json={"disciplines": d, "rca": rca}).json()
    assert r["check"]["ready"], r["check"]["issues"]
    assert c.post(f"/problem-reports/{rid}/status", json={"status": "in_review"}).status_code == 200
    ok = c.post(f"/problem-reports/{rid}/status", json={"status": "approved"}).json()
    assert ok["status"] == "approved" and ok["approved_by"] and ok["version"] == 1
    assert ok["permanent_fixes"] == ["Vacuum switch with alarm on the gripper"]
    pdf = c.get(ok["pdf_path"], params={"version": 1})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # 5. Learning loop: the next incident on this machine and code sees the confirmed root cause first
    k = c.get(f"/machines/{m.id}/confirmed-knowledge", params={"fault_code": "E-101"}).json()
    assert k["items"][0]["report_id"] == rid and "no model is trained" in k["note"].lower()
    i2 = inc.add(s, machine_id=m.id, line_id=line.id, title="Drops again", fault_code="E-101",
                 started_at=T0 + timedelta(days=30))
    inc.log(i2, "observation", "Carton slips", ts=T0 + timedelta(days=30, minutes=1))
    inc.log(i2, "check", "Vacuum 0.5 bar", ts=T0 + timedelta(days=30, minutes=5))
    n = c.post(f"/incidents/{i2.id}/reports", json={"kind": "3d", "draft": False}).json()
    sug2 = c.post(f"/problem-reports/{n['id']}/suggest-causes").json()
    assert sug2["confirmed"][0]["report_id"] == rid
    assert sug2["confirmed"][0]["href"] == f"/incidents/{i.id}/report?id={rid}"
    assert "Vacuum cups worn past their life" in llm.prompts[-1]

    # 6. The line page: open long-term action and the recurring drafts
    lp = c.get(f"/lines/{line.id}/problem-solving").json()
    assert [a["title"] for a in lp["open_long_term_actions"]] == ["Vacuum switch with alarm on the gripper"]
    assert {x["kind"] for x in lp["recurrences"]} == {"3d"}
    assert lp["counts"] == {"draft": 2, "in_review": 0, "approved": 1}
