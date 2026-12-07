"""Injectable collaborators (document store, LLM, fetcher). Tests swap them with configure()."""
from __future__ import annotations

import ipaddress
import os
import socket
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Optional

from ai.core.llm import LLMClient
from ai.features.lifecycle_research import FetchedPage, Fetcher

from jobqueue.documents import DocumentStore, configure_documents, get_documents

_llm_factory: Optional[Callable[[], LLMClient]] = None
_fetcher: Optional[Fetcher] = None


def _check_public_https(url: str) -> None:
    """Refuse non-https URLs and hosts that resolve to non-public addresses (SSRF guard).

    Residual risk: DNS can change between this check and the connect (rebinding);
    deploy the worker with egress rules that block private ranges and metadata IPs.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError("only https URLs are fetched")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError("host does not resolve") from exc
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise ValueError("refusing to fetch a non-public address")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_public_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UrllibFetcher:
    """https only, public addresses only, bounded size and time. Read-only GETs."""

    def fetch(self, url: str) -> FetchedPage:
        _check_public_https(url)
        req = urllib.request.Request(url, headers={"User-Agent": "controls-lifecycle-worker"})
        opener = urllib.request.build_opener(_SafeRedirect)
        with opener.open(req, timeout=15) as r:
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
