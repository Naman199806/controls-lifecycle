"""Deterministic spares recommendations: how many of each installed part to keep on the shelf.

For every catalog number (base + series) installed in a plant, the target on-shelf quantity comes
from the installed quantity, the highest machine criticality, the lifecycle status, and failure
history; the current shelf count uses exact matches only (``parser.match_installed_base``: a
different series is never a spare and counts as zero). Every unit of a target and every priority
point comes from a line of the versioned policy file (data/spares_policy.yml), and each
recommendation carries cited reason strings.

This decides quantities, never parts: it does not name a substitute and never says a part is
compatible or safe to install. A Discontinued part gets "buy remaining stock or plan migration",
and the migration plan (rules engine verdicts) is where replacements are judged. No LLM calls,
no clock (``as_of`` is explicit), no I/O beyond the cached policy file.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Literal, Optional

import yaml
from parser import Device, StoreroomItem, match_installed_base, normalize_catalog_number
from pydantic import BaseModel, ConfigDict, Field

from .loader import DATA_DIR, RuleDataError
from .risk import FailureHistory

POLICY_FILE = DATA_DIR / "spares_policy.yml"  # .yml: loader globs *.yaml as rule files

Priority = Literal["critical", "high", "medium", "low", "covered"]
BANDS: tuple[str, ...] = ("low", "medium", "high", "critical")
PRIORITY_ORDER: tuple[Priority, ...] = ("critical", "high", "medium", "low", "covered")
LIFECYCLE_STATUSES = ("active", "active_mature", "end_of_life", "discontinued", "unknown")
LIFECYCLE_RANK = {"active": 0, "unknown": 1, "active_mature": 2, "end_of_life": 3, "discontinued": 4}
NEUTRAL_CRITICALITY = 3
MAX_CITED = 5
DISCONTINUED_ACTION = "Buy remaining stock or plan migration"
LTB_PASSED_ACTION = "Last-time-buy date passed: buy remaining stock or plan migration"


class SparesPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    base_target: list[dict[str, int]]
    criticality_add: dict[int, int]
    lifecycle_add: dict[str, int]
    failure_add: list[dict[str, int]]
    max_per_installed: int = Field(ge=1)
    priority_points: dict[str, object]
    last_time_buy_window_days: int = Field(ge=0)
    bands: dict[str, int]


class InstalledUnit(BaseModel):
    """One installed device, with the facts about its machine and part that the policy uses."""
    model_config = ConfigDict(frozen=True)

    device_id: str
    raw_catalog_number: str
    vendor: str = ""
    machine_id: str
    criticality: Optional[int] = None            # 1-5; None = not set (treated as 3)
    lifecycle_status: Optional[str] = None       # None = no confirmed lifecycle record
    lifecycle_source_url: Optional[str] = None
    last_time_buy: Optional[date] = None
    failures: Optional[FailureHistory] = None


class ShelfStock(BaseModel):
    """Quantity of one storeroom row (or a sum of rows) for a catalog number."""
    model_config = ConfigDict(frozen=True)

    raw_catalog_number: str
    quantity: int
    manufacturer: Optional[str] = None
    description: Optional[str] = None


class SpareRecommendation(BaseModel):
    catalog_number: str                    # display form, "1756-L61/B"
    base_catalog_number: str
    series: Optional[str]
    vendor: str
    description: Optional[str]
    installed_qty: int
    machines: int
    max_criticality: Optional[int]
    lifecycle_status: str
    lifecycle_source_url: Optional[str]
    last_time_buy: Optional[date]
    failures: int
    on_shelf: int                          # exact matches only
    mismatch_on_shelf: int                 # other series: not a spare, listed for a human to check
    target_qty: int
    shortfall: int
    priority: Priority
    priority_points: int
    action: str
    reasons: list[str]
    migration_device_id: Optional[str] = Field(
        None, description="A device using this part, whose migration plan judges replacements.")


class SparesTotals(BaseModel):
    lines: int
    installed: int
    on_shelf: int
    target: int
    shortfall: int
    by_priority: dict[str, int]


class SparesReport(BaseModel):
    items: list[SpareRecommendation]
    totals: SparesTotals
    policy_version: str
    as_of: date


# ---- policy ------------------------------------------------------------------------------------

def load_spares_policy(path: Path = POLICY_FILE) -> SparesPolicy:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        policy = SparesPolicy.model_validate(data)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise RuleDataError(f"invalid spares policy file {Path(path).name}: {exc}") from exc
    pp = policy.priority_points
    missing = [k for k in LIFECYCLE_STATUSES if k not in policy.lifecycle_add]
    missing += [str(c) for c in range(1, 6) if c not in policy.criticality_add]
    missing += [b for b in BANDS if b not in policy.bands]
    missing += [k for k in ("criticality", "lifecycle", "nothing_on_shelf", "partial_shelf",
                            "last_time_buy_soon", "failures") if k not in pp]
    if not missing:
        missing += [f"priority_points.lifecycle.{k}" for k in LIFECYCLE_STATUSES if k not in pp["lifecycle"]]  # type: ignore[operator]
        missing += [f"priority_points.criticality.{c}" for c in range(1, 6) if c not in pp["criticality"]]  # type: ignore[operator]
    if not policy.base_target or any("min_installed" not in t or "target" not in t for t in policy.base_target):
        missing.append("base_target[min_installed, target]")
    if missing:
        raise RuleDataError(f"spares policy missing keys: {missing}")
    return policy


@lru_cache(maxsize=1)
def default_spares_policy() -> SparesPolicy:
    return load_spares_policy()


def _tier(value: int, tiers: list[dict[str, int]], key: str, out: str) -> int:
    for t in sorted(tiers, key=lambda t: t[key], reverse=True):
        if value >= t[key]:
            return int(t[out])
    return 0


# ---- recommendation ------------------------------------------------------------------------------

def _status(raw: Optional[str]) -> str:
    status = (raw or "unknown").strip().lower().replace(" ", "_")
    if status not in LIFECYCLE_RANK:
        raise ValueError(f"unknown lifecycle status {raw!r}; expected one of {list(LIFECYCLE_STATUSES)}")
    return status


def _display(base: str, series: Optional[str]) -> str:
    return f"{base}/{series}" if series else base


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _cited_failures(citations: list[str]) -> str:
    if not citations:
        return "imported CMMS work orders"
    shown = "; ".join(citations[:MAX_CITED])
    more = len(citations) - MAX_CITED
    return shown + (f"; and {more} more" if more > 0 else "")


def _as_date(as_of: date | datetime) -> date:
    if isinstance(as_of, datetime):
        if as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware (UTC)")
        return as_of.astimezone(timezone.utc).date()
    return as_of


def recommend_spares(units: Iterable[InstalledUnit], shelf: Iterable[ShelfStock], *,
                     as_of: date | datetime, policy: Optional[SparesPolicy] = None) -> SparesReport:
    """One recommendation per installed catalog number (base + series), most urgent first.

    Same input, same output (in any order): no clock, no randomness, no LLM.
    """
    p = policy or default_spares_policy()
    today = _as_date(as_of)
    pp = p.priority_points

    groups: dict[tuple[str, Optional[str]], list[InstalledUnit]] = {}
    for u in units:
        if u.criticality is not None and u.criticality not in range(1, 6):
            raise ValueError(f"criticality must be 1-5, got {u.criticality!r} for device {u.device_id}")
        _status(u.lifecycle_status)
        base, series = normalize_catalog_number(u.raw_catalog_number)
        if base:
            groups.setdefault((base, series), []).append(u)

    stock = sorted(shelf, key=lambda s: (s.raw_catalog_number, s.manufacturer or "", s.quantity, s.description or ""))
    items: list[StoreroomItem] = []
    for s in stock:
        if s.quantity < 0:
            raise ValueError(f"shelf quantity must be >= 0, got {s.quantity} for {s.raw_catalog_number}")
        base, series = normalize_catalog_number(s.raw_catalog_number)
        items.append(StoreroomItem(catalog_number=base, raw_catalog_number=s.raw_catalog_number, series=series,
                                   description=s.description, manufacturer=s.manufacturer, qty_on_hand=s.quantity,
                                   bin_location=None, min_qty=None, unit_cost=None))

    keys = sorted(groups, key=lambda k: (k[0], k[1] or ""))
    vendors = {k: _vendor(groups[k]) for k in keys}
    reps = [Device(name=_display(*k), catalog_number=k[0], series=k[1], raw_catalog_number=_display(*k),
                   vendor=vendors[k], firmware=None, parent=None, slot=None, address=None, keying=None)
            for k in keys]
    matches = match_installed_base(reps, items)

    recs: list[SpareRecommendation] = []
    for key, rep, m in zip(keys, reps, matches):
        recs.append(_recommend(key, groups[key], rep, m, items, today, p, pp))

    rank = {b: i for i, b in enumerate(PRIORITY_ORDER)}
    recs.sort(key=lambda r: (rank[r.priority], -r.priority_points, -r.shortfall, r.catalog_number))
    by_priority = {b: 0 for b in PRIORITY_ORDER}
    for r in recs:
        by_priority[r.priority] += 1
    totals = SparesTotals(lines=len(recs), installed=sum(r.installed_qty for r in recs),
                          on_shelf=sum(r.on_shelf for r in recs), target=sum(r.target_qty for r in recs),
                          shortfall=sum(r.shortfall for r in recs), by_priority=by_priority)
    return SparesReport(items=recs, totals=totals, policy_version=p.version, as_of=today)


def _vendor(group: list[InstalledUnit]) -> str:
    counts: dict[str, int] = {}
    for u in group:
        if u.vendor:
            counts[u.vendor] = counts.get(u.vendor, 0) + 1
    return min(counts, key=lambda v: (-counts[v], v)) if counts else ""


def _recommend(key, group: list[InstalledUnit], rep: Device, m, items: list[StoreroomItem], today: date,
               p: SparesPolicy, pp: dict) -> SpareRecommendation:
    base, series = key
    v = p.version
    reasons: list[str] = []
    ordered = sorted(group, key=lambda u: u.device_id)

    installed = len(group)
    machines = len({u.machine_id for u in group})
    target = _tier(installed, p.base_target, "min_installed", "target")
    reasons.append(f"{installed} installed on {_plural(machines, 'machine')} across the plant: base target "
                   f"{target} (source: installed base; policy {v} base_target)")

    crits = [u.criticality for u in group if u.criticality is not None]
    max_crit = max(crits) if crits else None
    crit = max_crit if max_crit is not None else NEUTRAL_CRITICALITY
    add = p.criticality_add[crit]
    target += add
    crit_text = f"highest machine criticality {crit}/5" if max_crit is not None else \
        f"machine criticality not set, treated as {NEUTRAL_CRITICALITY}/5"
    reasons.append(f"{crit_text}: +{add} (source: machine records; policy {v} criticality_add)")

    worst = max(ordered, key=lambda u: LIFECYCLE_RANK[_status(u.lifecycle_status)])  # first device wins ties
    status = _status(worst.lifecycle_status)
    url = worst.lifecycle_source_url
    add = p.lifecycle_add[status]
    target += add
    if status == "unknown":
        reasons.append(f"lifecycle status not known: +{add} (source: no confirmed lifecycle record; "
                       f"policy {v} lifecycle_add)")
    else:
        reasons.append(f"lifecycle status is {status.replace('_', ' ')}: +{add} "
                       f"(source: {url or 'confirmed lifecycle record'}; policy {v} lifecycle_add)")

    histories = [u.failures for u in ordered if u.failures is not None]
    failures = sum(h.failures for h in histories)
    if histories:
        months = max(h.window_months for h in histories)
        add = _tier(failures, p.failure_add, "min_failures", "add")
        target += add
        cites = [c for h in histories for c in h.citations]
        reasons.append(f"{_plural(failures, 'failure work order')} in the last {months} months: +{add} "
                       f"(source: {_cited_failures(cites)}; policy {v} failure_add)")

    cap = p.max_per_installed * installed
    if target > cap:
        target = cap
        reasons.append(f"capped at {cap} ({p.max_per_installed} per installed unit) "
                       f"(source: policy {v} max_per_installed)")

    on_shelf = m.qty_available if m.match_type == "exact" else 0
    mismatch = m.mismatch_qty if m.match_type == "series_mismatch" else 0
    if on_shelf:
        reasons.append(f"{on_shelf} exact spare(s) on the shelf (source: storeroom import, exact match on "
                       "catalog number and series)")
    elif mismatch:
        other = ", ".join(s or "none" for s in m.mismatch_series)
        reasons.append(f"{mismatch} on the shelf only in series {other}; counted as zero, a different series "
                       "is not a spare until a rule verdict says so (source: storeroom import, exact match rule)")
    else:
        reasons.append("no exact spare on the shelf (source: storeroom import)")
    shortfall = max(0, target - on_shelf)

    ltb = min((u.last_time_buy for u in group if u.last_time_buy), default=None)
    ltb_soon = False
    ltb_passed = False
    if ltb is not None:
        ltb_src = next((u.lifecycle_source_url for u in ordered if u.last_time_buy == ltb and u.lifecycle_source_url),
                       None) or "confirmed lifecycle record"
        days = (ltb - today).days
        if days < 0:
            ltb_passed = ltb_soon = True
            reasons.append(f"last-time-buy date passed on {ltb.isoformat()} (source: {ltb_src})")
        else:
            ltb_soon = days <= p.last_time_buy_window_days
            reasons.append(f"last-time-buy date {ltb.isoformat()} is in {_plural(days, 'day')} (source: {ltb_src})")

    points = 0
    if shortfall:
        points += int(pp["criticality"][crit])
        points += int(pp["lifecycle"][status])
        points += int(pp["nothing_on_shelf"] if on_shelf == 0 else pp["partial_shelf"])
        if ltb_soon:
            points += int(pp["last_time_buy_soon"])
        if failures:
            points += _tier(failures, pp["failures"], "min_failures", "points")
        priority: Priority = "low"
        for b in BANDS:  # ordered low -> critical
            if points >= p.bands[b]:
                priority = b  # type: ignore[assignment]
    else:
        priority = "covered"

    needs_migration = status == "discontinued" or ltb_passed
    if not shortfall:
        action = "Covered"
    elif ltb_passed:
        action = LTB_PASSED_ACTION
    elif status == "discontinued":
        action = DISCONTINUED_ACTION
    elif ltb is not None and ltb_soon:
        action = f"Buy {shortfall} before the last-time-buy date {ltb.isoformat()}"
    else:
        action = f"Buy {shortfall}"

    description = next((i.description for i in items
                        if i.catalog_number == base and i.series == series and i.description), None)
    return SpareRecommendation(
        catalog_number=_display(base, series), base_catalog_number=base, series=series, vendor=rep.vendor,
        description=description, installed_qty=installed, machines=machines, max_criticality=max_crit,
        lifecycle_status=status, lifecycle_source_url=url, last_time_buy=ltb, failures=failures,
        on_shelf=on_shelf, mismatch_on_shelf=mismatch, target_qty=target, shortfall=shortfall,
        priority=priority, priority_points=points, action=action, reasons=reasons,
        migration_device_id=worst.device_id if needs_migration else None)


__all__ = [
    "DISCONTINUED_ACTION", "LTB_PASSED_ACTION", "POLICY_FILE", "PRIORITY_ORDER", "InstalledUnit", "Priority",
    "ShelfStock", "SpareRecommendation", "SparesPolicy", "SparesReport", "SparesTotals",
    "default_spares_policy", "load_spares_policy", "recommend_spares",
]
