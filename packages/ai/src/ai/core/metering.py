"""Metering, monthly budget and model routing for every LLM call (brief 130).

``MeteredLLM`` wraps any ``LLMClient`` (same ``complete`` signature) and requires a feature name. Each call writes one
``UsageRecord`` (tokens, estimated cost, latency, cache hit) to a ``UsageSink`` the caller provides; ``ai`` never
imports the store, so the API or worker passes a sink that writes ``ai_usage``. A sink that fails never breaks an answer.

Budget: a ``BudgetGate`` reports spend against the tenant's monthly cap. At the alert level (80% by default) the call
still runs and the state is ``warn``. At 100% the model is NOT called: the caller gets an empty response with
``stop_reason == "budget_exhausted"`` and shows ``fallback_from_search`` (search results with citations, no generated
text). The product keeps working; nothing here decides compatibility or safety. No prompt text is stored or logged.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal, Optional, Protocol
from uuid import UUID

from ai.core.llm import LLMClient, LLMResponse, Message, ToolSpec
from ai.evals.cost import Price, estimate_cost, load_prices

log = logging.getLogger("ai.metering")

BUDGET_EXHAUSTED = "budget_exhausted"
DEFAULT_ALERT_PCT = 80
BudgetState = Literal["unlimited", "ok", "warn", "exhausted"]


# ---- usage ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageRecord:
    tenant_id: UUID
    feature: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cache_hit: bool
    latency_ms: int
    at: datetime
    line_id: Optional[UUID] = None
    budget_fallback: bool = False


class UsageSink(Protocol):
    def record(self, rec: UsageRecord) -> None: ...


# ---- budget ---------------------------------------------------------------------------------------

def budget_state(spent_usd: float, cap_usd: Optional[float], alert_at_pct: int = DEFAULT_ALERT_PCT) -> BudgetState:
    if cap_usd is None:
        return "unlimited"
    if cap_usd <= 0 or spent_usd >= cap_usd:
        return "exhausted"
    return "warn" if spent_usd * 100 >= cap_usd * alert_at_pct else "ok"


@dataclass(frozen=True)
class BudgetStatus:
    spent_usd: float
    cap_usd: Optional[float] = None
    alert_at_pct: int = DEFAULT_ALERT_PCT

    @property
    def state(self) -> BudgetState:
        return budget_state(self.spent_usd, self.cap_usd, self.alert_at_pct)

    @property
    def pct(self) -> Optional[float]:
        if not self.cap_usd or self.cap_usd <= 0:
            return None
        return round(self.spent_usd * 100 / self.cap_usd, 1)


class BudgetGate(Protocol):
    def status(self) -> BudgetStatus: ...


@dataclass(frozen=True)
class SearchHit:
    source_id: str
    title: str
    snippet: str = ""


@dataclass(frozen=True)
class FallbackCitation:
    id: str
    title: str
    snippet: str


@dataclass(frozen=True)
class BudgetFallback:
    """What to show when the monthly AI budget is spent: sources only. ``generated_text`` is always None."""
    citations: list[FallbackCitation]
    notice: str
    generated_text: None = None


FALLBACK_NOTICE = ("This month's AI budget is used up, so there is no AI-written answer. These are the matching "
                   "sources from your files; open each one to read it.")


def fallback_from_search(hits: list[SearchHit]) -> BudgetFallback:
    return BudgetFallback(citations=[FallbackCitation(h.source_id, h.title, h.snippet) for h in hits],
                          notice=FALLBACK_NOTICE)


# ---- the wrapper ----------------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MeteredLLM:
    """An ``LLMClient`` that records every call and honours the tenant's budget."""

    def __init__(self, inner: LLMClient, *, tenant_id: UUID, feature: str, sink: UsageSink,
                 line_id: Optional[UUID] = None, gate: Optional[BudgetGate] = None,
                 prices: Optional[dict[str, Price]] = None, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = _utcnow):
        if not feature or not feature.strip():
            raise ValueError("feature is required: every LLM call is metered under a feature name")
        self.inner = inner
        self.tenant_id = tenant_id
        self.feature = feature.strip()
        self.line_id = line_id
        self._sink, self._gate, self._clock, self._now = sink, gate, clock, now
        self._prices = prices if prices is not None else load_prices()
        self.budget: Optional[BudgetStatus] = None

    def complete(self, messages: list[Message], *, system: str = "", tools: Optional[list[ToolSpec]] = None,
                 max_tokens: int = 2048, temperature: float = 0.0) -> LLMResponse:
        if self._gate is not None:
            self.budget = self._gate.status()
            if self.budget.state == "exhausted":
                self._record(model="none", input_tokens=0, output_tokens=0, cost_usd=0.0, latency_ms=0,
                             cache_hit=False, fallback=True)
                return LLMResponse(text="", stop_reason=BUDGET_EXHAUSTED)
        started = self._clock()
        resp = self.inner.complete(messages, system=system, tools=tools, max_tokens=max_tokens,
                                   temperature=temperature)
        latency_ms = max(0, round((self._clock() - started) * 1000))
        cost = estimate_cost(resp.usage, resp.model, self._prices) if resp.model else None
        self._record(model=resp.model or "unknown", input_tokens=resp.usage.input_tokens,
                     output_tokens=resp.usage.output_tokens, cost_usd=cost or 0.0, latency_ms=latency_ms,
                     cache_hit=False, fallback=False)
        return resp

    def record_cache_hit(self, model: str, latency_ms: int = 0) -> None:
        """A repeat question answered from the cache: counted, no tokens, no cost."""
        self._record(model=model or "unknown", input_tokens=0, output_tokens=0, cost_usd=0.0,
                     latency_ms=latency_ms, cache_hit=True, fallback=False)

    def _record(self, *, model: str, input_tokens: int, output_tokens: int, cost_usd: float, latency_ms: int,
                cache_hit: bool, fallback: bool) -> None:
        rec = UsageRecord(tenant_id=self.tenant_id, feature=self.feature, model=model, input_tokens=input_tokens,
                          output_tokens=output_tokens, cost_usd=cost_usd, cache_hit=cache_hit,
                          latency_ms=latency_ms, at=self._now(), line_id=self.line_id, budget_fallback=fallback)
        try:
            self._sink.record(rec)
        except Exception:  # metering must never take an answer down; log the type only, never prompt text
            log.warning("ai usage not recorded", extra={"event": "ai_usage_record_failed", "feature": self.feature})


