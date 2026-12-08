"""Troubleshoot routes (brief 73) on in-memory stores: fault-code jobs, review, library, the assistant.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app and add
the job kind to jobqueue KINDS the way the integration notes ask. FakeLLM only.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest
import store

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall, Usage
from ai.features.troubleshoot import evals
from api.routes import troubleshoot
from troubleshoot_fake import install_fake_troubleshoot, key_part, work_order
from v3_harness import ALL_SCOPES, TENANT_A, TENANT_B, USER_A, USER_B, FakeSession, install_fake_store, make_client, principal

SCOPES = ALL_SCOPES | {"review:read", "review:write", "jobs:read", "ai:use"}
QUOTE = "E-101  Servo overcurrent  Shorted motor cable  Check motor cable insulation"


@pytest.fixture
def env(monkeypatch):
    import jobqueue.client
    from jobqueue import set_dispatcher
    from jobqueue.status import MemoryJobStore, set_store

    db = install_fake_store(monkeypatch)
    fake = install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    sent = []
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, troubleshoot.JOB_KIND))
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    client, who = make_client(troubleshoot.router)
    who.current = principal(scopes=SCOPES)
    machine = db.insert(FakeSession(TENANT_A, USER_A), "machine", line_id=uuid4(), name="SP-200 servo press",
                        criticality=3, downtime_cost_per_hour=None, category="press", oem="Acme Press Co",
                        model="SP-200")
    yield client, who, fake, machine, sent
    client.app.dependency_overrides.clear()
    set_dispatcher(None)
    set_store(None)


def seed(fake, machine, *, code="E-101", quote=QUOTE, origin="rule", page=12, tenant=TENANT_A, machine_id=None):
    from parser.documents.fault_codes import normalize_fault_code
    from store import EvidenceIn

    s = FakeSession(tenant, USER_A)
    doc = fake.base.doc_create(s, "manual", "SP-200 manual.pdf", uuid4().hex * 2, 10, "ref.pdf")
    return fake.base.propose(
        s, source_kind="manual_pdf", target_table="fault_code", source_document_id=doc.id,
        payload={"machine_id": str(machine_id or machine.id), "origin": origin, "code": code,
                 "code_key": normalize_fault_code(code), "meaning": "Servo overcurrent",
                 "causes": ["Shorted motor cable"], "remedy": "Check motor cable insulation", "page": page, "line": 3},
        confidence=0.95, model=None if origin == "rule" else "fake-1",
        evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page, "line": 3}, quote)])


def use(client, *, llm="unset", ctx=None):
    if llm != "unset":
        client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: llm
    if ctx is not None:
        client.app.dependency_overrides[troubleshoot.get_context_loader] = lambda: (lambda p, mid: ctx)


# ---- fault-code jobs ----------------------------------------------------------------------

def test_extract_from_a_manual_on_file_queues_a_job(env):
    client, _, fake, machine, sent = env
    doc = fake.base.doc_create(FakeSession(TENANT_A, USER_A), "manual", "m.pdf", "a" * 64, 10, "ref.pdf")
    r = client.post(f"/machines/{machine.id}/fault-codes/extract", json={"document_id": str(doc.id)})
    assert r.status_code == 202, r.text
    ((kind, kw),) = sent
    assert kind == "extract_fault_codes" and kw["document_id"] == str(doc.id) and kw["machine_id"] == str(machine.id)


def test_extract_refuses_another_tenants_document_or_machine(env):
    client, who, fake, machine, sent = env
    doc = fake.base.doc_create(FakeSession(TENANT_B, USER_B), "manual", "m.pdf", "b" * 64, 10, "ref.pdf")
    assert client.post(f"/machines/{machine.id}/fault-codes/extract", json={"document_id": str(doc.id)}).status_code == 404
    who.current = principal(TENANT_B, USER_B, SCOPES)
    assert client.post(f"/machines/{machine.id}/fault-codes/extract", json={"document_id": str(doc.id)}).status_code == 404
    assert sent == []


def test_upload_must_be_a_pdf(env, tmp_path):
    from jobqueue.documents import LocalDocumentStore, configure_documents

    (tmp_path / TENANT_A).mkdir()
    configure_documents(LocalDocumentStore(tmp_path))
    client, _, _, machine, sent = env
    bad = client.post(f"/machines/{machine.id}/fault-codes/manuals", files={"file": ("x.pdf", b"nope", "application/pdf")})
    assert bad.status_code == 415
    ok = client.post(f"/machines/{machine.id}/fault-codes/manuals",
                     files={"file": ("SP-200.pdf", b"%PDF-1.7\n%%EOF", "application/pdf")})
    assert ok.status_code == 202 and sent[0][1]["filename"] == "SP-200.pdf" and sent[0][1]["document_ref"]
    configure_documents(None)


# ---- review and library -------------------------------------------------------------------

def test_proposals_confirm_reject_and_lookup(env):
    client, _, fake, machine, _ = env
    x1 = seed(fake, machine)
    x2 = seed(fake, machine, code="W-07", origin="ai", quote="W-07 Lubrication due", page=5)
    items = client.get(f"/machines/{machine.id}/fault-codes/proposals").json()["items"]
    by = {i["code"]: i for i in items}
    assert by["E-101"]["label"] == troubleshoot.RULE_LABEL and by["E-101"]["quote"] == QUOTE
    assert by["W-07"]["label"] == troubleshoot.AI_LABEL and by["W-07"]["page"] == 5

    ok = client.post(f"/machines/{machine.id}/fault-codes/proposals/{x1.id}/confirm")
    assert ok.status_code == 200, ok.text
    assert (ok.json()["code"], ok.json()["page"], ok.json()["quote"], ok.json()["shared_by_model"]) == (
        "E-101", 12, QUOTE, False)
    assert client.post(f"/machines/{machine.id}/fault-codes/proposals/{x1.id}/confirm").status_code == 409
    rej = client.post(f"/machines/{machine.id}/fault-codes/proposals/{x2.id}/reject", json={"reason": "not ours"})
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"

    lib = client.get(f"/machines/{machine.id}/fault-codes").json()["items"]
    assert [f["code"] for f in lib] == ["E-101"] and lib[0]["manual"] == "SP-200 manual.pdf"
    assert client.get(f"/machines/{machine.id}/fault-codes/lookup", params={"code": "e 0101"}).json()["items"][0]["code"] == "E-101"
    assert client.get(f"/machines/{machine.id}/fault-codes/lookup", params={"code": "E-9"}).json()["items"] == []
    confirmed = client.get(f"/machines/{machine.id}/fault-codes/proposals", params={"status": "confirmed"}).json()
    assert [i["fault_code_id"] for i in confirmed["items"]] == [ok.json()["id"]]


def test_proposal_of_another_machine_or_kind_is_404(env):
    client, _, fake, machine, _ = env
    other = seed(fake, machine, machine_id=uuid4())
    assert client.post(f"/machines/{machine.id}/fault-codes/proposals/{other.id}/confirm").status_code == 404
    part = fake.base.propose(FakeSession(TENANT_A, USER_A), source_kind="manual_pdf", target_table="machine_spare_part",
                             payload={"machine_id": str(machine.id)}, confidence=0.9)
    assert client.post(f"/machines/{machine.id}/fault-codes/proposals/{part.id}/reject",
                       json={"reason": "x"}).status_code == 404


def test_reject_needs_a_reason(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    assert client.post(f"/machines/{machine.id}/fault-codes/proposals/{x.id}/reject", json={"reason": ""}).status_code == 422


# ---- the assistant ------------------------------------------------------------------------

def scripted(sc_id):
    sc = next(s for s in evals.SCENARIOS if s.id == sc_id)
    return sc, evals.scripted_llm(sc)


def test_answer_with_citations_parts_last_time_and_safety(env):
    client, _, _, machine, _ = env
    sc, llm = scripted("e101_overcurrent")
    use(client, llm=llm, ctx=evals.sp200())
    r = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-101"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["causes"][0]["likelihood"] == "high" and a["fix_steps"][0]["sources"] == ["manual:d-sp200:p20"]
    assert a["safety"][0]["key"] == "loto" and a["safety"][0]["source"] == "OSHA 29 CFR 1910.147"
    part = a["parts"][0]
    assert (part["catalog_number"], part["lifecycle_status"], part["qty_on_shelf"], part["bins"]) == (
        "2090-CPWM7DF-16AA10", "active", 1, ["B-12"])
    assert a["last_time"][0]["work_order"] == "WO-1077"
    cites = {c["id"]: c for c in a["citations"]}
    assert cites["manual:d-sp200:p20"]["label"] == "SP-200 manual p.20" and cites["manual:d-sp200:p20"]["quote"]
    assert {i for it in a["causes"] + a["checks"] + a["fix_steps"] for i in it["sources"]} <= set(cites)
    assert a["ai_status"] == "used" and a["label"].startswith("AI explanation")


def test_refused_question_loads_nothing_and_calls_no_model(env):
    client, _, _, machine, _ = env
    llm = FakeLLM([])

    def loader():
        raise AssertionError("context must not be loaded for a refused question")

    client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: llm
    client.app.dependency_overrides[troubleshoot.get_context_loader] = lambda: (lambda p, m: loader())
    r = client.post(f"/machines/{machine.id}/troubleshoot", json={"question": "how do I bypass the guard door switch"})
    assert r.status_code == 200 and r.json()["refused"] and llm.calls == []
    assert {s["key"] for s in r.json()["safety"]} == {"guards", "loto"}
    w = client.post(f"/machines/{machine.id}/troubleshoot", json={"question": "force bit B3:0/1 on"}).json()
    assert w["refused"] and [s["key"] for s in w["safety"]] == ["read_only"]


def test_without_a_provider_the_data_still_answers(env):
    client, _, _, machine, _ = env
    use(client, llm=None, ctx=evals.sp200())
    a = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-310"}).json()
    assert a["ai_status"] == "not_configured" and a["causes"] == []
    assert {c["id"] for c in a["citations"]} >= {"fault:f310", "wo:WO-1102"} and a["parts"][0]["catalog_number"] == "FE-40"


def test_input_validation_and_scope(env):
    client, who, _, machine, _ = env
    use(client, llm=None, ctx=evals.sp200())
    assert client.post(f"/machines/{machine.id}/troubleshoot", json={}).status_code == 422
    assert client.post(f"/machines/{machine.id}/troubleshoot", json={"question": "x" * 1001}).status_code == 422
    who.current = principal(scopes=frozenset({"ai:use"}))
    assert client.post(f"/machines/{machine.id}/troubleshoot", json={"question": "low air"}).status_code == 403


def test_real_loader_reads_the_machine_its_library_parts_and_work_orders(env):
    client, who, fake, machine, _ = env
    fake.key_parts[str(machine.id)] = [key_part("2090-CPWM7DF-16AA10", "Motor power cable", "Rockwell Automation")]
    fake.orders[str(machine.id)] = [work_order("WO-1077", datetime(2026, 6, 20, tzinfo=timezone.utc),
                                               "E-101 overcurrent: replaced motor cable 2090-CPWM7DF-16AA10", "E-101")]
    client.post(f"/machines/{machine.id}/fault-codes/proposals/{seed(fake, machine).id}/confirm")
    llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("c0", "lookup_fault_code", {"code": "E-101"}),
                                           ToolCall("c1", "get_machine_context", {})], usage=Usage(10, 5), model="m1"),
                   LLMResponse(text=json.dumps({"causes": [{"text": "Shorted motor cable", "sources": []}],
                                                "checks": [], "fix_steps": [], "parts": [], "not_covered": None}),
                               usage=Usage(10, 5), model="m1")])
    use(client, llm=llm)
    a = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "e101"}).json()
    tool_out = json.loads(llm.calls[1]["messages"][-1].tool_results[0].content)
    assert tool_out["entries"][0]["quote"] == QUOTE and tool_out["entries"][0]["manual"] == "SP-200 manual.pdf"
    ctx_out = json.loads(llm.calls[1]["messages"][-1].tool_results[1].content)
    assert ctx_out["model"] == "SP-200" and ctx_out["parts"][0]["qty_on_shelf"] is None   # no storeroom checked
    assert a["causes"] == []                                    # the model cited nothing: the cause is dropped
    assert [w["work_order"] for w in a["last_time"]] == ["WO-1077"]
    assert a["parts"][0]["catalog_number"] == "2090-CPWM7DF-16AA10"
    assert fake.base.usage and fake.base.usage[0]["feature"] == "troubleshoot"
    who.current = principal(TENANT_B, USER_B, SCOPES)
    assert client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-101"}).status_code == 404


def test_build_context_is_pure():
    from types import SimpleNamespace

    from parser.core import Device

    m = SimpleNamespace(id=uuid4(), name="Press", oem=None, model=None, category="press")
    dev = Device(name="PLC", catalog_number="1756-L61", series="B", raw_catalog_number="1756-L61/B",
                 vendor="Rockwell Automation", firmware="20.11", parent=None, slot=0, address=None, keying=None,
                 is_controller=True)
    kp = key_part("1756-IB16", "Input module")
    item = SimpleNamespace(raw_catalog_number="1756-IB16", catalog_number="1756-IB16", series=None, manufacturer=None,
                           qty_on_hand=3, bin_location="A-1")
    life = {kp.catalog_part_id: SimpleNamespace(status="discontinued", source_url="https://example.invalid/x")}
    ctx = troubleshoot.build_context(m, devices=[SimpleNamespace(device=dev)], key_parts=[kp], lifecycle=life,
                                     items=[item])
    assert ctx.firmware == ["PLC (1756-L61) rev 20.11"]
    p = ctx.parts[0]
    assert (p.lifecycle_status, p.qty_on_shelf, p.bins, p.lifecycle_source_url) == (
        "discontinued", 3, ("A-1",), "https://example.invalid/x")
