"""refresh_lifecycle_into_review: research -> extraction proposal (never a catalog write)."""
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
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


def reply(**over):
    data = {"status": "discontinued", "status_date": "2023-01-01", "successor_catalog_numbers": ["1756-L83E"],
            "source_url": URL, "supporting_quote": QUOTE, "confidence": 0.9}
    data.update(over)
    return LLMResponse(text=json.dumps(data), model="fake-model-1")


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
