"""PM optimiser and PFMEA routes (brief 94) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_pm_plans_db.py.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import store
from parser.documents import PdfPage
from pm_plans_fake import FakePmPlans
from store import pm_plans as real

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import pm as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

END = datetime(2026, 12, 1, tzinfo=timezone.utc)
T0 = END - timedelta(days=365)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})
WEAR = [30, 31, 29, 32, 30, 28, 31]


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakePmPlans(db)
    monkeypatch.setattr(store, "pm_plans", repo, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    pal = store.machines.create(s, line.id, "Palletizing robot")
    wrap = store.machines.create(s, line.id, "Stretch wrapper")
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_pm_llm] = lambda: state["llm"]
    return client, who, repo, state, {"line": line.id, "pal": pal.id, "wrap": wrap.id, "s": s}


def seed_wear(repo, ids, code="E-101", machine="pal"):
    t = T0 + timedelta(days=20)
    for d in WEAR:
        t += timedelta(days=d)
        repo.add_failure(ids["s"], ids[machine], t, code=code, repair=45, label="Gripper drops cartons")


def add_task(client, ids, **kw):
    body = {"machine_id": str(ids["pal"]), "title": "Replace vacuum cups", "kind": "replacement",
            "interval_days": 60, "fault_codes": ["E-101"], "external_id": "PM-100", **kw}
    r = client.post(f"/lines/{ids['line']}/pm/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_add_edit_and_list_tasks(env):
    client, _, _, _, ids = env
    t = add_task(client, ids)
    assert (t["source"], t["status"], t["fault_codes"], t["machine_name"]) == ("person", "active", ["E-101"],
                                                                              "Palletizing robot")
    r = client.patch(f"/pm/tasks/{t['id']}", json={"interval_days": 45})
    assert r.json()["interval_days"] == 45
    got = client.get(f"/lines/{ids['line']}/pm/tasks").json()
    assert [x["title"] for x in got["items"]] == ["Replace vacuum cups"]
    other = client.post(f"/lines/{uuid4()}/pm/tasks", json={"machine_id": str(ids["pal"]), "title": "x"})
    assert other.status_code in (404, 422)


def test_machine_must_be_on_the_line(env, monkeypatch):
    client, _, _, _, ids = env
    s = ids["s"]
    other_line = store.lines.create(s, "p", "Line 9")
    m = store.machines.create(s, other_line.id, "Elsewhere")
    r = client.post(f"/lines/{ids['line']}/pm/tasks", json={"machine_id": str(m.id), "title": "x"})
    assert r.status_code == 422


def test_csv_import_matches_machines_and_rejects_rows(env):
    client, _, _, _, ids = env
    data = ("machine,title,kind,interval_days,fault_codes,task_id,last_done\n"
            "Palletizing robot,Replace vacuum cups,replacement,60,E-101;E-102,PM-100,2026-11-01\n"
            "stretch wrapper,Clean film rollers,cleaning,7,,PM-200,\n"
            "Unknown machine,Grease,lubrication,30,,PM-300,\n"
            "Palletizing robot,Check belts,inspection,abc,,PM-400,\n"
            "Palletizing robot,,inspection,30,,PM-500,\n")
    r = client.post(f"/lines/{ids['line']}/pm/tasks/import", files={"file": ("pm.csv", data, "text/csv")})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["created"], out["updated"]) == (2, 0)
    assert [x["row"] for x in out["rejected"]] == [4, 5, 6]
    assert out["tasks"][0]["fault_codes"] == ["E-101", "E-102"] and out["tasks"][0]["source"] == "csv"
    again = client.post(f"/lines/{ids['line']}/pm/tasks/import", files={"file": ("pm.csv", data, "text/csv")}).json()
    assert (again["created"], again["updated"]) == (0, 2)            # same CMMS ids update, never duplicate
    bad = client.post(f"/lines/{ids['line']}/pm/tasks/import", files={"file": ("pm.pdf", b"%PDF", "application/pdf")})
    assert bad.status_code == 415


def test_tasks_from_cmms_preventive_work_orders(env):
    client, _, repo, _, ids = env
    s = ids["s"]
    for d in (0, 29, 61, 90, 121):
        repo.add_preventive(s, ids["pal"], T0 + timedelta(days=d), "Lubricate  axis rails")
    repo.add_preventive(s, ids["wrap"], T0, "Check film tension")
    out = client.post(f"/lines/{ids['line']}/pm/tasks/from-cmms").json()
    by = {t["title"]: t for t in out["tasks"]}
    assert by["Lubricate axis rails"]["interval_days"] == 30 and by["Lubricate axis rails"]["source"] == "cmms"
    assert by["Check film tension"]["interval_days"] is None                # one work order: no interval invented
    again = client.post(f"/lines/{ids['line']}/pm/tasks/from-cmms").json()
    assert (again["created"], again["updated"]) == (0, 2)


def test_analyse_recommends_with_evidence_and_never_applies(env):
    client, _, repo, _, ids = env
    seed_wear(repo, ids)
    seed_wear(repo, ids, code="E-9")
    t = add_task(client, ids)
    r = client.post(f"/lines/{ids['line']}/pm/analyse", json={"until": END.isoformat()})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["machines"] == 2 and out["counts"]["shorten"] == 1 and out["counts"]["add"] == 1
    sh = next(x for x in out["recommendations"] if x["action"] == "shorten")
    assert sh["pm_task_id"] == t["id"] and sh["cmms_task_id"] == "PM-100" and sh["rule_id"] == "PM-R3"
    assert sh["proposed_interval_days"] < 30 and sh["current_interval_days"] == 60
    assert sh["fit"]["pattern"] == "wear_out" and sh["stats"]["failures"] == 7
    assert {e["kind"] for e in sh["evidence"]} >= {"failure_interval", "weibull", "mtbf", "task"}
    assert sh["assumptions"] and "never applied" in out["note"]
    add = next(x for x in out["recommendations"] if x["action"] == "add")
    assert add["fault_code"] == "E-9" and add["pm_task_id"] is None
    # the task itself is unchanged: nothing is applied
    assert client.get(f"/lines/{ids['line']}/pm/tasks").json()["items"][0]["interval_days"] == 60
    # a second run supersedes the open ones
    client.post(f"/lines/{ids['line']}/pm/analyse", json={"until": END.isoformat()})
    page = client.get(f"/lines/{ids['line']}/pm/recommendations", params={"status": "superseded"}).json()
    assert len(page["items"]) == 2


def test_too_few_failures_says_not_enough_data(env):
    client, _, repo, _, ids = env
    repo.add_failure(ids["s"], ids["pal"], T0 + timedelta(days=100), code="E-101")
    add_task(client, ids)
    out = client.post(f"/lines/{ids['line']}/pm/analyse", json={"until": END.isoformat()}).json()
    (rec,) = out["recommendations"]
    assert rec["action"] == "keep" and rec["data_status"] == "not_enough_data"
    assert rec["proposed_interval_days"] is None and "not enough data" in rec["reasons"][0].lower()
    ov = client.get(f"/lines/{ids['line']}/pm", params={"until": END.isoformat()}).json()
    pal = next(m for m in ov["machines"] if m["machine_name"] == "Palletizing robot")
    assert pal["stats"]["mtbf_hours"] is None and pal["fit"]["status"] == "not_enough_data"
    assert ov["counts"]["proposed"] == 1 and ov["counts"]["tasks"] == 1


def test_decide_and_export_csv_for_the_cmms(env):
    client, _, repo, _, ids = env
    seed_wear(repo, ids)
    add_task(client, ids)
    rec = client.post(f"/lines/{ids['line']}/pm/analyse", json={"until": END.isoformat()}).json()["recommendations"][0]
    bad = client.post(f"/pm/recommendations/{rec['id']}/decision", json={"accept": False})
    assert bad.status_code == 422
    ok = client.post(f"/pm/recommendations/{rec['id']}/decision", json={"accept": True}).json()
    assert ok["status"] == "accepted"
    again = client.post(f"/pm/recommendations/{rec['id']}/decision", json={"accept": True})
    assert again.status_code == 409
    r = client.get(f"/lines/{ids['line']}/pm/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == list(routes.CSV_COLUMNS)
    assert rows[1][3] == "PM-100" and rows[1][5] == "shorten" and rows[1][8] == "PM-R3"
    assert len(list(csv.reader(io.StringIO(client.get(f"/lines/{ids['line']}/pm/export.csv").content
                                           .decode("utf-8-sig"))))) == 1     # exported once
    allrows = client.get(f"/lines/{ids['line']}/pm/export.csv", params={"include_exported": True}).content
    assert len(list(csv.reader(io.StringIO(allrows.decode("utf-8-sig"))))) == 2


def test_csv_cells_cannot_inject_formulas():
    assert routes._cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and routes._cell("Fine") == "Fine"


def manual_pages():
    return [PdfPage(12, ("7 Maintenance schedule", "Replace gripper vacuum cups every 6 months",
                         "Check vacuum cups for wear: every 500 h"))]


def test_manual_suggestions_review_queue(env, monkeypatch):
    client, _, _, state, ids = env
    doc = uuid4()
    monkeypatch.setattr(routes, "_manual_pages", lambda p, m, d: (manual_pages(), "Palletizing robot"))
    r = client.post(f"/machines/{ids['pal']}/pm/manual-suggestions", json={"document_id": str(doc)})
    assert r.json()["ai_status"] == "not_configured" and r.json()["suggested"] == []
    state["llm"] = FakeLLM([LLMResponse(text=json.dumps({"tasks": [
        {"page": 12, "line": 2, "quote": "Replace gripper vacuum cups every 6 months", "title": "Replace vacuum cups",
         "kind": "replacement", "interval_value": 6, "interval_unit": "months", "confidence": 0.9},
        {"page": 12, "line": 3, "quote": "Check vacuum cups for wear: every 500 h", "title": "Check cups",
         "kind": "inspection", "interval_value": 200, "interval_unit": "hours"}]}),
        model="fake-model-1", usage=Usage(300, 80))])
    out = client.post(f"/machines/{ids['pal']}/pm/manual-suggestions", json={"document_id": str(doc)}).json()
    assert out["ai_status"] == "ok" and [d["reason"] for d in out["dropped"]] == ["the interval is not in the quoted line"]
    (sug,) = out["suggested"]
    assert (sug["status"], sug["source"], sug["interval_days"]) == ("suggested", "manual_ai", 180)
    assert sug["citation"] == {"document_id": str(doc), "page": 12, "line": 2,
                               "quote": "Replace gripper vacuum cups every 6 months"}
    assert sug["label"] and "review" in sug["label"]
    queue = client.get(f"/lines/{ids['line']}/pm/tasks", params={"status": "suggested"}).json()["items"]
    assert [q["id"] for q in queue] == [sug["id"]]
    assert client.post(f"/pm/tasks/{sug['id']}/review", json={"accept": False}).status_code == 422
    ok = client.post(f"/pm/tasks/{sug['id']}/review", json={"accept": True}).json()
    assert ok["status"] == "active" and ok["label"] is None


def _modes(repo, ids, *, with_cause=True):
    s = ids["s"]
    inc = [uuid4(), uuid4()]
    repo.add_mode(s, ids["line"], real.FailureMode(
        machine_id=ids["pal"], machine_name="Palletizing robot", fault_code="E-101", title="Gripper drops cartons",
        failures=6, worst_severity=2, incident_ids=inc, latest_incident_id=inc[0], first_at=T0, last_at=END))
    if with_cause:
        repo.add_cause(s, ids["line"], real.ApprovedCause(
            incident_id=uuid4(), report_id=uuid4(), machine_id=ids["pal"], fault_code="E-101",
            root_cause="Worn vacuum cups",
            root_cause_category="material", permanent_fixes=["Cup swap on a 4-month PM"], approved_at=END))
    return inc


def test_pfmea_propose_edit_approve_and_export(env):
    client, who, repo, _, ids = env
    inc = _modes(repo, ids)
    r = client.post(f"/lines/{ids['line']}/pfmea/propose", json={"until": END.isoformat()})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["created"], out["refreshed"]) == (1, 0)
    (it,) = out["items"]
    assert it["status"] == "proposed" and it["origin"] == "data"
    assert it["row"]["cause"] == "Worn vacuum cups" and it["row"]["occurrence"] == 7 and it["row"]["severity"] == 6
    assert it["basis"]["occurrence"]["status"] == "ok" and it["problem_report_href"].startswith("/incidents/")
    assert it["incident_hrefs"] == [f"/incidents/{i}" for i in inc]
    assert it["score"]["action_priority"] is None and not it["check"]["ok"]       # detection still unknown

    again = client.post(f"/lines/{ids['line']}/pfmea/propose", json={"until": END.isoformat()}).json()
    assert (again["created"], again["refreshed"]) == (0, 1)

    row = dict(it["row"], effect="Damaged cartons, line stop", detection=5,
               detection_controls=[{"kind": "automatic_alarm", "text": "Vacuum low alarm"}])
    ed = client.put(f"/pfmea/{it['id']}", json={"row": row}).json()
    assert ed["status"] == "draft" and ed["score"] == {"rpn": 210, "action_priority": "M", "complete": True}
    assert ed["check"]["ok"]
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert client.post(f"/pfmea/{it['id']}/status", json={"status": "approved"}).status_code == 403
    who.current = principal(scopes=SCOPES)
    ap = client.post(f"/pfmea/{it['id']}/status", json={"status": "approved"}).json()
    assert ap["status"] == "approved" and ap["approved_at"]

    high = dict(row, severity=9, occurrence=7, detection=7)
    ed2 = client.put(f"/pfmea/{it['id']}", json={"row": high}).json()
    assert (ed2["status"], ed2["version"], ed2["score"]["action_priority"]) == ("draft", 2, "H")
    blocked = client.post(f"/pfmea/{it['id']}/status", json={"status": "approved"})
    assert blocked.status_code == 422 and "action" in blocked.json()["detail"].lower()

    x = client.get(f"/lines/{ids['line']}/pfmea/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(x.content))["PFMEA"]
    header = [c.value for c in ws[4]]
    assert header[:len(routes.pf.COLUMNS)] == list(routes.pf.COLUMNS)
    assert ws.cell(row=5, column=routes.pf.COLUMNS.index("AP") + 1).value == "H"


def test_pfmea_short_history_is_not_enough_data(env):
    client, _, repo, _, ids = env
    _modes(repo, ids, with_cause=False)
    out = client.post(f"/lines/{ids['line']}/pfmea/propose", json={"window_days": 90,
                                                                  "until": END.isoformat()}).json()
    (it,) = out["items"]
    assert it["row"]["occurrence"] is None and it["basis"]["occurrence"]["status"] == "not_enough_data"
    assert it["row"]["cause"] == "" and it["problem_report_id"] is None
    assert client.delete(f"/pfmea/{it['id']}").status_code == 204
    assert client.get(f"/lines/{ids['line']}/pfmea").json()["items"] == []


def test_person_adds_a_row_and_bad_ratings_are_refused(env):
    client, _, _, _, ids = env
    r = client.post(f"/lines/{ids['line']}/pfmea", json={"row": {"process_step": "Wrap", "failure_mode": "Film break",
                                                                "severity": 5}})
    assert r.status_code == 201 and r.json()["status"] == "draft" and r.json()["origin"] == "person"
    bad = client.post(f"/lines/{ids['line']}/pfmea", json={"row": {"severity": 11}})
    assert bad.status_code == 422


def test_machine_view_and_tenant_isolation(env):
    client, who, repo, _, ids = env
    seed_wear(repo, ids)
    t = add_task(client, ids)
    mv = client.get(f"/machines/{ids['pal']}/pm", params={"until": END.isoformat()}).json()
    assert mv["reliability"]["fit"]["pattern"] == "wear_out" and mv["tasks"][0]["id"] == t["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/pm/tasks/{t['id']}/review").status_code in (404, 405)
    assert client.post(f"/pm/tasks/{t['id']}/retire", json={"reason": "x"}).status_code == 404
    assert client.get(f"/lines/{ids['line']}/pm/tasks").status_code == 404
    assert client.get(f"/machines/{ids['pal']}/pm").status_code == 404
