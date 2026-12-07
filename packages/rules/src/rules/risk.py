"""Deterministic, explainable risk scoring per device and per machine.

Every point in a score is a factor with a reason; the factors always sum to the score.
Weights come from a versioned YAML file (data/risk_weights.yml) and each score records
the version that produced it. No LLM calls. A risk score is a planning signal about spares
and lifecycle exposure; it never says a part is compatible or safe to install.
"""
from __future__ import annotations

from functools import lru_cache
from parser import Device, Match
from pathlib import Path
from typing import Iterable, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .loader import DATA_DIR, RuleDataError

WEIGHTS_FILE = DATA_DIR / "risk_weights.yml"  # .yml: loader globs *.yaml as rule files

Band = Literal["low", "medium", "high", "critical"]
BANDS: tuple[Band, ...] = ("low", "medium", "high", "critical")
LIFECYCLE_STATUSES = ("active", "active_mature", "end_of_life", "discontinued", "unknown")
MAX_SCORE = 100
TOP_DRIVERS = 5


class Factor(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    points: int
    reason: str


class RiskScore(BaseModel):
    device_name: str
    catalog_number: str
    score: int = Field(ge=0, le=MAX_SCORE)
    band: Band
    factors: list[Factor]
    weights_version: str


class Driver(BaseModel):
    device_name: str
    factor: str
    points: int
    reason: str


class MachineRisk(BaseModel):
    max_score: int
    band: Band
    device_count: int
    counts: dict[Band, int]
    top_drivers: list[Driver]
    weights_version: str


class RiskWeights(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    lifecycle: dict[str, int]
    spares: dict[str, int]
    firmware_age: list[dict[str, float]]
    downtime_cost: list[dict[str, float]]
    criticality_multiplier: dict[int, float]
    bands: dict[str, int]


def load_risk_weights(path: Path = WEIGHTS_FILE) -> RiskWeights:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        weights = RiskWeights.model_validate(data)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise RuleDataError(f"invalid risk weights file {Path(path).name}: {exc}") from exc
    missing = [k for k in LIFECYCLE_STATUSES if k not in weights.lifecycle]
    missing += [k for k in ("exact", "series_mismatch", "no_spare", "exact_zero_qty") if k not in weights.spares]
    missing += [str(c) for c in range(1, 6) if c not in weights.criticality_multiplier]
    missing += [b for b in BANDS if b not in weights.bands]
    if missing:
        raise RuleDataError(f"risk weights missing keys: {missing}")
    return weights


@lru_cache(maxsize=1)
def default_risk_weights() -> RiskWeights:
    return load_risk_weights()


def band_for(score: int, weights: RiskWeights) -> Band:
    band: Band = "low"
    for b in BANDS:  # ordered low -> critical
        if score >= weights.bands[b]:
            band = b
    return band


def _tier(value: float, tiers: list[dict[str, float]], key: str) -> int:
    for t in sorted(tiers, key=lambda t: t[key], reverse=True):
        if value >= t[key]:
            return int(t["points"])
    return 0


def score_device(
    device: Device,
    lifecycle_status: Optional[str],
    spares: Optional[Match],
    machine_criticality: int = 3,
    downtime_cost_per_hour: Optional[float] = None,
    *,
    firmware_age_years: Optional[float] = None,
    weights: Optional[RiskWeights] = None,
) -> RiskScore:
    """Score one device 0-100. Same input, same output: no clock, no randomness, no I/O
    beyond the cached weights file."""
    w = weights or default_risk_weights()
    if machine_criticality not in w.criticality_multiplier:
        raise ValueError(f"machine_criticality must be 1-5, got {machine_criticality!r}")
    factors: list[Factor] = []

    status = (lifecycle_status or "unknown").strip().lower().replace(" ", "_")
    if status not in w.lifecycle:
        raise ValueError(f"unknown lifecycle status {lifecycle_status!r}; expected one of {list(LIFECYCLE_STATUSES)}")
    reason = ("lifecycle status not known" if status == "unknown"
              else f"lifecycle status is {status.replace('_', ' ')}")
    factors.append(Factor(name="lifecycle", points=w.lifecycle[status], reason=reason))

    if spares is None:
        key, reason = "no_spare", "no storeroom match supplied; treated as no spare"
    elif spares.match_type == "exact" and spares.qty_available >= 1:
        key, reason = "exact", f"{spares.qty_available} exact spare(s) in stock"
    elif spares.match_type == "exact":
        key, reason = "exact_zero_qty", "exact match listed but no usable quantity"
    elif spares.match_type == "series_mismatch":
        key, reason = "series_mismatch", "stock only in a different series; compatibility must be checked"
    else:
        key, reason = "no_spare", "no spare in stock"
    factors.append(Factor(name="spares", points=w.spares[key], reason=reason))

    if firmware_age_years is not None:
        if firmware_age_years < 0:
            raise ValueError("firmware_age_years must be >= 0")
        pts = _tier(firmware_age_years, w.firmware_age, "min_years")
        factors.append(Factor(name="firmware_age", points=pts,
                              reason=f"installed firmware {device.firmware or '?'} is {firmware_age_years:g} years old"))

    if downtime_cost_per_hour is not None:
        if downtime_cost_per_hour < 0:
            raise ValueError("downtime_cost_per_hour must be >= 0")
        pts = _tier(downtime_cost_per_hour, w.downtime_cost, "min_per_hour")
        factors.append(Factor(name="downtime_cost", points=pts,
                              reason=f"downtime costs {downtime_cost_per_hour:g} per hour"))

    subtotal = sum(f.points for f in factors)
    mult = w.criticality_multiplier[machine_criticality]
    adjusted = int(round(subtotal * mult))
    factors.append(Factor(name="criticality", points=adjusted - subtotal,
                          reason=f"machine criticality {machine_criticality}/5 multiplies {subtotal} by {mult:g}"))

    if adjusted > MAX_SCORE:
        factors.append(Factor(name="cap", points=MAX_SCORE - adjusted, reason=f"score capped at {MAX_SCORE}"))

    if device.inhibited:
        factors.append(Factor(name="inhibited", points=0,
                              reason="module is inhibited in the project (info only; may be unused)"))

    score = sum(f.points for f in factors)
    return RiskScore(device_name=device.name, catalog_number=device.catalog_number, score=score,
                     band=band_for(score, w), factors=factors, weights_version=w.version)


_NOT_DRIVERS = {"criticality", "cap", "inhibited"}


def score_machine(device_scores: Iterable[RiskScore]) -> MachineRisk:
    """Roll device scores up to one machine: worst score, count per band, top 5 drivers."""
    scores = list(device_scores)
    versions = sorted({s.weights_version for s in scores})
    if len(versions) > 1:
        raise ValueError(f"cannot roll up scores from different weight versions: {versions}")
    version = versions[0] if versions else default_risk_weights().version
    counts: dict[Band, int] = {b: 0 for b in BANDS}
    for s in scores:
        counts[s.band] += 1
    worst = max(scores, key=lambda s: s.score, default=None)
    drivers = [
        Driver(device_name=s.device_name, factor=f.name, points=f.points, reason=f.reason)
        for s in scores for f in s.factors if f.points > 0 and f.name not in _NOT_DRIVERS
    ]
    drivers.sort(key=lambda d: (-d.points, d.device_name, d.factor))
    return MachineRisk(
        max_score=worst.score if worst else 0,
        band=worst.band if worst else "low",
        device_count=len(scores),
        counts=counts,
        top_drivers=drivers[:TOP_DRIVERS],
        weights_version=version,
    )


__all__ = [
    "Band", "Driver", "Factor", "MachineRisk", "RiskScore", "RiskWeights", "WEIGHTS_FILE",
    "band_for", "default_risk_weights", "load_risk_weights", "score_device", "score_machine",
]
