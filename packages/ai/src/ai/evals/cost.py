"""Per-model price table and cost estimate.

Prices are USD per million tokens (MTok) and are configuration, not truth: check them against
the provider's pricing page before quoting numbers to a customer. Override or extend the table
with a JSON file named by `$AI_PRICE_TABLE`: {"model-id": {"input": 3.0, "output": 15.0}}.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ai.core.llm import Usage


@dataclass(frozen=True)
class Price:
    input_per_mtok: float
    output_per_mtok: float


DEFAULT_PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(5.00, 25.00),
    "claude-sonnet-5-5": Price(3.00, 15.00),
    "claude-haiku-5-5": Price(1.00, 5.00),
}


def load_prices(path: Optional[str | Path] = None) -> dict[str, Price]:
    """Default table, overlaid with the JSON file at `path` or `$AI_PRICE_TABLE` if set."""
    prices = dict(DEFAULT_PRICES)
    path = path or os.environ.get("AI_PRICE_TABLE")
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        for model, p in raw.items():
            prices[model] = Price(float(p["input"]), float(p["output"]))
    return prices


def _lookup(model: str, prices: dict[str, Price]) -> Optional[Price]:
    if model in prices:
        return prices[model]
    # Dated snapshots ("claude-sonnet-5-5-20261001") price like their alias.
    matches = [k for k in prices if model.startswith(k + "-")]
    return prices[max(matches, key=len)] if matches else None


def estimate_cost(usage: Usage, model: str,
                  prices: Optional[dict[str, Price]] = None) -> Optional[float]:
    """USD cost of `usage` on `model`, or None when the model is not in the table."""
    price = _lookup(model, prices if prices is not None else load_prices())
    if price is None:
        return None
    return (usage.input_tokens * price.input_per_mtok
            + usage.output_tokens * price.output_per_mtok) / 1_000_000
