"""Scorers compare one prediction with one expected value and return {field: correct}.

A dict `expected` is scored field by field (only the fields the golden row names); anything
else is scored as a single field called "value". Predictions may be dicts, pydantic models
or dataclasses.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any, Callable

from parser.core.catalog import normalize_catalog_number

Compare = Callable[[str, Any, Any], bool]
Scorer = Callable[[Any, Any], dict[str, bool]]


def _as_dict(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    return obj


def field_scorer(compare: Compare) -> Scorer:
    """Build a scorer from a per-field comparison `compare(field, predicted, expected)`."""
    def score(predicted: Any, expected: Any) -> dict[str, bool]:
        pred = _as_dict(predicted)
        if isinstance(expected, dict):
            pred = pred if isinstance(pred, dict) else {}
            return {k: compare(k, pred.get(k), v) for k, v in expected.items()}
        return {"value": compare("value", pred, expected)}
    return score


def _exact(_field: str, p: Any, e: Any) -> bool:
    return p == e


def _catalog(field: str, p: Any, e: Any) -> bool:
    if "catalog" in field and isinstance(p, str) and isinstance(e, str):
        return normalize_catalog_number(p) == normalize_catalog_number(e)
    return p == e


def _number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


exact: Scorer = field_scorer(_exact)
"""Every named field must be equal."""

normalized_catalog: Scorer = field_scorer(_catalog)
"""Fields with "catalog" in the name compare via `normalize_catalog_number`; others exactly."""


def numeric_tolerance(rel: float = 0.0, abs_tol: float = 0.0) -> Scorer:
    """Numeric fields (numbers or numeric strings) pass within `rel`/`abs_tol`; others exactly."""
    def compare(_field: str, p: Any, e: Any) -> bool:
        if isinstance(p, bool) != isinstance(e, bool):
            return False
        pn, en = _number(p), _number(e)
        if pn is not None and en is not None:
            return math.isclose(pn, en, rel_tol=rel, abs_tol=abs_tol)
        return p == e
    return field_scorer(compare)


SCORERS: dict[str, Scorer] = {
    "exact": exact,
    "normalized_catalog": normalized_catalog,
    "numeric_tolerance": numeric_tolerance(rel=0.01),
}
