"""Lifecycle research into the review queue: the agent proposes, a person confirms later.

Nothing here writes the shared catalog. The proposal (verified or not) becomes an
``extraction`` row (source_kind ``web_page``, target_table ``lifecycle_record``) with its
evidence; the API's review routes confirm or reject it.
"""
from __future__ import annotations

import dataclasses
from typing import Optional

from worker import deps
from worker.app import app
from worker.jobs import _store_engine, run_job

TARGET_TABLE = "lifecycle_record"
SOURCE_KIND = "web_page"


class _ModelRecorder:
    """Pass-through LLM client that remembers which model answered (for extraction.model)."""

    def __init__(self, inner):
        self._inner = inner
        self.model: Optional[str] = None

    def complete(self, messages, **kw):
        resp = self._inner.complete(messages, **kw)
        self.model = getattr(resp, "model", None) or self.model
        return resp


def _evidence(proposal):
    from store import EvidenceIn

    if not proposal.source_url:
        return []
    out = []
    if proposal.supporting_quote:
        out.append(EvidenceIn("text_span", {"url": proposal.source_url}, proposal.supporting_quote))
    out.append(EvidenceIn("url", {"url": proposal.source_url}))
    return out


def reviewable(proposal) -> bool:
    """Verified proposals, and failed ones that still name a status (shown, never confirmable)."""
    return proposal.status == "proposed" or (proposal.status == "rejected"
                                             and proposal.lifecycle_status is not None)


@app.task(bind=True, name="worker.refresh_lifecycle_into_review", acks_late=True)
def refresh_lifecycle_into_review(self, catalog_number: str, manufacturer: str, candidate_urls: list[str],
                                  user_id: str, request_id: str, tenant_id: str,
                                  job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        import store
        from ai.features.lifecycle_research import research_lifecycle

        llm = _ModelRecorder(deps.llm())
        proposal = research_lifecycle(llm, deps.fetcher(), catalog_number, manufacturer, candidate_urls)
        result = {"extraction_id": None, "proposal_status": proposal.status,
                  "verified": proposal.verified, "reasons": list(proposal.reasons)}
        if not reviewable(proposal):
            return result
        with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
            x = store.extractions.propose(
                s, source_kind=SOURCE_KIND, target_table=TARGET_TABLE,
                payload=dataclasses.asdict(proposal), confidence=proposal.confidence,
                model=llm.model, evidence=_evidence(proposal))
        result["extraction_id"] = str(x.id)
        return result
    return run_job(self, "refresh_lifecycle_into_review", job_id, request_id, tenant_id, work)
