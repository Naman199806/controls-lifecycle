"""The weekly line (brief 290, point 3): what a person did with their alerts this week.

Only a person's own choices are stored (``store.inbox_state``), so the line counts alerts they handled, not every alert
that fired: acted on (acknowledged), snoozed, or marked not useful. Alerts per person per hour is the 240 health page.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Handled:
    acknowledged: int
    snoozed: int
    not_useful: int

    @property
    def total(self) -> int:
        return self.acknowledged + self.snoozed + self.not_useful


def weekly_line(h: Handled) -> str:
    if h.total == 0:
        return "No alerts handled this week."
    pct = round(100 * h.acknowledged / h.total)
    parts = [f"{h.acknowledged} acted on ({pct}%)"]
    if h.snoozed:
        parts.append(f"{h.snoozed} snoozed")
    if h.not_useful:
        parts.append(f"{h.not_useful} not useful")
    return f"{h.total} alerts handled this week: " + ", ".join(parts) + "."


def usefulness_pct(not_useful: int, handled: int) -> float:
    """Share of handled alerts nobody called not useful (feeds the alert-quality numbers, brief 240)."""
    return 100.0 if handled == 0 else round(100 * (1 - not_useful / handled), 1)
