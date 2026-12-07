"""refresh_lifecycle_into_review: research -> extraction proposal (never a catalog write)."""
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.lifecycle_research import FetchedPage

from conftest import TENANT
from jobqueue.status import JobStatus, _now, get_store, uuid7
from worker import deps, jobs_lifecycle

USER = "00000000-0000-0000-0000-00000000aaaa"
URL = "https://vendor.example/1756-L73"
QUOTE = "The 1756-L73 controller is discontinued as of 2023-01-01."


class Pages:
    def __init__(self, text=f"Intro. {QUOTE} Successor is 1756-L83E."):
        self.text = text

    def fetch(self, url):
        return FetchedPage(url, 200, self.text, datetime.now(timezone.utc))


def reply(usage=None, model="fake-model-1", **over):
    data = {"status": "discontinued", "status_date": "2023-01-01", "successor_catalog_numbers": ["1756-L83E"],
            "source_url": URL, "supporting_quote": QUOTE, "confidence": 0.9}
    data.update(over)
    return LLMResponse(text=json.dumps(data), model=model, usage=usage or Usage())


@pytest.fixture
def proposals(monkeypatch):
    calls = []

    @contextmanager
    def fake_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    class Extractions:
        def propose(self, s, **kw):
            calls.append(dict(session=s, **kw))
            return SimpleNamespace(id=uuid4())

    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", fake_session)
    monkeypatch.setattr(store, "extractions", Extractions())
    return calls


@pytest.fixture
def call_log(monkeypatch, proposals):
    rows = []

    @contextmanager
    def fake_service(engine):
        yield SimpleNamespace(role="service")

    class CallLog:
        def record(self, s, **kw):
            assert s.role == "service"
            rows.append(kw)
            return uuid4()

    monkeypatch.setattr(store, "service_session", fake_service)
    monkeypatch.setattr(store, "llm_call_log", CallLog())
    return rows


def run(llm_reply, fetcher=None, urls=(URL,)):
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([llm_reply]),
                   fetcher=fetcher or Pages())
    jid = uuid7()
    get_store().put(JobStatus(job_id=jid, state="queued", request_id="req-1", created_at=_now(),
                              updated_at=_now(), kind="refresh_lifecycle_into_review", tenant_id=TENANT))
    jobs_lifecycle.refresh_lifecycle_into_review.apply(kwargs=dict(
        catalog_number="1756-L73", manufacturer="Rockwell Automation", candidate_urls=list(urls),
        user_id=USER, request_id="req-1", tenant_id=TENANT, job_id=jid))
    return get_store().get(jid)


def test_verified_proposal_goes_to_review_queue(proposals):
    s = run(reply())
    assert s.state == "succeeded", s.error
    assert s.result["verified"] is True and s.result["extraction_id"]
    (call,) = proposals
    assert call["session"].tenant_id == TENANT and call["session"].user_id == USER
    assert call["source_kind"] == "web_page" and call["target_table"] == "lifecycle_record"
    assert call["model"] == "fake-model-1" and call["confidence"] == 0.9
    p = call["payload"]
    assert p["lifecycle_status"] == "discontinued" and p["verified"] is True
    assert p["source_url"] == URL and p["successor_catalog_numbers"] == ["1756-L83E"]
    kinds = [(e.kind, e.locator, e.excerpt) for e in call["evidence"]]
    assert kinds == [("text_span", {"url": URL}, QUOTE), ("url", {"url": URL}, None)]


def test_unverified_proposal_is_queued_but_marked(proposals):
    s = run(reply(supporting_quote="The 1756-L73 is discontinued forever."))  # not verbatim
    assert s.state == "succeeded"
    assert s.result["verified"] is False and s.result["proposal_status"] == "rejected"
    (call,) = proposals
    assert call["payload"]["verified"] is False and call["confidence"] <= 0.3
    assert any("verbatim" in r for r in call["payload"]["reasons"])


def test_nothing_to_review_writes_nothing(proposals):
    s = run(LLMResponse(text=json.dumps({"status": None})))
    assert s.state == "succeeded" and s.result["extraction_id"] is None
    assert proposals == []


def test_no_urls_writes_nothing(proposals):
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([]), fetcher=Pages())
    s = run(reply(), urls=())
    assert s.result["proposal_status"] == "insufficient_sources" and proposals == []


def test_missing_database_fails_permanently(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    jobs_lifecycle._store_engine.cache_clear()
    s = run(reply())
    assert s.state == "failed" and s.error.code == "WORKER_NO_DATABASE"


TENANT_UUID = "00000000-0000-0000-0000-0000000000b1"


def run_as(tenant, llm_reply):
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([llm_reply]), fetcher=Pages())
    jid = uuid7()
    get_store().put(JobStatus(job_id=jid, state="queued", request_id="req-2", created_at=_now(),
                              updated_at=_now(), kind="refresh_lifecycle_into_review", tenant_id=tenant))
    jobs_lifecycle.refresh_lifecycle_into_review.apply(kwargs=dict(
        catalog_number="1756-L73", manufacturer="Rockwell Automation", candidate_urls=[URL],
        user_id=USER, request_id="req-2", tenant_id=tenant, job_id=jid))
    return get_store().get(jid)


def test_llm_usage_and_cost_logged(call_log, proposals):
    s = run_as(TENANT_UUID, reply(usage=Usage(1000, 200), model="claude-sonnet-5-5"))
    assert s.state == "succeeded", s.error
    (row,) = call_log
    assert row["feature"] == "lifecycle_research" and row["model"] == "claude-sonnet-5-5"
    assert str(row["tenant_id"]) == TENANT_UUID
    assert row["input_tokens"] == 1000 and row["output_tokens"] == 200 and row["latency_ms"] >= 0
    expected = (1000 * 3.00 + 200 * 15.00) / 1_000_000
    assert row["cost_usd"] == pytest.approx(expected)
    assert s.result["llm_calls"] == 1 and s.result["cost_usd"] == pytest.approx(expected)
    assert s.result["input_tokens"] == 1000 and s.result["output_tokens"] == 200


def test_unpriced_model_logs_zero_cost_and_reports_unknown(call_log, proposals):
    s = run_as(TENANT_UUID, reply(usage=Usage(10, 5), model="mystery-model"))
    (row,) = call_log
    assert row["cost_usd"] == 0.0
    assert s.result["cost_usd"] is None


def test_call_logged_even_when_nothing_to_review(call_log, proposals):
    s = run_as(TENANT_UUID, LLMResponse(text=json.dumps({"status": None}), model="m", usage=Usage(5, 1)))
    assert s.result["extraction_id"] is None and len(call_log) == 1 and proposals == []


def test_no_llm_call_no_log(call_log, proposals):
    deps.configure(documents=deps.documents(), llm_factory=lambda: FakeLLM([]), fetcher=Pages())
    s = run(reply(), urls=())
    assert s.state == "succeeded" and call_log == [] and s.result["llm_calls"] == 0


def test_call_log_failure_does_not_fail_the_job(monkeypatch, proposals, logs):
    @contextmanager
    def broken(engine):
        raise RuntimeError("db down")
        yield

    monkeypatch.setattr(store, "service_session", broken)
    s = run_as(TENANT_UUID, reply(usage=Usage(1, 1)))
    assert s.state == "succeeded" and s.result["extraction_id"]
    assert any(line.get("event") == "llm_call_log_failed" for line in logs)
