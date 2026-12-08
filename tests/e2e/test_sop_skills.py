"""E2E (brief 95): a fixed breakdown becomes know-how that stays on the line.

A resolved incident (brief 88 contract) -> one click drafts an SOP from its log: steps, the photo from the
timeline, tools, the fitted part (from the record), cautions, every item cited; the model's line that bypasses an
interlock never reaches a person -> the safety rules block approval while hands-on work comes before the lock-out
and a hazard is missing -> a person fixes it, approves, prints (PDF) -> troubleshoot finds the SOP for the fault
code -> the approved 8D becomes a one-point lesson -> the night technician signs off with a day-shift trainer ->
the skills matrix proposes levels from that evidence (nothing applied), shows "nobody on nights can fix the
palletizer" -> a supervisor confirms the level and the gap closes to "only one person".

Scripted model (no network), in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_sops_db.py and services/api/tests/test_sops_db.py.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})


class LeadLLM:
    """Scripted, no network. Writes from the ids it is shown; puts the hands-on step before the lock-out (the rules
    catch it), forgets hazards for the OPL, and adds one line that jumpers an interlock (the post-checks drop it)."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        ev = re.findall(r"^\[(ev:[^\]]+)\]", prompt, re.M)
        photo = re.findall(r"^\[(photo:[^\]]+)\]", prompt, re.M)
        if "Kind: OPL" in prompt:
            rep = re.findall(r"^\[(report:[^\]]+)\]", prompt, re.M)
            body = {"key_point": {"text": "A cracked cup lip means change all four cups", "cites": rep + [ev[1]]},
                    "photo": photo[0], "ppe": [{"text": "Gloves", "cites": [ev[1]]}]}
        else:
            body = {"title": {"text": "Change the gripper vacuum cups", "cites": [ev[1]]},
                    "ppe": [{"text": "Safety glasses", "cites": [ev[0]]}],
                    "tools": [{"text": "Cup removal tool", "cites": [ev[1]]}],
                    "steps": [{"kind": "hands_on", "text": "Fit four new cups", "cites": [ev[1]], "photo": photo[0]},
                              {"kind": "isolate", "text": "Lock out the cell and bleed the air", "cites": [ev[0]]},
                              {"kind": "hands_on", "text": "Jumper the door interlock to jog the arm",
                               "cites": [ev[0]]},
                              {"kind": "verify", "text": "Vacuum reads 0.6 bar on the HMI", "cites": [ev[2]]}],
                    "cautions": [{"text": "The arm drops when the air is bled: support it first", "cites": [ev[0]]}]}
        return LLMResponse(text=json.dumps({"sop": body}), model="fake-model-1", usage=Usage(800, 250))


@pytest.fixture
def env(monkeypatch):
    import store
    from incidents_fake import FakeIncidents
    from problem_reports_fake import FakeProblemReports
    from sops_fake import FakeFaultCodes, FakeSops
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import problem_reports, sops

    db = install_fake_store(monkeypatch)
    inc = FakeIncidents()
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    monkeypatch.setattr(store, "problem_reports", FakeProblemReports(db), raising=False)
    repo = FakeSops(db, inc)
    monkeypatch.setattr(store, "sops", repo, raising=False)
    faults = FakeFaultCodes()
    monkeypatch.setattr(store, "fault_codes", faults, raising=False)
    c, who = make_client(sops.router, problem_reports.router)       # until main.py registers it
    who.current = principal(scopes=SCOPES)
    llm = LeadLLM()
    c.app.dependency_overrides[sops.get_sop_llm] = lambda: llm
    c.app.dependency_overrides[problem_reports.get_problem_report_llm] = lambda: None
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot")
    faults.add(m.id, "E-101", "Low vacuum at the gripper")
    return c, who, inc, repo, llm, s, line, m


