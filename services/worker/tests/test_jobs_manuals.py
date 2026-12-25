"""extract_manual_parts: PDF -> rule rows + AI rows as review-queue proposals. FakeLLM, in-memory store."""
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
from manual_pdfs import build_pdf, servo_press_manual  # noqa: E402

from ai.core.config import ProviderConfigError
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from conftest import TENANT
from jobqueue.status import JobStatus, _now, get_store, uuid7
from worker import deps, jobs_manuals

USER = "00000000-0000-0000-0000-00000000aaaa"
MACHINE = "0190a0b0-0000-7000-8000-000000000001"
BELT = "Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours."


class FakeStore:
    def __init__(self):
        self.proposals: list[dict] = []
        self.docs: dict[str, SimpleNamespace] = {}
        self.usage: list[dict] = []
        self.machines = {MACHINE}

    def install(self, mp):
        fake = self

        @contextmanager
        def tenant_session(engine, tenant_id, user_id):
            yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

        @contextmanager
        def service_session(engine):
            yield SimpleNamespace(role="service")

        class Machines:
            def get(self, s, mid):
                if str(mid) not in fake.machines:
                    raise store.StoreNotFound("machine not found")
                return SimpleNamespace(id=mid)

        class Documents:
            def create(self, s, kind, filename, sha256, size, ref):
                assert kind == "manual" and len(sha256) == 64
                return fake.docs.setdefault(sha256, SimpleNamespace(id=uuid4(), filename=filename, storage_ref=ref))

        class Extractions:
            def propose(self, s, **kw):
                fake.proposals.append(kw)
                return SimpleNamespace(id=uuid4())

        class ManualParts:
            def existing_keys(self, s, machine_id, document_id):
                return {(p["payload"]["catalog_number"], p["payload"]["series"], p["payload"]["page"])
                        for p in fake.proposals if p["source_document_id"] == document_id}

        class CallLog:
            def record(self, s, **kw):
                assert s.role == "service"
                fake.usage.append(kw)

        mp.setattr(jobs_manuals, "_store_engine", lambda: object())
        mp.setattr(store, "tenant_session", tenant_session)
        mp.setattr(store, "service_session", service_session)
        mp.setattr(store, "machines", Machines())
        mp.setattr(store, "documents", Documents())
        mp.setattr(store, "extractions", Extractions())
        mp.setattr(store, "manual_parts", ManualParts(), raising=False)
        scans = SimpleNamespace(register=lambda s, m, d, **kw: (SimpleNamespace(
            text_pages=kw["text_pages"], scan_pages=tuple(kw["scan_pages"]), scan_state="none"), False))
        mp.setattr(store, "manual_scans", scans, raising=False)
        mp.setitem(sys.modules, "store.manual_scans", scans)
        mp.setitem(sys.modules, "store.manual_parts", store.manual_parts)
        mp.setattr(store, "llm_call_log", CallLog())
        return self


@pytest.fixture
def db(monkeypatch):
    return FakeStore().install(monkeypatch)


def ai_reply(*parts):
    return LLMResponse(text=json.dumps({"parts": list(parts)}), model="fake-model-1", usage=Usage(1200, 150))


BELT_PART = {"page": 4, "line": 2, "quote": BELT, "part_number": "BLT-5521-A", "description": "Drive belt",
             "quantity": 1, "manufacturer": None, "confidence": 0.8}


def run(put_doc, pdf: bytes, llm_factory=None, machine=MACHINE):
    deps.configure(documents=deps.documents(), llm_factory=llm_factory)
    ref = put_doc(f"{uuid4().hex}.pdf", pdf)
    jid = uuid7()
    get_store().put(JobStatus(job_id=jid, state="queued", request_id="req-m", created_at=_now(),
                              updated_at=_now(), kind=jobs_manuals.KIND, tenant_id=TENANT))
    jobs_manuals.extract_manual_parts.apply_async(kwargs=dict(
        document_ref=ref, filename="sp200-manual.pdf", machine_id=machine, user_id=USER,
        request_id="req-m", tenant_id=TENANT, job_id=jid))
    return get_store().get(jid)


