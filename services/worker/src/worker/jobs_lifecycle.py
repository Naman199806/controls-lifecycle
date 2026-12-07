"""Lifecycle research into the review queue: the agent proposes, a person confirms later.

Nothing here writes the shared catalog. The proposal (verified or not) becomes an
``extraction`` row (source_kind ``web_page``, target_table ``lifecycle_record``) with its
evidence; the API's review routes confirm or reject it.
"""
from __future__ import annotations

import dataclasses
import logging
import time
from typing import Optional

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job

TARGET_TABLE = "lifecycle_record"
SOURCE_KIND = "web_page"
FEATURE = "lifecycle_research"


class _ModelRecorder:
    """Pass-through LLM client that remembers the model, token usage and latency of its calls."""

    def __init__(self, inner):
        self._inner = inner
        self.model: Optional[str] = None
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.latency_ms = 0

    def complete(self, messages, **kw):
        started = time.monotonic()
        resp = self._inner.complete(messages, **kw)
        self.latency_ms += round((time.monotonic() - started) * 1000)
        self.calls += 1
        self.model = getattr(resp, "model", None) or self.model
        usage = getattr(resp, "usage", None)
        self.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
        self.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
        return resp

    def cost_usd(self) -> Optional[float]:
        """USD from the price table (``AI_PRICE_TABLE`` overrides), or None for an unpriced model."""
        from ai.core.llm import Usage
        from ai.evals.cost import estimate_cost

        if not self.calls:
            return 0.0
        return estimate_cost(Usage(self.input_tokens, self.output_tokens), self.model or "")


def _log_llm_usage(llm: _ModelRecorder, tenant_id: str, cost: Optional[float]) -> None:
    """One llm_call_log row (usage and cost only, never prompt text). A logging failure never
    fails the research job: the event is logged and the job goes on."""
    import store

    try:
        with store.service_session(_store_engine()) as s:
            store.llm_call_log.record(
                s, tenant_id=tenant_id, feature=FEATURE, model=llm.model or "unknown",
                input_tokens=llm.input_tokens, output_tokens=llm.output_tokens,
                latency_ms=llm.latency_ms, cost_usd=cost or 0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging is best effort
        logs.log_event("llm_call_log_failed", logging.WARNING, error_class=type(exc).__name__)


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
        cost = llm.cost_usd()
        if llm.calls:
            _log_llm_usage(llm, tenant_id, cost)
        result = {"extraction_id": None, "proposal_status": proposal.status,
                  "verified": proposal.verified, "reasons": list(proposal.reasons),
                  "llm_calls": llm.calls, "model": llm.model, "input_tokens": llm.input_tokens,
                  "output_tokens": llm.output_tokens, "cost_usd": cost}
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
