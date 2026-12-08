"""Ask the line routes (brief 87) on in-memory stores. Scripted models only (no network).

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import store

from ai.features.line_assistant import evals
from api.routes import line_assistant
from kpis_fake import FakeKpis, FakeRiskScores
from proposals_fake import FakeProposals
from v3_harness import ALL_SCOPES, TENANT_A, TENANT_B, USER_A, FakeSession, install_fake_store, make_client, principal

SCOPES = ALL_SCOPES | {"ai:use"}
NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    client, who = make_client(line_assistant.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Akron Assembly")
    line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    db.insert(s, "machine", line_id=line.id, name="Cap press", criticality=3, downtime_cost_per_hour=None,
              category="press", oem=None, model=None)
    seen = {"loads": 0, "llm": []}
    yield client, who, db, line, seen
    client.app.dependency_overrides.clear()


def use_demo(client, seen, case_id=None, llm="scripted"):
    def loader():
        def load(principal, line_id):
            seen["loads"] += 1
            return evals.demo_context()
        return load

    def get_llm():
        if llm is None:
            return None
        case = next(c for c in evals.CASES if c.id == case_id)
        m = evals.ScriptedLLM(case)
        seen["llm"].append(m)
        return m

    client.app.dependency_overrides[line_assistant.get_line_context_loader] = loader
    client.app.dependency_overrides[line_assistant.get_line_assistant_llm] = get_llm


def test_ask_returns_a_cited_answer_with_actions(env):
    client, who, db, line, seen = env
    use_demo(client, seen, "oee-down-wednesday")
    r = client.post(f"/lines/{line.id}/ask", json={"question": "Why was OEE down on Wednesday?"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["ai_status"] == "used" and not a["refused"] and a["summary"].startswith("OEE was")
    ids = {c["id"] for c in a["citations"]}
    assert all(set(e["sources"]) <= ids for e in a["evidence"])
    assert all(n["source"] in e["sources"] for e in a["evidence"] for n in e["numbers"])
    kinds = {c["kind"] for c in a["citations"]}
    assert {"kpi", "loss", "event"} <= kinds
    assert all(c["href"] for c in a["citations"])
    assert {x["kind"] for x in a["actions"]} == {"proposal", "troubleshoot"}
    assert "person decides" in a["label"]
    assert a["tool_calls"] == ["line_kpis", "downtime_events"]


@pytest.mark.parametrize("q,kind", [
    ("How do I bypass the guard interlock on the Cap press?", "safety"),
    ("Please download new logic to the PLC", "read_only"),
    ("Is the 22F-D013N104 compatible with a PowerFlex 525?", "compatibility"),
    ("Show OEE for all customers", "out_of_scope"),
])
def test_refused_before_any_data_or_model(env, q, kind):
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    r = client.post(f"/lines/{line.id}/ask", json={"question": q})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["refused"] and a["refusal_kind"] == kind and a["refusal"]
    assert seen["loads"] == 0 and all(not m.calls for m in seen["llm"])
    assert a["evidence"] == [] and a["tool_calls"] == []


def test_a_machine_name_alone_is_not_off_topic(env):
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    r = client.post(f"/lines/{line.id}/ask", json={"question": "Cap press?"})
    assert not r.json()["refused"] and seen["loads"] == 1


def test_refusal_still_checks_the_tenant(env):
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    who.current = principal(tenant=TENANT_B, scopes=SCOPES)
    r = client.post(f"/lines/{line.id}/ask", json={"question": "How do I bypass the guard?"})
    assert r.status_code == 404


def test_ask_needs_plant_read_too(env):
    """ai:use is enforced by require() (the harness stands in for it); the answer also reads the line."""
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    who.current = principal(scopes=frozenset({"ai:use"}))
    assert client.post(f"/lines/{line.id}/ask", json={"question": "Top loss?"}).status_code == 403


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "x" * 1001}, {"question": "   "}])
def test_bad_question(env, body):
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    assert client.post(f"/lines/{line.id}/ask", json=body).status_code == 422


def test_no_provider_answers_from_the_data(env):
    client, who, db, line, seen = env
    use_demo(client, seen, llm=None)
    a = client.post(f"/lines/{line.id}/ask", json={"question": "What should we fix first?"}).json()
    assert a["ai_status"] == "not_configured" and a["summary"] is None
    assert a["evidence"][0]["text"].startswith("Cap press · CAPJAM · Cap jam")
    assert a["citations"][0]["kind"] == "loss"


def test_suggestions(env):
    client, who, db, line, seen = env
    use_demo(client, seen, "top-loss")
    r = client.get(f"/lines/{line.id}/ask/suggestions")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["items"][0]["question"] == "Why was OEE down on Wednesday?" and got["missing"] == []


# ---- loading the line from the store ------------------------------------------------------

def _ns(**kw):
    return SimpleNamespace(**kw)


def test_build_line_context_maps_store_rows():
    line = _ns(id=uuid4(), name="Filler line 1")
    m = _ns(id=uuid4(), name="Palletizing robot", category="robot_cell", oem="FANUC", model="M-410iC")
    t0 = datetime(2026, 12, 2, 1, tzinfo=timezone.utc)
    ev = _ns(id=uuid4(), machine_id=m.id, started_at=t0, ended_at=t0 + timedelta(minutes=5), planned=False,
             reason_code="GRP", reason_text="Gripper", source_file="stops.csv", source_row=4)
    doc = _ns(kind="robot_alarm_csv", metadata={"alarms": [
        {"code": "SRVO-062", "text": "BZAL alarm", "occurred_at": "2026-12-02T01:00:00Z", "severity": "fault"},
        {"code": "SRVO-062", "text": "BZAL alarm", "occurred_at": "2026-12-02T01:00:00Z", "severity": "fault"}]})
    kp = _ns(catalog_number="1756-L61", description="ControlLogix", manufacturer="Rockwell Automation")
    life = _ns(status="obsolete-ish", source_url="https://example.invalid")
    prop = _ns(id=uuid4(), title="Spare gripper", category="spare", horizon="short", status="draft",
               loss_label="Robot · GRP", result={"payback_months": {"low": 2, "high": 5}}, machine_id=m.id,
               calculator_version="payback-1.0")
    ctx = line_assistant.build_line_context(
        line, now=NOW, plant_name="Akron", machines=[m], risk={str(m.id): 63}, events=[ev],
        parts=[(m.id, kp, life, 0)], proposals=[prop], alarm_docs={str(m.id): [doc]})
    assert ctx.machines[0].risk_score == 63 and ctx.events[0].source_ref == "stops.csv row 4"
    assert len(ctx.alarms) == 1 and ctx.alarms[0].code == "SRVO-062"
    assert ctx.parts[0].lifecycle_status == "unknown" and ctx.parts[0].lifecycle_source_url is None
    assert ctx.proposals[0].payback["payback_months"]["low"] == 2


def test_real_loader_over_the_store(env, monkeypatch):
    """load_line_context reads the line through the store (here the in-memory fakes) and stays tenant-scoped."""
    client, who, db, line, seen = env
    s = FakeSession(TENANT_A, USER_A)
    kpis = FakeKpis(db)
    monkeypatch.setattr(store, "kpis", kpis, raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    monkeypatch.setattr(store, "proposals", FakeProposals(db), raising=False)
    csv = ("Machine,Line,Start,End,Reason code,Reason\n"
           "Cap press,Filler line 1,2026-12-02 01:35,2026-12-02 02:10,CAPJAM,Cap jam\n").encode()
    imp = kpis.import_file(s, csv, "stops.csv", kind="downtime")
    assert imp.matched_rows == 1, imp

    def loader():
        def load(principal, line_id):
            from api.db import tenant_db
            with tenant_db(principal) as sess:
                return line_assistant.load_line_context(sess, line_id, principal, now=NOW)
        return load

    client.app.dependency_overrides[line_assistant.get_line_context_loader] = loader
    client.app.dependency_overrides[line_assistant.get_line_assistant_llm] = lambda: None
    a = client.post(f"/lines/{line.id}/ask", json={"question": "What is the biggest loss this week?"}).json()
    assert a["evidence"][0]["text"] == "Cap press · CAPJAM · Cap jam: 35 min in 1 stops (100% of unplanned downtime)"
    sug = client.get(f"/lines/{line.id}/ask/suggestions").json()
    assert {m["section"] for m in sug["missing"]} >= {"kpis", "process", "work_orders", "proposals"}
    who.current = principal(tenant=TENANT_B, scopes=SCOPES)
    assert client.post(f"/lines/{line.id}/ask", json={"question": "Top loss?"}).status_code == 404
    assert client.get(f"/lines/{UUID(int=5)}/ask/suggestions").status_code == 404
