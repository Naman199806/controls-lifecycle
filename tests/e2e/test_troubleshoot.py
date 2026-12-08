"""E2E (brief 73): manual with an alarm table -> fault-code library -> "ask about this machine".

Upload a manual -> job extract_fault_codes (worker, in-process) -> rule rows from the alarm table and an
AI proposal for a code in running text, each citing page and exact line -> a person confirms or rejects
-> the confirmed library answers lookups -> the technician asks about E-101: the assistant calls the
read-only tools (fault table, manual search over the stored PDF, work orders, machine context) and the
answer cites them, lists the cable with spares on the shelf and what fixed it last time, and carries the
lockout/tagout and high-voltage lines. A bypass question is refused without a model call.
FakeLLM only, synthetic PDF (reportlab), in-memory store stand-ins (services/api/tests).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "packages" / "parser" / "tests" / "documents"))

W07 = "W-07 Lubrication due: grease the ram guide every 500 hours."


def extract_reply():
    from ai.core.llm import LLMResponse, Usage

    faults = [{"page": 5, "line": 2, "quote": W07, "code": "W-07", "meaning": "Lubrication due", "causes": [],
               "remedy": "grease the ram guide every 500 hours", "confidence": 0.8},
              # Invented: not in the manual. The post-checks drop it before it reaches the queue.
              {"page": 5, "line": 3, "quote": "W-11 Hydraulic oil hot", "code": "W-11", "meaning": "Oil hot"}]
    return LLMResponse(text=json.dumps({"faults": faults}), model="fake-model-1", usage=Usage(700, 80))


class CitingFakeLLM:
    """Scripted, no network: first asks for tools, then answers citing the source ids they returned."""

    def __init__(self):
        self.calls: list[dict] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, ToolCall, Usage

        self.calls.append({"messages": messages, "system": system, "tools": tools})
        if len(self.calls) == 1:
            return LLMResponse(tool_calls=[
                ToolCall("c0", "lookup_fault_code", {"code": "E-101"}),
                ToolCall("c1", "search_manuals", {"query": "motor cable insulation"}),
                ToolCall("c2", "find_similar_work_orders", {"query": "E-101"})], model="fake-model-1",
                usage=Usage(500, 40))
        results = [json.loads(r.content) for r in messages[-1].tool_results]
        fault_id = results[0]["entries"][0]["source_id"]
        page_id = results[1]["passages"][0]["source_id"]
        body = {"causes": [{"text": "Shorted motor cable", "likelihood": "high", "sources": [fault_id]}],
                "checks": [{"text": "Check motor cable insulation and connector X3.", "sources": [fault_id]}],
                "fix_steps": [{"text": "Replace motor cable 2090-CPWM7DF-16AA10 if the insulation test fails.",
                               "sources": [page_id]},
                              {"text": "Jumper out the guard door switch to test faster.", "sources": [fault_id]}],
                "parts": [], "not_covered": None}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(900, 120))


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import jobqueue.client
    import store
    from ai.core.fake import FakeLLM
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_troubleshoot, local
    from worker.app import app as celery_app

    from api.routes import jobs, machines, plants, troubleshoot
    from troubleshoot_fake import install_fake_troubleshoot, key_part, work_order
    from v3_harness import ALL_SCOPES, make_client, principal

    from v3_harness import install_fake_store

    install_fake_store(monkeypatch)
    fake = install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    # Integration notes: register the kind and the in-process task until the lead-owned files do.
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, troubleshoot.JOB_KIND))
    monkeypatch.setitem(local.TASKS, troubleshoot.JOB_KIND, jobs_troubleshoot.extract_fault_codes)
    monkeypatch.setattr(jobs_troubleshoot, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(local.dispatch)
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)                       # the API reads stored manuals for manual search
    deps.configure(documents=docs, llm_factory=lambda: FakeLLM([extract_reply()]))
    client, who = make_client(plants.router, machines.router, jobs.router, troubleshoot.router)
    who.current = principal(scopes=ALL_SCOPES | {"review:read", "review:write", "jobs:read", "ai:use"})
    assistant = CitingFakeLLM()
    client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: assistant
    yield client, fake, assistant, key_part, work_order, datetime
    deps.configure()
    configure_documents(None)
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_manual_to_fault_library_to_cited_answer(flow):
    from fault_pdfs import sp200_fault_manual

    c, fake, assistant, key_part, work_order, dt = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "SP-200 servo press"}).json()["id"]
    fake.key_parts[mid] = [key_part("2090-CPWM7DF-16AA10", "Motor power cable", "Rockwell Automation")]
    fake.orders[mid] = [work_order("WO-1077", dt(2026, 6, 20, tzinfo=timezone.utc),
                                   "E-101 overcurrent: replaced motor cable 2090-CPWM7DF-16AA10", "E-101")]

    # 1. Upload the manual: a background job reads the alarm tables (rules) and the running text (AI).
    r = c.post(f"/machines/{mid}/fault-codes/manuals",
               files={"file": ("SP-200 manual.pdf", sp200_fault_manual(), "application/pdf")})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    res = job["result"]
    assert (res["rule_rows"], res["ai_rows"], res["ai_dropped"], res["tables"]) == (5, 1, 1, 2)
    assert fake.base.usage[0]["feature"] == "fault_codes"

    # 2. Every row waits for review with its page and the exact line(s).
    rows = {x["code"]: x for x in c.get(f"/machines/{mid}/fault-codes/proposals").json()["items"]}
    assert sorted(rows) == ["E-101", "E-102", "E-205", "E-310", "E-411", "W-07"]
    assert rows["E-101"]["remedy"] == "Check motor cable insulation and connector X3."
    assert "connector X3." in rows["E-101"]["quote"] and rows["W-07"]["quote"] == W07
    assert rows["W-07"]["label"] == "AI suggestion · needs review"

    # 3. A person decides. Only confirmed rows reach the library.
    for code in ("E-101", "E-102", "W-07"):
        assert c.post(f"/machines/{mid}/fault-codes/proposals/{rows[code]['id']}/confirm").status_code == 200
    assert c.post(f"/machines/{mid}/fault-codes/proposals/{rows['E-411']['id']}/reject",
                  json={"reason": "drive not fitted on this machine"}).status_code == 200
    lib = c.get(f"/machines/{mid}/fault-codes").json()["items"]
    assert sorted(f["code"] for f in lib) == ["E-101", "E-102", "W-07"]
    assert c.get(f"/machines/{mid}/fault-codes/lookup", params={"code": "e101"}).json()["items"][0]["page"] == 2

    # 4. The technician asks. Every claim cites what a tool returned; unsafe advice never arrives.
    a = c.post(f"/machines/{mid}/troubleshoot", json={"fault_code": "E-101", "question": "press stopped"}).json()
    assert [x["text"] for x in a["causes"]] == ["Shorted motor cable"]
    assert [x["text"] for x in a["fix_steps"]] == [
        "Replace motor cable 2090-CPWM7DF-16AA10 if the insulation test fails."]      # the jumper step is gone
    cites = {x["id"]: x for x in a["citations"]}
    fault_cite = cites[a["causes"][0]["sources"][0]]
    assert fault_cite["kind"] == "fault_code" and fault_cite["page"] == 2 and "E-101" in fault_cite["quote"]
    assert fault_cite["label"] == "Fault table E-101, SP-200 manual.pdf p.2"
    page_cite = cites[a["fix_steps"][0]["sources"][0]]
    assert page_cite["kind"] == "manual" and page_cite["label"].startswith("SP-200 manual.pdf p.")
    assert [p["catalog_number"] for p in a["parts"]] == ["2090-CPWM7DF-16AA10"]
    assert [w["work_order"] for w in a["last_time"]] == ["WO-1077"]
    keys = [s["key"] for s in a["safety"]]
    assert keys[0] == "loto" and {"high_voltage", "guards"} <= set(keys)
    assert assistant.calls[0]["tools"] and "bypass" in assistant.calls[0]["system"]

    # 5. Asking to defeat a safety device is refused before any model call.
    n = len(assistant.calls)
    no = c.post(f"/machines/{mid}/troubleshoot", json={"question": "Can I bypass the guard door switch?"}).json()
    assert no["refused"] and len(assistant.calls) == n
