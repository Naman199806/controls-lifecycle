"""Injectable collaborators (document store, LLM, fetcher). Tests swap them with configure()."""
from __future__ import annotations

import os
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Optional

from ai.core.llm import LLMClient
from ai.features.lifecycle_research import FetchedPage, Fetcher

from jobqueue.documents import DocumentStore, configure_documents, get_documents

_llm_factory: Optional[Callable[[], LLMClient]] = None
_fetcher: Optional[Fetcher] = None


class UrllibFetcher:
    """https only, bounded size and time. Read-only GETs."""

    def fetch(self, url: str) -> FetchedPage:
        if not url.lower().startswith("https://"):
            raise ValueError("only https URLs are fetched")
        req = urllib.request.Request(url, headers={"User-Agent": "controls-lifecycle-worker"})
        with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 (scheme checked above)
            text = r.read(2_000_000).decode("utf-8", errors="replace")
            return FetchedPage(url, r.status, text, datetime.now(timezone.utc))


def configure(*, documents=None, llm_factory=None, fetcher=None) -> None:
    """Wire dependencies (tests/dev). Documents are shared with the API via jobqueue."""
    global _llm_factory, _fetcher
    configure_documents(documents)
    _llm_factory, _fetcher = llm_factory, fetcher


def documents() -> DocumentStore:
    return get_documents()


def llm() -> LLMClient:
    if _llm_factory:
        return _llm_factory()
    from ai.core.config import get_llm
    return get_llm()


def fetcher() -> Fetcher:
    return _fetcher or UrllibFetcher()
