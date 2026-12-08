"""Plan a batch (dedupe, resume, limit, cost) and run it part by part under the budget."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional, TextIO

from ai.evals.cost import Price

from scripts.catalog_bootstrap.budget import Budget, BudgetExceeded, part_cost_bounds
from scripts.catalog_bootstrap.checkpoint import Checkpoint
from scripts.catalog_bootstrap.seeds import SeedPart
from scripts.catalog_bootstrap.sources import VendorSources, candidate_urls

# research(part, urls) -> the refresh_lifecycle_into_review job result
Research = Callable[[SeedPart, list[str]], dict]


@dataclass
class PlanItem:
    part: SeedPart
    urls: list[str]
    expected_usd: float
    worst_case_usd: float


@dataclass
class Plan:
    items: list[PlanItem] = field(default_factory=list)
    skipped_confirmed: int = 0
    skipped_done: int = 0
    over_limit: int = 0

    @property
    def expected_usd(self) -> float:
        return sum(i.expected_usd for i in self.items)

    @property
    def worst_case_usd(self) -> float:
        return sum(i.worst_case_usd for i in self.items)


def build_plan(parts: list[SeedPart], *, sources: dict[str, VendorSources], price: Price,
               confirmed: set[tuple[str, str]], done: set[str], limit: Optional[int]) -> Plan:
    """``confirmed``: (vendor, base catalog number) already in the catalog. ``done``: checkpoint keys."""
    plan = Plan()
    for part in parts:
        if (part.vendor, part.catalog_number) in confirmed:
            plan.skipped_confirmed += 1
            continue
        if part.key in done:
            plan.skipped_done += 1
            continue
        if limit is not None and len(plan.items) >= limit:
            plan.over_limit += 1
            continue
        urls = candidate_urls(sources, part)
        expected, worst = part_cost_bounds(len(urls), part.catalog_number, part.vendor, price)
        plan.items.append(PlanItem(part, urls, expected, worst))
    return plan


def format_plan(plan: Plan, *, max_spend_usd: Optional[float], dry_run: bool = True,
                already_spent_usd: float = 0.0) -> str:
    families = Counter((i.part.vendor, i.part.family) for i in plan.items)
    lines = [("DRY RUN (nothing fetched, no model calls; add --yes-spend to run)" if dry_run
              else "RUN"),
             f"{len(plan.items)} parts to research"
             f" (skipped: {plan.skipped_confirmed} already confirmed, {plan.skipped_done} done in checkpoint,"
             f" {plan.over_limit} over --limit)"]
    for (vendor, family), n in sorted(families.items()):
        lines.append(f"  {vendor:<20} {family:<28} {n:>4}")
    categories = Counter(i.part.category or "uncategorized" for i in plan.items)
    if categories:
        lines.append("By category: " + ", ".join(f"{c} {n}" for c, n in sorted(categories.items())))
    no_src = sum(1 for i in plan.items if not i.urls)
    if no_src:
        lines.append(f"  {no_src} parts have no source URL template and will be recorded as no_sources")
    lines.append(f"Estimated model cost: ${plan.expected_usd:.2f} expected, ${plan.worst_case_usd:.2f} worst case")
    cap = "not set" if max_spend_usd is None else f"${max_spend_usd:.2f}"
    lines.append(f"Spend cap: {cap} (already spent in this checkpoint: ${already_spent_usd:.2f})")
    return "\n".join(lines)


@dataclass
class Summary:
    counts: Counter = field(default_factory=Counter)
    stopped_reason: Optional[str] = None
    spent_usd: float = 0.0

    @property
    def queued_for_review(self) -> int:
        return self.counts["proposed"] + self.counts["queued_unverified"]


def outcome_of(result: dict) -> str:
    if result.get("extraction_id"):
        return "proposed" if result.get("verified") else "queued_unverified"
    if result.get("proposal_status") == "insufficient_sources":
        return "no_sources"
    return "nothing_found"


def run_plan(plan: Plan, *, research: Research, budget: Budget, checkpoint: Checkpoint,
             out: Optional[TextIO] = None) -> Summary:
    summary = Summary()
    start_spent = budget.spent_usd
    total = len(plan.items)
    for n, item in enumerate(plan.items, start=1):
        part = item.part
        if not budget.can_afford(item.worst_case_usd):
            summary.stopped_reason = "budget"
            break
        before = budget.spent_usd
        record = {"key": part.key, "vendor": part.vendor, "catalog_number": part.catalog_number,
                  "family": part.family}
        try:
            result = research(part, item.urls)
        except BudgetExceeded:
            summary.stopped_reason = "budget"
            break
        except Exception as exc:  # noqa: BLE001 - one bad part never stops the batch
            record.update(outcome="failed", error=type(exc).__name__, extraction_id=None, verified=False)
        else:
            record.update(outcome=outcome_of(result), extraction_id=result.get("extraction_id"),
                          verified=bool(result.get("verified")),
                          proposal_status=result.get("proposal_status"))
        record["cost_usd"] = round(budget.spent_usd - before, 6)
        record["at"] = datetime.now(timezone.utc).isoformat()
        checkpoint.append(record)
        summary.counts[record["outcome"]] += 1
        if out is not None:
            print(f"[{n}/{total}] {part.vendor} {part.catalog_number}: {record['outcome']}"
                  f" (${record['cost_usd']:.4f}, total ${budget.spent_usd:.4f})", file=out)
    summary.spent_usd = budget.spent_usd - start_spent
    return summary
