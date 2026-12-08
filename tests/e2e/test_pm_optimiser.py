"""E2E (brief 94): PM tasks for one line come from a CSV, the CMMS sync's preventive work orders and an OEM manual
(AI suggestion with a cited page, accepted by a person) -> the failure history (incidents, corrective work orders)
runs through rules.reliability -> per machine and task: shorten (wear-out failures before the PM), add (an
uncovered failure mode), keep with "not enough data" (two failures) -> a person accepts one and rejects one ->
only the accepted change goes out in the CMMS CSV, and the task itself is untouched -> the line's failure modes
and the approved 8D root cause propose a PFMEA row (occurrence from the failure rate) -> an engineer completes it,
the AIAG-VDA action priority follows, approval needs review:write and a clean check -> XLSX export.

Scripted model only (no network), in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_pm_plans_db.py and services/api/tests/test_pm_db.py.
"""
from __future__ import annotations

import csv
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

END = datetime(2026, 12, 1, tzinfo=timezone.utc)
T0 = END - timedelta(days=365)


class ManualLLM:
    """Scripted, no network: reads the interval lines it is shown; one task cites an interval the line lacks."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.prompts.append(messages[0].text)
        body = {"tasks": [
            {"page": 7, "line": 2, "quote": "Inspect toothed belt tension every 3 months", "title": "Inspect belt",
             "kind": "inspection", "interval_value": 3, "interval_unit": "months", "confidence": 0.9},
            {"page": 7, "line": 3, "quote": "Grease the turntable bearing every 1000 h", "title": "Grease bearing",
             "kind": "lubrication", "interval_value": 500, "interval_unit": "hours", "confidence": 0.9},
        ]}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(400, 90))


@pytest.fixture
def env(monkeypatch):
    import store
    from parser.documents import PdfPage
    from pm_plans_fake import FakePmPlans
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import pm

    db = install_fake_store(monkeypatch)
    repo = FakePmPlans(db)
    monkeypatch.setattr(store, "pm_plans", repo, raising=False)
    c, who = make_client(pm.router)                             # until main.py registers it
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
    llm = ManualLLM()
    c.app.dependency_overrides[pm.get_pm_llm] = lambda: llm
    monkeypatch.setattr(pm, "_manual_pages", lambda p, m, d: ([PdfPage(7, (
        "Maintenance intervals", "Inspect toothed belt tension every 3 months",
        "Grease the turntable bearing every 1000 h"))], "Stretch wrapper"))
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    pal = store.machines.create(s, line.id, "Palletizing robot")
    wrap = store.machines.create(s, line.id, "Stretch wrapper")
    return c, who, repo, llm, s, line.id, pal.id, wrap.id


def test_pm_tasks_to_recommendations_to_cmms_csv_and_pfmea(env):
    import importlib

    real = importlib.import_module("store.pm_plans")   # the module; store.pm_plans is the fake here

    c, who, repo, llm, s, line, pal, wrap = env

    # 1. PM tasks: a CSV from the CMMS, the synced preventive work orders, and the OEM manual
    csv_in = ("machine,title,kind,interval_days,fault_codes,task_id\n"
              "Palletizing robot,Replace vacuum cups,replacement,60,E-101,PM-100\n"
              "Stretch wrapper,Clean film rollers,cleaning,7,W-7,PM-200\n")
    imp = c.post(f"/lines/{line}/pm/tasks/import", files={"file": ("pm.csv", csv_in, "text/csv")}).json()
    assert imp["created"] == 2 and imp["rejected"] == []
    for d in (0, 30, 60, 91):
        repo.add_preventive(s, wrap, T0 + timedelta(days=d), "Lubricate film carriage")
    cm = c.post(f"/lines/{line}/pm/tasks/from-cmms").json()
    assert cm["created"] == 1 and cm["tasks"][0]["interval_days"] == 30
    sug = c.post(f"/machines/{wrap}/pm/manual-suggestions", json={"document_id": str(uuid4())}).json()
    assert sug["ai_status"] == "ok" and [d["reason"] for d in sug["dropped"]] == ["the interval is not in the quoted line"]
    (belt,) = sug["suggested"]
    assert belt["status"] == "suggested" and belt["citation"]["page"] == 7 and belt["interval_days"] == 90
    assert "Maintenance intervals" not in llm.prompts[0]                 # only interval lines reach the model
    assert c.post(f"/pm/tasks/{belt['id']}/review", json={"accept": True}).json()["status"] == "active"

    # 2. Failure history: wear-out drops on the palletizer (E-101), an uncovered jam (E-9), two wrapper film breaks
    t = T0 + timedelta(days=20)
    for d in (30, 31, 29, 32, 30, 28, 31):
        t += timedelta(days=d)
        repo.add_failure(s, pal, t, code="E-101", repair=45, label="Gripper drops cartons")
        repo.add_failure(s, pal, t + timedelta(days=3), code="E-9", repair=20, source="work_order", label="WO jam")
    repo.add_failure(s, wrap, T0 + timedelta(days=100), code="W-7", label="Film break")
    repo.add_failure(s, wrap, T0 + timedelta(days=180), code="W-7", label="Film break")

    # 3. Analyse the line: fixed rules, evidence and assumptions on every recommendation
    out = c.post(f"/lines/{line}/pm/analyse", json={"until": END.isoformat()}).json()
    by = {(r["machine_name"], r["title"]): r for r in out["recommendations"]}
    cups = by[("Palletizing robot", "Replace vacuum cups")]
    assert cups["action"] == "shorten" and cups["proposed_interval_days"] < 30 and cups["rule_id"] == "PM-R3"
    assert any(e["kind"] == "weibull" for e in cups["evidence"]) and cups["assumptions"]
    add = by[("Palletizing robot", "New PM for E-9")]
    assert add["action"] == "add" and add["rule_id"] == "PM-R6"
    rollers = by[("Stretch wrapper", "Clean film rollers")]
    assert rollers["action"] == "keep" and rollers["data_status"] == "not_enough_data"
    assert "not enough data" in rollers["reasons"][0].lower()

    # 4. A person decides; only the accepted change is exported; nothing is applied to the task
    assert c.post(f"/pm/recommendations/{cups['id']}/decision", json={"accept": True}).json()["status"] == "accepted"
    rej = c.post(f"/pm/recommendations/{add['id']}/decision", json={"accept": False, "reason": "OEM service covers it"})
    assert rej.json()["status"] == "rejected"
    rows = list(csv.reader(io.StringIO(c.get(f"/lines/{line}/pm/export.csv").content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1][3] == "PM-100" and rows[1][5] == "shorten"
    tasks = c.get(f"/lines/{line}/pm/tasks", params={"machine_id": str(pal)}).json()["items"]
    assert next(x for x in tasks if x["external_id"] == "PM-100")["interval_days"] == 60
    ov = c.get(f"/lines/{line}/pm", params={"until": END.isoformat()}).json()
    assert ov["counts"]["tasks"] == 4 and ov["counts"]["accepted_not_exported"] == 0

    # 5. PFMEA: the failure mode and the approved 8D propose a row; the engineer completes and approves it
    repo.add_mode(s, line, real.FailureMode(
        machine_id=pal, machine_name="Palletizing robot", fault_code="E-101", title="Gripper drops cartons",
        failures=7, worst_severity=2, incident_ids=[uuid4()], latest_incident_id=uuid4(), first_at=T0, last_at=END))
    repo.add_cause(s, line, real.ApprovedCause(
        incident_id=uuid4(), report_id=uuid4(), machine_id=pal, fault_code="E-101",
        root_cause="Worn vacuum cups",
        root_cause_category="material", permanent_fixes=["Cup swap on the PM"], approved_at=END))
    (row,) = c.post(f"/lines/{line}/pfmea/propose", json={"until": END.isoformat()}).json()["items"]
    assert row["row"]["occurrence"] == 7 and row["row"]["cause"] == "Worn vacuum cups"
    assert row["row"]["prevention_controls"][0]["kind"] == "pm_task"
    assert row["row"]["detection"] is None and row["score"]["action_priority"] is None
    filled = dict(row["row"], effect="Damaged cartons, line stop", severity=8, detection=7,
                  detection_controls=[{"kind": "visual_inspection", "text": "Operator checks the pallet"}])
    ed = c.put(f"/pfmea/{row['id']}", json={"row": filled}).json()
    assert ed["score"]["action_priority"] == "H" and not ed["check"]["ok"]
    assert c.post(f"/pfmea/{row['id']}/status", json={"status": "approved"}).status_code == 422
    filled["actions"] = [{"text": "Vacuum switch stops the robot", "owner": "A. Lee", "due_on": "2027-01-31"}]
    assert c.put(f"/pfmea/{row['id']}", json={"row": filled}).json()["check"]["ok"]
    ap = c.post(f"/pfmea/{row['id']}/status", json={"status": "approved"}).json()
    assert ap["status"] == "approved"
    x = c.get(f"/lines/{line}/pfmea/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
