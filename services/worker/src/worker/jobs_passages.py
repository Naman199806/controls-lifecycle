"""What is kept from a manual for the search: its words (brief 356) and, with a provider, its embeddings (brief 355).

Words: ``store_words`` runs inside the two jobs that read a manual, AI on or off. Manuals read before brief 356, or
with older word rules, are done by ``worker.index_manual_words`` from beat; until then they are searched by reading
the file, as before.

Embeddings: a few lines at a time -> vectors -> ``manual_passage``. That step runs inside the two jobs that read a manual, only when an embedding provider is configured, the company's AI
setting is on, the uploader may use AI and the monthly AI budget is not spent. It never fails those jobs: without
passages the manual is still searched by words.
"""
from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID

from worker import deps, logs
from worker.app import app

FEATURE = "manual_passages"
BATCH = 64
BACKLOG_LIMIT = 50          # manuals looked at per run of the background job
BACKLOG_SECONDS = 60        # no new manual is started after this; the next run goes on


def store_words(engine: Any, pages: Any, document_id: UUID, user_id: str, tenant_id: str) -> None:
    """Work the words out once, while the file is open. Never fails the reading of a manual."""
    try:
        import store
        from ai.features.troubleshoot import WORDS_VERSION, encode_pages

        words = encode_pages(pages)
        with store.tenant_session(engine, tenant_id, user_id) as s:
            store.manual_words.save(s, document_id, WORDS_VERSION, words)
    except Exception as exc:  # noqa: BLE001 - the background job does it later
        logs.log_event("manual_words_failed", logging.WARNING, error_class=type(exc).__name__)


def backfill(engine: Any, documents: Any, limit: int = BACKLOG_LIMIT, seconds: float = BACKLOG_SECONDS) -> dict[str, int]:
    """The manuals that have no words yet, a bounded number per run."""
    import store
    from ai.features.troubleshoot import WORDS_VERSION, encode_pages
    from parser.documents import read_pdf

    with store.service_session(engine) as s:
        waiting = store.manual_words.backlog(s, WORDS_VERSION, limit)
    done = failed = 0
    started = time.monotonic()
    for w in waiting:
        if time.monotonic() - started >= seconds:
            break
        try:
            words = encode_pages(read_pdf(documents.get(w.storage_ref, str(w.tenant_id))).pages)
        except Exception as exc:  # noqa: BLE001 - one bad file never holds the others up
            logs.log_event("manual_words_unreadable", logging.WARNING, error_class=type(exc).__name__)
            words = None
        try:
            with store.service_session(engine) as s:
                store.manual_words.save(s, w.document_id, WORDS_VERSION, words)
        except store.StoreNotFound:      # deleted meanwhile
            continue
        failed += words is None
        done += words is not None
    return {"indexed": done, "failed": failed, "waiting": len(waiting) - done - failed}


@app.task(name="worker.index_manual_words")
def index_manual_words() -> dict:
    from worker.jobs import _store_engine

    return backfill(_store_engine(), deps.documents())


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
