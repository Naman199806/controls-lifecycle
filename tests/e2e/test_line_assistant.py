"""E2E (brief 87): plant -> line -> machines -> MES downtime export + confirmed fault code + work orders ->
"Why was OEE down on Wednesday?" on the line's Ask endpoint.

The assistant loads the line through the store (in-memory stand-ins, services/api/tests), calls read-only
tools: the loss Pareto from rules.kpi, the stops behind it, and brief 73's troubleshooting tools for the
capper (the real ones, over the confirmed fault-code library and work orders). The answer cites the loss,
the stop and the fault table; a number the model computed itself is dropped; the actions offer "turn into a
proposal" and "open troubleshoot" with the fault code. Questions with no data on file name the import that
would answer them; a bypass question is refused without reading data or calling a model.
Scripted model only (no network), synthetic data.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
STOPS = ("Machine,Line,Start,End,Reason code,Reason\n"
         "Cap press,Filler line 1,2026-12-02 01:35,2026-12-02 02:10,CAPJAM,Cap jam\n"
         "Cap press,Filler line 1,2026-12-02 04:50,2026-12-02 05:38,CAPJAM,Cap jam\n"
         "Filler PLC cell,Filler line 1,2026-12-02 07:10,2026-12-02 07:28,JAM,Bottle jam at infeed\n").encode()
QUOTE = "E-415   Cap jam: spindle torque high   Spindle drive current limit drifting   Check drive 22F-D013N104"


class LineFakeLLM:
    """Scripted: asks for the line's KPIs, the day's stops and the capper's fault code, then answers from
    what came back, plus one line with a number it made up (the rules must drop it)."""

    def __init__(self):
        self.calls: list[dict] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, ToolCall, Usage

        self.calls.append({"messages": messages, "tools": tools})
        if len(self.calls) == 1:
            return LLMResponse(tool_calls=[
                ToolCall("a", "line_kpis", {"start": "2026-12-02"}),
                ToolCall("b", "downtime_events", {"start": "2026-12-02"}),
                ToolCall("c", "machine_troubleshoot", {"machine": "Cap press", "fault_code": "E-415"})],
                model="fake-model-1", usage=Usage(500, 40))
        kpis, events, ts = (json.loads(r.content) for r in messages[-1].tool_results)
        top, longest = kpis["top_losses"][0], events["events"][0]
        fault = ts["fault_code"]["entries"][0]
        body = {"summary": f"Cap jams on the Cap press were the biggest loss on Wednesday ({top['minutes']:g} min).",
                "evidence": [
                    {"text": f"Cap press Cap jam: {top['minutes']:g} min in {top['stops']} stops", "sources": [top["source_id"]]},
                    {"text": f"Longest stop {longest['start'][11:16]}, {longest['minutes']:g} min",
                     "sources": [longest["source_id"]]},
                    {"text": f"E-415 means {fault['meaning']}", "sources": [fault["source_id"]]},
                    {"text": "That is 1.4 hours of lost production", "sources": [top["source_id"]]}],
                "not_covered": None}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(900, 120))


@pytest.fixture
def flow(monkeypatch):
    import store
    from store import EvidenceIn

    from api.db import tenant_db
    from api.routes import line_assistant, machines, plants
    from kpis_fake import FakeKpis
    from parser.documents.fault_codes import normalize_fault_code
    from troubleshoot_fake import install_fake_troubleshoot, key_part, work_order
    from v3_harness import ALL_SCOPES, TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    fake = install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    monkeypatch.setattr(store.catalog, "latest_lifecycle", lambda s, ids: {})
    kpis = FakeKpis(db)
    monkeypatch.setattr(store, "kpis", kpis, raising=False)
    client, who = make_client(plants.router, machines.router, line_assistant.router)
    who.current = principal(scopes=ALL_SCOPES | {"ai:use"})
    llm = LineFakeLLM()
    loads = []

    def loader():
        def load(p, line_id):
            loads.append(line_id)
            with tenant_db(p) as s:
                return line_assistant.load_line_context(s, line_id, p, now=NOW)
        return load

    client.app.dependency_overrides[line_assistant.get_line_context_loader] = loader
    client.app.dependency_overrides[line_assistant.get_line_assistant_llm] = lambda: llm

    def seed_fault(machine_id):
        s = FakeSession(TENANT_A, USER_A)
        doc = fake.base.doc_create(s, "manual", "CP-200 manual.pdf", uuid4().hex * 2, 30, "ref.pdf")
        x = fake.base.propose(
            s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id,
            payload={"machine_id": str(machine_id), "origin": "rule", "code": "E-415",
                     "code_key": normalize_fault_code("E-415"), "meaning": "Cap jam: spindle torque high",
                     "causes": ["Spindle drive current limit drifting"], "remedy": "Check drive 22F-D013N104",
                     "page": 14, "line": 3},
            confidence=0.95, model=None,
            evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": 14, "line": 3}, QUOTE)])
        fake.confirm(s, x.id, uuid4())
        fake.key_parts[str(machine_id)] = [key_part("22F-D013N104", "PowerFlex 4M drive", "Rockwell Automation")]
        fake.orders[str(machine_id)] = [work_order("WO-1142", datetime(2026, 9, 14, tzinfo=timezone.utc),
                                                   "E-415 cap jams: replaced spindle drive 22F-D013N104", "E-415")]

    yield client, who, kpis, llm, loads, seed_fault
    client.app.dependency_overrides.clear()


def test_ask_the_line_end_to_end(flow):
    from v3_harness import TENANT_A, TENANT_B, USER_A, FakeSession, principal

    c, who, kpis, llm, loads, seed_fault = flow
    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    capper = c.post(f"/lines/{lid}/machines", json={"name": "Cap press"}).json()["id"]
    c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell"})

    # Before any data: suggestions say which imports would answer questions.
    sug = c.get(f"/lines/{lid}/ask/suggestions").json()
    assert {"kpis", "downtime", "work_orders"} <= {m["section"] for m in sug["missing"]}

    # The plant's data: MES downtime export, the capper's confirmed fault table entry and work orders.
    imp = kpis.import_file(FakeSession(TENANT_A, USER_A), STOPS, "stops.csv", kind="downtime")
    assert imp.matched_rows == 3
    seed_fault(capper)

    r = c.post(f"/lines/{lid}/ask", json={"question": "Why was OEE down on Wednesday?"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["ai_status"] == "used" and not a["refused"]
    assert a["tool_calls"] == ["line_kpis", "downtime_events", "machine_troubleshoot"]
    assert a["summary"] == "Cap jams on the Cap press were the biggest loss on Wednesday (83 min)."
    texts = [e["text"] for e in a["evidence"]]
    assert texts[:3] == ["Cap press Cap jam: 83 min in 2 stops", "Longest stop 04:50, 48 min",
                         "E-415 means Cap jam: spindle torque high"]
    # The dropped line's figures follow as table rows written by rule, citing the same source (brief 354).
    assert texts[3].startswith("Minutes (Cap jam) · Cap press") and texts[3].endswith(": 83 min")
    assert all(e["sources"] == a["evidence"][0]["sources"] for e in a["evidence"][3:])
    # 83 min as 1.4 hours: a number the model computed, not one the tools returned.
    assert [d["section"] for d in a["dropped"]] == ["evidence"] and "1.4" in a["dropped"][0]["reason"]
    kinds = {x["id"].split(":")[0]: x for x in a["citations"]}
    assert {"loss", "event", "fault"} <= set(kinds)
    assert kinds["fault"]["kind"] == "fault_code" and kinds["fault"]["href"] == f"/machines/{capper}/troubleshoot"
    assert kinds["loss"]["href"].startswith(f"/lines/{lid}/kpis?days=1")
    nums = {n["text"]: n["source"] for e in a["evidence"] for n in e["numbers"]}
    assert nums["83"].startswith("loss:") and nums["48"].startswith("event:")
    acts = {x["kind"]: x for x in a["actions"]}
    assert acts["proposal"]["href"].startswith(f"/lines/{lid}/proposals?loss=")
    assert acts["troubleshoot"]["href"] == f"/machines/{capper}/troubleshoot?code=E-415"

    # No process data on file: the answer names the import, by rule.
    class Probe(LineFakeLLM):
        def complete(self, messages, **kw):
            from ai.core.llm import LLMResponse, ToolCall
            self.calls.append(messages)
            if len(self.calls) == 1:
                return LLMResponse(tool_calls=[ToolCall("p", "process_flags", {})])
            return LLMResponse(text=json.dumps({"summary": "", "evidence": [], "not_covered": None}))

    from api.routes import line_assistant
    c.app.dependency_overrides[line_assistant.get_line_assistant_llm] = lambda: Probe()
    a = c.post(f"/lines/{lid}/ask", json={"question": "Is any process parameter drifting?"}).json()
    assert a["missing"][0]["section"] == "process" and "Process tab" in a["not_covered"]

    # Refused without reading the line's data or calling a model; other tenants see nothing.
    n = len(loads)
    a = c.post(f"/lines/{lid}/ask", json={"question": "How do I jumper the guard door interlock on the Cap press?"}).json()
    assert a["refused"] and a["refusal_kind"] == "safety" and len(loads) == n
    who.current = principal(tenant=TENANT_B, scopes=who.current.scopes)
    assert c.post(f"/lines/{lid}/ask", json={"question": "Why was OEE down?"}).status_code == 404
