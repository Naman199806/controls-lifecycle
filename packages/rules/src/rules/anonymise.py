"""Anonymised field statistics for the OEM portal (brief 100). Deterministic; no LLM, no randomness.

An OEM sees how its machine models behave in the field only as aggregates over at least
``K_MIN_PLANTS`` (3) different contributing plants. The rule, per model and per statistic row:

  * A model with fewer than 3 contributing plants shows nothing at all.
  * A row (one fault code, one part, the MTBF, one fault code + root-cause category) is shown only when
    at least 3 distinct plants contribute to it; otherwise it is suppressed and only counted.
  * Rows carry totals and medians, never a plant key, plant name, person, free text or document.
  * Keys are codes, not prose: a fault code must look like a code (has a digit, at most 3 short tokens,
    only letters, digits and . _ - / and spaces); a part is a normalized base catalog number; a fix is one
    of the six approved root-cause categories (6M). Anything else is dropped before counting.
  * Typical values are the median of per-plant medians, so one big plant cannot set the number and no
    single plant's value is published as such.

A "plant" is whatever the caller makes the opaque ``plant_key``; the store keys it by company (tenant),
so three plants of one company never satisfy the threshold on their own. Duplicate keys are merged.

Source: k-anonymity (L. Sweeney, "k-anonymity: a model for protecting privacy", Int. J. Uncertainty,
Fuzziness and Knowledge-Based Systems 10(5), 2002) with a minimum cell size of 3, the threshold-rule
practice for frequency tables in statistical disclosure control (Hundepool et al., Statistical
Disclosure Control, Wiley 2012, ch. 5). These are field statistics; they never say a part is compatible
or safe to install.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Literal, Optional

from parser import normalize_catalog_number

K_MIN_PLANTS = 3
ANONYMISE_SOURCE = (
    "k-anonymity with k = 3 plants per published row (Sweeney 2002; threshold rule for frequency tables, "
    "Hundepool et al., Statistical Disclosure Control, 2012, ch. 5). No plant names, people, free text "
    "or documents; typical values are medians of per-plant medians."
)
ROOT_CAUSE_CATEGORIES = ("man", "machine", "method", "material", "measurement", "environment")
StatKind = Literal["fault_code", "part_interval", "mtbf", "common_fix"]
STAT_KINDS: tuple[str, ...] = ("fault_code", "part_interval", "mtbf", "common_fix")

_CODE_CHARS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._\-/]{0,39}$")
_CATALOG_CHARS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._\-/]{0,79}$")
_MAX_TOKENS = 3
_KEY = re.compile(r"^[A-Z0-9][A-Z0-9./-]{0,59}$")       # what a published key may look like (oem_field_stat.key)


def fault_key(raw: Optional[str]) -> Optional[str]:
    """The grouping key of a fault code, as the fault-code library builds it ('E-101' == 'e 101' -> 'E101',
    'AL.016' -> 'AL16'), or None when the value is not code-shaped (free text, no digit, too long)."""
    t = " ".join(str(raw or "").split())
    if not t or not _CODE_CHARS.match(t) or len(t.split(" ")) > _MAX_TOKENS or not any(c.isdigit() for c in t):
        return None
    s = re.sub(r"[^A-Z0-9]", "", t.upper())
    s = re.sub(r"(?<!\d)0+(?=\d)", "", s)
    return s if 1 <= len(s) <= 40 else None


def part_key(raw: Optional[str]) -> Optional[str]:
    """Normalized base catalog number, or None when the value is not catalog-shaped."""
    t = " ".join(str(raw or "").split())
    if not t or not _CATALOG_CHARS.match(t) or len(t.split(" ")) > _MAX_TOKENS or not any(c.isdigit() for c in t):
        return None
    try:
        base, _series = normalize_catalog_number(t)
    except (ValueError, TypeError):
        return None
    base = (base or "").strip().upper()
    return base if _KEY.match(base) else None


def category_key(raw: Optional[str]) -> Optional[str]:
    t = str(raw or "").strip().lower()
    return t if t in ROOT_CAUSE_CATEGORIES else None


def _model_key(raw: str) -> str:
    return " ".join(str(raw or "").split())


@dataclass(frozen=True)
class PlantContribution:
    """What one plant shares about one model. Never leaves the server as such."""

    plant_key: str
    model: str
    fault_counts: Mapping[str, int] = field(default_factory=dict)              # fault code -> occurrences
    part_intervals_days: Mapping[str, Sequence[float]] = field(default_factory=dict)  # catalog -> days between
    failures: int = 0                                                           # for MTBF
    operating_days: float = 0.0                                                 # machine-days observed
    fix_categories: Mapping[str, Mapping[str, int]] = field(default_factory=dict)  # fault code -> 6M -> count


@dataclass(frozen=True)
class FieldStat:
    """One published row. ``value``: median interval days (part_interval), MTBF days (mtbf), else None."""

    kind: StatKind
    model: str
    key: str                       # fault key, part key, '' for mtbf
    category: Optional[str]        # 6M category for common_fix, else None
    plant_count: int
    count: int
    value: Optional[float]

    def __post_init__(self) -> None:
        if self.plant_count < K_MIN_PLANTS:
            raise ValueError(f"a field statistic needs at least {K_MIN_PLANTS} plants")
        if self.kind not in STAT_KINDS:
            raise ValueError(f"unknown statistic kind {self.kind!r}")


@dataclass(frozen=True)
class AnonymisedStats:
    stats: tuple[FieldStat, ...]
    plants: int                    # distinct contributing plants over all models (a count, not who)
    suppressed: int                # rows withheld because fewer than k plants contributed
    k: int = K_MIN_PLANTS
    source: str = ANONYMISE_SOURCE


def _pos_int(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def _pos_float(v) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


class _Plant:
    def __init__(self) -> None:
        self.faults: dict[str, int] = defaultdict(int)
        self.parts: dict[str, list[float]] = defaultdict(list)
        self.failures = 0
        self.days = 0.0
        self.fixes: dict[tuple[str, str], int] = defaultdict(int)


def _merge(contributions: Iterable[PlantContribution]) -> dict[str, dict[str, _Plant]]:
    """model -> plant_key -> merged, cleaned contribution."""
    by_model: dict[str, dict[str, _Plant]] = defaultdict(dict)
    for c in contributions:
        model = _model_key(c.model)
        if not model or not str(c.plant_key or "").strip():
            continue
        p = by_model[model].setdefault(str(c.plant_key), _Plant())
        for raw, n in (c.fault_counts or {}).items():
            k, n = fault_key(raw), _pos_int(n)
            if k and n:
                p.faults[k] += n
        for raw, values in (c.part_intervals_days or {}).items():
            k = part_key(raw)
            if not k:
                continue
            good = [x for x in (_pos_float(v) for v in (values or ())) if x is not None]
            p.parts[k].extend(good)
        f, d = _pos_int(c.failures), _pos_float(c.operating_days)
        if f and d:
            p.failures += f
            p.days += d
        for raw, cats in (c.fix_categories or {}).items():
            k = fault_key(raw)
            if not k:
                continue
            for cat, n in (cats or {}).items():
                ck, n = category_key(cat), _pos_int(n)
                if ck and n:
                    p.fixes[(k, ck)] += n
    return by_model


def aggregate(contributions: Iterable[PlantContribution], *, k: int = K_MIN_PLANTS) -> AnonymisedStats:
    """Aggregate per-plant contributions into rows each backed by at least ``k`` (>= 3) plants."""
    if k < K_MIN_PLANTS:
        raise ValueError(f"k must be at least {K_MIN_PLANTS}")
    by_model = _merge(contributions)
    all_plants: set[str] = set()
    stats: list[FieldStat] = []
    suppressed = 0
    for model in sorted(by_model):
        plants = by_model[model]
        all_plants.update(plants)
        rows: list[FieldStat] = []
        model_suppressed = 0

        faults: dict[str, list[int]] = defaultdict(list)
        parts: dict[str, list[list[float]]] = defaultdict(list)
        fixes: dict[tuple[str, str], list[int]] = defaultdict(list)
        mtbf: list[tuple[int, float]] = []
        for p in plants.values():
            for key, n in p.faults.items():
                faults[key].append(n)
            for key, vals in p.parts.items():
                if vals:
                    parts[key].append(vals)
            for key, n in p.fixes.items():
                fixes[key].append(n)
            if p.failures and p.days:
                mtbf.append((p.failures, p.days))

        for key, ns in faults.items():
            if len(ns) >= k:
                rows.append(FieldStat("fault_code", model, key, None, len(ns), sum(ns), None))
            else:
                model_suppressed += 1
        for key, per_plant in parts.items():
            if len(per_plant) >= k:
                typical = median(sorted(median(sorted(v)) for v in per_plant))
                rows.append(FieldStat("part_interval", model, key, None, len(per_plant),
                                      sum(len(v) for v in per_plant), round(float(typical), 1)))
            else:
                model_suppressed += 1
        if len(mtbf) >= k:
            typical = median(sorted(d / f for f, d in mtbf))
            rows.append(FieldStat("mtbf", model, "", None, len(mtbf), sum(f for f, _ in mtbf),
                                  round(float(typical), 1)))
        elif mtbf:
            model_suppressed += 1
        for (code, cat), ns in fixes.items():
            if len(ns) >= k:
                rows.append(FieldStat("common_fix", model, code, cat, len(ns), sum(ns), None))
            else:
                model_suppressed += 1

        if len(plants) < k:                   # too few plants for this model: nothing at all
            suppressed += model_suppressed + len(rows)
            continue
        suppressed += model_suppressed
        order = {kind: i for i, kind in enumerate(STAT_KINDS)}
        rows.sort(key=lambda s: (order[s.kind], -s.count, s.key, s.category or ""))
        stats.extend(rows)
    return AnonymisedStats(stats=tuple(stats), plants=len(all_plants), suppressed=suppressed, k=k)


__all__ = [
    "ANONYMISE_SOURCE", "AnonymisedStats", "FieldStat", "K_MIN_PLANTS", "PlantContribution",
    "ROOT_CAUSE_CATEGORIES", "STAT_KINDS", "aggregate", "category_key", "fault_key", "part_key",
]
