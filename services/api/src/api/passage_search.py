"""Search by meaning for one question (brief 355): embed it and ask the store for the nearest passages.

Only with a configured provider and the company's AI setting on; otherwise the context searches by words alone.
The lookup opens its own session as the same person, so row-level security holds when the model asks later.
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from typing import Any, Sequence
from uuid import UUID

log = logging.getLogger("api.passage_search")

FEATURE = "manual_search"


def with_meaning(ctx: Any, s: Any, document_ids: Sequence[UUID]) -> Any:
    """``ctx`` with ``meaning`` set when it can be used."""
    from ai.core.embed import get_embedder

    try:
        embedder = get_embedder()
    except Exception as exc:  # noqa: BLE001 - a provider that cannot be built leaves the word search
        log.warning("embedder_unavailable", extra={"error_class": type(exc).__name__})
        return ctx
    if embedder is None or not document_ids:
        return ctx
    tenant_id, user_id, ids = s.tenant_id, s.user_id, list(document_ids)
    asked: dict[str, dict] = {}

    def near(query: str) -> dict[tuple[str, int, int], float]:
        import store
        from store import manual_passages

        from . import db

        if query in asked:
            return asked[query]
        with store.tenant_session(db.get_engine(), tenant_id, user_id) as session:
            budget = store.ai_usage.budget_status(session)
        if budget.cap_usd is not None and budget.spent_usd >= budget.cap_usd:
            return {}
        started = time.monotonic()
        got = embedder.embed([query])
        with store.tenant_session(db.get_engine(), tenant_id, user_id) as session:
            found = manual_passages.near(session, ids, embedder.model, got.vectors[0],
                                         min_similarity=embedder.min_similarity)
        try:
            with store.service_session(db.get_engine()) as svc:
                store.llm_call_log.record(svc, tenant_id=tenant_id, feature=FEATURE, model=embedder.model,
                                          input_tokens=got.input_tokens, output_tokens=0,
                                          latency_ms=int((time.monotonic() - started) * 1000), cost_usd=0.0)
        except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
            log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})
        asked[query] = {(str(p.document_id), p.page, p.line): p.similarity for p in found}
        return asked[query]

    return replace(ctx, meaning=near, min_similarity=embedder.min_similarity)


__all__ = ["FEATURE", "with_meaning"]
