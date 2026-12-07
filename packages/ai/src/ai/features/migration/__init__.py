"""Migration copilot: rank replacement candidates for an obsolete device and write a plan.

Compatibility is decided by the rules engine (``rules.evaluate_replacement``) *before* this
feature runs; verdicts arrive here as data. This feature only ranks deterministically and
asks the LLM to explain. A post-check rejects any plan that calls a non-compatible
candidate "compatible".
"""

from ai.features.migration.plan import (
    MigrationCandidate,
    MigrationPlan,
    RankedOption,
    deterministic_plan,
    find_overclaims,
    plan_migration,
    rank_candidates,
)

__all__ = [
    "MigrationCandidate",
    "MigrationPlan",
    "RankedOption",
    "deterministic_plan",
    "find_overclaims",
    "plan_migration",
    "rank_candidates",
]