# ---- model routing --------------------------------------------------------------------------------

Tier = Literal["small", "large"]
_TIERS: tuple[str, ...] = ("small", "large")

DEFAULT_TIERS: dict[str, str] = {"small": "claude-haiku-5-5", "large": "claude-sonnet-5-5"}
#: Features that need the larger model: they reason across several sources. Everything else (classification,
#: extraction, drafting, summaries) uses the small one, including any feature not listed.
DEFAULT_FEATURE_TIERS: dict[str, str] = {
    "troubleshoot": "large", "fault_trace": "large", "copilot": "large", "line_assistant": "large",
    "nameplate": "small", "asset_normalize": "small", "voice": "small", "chat": "small", "sop_draft": "small",
    "shift_report": "small", "problem_report": "small", "rfq_parse": "small", "knowledge_suggest": "small",
    "incident_summary": "small", "roadmap_summary": "small", "plc_diff_summary": "small", "digest": "small",
}


@dataclass(frozen=True)
class ModelRoutes:
    """Config, not code: which model id serves each tier, and which tier each feature uses."""
    tiers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TIERS))
    features: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_FEATURE_TIERS))

    @classmethod
    def default(cls) -> "ModelRoutes":
        return cls()

    def tier_for(self, feature: str) -> str:
        return self.features.get(feature, "small")

    def model_for(self, feature: str) -> str:
        return self.tiers[self.tier_for(feature)]

    def client_for(self, feature: str, factory: Callable[[str], LLMClient]) -> LLMClient:
        """Build the provider client for this feature's model; ``factory`` maps a model id to a client."""
        return factory(self.model_for(feature))


def load_routes(path: Optional[str | Path] = None) -> ModelRoutes:
    """Defaults overlaid with the JSON at ``path`` or ``$AI_MODEL_ROUTES``:
    ``{"tiers": {"small": "model-id", "large": "model-id"}, "features": {"feature": "small" | "large"}}``."""
    path = path or os.environ.get("AI_MODEL_ROUTES")
    tiers, features = dict(DEFAULT_TIERS), dict(DEFAULT_FEATURE_TIERS)
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        for name, model in (raw.get("tiers") or {}).items():
            if name not in _TIERS or not str(model).strip():
                raise ValueError(f"model routes: unknown tier or empty model {name!r}")
            tiers[name] = str(model).strip()
        for feature, tier in (raw.get("features") or {}).items():
            if tier not in _TIERS:
                raise ValueError(f"model routes: feature {feature!r} has tier {tier!r}; use small or large")
            features[feature] = tier
    return ModelRoutes(tiers=tiers, features=features)
