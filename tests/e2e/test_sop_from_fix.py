"""E2E (brief 158): a fix that keeps working becomes the line's SOP, approved by an engineer.

The palletizer's E-101 was fixed with the same vacuum cup set three times in six months: twice logged as incidents
(brief 88), once in an imported CMMS work order -> Line main shows "Make this an SOP" for that machine and fault, with
the rule and the fixes it rests on -> one click drafts it: the machine's LOTO procedure is step 1, every other step
cites at least one of the three fixes, the step the model made up and the one that jumpers an interlock are left
out, the part and the manual page the fixes cited are on it -> it is a draft: troubleshoot does not offer it, and it
cannot be approved without review:write and the safety rules -> an engineer adds hazards and PPE and approves ->
troubleshoot now opens it for E-101, and the candidate is gone.

Scripted model (no network), in-memory store stand-ins (services/api/tests).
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

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
TECH = frozenset({"plant:read", "plant:write", "ai:use"})
ENGINEER = frozenset({*TECH, "review:write"})


class StepsLLM:
    """Writes steps from the fix ids it is shown; adds one uncited step and one that jumpers an interlock."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        ids = re.findall(r"^\[((?:inc|wo):[^\]]+)\]", prompt, re.M)
        body = {"title": {"text": "E-101: change the gripper vacuum cups", "cites": ids[:1]},
                "tools": [{"text": "Vacuum gauge", "cites": ids[-1:]}],
                "steps": [{"kind": "inspect", "text": "Read the vacuum at the gripper: below 0.4 bar means worn cups",
                           "cites": ids[:2]},
                          {"kind": "hands_on", "text": "Fit the VC-40 cup set, all four cups", "cites": ids},
                          {"kind": "hands_on", "text": "Recalibrate the vision camera", "cites": []},
                          {"kind": "hands_on", "text": "Jumper the door interlock to jog the arm", "cites": ids[:1]},
                          {"kind": "restore", "text": "Restore air and remove your lock", "cites": ids[:1]},
                          {"kind": "verify", "text": "Vacuum reads 0.6 bar and ten cartons place cleanly",
                           "cites": ids[:2]}]}
        return LLMResponse(text=json.dumps({"sop": body}), model="fake-model-1", usage=Usage(700, 250))


@pytest.fixture
def env(monkeypatch):
    import store
    from sop_from_fix_fakes import FakeAudit, FakeFaultCodePages, FakeWorkOrders, FixIncidents
    from sops_fake import FakeSops
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import sop_from_fix, sops

    db = install_fake_store(monkeypatch)
    inc, wos, audit, pages = FixIncidents(), FakeWorkOrders(), FakeAudit(), FakeFaultCodePages()
    repo = FakeSops(db, inc)
    for name, mod in (("incidents", inc), ("sops", repo), ("work_orders", wos), ("audit", audit),
                      ("fault_codes", pages), ("job_notes", None)):
        monkeypatch.setattr(store, name, mod, raising=False)
    client, who = make_client(sop_from_fix.router, sops.router)
    who.current = principal(scopes=TECH)
    llm = StepsLLM()
    client.app.dependency_overrides[sop_from_fix.get_sop_from_fix_llm] = lambda: llm
    client.app.dependency_overrides[sop_from_fix.get_now] = lambda: NOW
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    m = store.machines.create(s, line.id, "Palletizing robot")
    page = pages.add(m.id, "E-101", page=57, filename="palletizer-manual.pdf")
    for days in (9, 75):
        t = NOW - timedelta(days=days)
        i = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons", fault_code="E-101",
                    started_at=t - timedelta(minutes=45), resolved_at=t)
        inc.log(i, "check", "Vacuum 0.3 bar at the gripper, cups cracked", ts=t - timedelta(minutes=30),
                result="worked", data={"fault_code_id": str(page.id)})
        inc.log(i, "part_used", "Cup set fitted", ts=t - timedelta(minutes=10), data={"catalog": "VC-40", "qty": 4})
    wos.add(s, m.id, closed_at=NOW - timedelta(days=140), failure_code="E101", part="vc 40",
            description="Replaced gripper cups, vacuum back to 0.6 bar", minutes=50)
    audit.put(m.id, [("electrical", "Main disconnect", "MCC-4 bucket 2"), ("pneumatic", "Cell air", "Valve V-12")])
    return client, who, llm, line, m, principal


def test_a_proven_fix_becomes_an_approved_sop(env):
    client, who, llm, line, m, principal = env

    # Line main: "Make this an SOP" for the palletizer's E-101
    cands = client.get(f"/lines/{line.id}/sop-candidates").json()
    [c] = cands["items"]
    assert (c["machine_name"], c["fault_code"], c["way_value"], c["count"]) == ("Palletizing robot", "E-101", "VC-40", 3)
    assert {f["source"] for f in c["fixes"]} == {"incident", "work_order"} and c["has_loto"]
    assert "3 times" in c["reason"] and "183 days" in cands["rule_source"]

    # one click: a cited draft, LOTO first
    r = client.post(f"/machines/{m.id}/sop-candidates/draft", json={"fault_code": c["fault_code"]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "draft" and d["dropped"] == 2 and d["manual_pages"] == 1
    sop = client.get(f"/sops/{d['sop_id']}").json()
    steps = sop["doc"]["steps"]
    assert steps[0]["kind"] == "isolate" and "MCC-4 bucket 2" in steps[0]["text"]
    fix_ids = {f["id"] for f in c["fixes"]}
    assert all(s["cites"] and set(s["cites"]) <= fix_ids for s in steps[1:])
    assert not any("interlock" in s["text"].lower() or "camera" in s["text"] for s in steps)
    assert sop["doc"]["parts"][0]["catalog"] == "VC-40"
    assert len(llm.prompts) == 1 and all(f"[{i}]" in llm.prompts[0] for i in fix_ids)

    # a draft is not live: troubleshoot does not offer it; a technician cannot approve it
    live = f"/machines/{m.id}/sops?fault_code=E-101"
    assert client.get(live).json()["items"] == []
    assert client.post(f"/sops/{d['sop_id']}/status", json={"status": "approved"}).status_code == 403

    # the engineer completes it (the safety rules ask for hazards and PPE) and approves it
    who.current = principal(scopes=ENGINEER)
    assert client.post(f"/sops/{d['sop_id']}/status", json={"status": "in_review"}).status_code == 422
    doc = sop["doc"]
    doc["hazards"] = [{"kind": "pneumatic", "text": "Stored air in the gripper", "cites": []}]
    doc["ppe"] = ["Safety glasses", "Cut-resistant gloves"]
    assert client.put(f"/sops/{d['sop_id']}", json={"doc": doc}).status_code == 200
    assert client.post(f"/sops/{d['sop_id']}/status", json={"status": "in_review"}).status_code == 200
    assert client.post(f"/sops/{d['sop_id']}/status", json={"status": "approved"}).status_code == 200

    # live: troubleshoot opens it for E-101; Line main no longer offers it
    assert [x["id"] for x in client.get(live).json()["items"]] == [d["sop_id"]]
    assert client.get(f"/lines/{line.id}/sop-candidates").json()["items"] == []
