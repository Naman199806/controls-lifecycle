"""Budget: worst-case estimate, hard stop before a call, actual cost from reported usage."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message, Usage
from ai.evals.cost import Price

from scripts.catalog_bootstrap.budget import Budget, BudgetExceeded, BudgetedLLM, part_cost_bounds

PRICE = Price(3.00, 15.00)


def test_worst_case_is_above_expected_and_scales_with_urls():
    exp1, worst1 = part_cost_bounds(1, "1756-L61", "Rockwell Automation", PRICE)
    exp2, worst2 = part_cost_bounds(2, "1756-L61", "Rockwell Automation", PRICE)
    assert 0 < exp1 < worst1 and worst2 > worst1
    assert part_cost_bounds(0, "1756-L61", "Rockwell Automation", PRICE) == (0.0, 0.0)


def test_budget_affordability():
    b = Budget(cap_usd=1.0)
    assert b.can_afford(1.0) and not b.can_afford(1.01)
    b.add(0.6)
    assert b.can_afford(0.4) and not b.can_afford(0.41)
    assert b.remaining_usd == pytest.approx(0.4)


def call(llm):
    return llm.complete([Message(role="user", text="x" * 400)], system="s", max_tokens=1024)


def test_budgeted_llm_adds_actual_cost():
    inner = FakeLLM([LLMResponse(text="{}", usage=Usage(1000, 100), model="claude-sonnet-5-5")])
    b = Budget(cap_usd=1.0)
    llm = BudgetedLLM(inner, b, PRICE, prices={})
    call(llm)
    assert b.spent_usd == pytest.approx((1000 * 3 + 100 * 15) / 1e6)
    assert llm.calls == 1 and not llm.tripped


def test_budgeted_llm_uses_table_price_for_the_answering_model():
    inner = FakeLLM([LLMResponse(text="{}", usage=Usage(1_000_000, 0), model="pricey")])
    b = Budget(cap_usd=100.0)
    BudgetedLLM(inner, b, PRICE, prices={"pricey": Price(10.0, 10.0)}).complete(
        [Message(role="user", text="x")], max_tokens=10)
    assert b.spent_usd == pytest.approx(10.0)


def test_budgeted_llm_refuses_a_call_it_cannot_afford():
    inner = FakeLLM([LLMResponse(text="{}")])
    b = Budget(cap_usd=0.001)  # below the worst case of one 1024-token answer at $15/MTok
    llm = BudgetedLLM(inner, b, PRICE, prices={})
    with pytest.raises(BudgetExceeded):
        call(llm)
    assert inner.calls == [] and llm.tripped and b.spent_usd == 0
