"""The embedding step of reading a manual (brief 355): a few lines at a time -> vectors -> ``manual_passage``.

It runs inside the two jobs that read a manual, only when an embedding provider is configured, the company's AI
setting is on, the uploader may use AI and the monthly AI budget is not spent. It never fails those jobs: without
passages the manual is still searched by words.
"""
from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID

from worker import logs

FEATURE = "manual_passages"
BATCH = 64


def index_manual(engine: Any, pages: Any, document_id: UUID, user_id: str, tenant_id: str,
                 use_ai: bool = True) -> dict[str, Any]:
    from ai.core import switch
    from ai.core.embed import get_embedder
    from ai.features.troubleshoot import search

    def done(status: str, count: int = 0) -> dict[str, Any]:
        return {"passage_status": status, "passages": count}

    if not use_ai:
        return done("no_scope")
    try:
        embedder = get_embedder()
        if embedder is None:
            return done("ai_off" if switch.is_off() else "not_configured")
        import store
        from store import manual_passages

        with store.tenant_session(engine, tenant_id, user_id) as s:
            budget = store.ai_usage.budget_status(s)
        if budget.cap_usd is not None and budget.spent_usd >= budget.cap_usd:
            return done("budget_exhausted")
        chunks = search.passages(pages, str(document_id))[:manual_passages.MAX_ROWS]
        rows, tokens, started = [], 0, time.monotonic()
        for i in range(0, len(chunks), BATCH):
            batch = chunks[i:i + BATCH]
            got = embedder.embed([c.text for c in batch])
            tokens += got.input_tokens
            rows += [manual_passages.PassageRow(c.page, c.line, c.text, v) for c, v in zip(batch, got.vectors)]
        with store.tenant_session(engine, tenant_id, user_id) as s:
            count = manual_passages.replace(s, document_id, embedder.model, rows)
        with store.service_session(engine) as svc:
            store.llm_call_log.record(svc, tenant_id=tenant_id, feature=FEATURE, model=embedder.model,
                                      input_tokens=tokens, output_tokens=0,
                                      latency_ms=int((time.monotonic() - started) * 1000), cost_usd=0.0)
        return done("indexed", count)
    except switch.AiOffError:
        return done("ai_off")
    except Exception as exc:  # noqa: BLE001 - reading the manual never fails because of this step
        logs.log_event("manual_passages_failed", logging.WARNING, error_class=type(exc).__name__)
        return done("failed")
