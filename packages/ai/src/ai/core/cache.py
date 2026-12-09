"""Safe answer cache (brief 130): a repeat question is free while the sources behind it are unchanged.

The key is feature + normalised question + the id AND revision of every source the answer cites, so an entry dies the
moment a manual page, PLC program or storeroom list it used changes revision. Entries live in a per-tenant partition
and the tenant id is part of the key too: one customer never gets another customer's answer. Only plain text answers
that cite at least one source are cached; tool-call turns, budget fallbacks and answers with nothing to invalidate on
are never stored. A cache hit is recorded as usage (cache_hit, no tokens, no cost) and is still served when the
monthly budget is spent. In-memory by default; a shared backend only has to implement ``AnswerCache``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Sequence
from uuid import UUID

from ai.core.llm import LLMResponse, Message, ToolSpec
from ai.core.metering import BUDGET_EXHAUSTED, MeteredLLM

DEFAULT_TTL_SECONDS = 24 * 3600     # a belt on top of revision keys, so nothing lives forever
DEFAULT_MAX_PER_TENANT = 500


@dataclass(frozen=True)
class SourceRef:
    """A cited source and its revision (document version, program revision, list import id ...)."""
    id: str
    revision: str


_TRAIL = re.compile(r"[\s?!.:;,]+$")


def normalize_question(question: str) -> str:
    return _TRAIL.sub("", " ".join(question.casefold().split()))


def cache_key(tenant_id: UUID, feature: str, question: str, sources: Sequence[SourceRef]) -> str:
    payload = json.dumps([str(tenant_id), feature, normalize_question(question),
                          sorted({(s.id, s.revision) for s in sources})], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AnswerCache(Protocol):
    def get(self, tenant_id: UUID, key: str) -> Optional[LLMResponse]: ...
    def put(self, tenant_id: UUID, key: str, response: LLMResponse) -> None: ...


class InMemoryAnswerCache:
    def __init__(self, max_entries_per_tenant: int = DEFAULT_MAX_PER_TENANT,
                 ttl_seconds: float = DEFAULT_TTL_SECONDS, clock: Callable[[], float] = time.monotonic):
        self._max, self._ttl, self._clock = max_entries_per_tenant, ttl_seconds, clock
        self._by_tenant: dict[UUID, OrderedDict[str, tuple[float, LLMResponse]]] = {}

    def get(self, tenant_id: UUID, key: str) -> Optional[LLMResponse]:
        part = self._by_tenant.get(tenant_id)
        hit = part.get(key) if part else None
        if hit is None:
            return None
        stored_at, resp = hit
        if self._clock() - stored_at > self._ttl:
            del part[key]
            return None
        return copy.deepcopy(resp)

    def put(self, tenant_id: UUID, key: str, response: LLMResponse) -> None:
        part = self._by_tenant.setdefault(tenant_id, OrderedDict())
        part[key] = (self._clock(), copy.deepcopy(response))
        part.move_to_end(key)
        while len(part) > self._max:
            part.popitem(last=False)


def _cacheable(resp: LLMResponse) -> bool:
    return bool(resp.text) and not resp.tool_calls and resp.stop_reason not in (BUDGET_EXHAUSTED, "tool_use")


class CachedLLM:
    """``MeteredLLM`` plus the cache. Plain ``complete`` is untouched; ``complete_cached`` needs the question and
    the sources the answer will cite."""

    def __init__(self, metered: MeteredLLM, cache: AnswerCache):
        self.metered, self.cache = metered, cache

    def complete(self, messages: list[Message], **kw) -> LLMResponse:
        return self.metered.complete(messages, **kw)

    def complete_cached(self, messages: list[Message], *, question: str, sources: Sequence[SourceRef],
                        system: str = "", tools: Optional[list[ToolSpec]] = None, max_tokens: int = 2048,
                        temperature: float = 0.0) -> LLMResponse:
        m = self.metered
        key = cache_key(m.tenant_id, m.feature, question, sources) if sources else None
        if key is not None:
            hit = self.cache.get(m.tenant_id, key)
            if hit is not None:
                m.record_cache_hit(hit.model)
                return hit
        resp = m.complete(messages, system=system, tools=tools, max_tokens=max_tokens, temperature=temperature)
        if key is not None and _cacheable(resp):
            self.cache.put(m.tenant_id, key, resp)
        return resp