def test_rule_rows_and_ai_rows_are_queued_with_page_and_quote(db, put_doc):
    st = run(put_doc, servo_press_manual(), lambda: FakeLLM([ai_reply(BELT_PART)]))
    assert st.state == "succeeded", st.error
    r = st.result
    assert (r["rule_rows"], r["ai_rows"], r["ai_status"], r["tables"], r["pages_read"]) == (6, 1, "used", 2, 4)
    assert r["model"] == "fake-model-1" and r["ai_calls"] == 1
    assert len(db.proposals) == 7
    for p in db.proposals:
        assert p["source_kind"] == "manual_pdf" and p["target_table"] == "machine_spare_part"
        assert p["payload"]["machine_id"] == MACHINE and str(p["source_document_id"]) == r["document_id"]
        (ev,) = p["evidence"]
        assert ev.kind == "text_span" and ev.locator["page"] == p["payload"]["page"]
        assert p["payload"]["part_number"].split()[0] in ev.excerpt
    rule = db.proposals[0]
    assert rule["model"] is None and rule["confidence"] == jobs_manuals.RULE_CONFIDENCE
    assert rule["payload"]["manufacturer"] == "Rockwell Automation" and rule["payload"]["origin"] == "rule"
    ai = db.proposals[-1]
    assert ai["payload"]["origin"] == "ai" and ai["model"] == "fake-model-1" and ai["confidence"] == 0.8
    assert ai["evidence"][0].excerpt == BELT
    assert db.usage[0]["feature"] == "manual_parts" and db.usage[0]["input_tokens"] == 1200


def test_same_manual_twice_queues_nothing_new(db, put_doc):
    pdf = servo_press_manual()
    run(put_doc, pdf, lambda: FakeLLM([ai_reply(BELT_PART)]))
    st = run(put_doc, pdf, lambda: FakeLLM([ai_reply(BELT_PART)]))
    assert st.result["rule_rows"] == 0 and st.result["ai_rows"] == 0 and st.result["duplicates"] == 6
    assert len(db.proposals) == 7


def test_no_ai_provider_still_queues_rule_rows(db, put_doc):
    def no_provider():
        raise ProviderConfigError("no provider")
    st = run(put_doc, servo_press_manual(), no_provider)
    assert st.state == "succeeded"
    assert (st.result["rule_rows"], st.result["ai_rows"], st.result["ai_status"]) == (6, 0, "not_configured")


def test_provider_outage_degrades_to_rules_only(db, put_doc):
    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider timeout")
    st = run(put_doc, servo_press_manual(), lambda: Down())
    assert st.state == "succeeded" and st.result["ai_status"] == "failed" and st.result["rule_rows"] == 6


def test_clean_table_needs_no_ai_call(db, put_doc):
    pdf = build_pdf([["Spare parts", ["Item", "Part No.", "Description", "Qty", "Mfr"],
                      ["1", "1756-IB16", "Input module", "2", "Rockwell"]]])
    st = run(put_doc, pdf, lambda: FakeLLM([]))
    assert st.result["ai_status"] == "not_needed" and st.result["ai_calls"] == 0 and db.usage == []


@pytest.mark.parametrize("data,code", [(b"%PDF-1.7\n\x00broken" * 20, "PARSER_PDF_INVALID"),
                                       (b"not a pdf", "PARSER_PDF_INVALID")])
def test_unreadable_pdf_fails_permanently_with_a_code(db, put_doc, data, code):
    st = run(put_doc, data, lambda: FakeLLM([]))
    assert st.state == "failed" and st.error.code == code and db.proposals == []


def test_deleted_machine_fails_permanently(db, put_doc):
    st = run(put_doc, servo_press_manual(), lambda: FakeLLM([]), machine=str(UUID(int=7)))
    assert st.state == "failed" and st.error.code == "STORE_NOT_FOUND"