def test_fixed_breakdown_to_sop_opl_and_skills(env):
    c, who, inc, repo, llm, s, line, m = env
    from uuid import UUID

    from v3_harness import USER_A

    i = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons", fault_code="E-101",
                started_at=T0, resolved_at=T0 + timedelta(minutes=40))
    inc.log(i, "check", "Locked out the cell and bled the air", ts=T0 + timedelta(minutes=10), result="worked")
    inc.log(i, "part_used", "Vacuum cup set fitted", ts=T0 + timedelta(minutes=30), data={"catalog": "VC-40", "qty": 4})
    inc.log(i, "check", "Vacuum 0.6 bar after the change", ts=T0 + timedelta(minutes=35), result="worked")
    inc.log(i, "photo", "Cracked cup lip", ts=T0 + timedelta(minutes=31), data={"photo_ref": "doc:9"})

    # 1. One click on the resolved incident: a cited draft, the interlock line dropped, the part from the record
    r = c.post(f"/incidents/{i.id}/sops", json={"kind": "sop"})
    assert r.status_code == 201, r.text
    x = r.json()
    sid = x["id"]
    assert x["title"] == "Change the gripper vacuum cups" and x["href"] == f"/lines/{line.id}/sops/{sid}"
    assert [st["kind"] for st in x["doc"]["steps"]] == ["hands_on", "isolate", "verify"]
    assert x["doc"]["steps"][0]["photo"]["caption"] == "Cracked cup lip"
    assert x["doc"]["parts"][0]["catalog"] == "VC-40" and x["draft"]["items"]["parts[0]"]["origin"] == "record"
    assert any("interlock" in d["reason"] or "guard" in d["reason"] for d in x["draft"]["dropped"])
    assert not any("Jumper" in st["text"] for st in x["doc"]["steps"])

    # 2. The rules block approval: hands-on before the lock-out, no hazards listed
    blocking = {iss["code"] for iss in x["check"]["issues"] if iss["blocking"]}
    assert blocking == {"hands_on_before_loto", "no_hazards"}
    assert c.post(f"/sops/{sid}/status", json={"status": "in_review"}).status_code == 422

    # 3. A person fixes the order, lists the hazard, adds the restore step: ready, approved, printed
    doc = x["doc"]
    doc["steps"] = [doc["steps"][1], doc["steps"][0],
                    {"id": "s9", "kind": "restore", "text": "Remove your lock, refit the guard, restore air"},
                    doc["steps"][2]]
    doc["hazards"] = [{"kind": "pneumatic", "text": "Stored air in the gripper and the arm can drop"}]
    x = c.put(f"/sops/{sid}", json={"doc": doc}).json()
    assert x["check"]["ready"] and x["check"]["issues"] == []
    assert c.post(f"/sops/{sid}/status", json={"status": "in_review"}).status_code == 200
    x = c.post(f"/sops/{sid}/status", json={"status": "approved"}).json()
    assert x["status"] == "approved" and x["version"] == 1
    pdf = c.get(f"/sops/{sid}/export.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # 4. Troubleshoot / HMI: the fault code opens the SOP (phone view link)
    got = c.get(f"/machines/{m.id}/sops", params={"fault_code": "e-101"}).json()["items"]
    assert [(g["id"], g["match"]) for g in got] == [(sid, "fault_code")]
    assert got[0]["phone_href"] == f"/lines/{line.id}/sops/{sid}?view=phone"

    # 5. The approved 8D becomes a one-point lesson; the rules want its hazard too
    import store

    rep = store.problem_reports.create(s, store.problem_reports.ReportIn(
        incident_id=i.id, kind="3d", title="Cups worn", machine_id=m.id, line_id=line.id, fault_code="E-101"))
    store.problem_reports.set_status(s, rep.id, "in_review")
    store.problem_reports.set_status(s, rep.id, "approved", knowledge={
        "root_cause": "Cups worn past their life", "root_cause_category": "material", "permanent_fixes": []})
    opl = c.post(f"/problem-reports/{rep.id}/sops", json={"kind": "opl"}).json()
    assert opl["kind"] == "opl" and opl["doc"]["key_point"].startswith("A cracked cup lip")
    assert opl["doc"]["photo"]["caption"] == "Cracked cup lip"
    assert {iss["code"] for iss in opl["check"]["issues"] if iss["blocking"]} == {"no_hazards"}
    assert "Cups worn past their life" in llm.prompts[-1]

    # 6. The crew: Ana (day, uses the app and fixed the incident) and Ben (night)
    ana = c.post(f"/lines/{line.id}/people", json={"name": "Ana", "shift": "day"}).json()
    ben = c.post(f"/lines/{line.id}/people", json={"name": "Ben", "shift": "night"}).json()
    p = repo.people[UUID(ana["id"])][1]
    repo.people[p.id] = (repo.people[p.id][0], p.__class__(**{**p.__dict__, "user_id": UUID(USER_A)}))
    so = c.post(f"/sops/{sid}/signoffs", json={"person_id": ben["id"], "trainer_person_id": ana["id"],
                                               "note": "Did it on nights with Ana watching"})
    assert so.status_code == 201

    # 7. The matrix proposes from evidence, applies nothing, and shows the night gap
    mx = c.get(f"/lines/{line.id}/skills").json()
    key = f"machine:{m.id}"
    assert [k["key"] for k in mx["skills"]] == [key, f"fault:{m.id}:E-101"]
    cell = {(cl["person_id"], cl["skill_key"]): cl for cl in mx["cells"]}
    assert (cell[(ben["id"], key)]["level"], cell[(ben["id"], key)]["proposed_level"]) == (0, 2)
    assert (cell[(ana["id"], key)]["level"], cell[(ana["id"], key)]["proposed_level"]) == (0, 2)
    assert {e["kind"] for e in cell[(ana["id"], key)]["evidence"]} == {"incident_fixed", "trained_other"}
    night = next(g for g in mx["gaps"] if g["skill_key"] == key and g["shift"] == "night")
    assert night["severity"] == "nobody" and "Nobody on the night shift" in night["message"]
    assert night["sop_href"] == f"/lines/{line.id}/sops/{sid}"

    # 8. A supervisor confirms Ben: the night gap is now "only one person"
    ok = c.put(f"/lines/{line.id}/skills/levels", json={"person_id": ben["id"], "skill_key": key, "level": 2,
                                                         "note": "Observed"})
    assert ok.status_code == 200 and ok.json()["level"] == 2
    mx = c.get(f"/lines/{line.id}/skills").json()
    night = next(g for g in mx["gaps"] if g["skill_key"] == key and g["shift"] == "night")
    assert night["severity"] == "single" and night["people"] == ["Ben"]
    assert next(cl for cl in mx["cells"] if cl["person_id"] == ana["id"] and cl["skill_key"] == key)["level"] == 0
