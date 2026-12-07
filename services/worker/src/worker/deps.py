"""Injectable collaborators (document store, LLM, fetcher). Tests swap them with configure()."""
from __future__ import annotations

import os
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Optional

from ai.core.llm import LLMClient
from ai.features.lifecycle_research import FetchedPage, Fetcher

from worker.documents import DocumentStore, LocalDocumentStore

_documents: Optional[DocumentStore] = None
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
    global _documents, _llm_factory, _fetcher
    _documents, _llm_factory, _fetcher = documents, llm_factory, fetcher


def documents() -> DocumentStore:
    return _documents or LocalDocumentStore(os.environ.get("DOCUMENT_ROOT", "./var/documents"))


def llm() -> LLMClient:
    if _llm_factory:
        return _llm_factory()
    from ai.core.config import get_llm
    return get_llm()


def fetcher() -> Fetcher:
    return _fetcher or UrllibFetcher()
