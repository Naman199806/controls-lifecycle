"""extract_fault_codes: manual PDF -> rule rows + AI rows as fault-code proposals. FakeLLM, in-memory store."""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import store

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "documents"))
from fault_pdfs import sp200_fault_manual  # noqa: E402

from ai.core.config import ProviderConfigError
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from conftest import TENANT
from jobqueue.status import JobStatus, _now, get_store, uuid7
from worker import deps, jobs_troubleshoot

USER = "00000000-0000-0000-0000-00000000aaaa"
MACHINE = "0190a0b0-0000-7000-8000-000000000001"
W07 = "W-07 Lubrication due: grease the ram guide every 500 hours."


class FakeStore:
    def __init__(self):
        self.proposals: list[dict] = []
        self.docs: dict[str, SimpleNamespace] = {}
        self.usage: list[dict] = []

    def install(self, mp):
        fake = self

        @contextmanager
        def session(*a):
            yield SimpleNamespace(role="service" if len(a) == 1 else "tenant")

        class Machines:
            def get(self, s, mid):
                if str(mid) != MACHINE:
                    raise store.StoreNotFound("machine not found")
                return SimpleNamespace(id=mid, oem="Acme Press Co", model="SP-200")

        class Documents:
            def create(self, s, kind, filename, sha256, size, ref):
                assert kind == "manual" and len(sha256) == 64
                return fake.docs.setdefault(sha256, SimpleNamespace(id=uuid4(), filename=filename, storage_ref=ref))

            def get(self, s, did):
                for d in fake.docs.values():
                    if d.id == did:
                        return d
                raise store.StoreNotFound("document not found")

        class Extractions:
            def propose(self, s, **kw):
                fake.proposals.append(kw)
                return SimpleNamespace(id=uuid4())

        fc = SimpleNamespace(existing_keys=lambda s, m, d: {
            (p["payload"]["code_key"], p["payload"]["page"]) for p in fake.proposals if p["source_document_id"] == d})
        mp.setattr(jobs_troubleshoot, "_store_engine", lambda: object())
        mp.setattr(store, "tenant_session", session)
        mp.setattr(store, "service_session", session)
        mp.setattr(store, "machines", Machines())
        mp.setattr(store, "documents", Documents())
        mp.setattr(store, "extractions", Extractions())
        mp.setattr(store, "fault_codes", fc, raising=False)
        scans = SimpleNamespace(register=lambda s, m, d, **kw: (SimpleNamespace(
            text_pages=kw["text_pages"], scan_pages=tuple(kw["scan_pages"]), scan_state="none"), False))
        mp.setattr(store, "manual_scans", scans, raising=False)
        mp.setitem(sys.modules, "store.manual_scans", scans)
        mp.setitem(sys.modules, "store.fault_codes", fc)
        mp.setattr(store, "llm_call_log", SimpleNamespace(record=lambda s, **kw: fake.usage.append(kw)))
        return self


@pytest.fixture
def db(monkeypatch):
    return FakeStore().install(monkeypatch)


def ai_reply(*faults):
    return LLMResponse(text=json.dumps({"faults": list(faults)}), model="fake-model-1", usage=Usage(800, 90))


W07_FAULT = {"page": 5, "line": 2, "quote": W07, "code": "W-07", "meaning": "Lubrication due", "causes": [],
             "remedy": "grease the ram guide every 500 hours", "confidence": 0.8}


def run(llm_factory=None, *, pdf: bytes | None = None, put_doc=None, document_id=None, machine=MACHINE):
    deps.configure(documents=deps.documents(), llm_factory=llm_factory)
    ref = put_doc(f"{uuid4().hex}.pdf", pdf) if pdf is not None else None
    jid = uuid7()
    get_store().put(JobStatus(job_id=jid, state="queued", request_id="req-f", created_at=_now(),
                              updated_at=_now(), kind=jobs_troubleshoot.KIND, tenant_id=TENANT))
    jobs_troubleshoot.extract_fault_codes.apply_async(kwargs=dict(
        machine_id=machine, user_id=USER, request_id="req-f", tenant_id=TENANT, job_id=jid,
        document_ref=ref, filename="SP-200 manual.pdf" if ref else None, document_id=document_id))
    return get_store().get(jid)


def test_rule_rows_and_ai_rows_are_queued_with_page_and_quote(db, put_doc):
    st = run(lambda: FakeLLM([ai_reply(W07_FAULT)]), pdf=sp200_fault_manual(), put_doc=put_doc)
    assert st.state == "succeeded", st.error
    r = st.result
    assert (r["rule_rows"], r["ai_rows"], r["ai_status"], r["tables"], r["candidates"]) == (5, 1, "used", 2, 2)
    for p in db.proposals:
        assert (p["source_kind"], p["target_table"]) == ("manual_pdf", "fault_code")
        assert p["payload"]["machine_id"] == MACHINE and str(p["source_document_id"]) == r["document_id"]
        (ev,) = p["evidence"]
        assert ev.kind == "text_span" and ev.locator["page"] == p["payload"]["page"]
        assert p["payload"]["code"] in ev.excerpt
    e101 = db.proposals[0]
    assert e101["payload"]["remedy"] == "Check motor cable insulation and connector X3."
    assert e101["evidence"][0].locator["line_end"] == e101["payload"]["line"] + 1
    assert e101["model"] is None and e101["confidence"] == jobs_troubleshoot.RULE_CONFIDENCE
    ai = db.proposals[-1]
    assert ai["payload"]["origin"] == "ai" and ai["model"] == "fake-model-1" and ai["evidence"][0].excerpt == W07
    assert db.usage[0]["feature"] == "fault_codes" and db.usage[0]["input_tokens"] == 800


def test_reads_a_manual_already_on_file(db, put_doc):
    run(lambda: FakeLLM([ai_reply()]), pdf=sp200_fault_manual(), put_doc=put_doc)
    (doc,) = db.docs.values()
    st = run(lambda: FakeLLM([ai_reply()]), document_id=str(doc.id))
    assert st.state == "succeeded" and st.result["duplicates"] == 5 and st.result["rule_rows"] == 0


def test_no_ai_provider_still_queues_rule_rows(db, put_doc):
    def no_provider():
        raise ProviderConfigError("no provider")
    st = run(no_provider, pdf=sp200_fault_manual(), put_doc=put_doc)
    assert (st.result["rule_rows"], st.result["ai_status"]) == (5, "not_configured")


def test_provider_outage_degrades_to_rules_only(db, put_doc):
    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider timeout")
    st = run(lambda: Down(), pdf=sp200_fault_manual(), put_doc=put_doc)
    assert st.state == "succeeded" and st.result["ai_status"] == "failed" and st.result["rule_rows"] == 5


@pytest.mark.parametrize("kw,code", [
    ({"pdf": b"not a pdf"}, "PARSER_PDF_INVALID"),
    ({"document_id": str(UUID(int=9))}, "STORE_NOT_FOUND"),
    ({}, "STORE_NOT_FOUND"),
    ({"pdf": b"%PDF-1.7", "machine": str(UUID(int=7))}, "STORE_NOT_FOUND"),
])
def test_bad_input_fails_permanently_with_a_code(db, put_doc, kw, code):
    st = run(lambda: FakeLLM([]), put_doc=put_doc, **kw)
    assert st.state == "failed" and st.error.code == code and db.proposals == []
