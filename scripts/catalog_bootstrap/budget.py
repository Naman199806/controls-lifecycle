"""Hard spend cap for a bootstrap batch.

Two guards: the runner does not start a part whose worst-case cost no longer fits, and
``BudgetedLLM`` refuses any single call whose worst case (prompt at ~3 chars/token plus a full
``max_tokens`` answer) would cross the cap. Actual cost is added from the usage each response
reports, priced by the answering model's table entry or, failing that, the planning price.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ai.core.llm import LLMClient, LLMResponse, Usage
from ai.evals.cost import Price, estimate_cost
from ai.features.lifecycle_research import max_prompt_chars

WORST_CHARS_PER_TOKEN = 3  # conservative: real text averages ~4
EXPECTED_CHARS_PER_TOKEN = 4
MAX_OUTPUT_TOKENS = 1024  # what research_lifecycle asks for
EXPECTED_OUTPUT_TOKENS = 250


class BudgetExceeded(Exception):
    """The next model call could take the batch over its cap. Nothing was sent."""


@dataclass
class Budget:
    cap_usd: float
    spent_usd: float = 0.0

    @property
    def remaining_usd(self) -> float:
        return self.cap_usd - self.spent_usd

    def can_afford(self, amount_usd: float) -> bool:
        return self.spent_usd + amount_usd <= self.cap_usd + 1e-12

    def add(self, amount_usd: float) -> None:
        self.spent_usd += max(0.0, amount_usd)


def _cost(input_tokens: float, output_tokens: float, price: Price) -> float:
    return (input_tokens * price.input_per_mtok + output_tokens * price.output_per_mtok) / 1_000_000


def part_cost_bounds(n_urls: int, catalog_number: str, vendor: str, price: Price) -> tuple[float, float]:
    """(expected, worst case) USD for researching one part with ``n_urls`` candidate pages."""
    chars = max_prompt_chars(["https://x.invalid/" + "p" * 80] * n_urls, catalog_number, vendor)
    if not chars:
        return 0.0, 0.0
    expected = _cost(chars / EXPECTED_CHARS_PER_TOKEN, EXPECTED_OUTPUT_TOKENS, price)
    worst = _cost(chars / WORST_CHARS_PER_TOKEN, MAX_OUTPUT_TOKENS, price)
    return expected, worst


class BudgetedLLM:
    """LLMClient wrapper that enforces the cap before each call and records actual spend."""

    def __init__(self, inner: LLMClient, budget: Budget, price: Price, prices: Optional[dict] = None):
        self.inner = inner
        self.budget = budget
        self.price = price
        self.prices = prices
        self.calls = 0
        self.tripped = False

    def complete(self, messages, *, system: str = "", tools=None, max_tokens: int = 2048,
                 temperature: float = 0.0) -> LLMResponse:
        chars = len(system) + sum(len(m.text) for m in messages)
        worst = _cost(chars / WORST_CHARS_PER_TOKEN, max_tokens, self.price)
        if not self.budget.can_afford(worst):
            self.tripped = True
            raise BudgetExceeded(f"next call could cost ${worst:.4f}; ${self.budget.remaining_usd:.4f} left")
        resp = self.inner.complete(messages, system=system, tools=tools, max_tokens=max_tokens,
                                   temperature=temperature)
        self.calls += 1
        usage = resp.usage or Usage()
        actual = estimate_cost(usage, resp.model or "", self.prices) if resp.model else None
        self.budget.add(actual if actual is not None else _cost(usage.input_tokens, usage.output_tokens,
                                                                self.price))
        return resp
