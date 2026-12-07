"""LLM call log: one row per model call, written with the service role.

Stores usage and cost only. Prompts and completions are never stored.
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from ._sql import one_or_none
from .session import ServiceSession


def record(
    s: ServiceSession, *, tenant_id: UUID, feature: str, model: str,
    input_tokens: int, output_tokens: int, latency_ms: int, cost_usd: Decimal | float,
) -> UUID:
    r = one_or_none(
        s,
        "insert into llm_call_log (tenant_id, feature, model, input_tokens, output_tokens, "
        "latency_ms, cost_usd) values (:t, :f, :m, :i, :o, :l, :c) returning id",
        t=tenant_id, f=feature, m=model, i=input_tokens, o=output_tokens,
        l=latency_ms, c=Decimal(str(cost_usd)),
    )
    return r.id
