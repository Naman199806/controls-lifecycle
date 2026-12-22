"""Brief 320: a timing budget is judged the same way everywhere, so a busy runner does not turn a good PR red.

A measurement is the median of several runs. Under the limit it passes. Over the limit by 20% or less it is measured
once more, both numbers are printed, and the second one decides. Further over, it fails at once. Limits are not touched.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Callable

RUNS = 3          # runs per measurement
NEAR = 0.20       # "within 20% of the limit": worth one retry


@dataclass(frozen=True)
class Result:
    name: str
    first: float
    retry: float | None
    limit: float

    @property
    def ok(self) -> bool:
        return (self.first if self.retry is None else self.retry) <= self.limit

    def __str__(self) -> str:
        second = "" if self.retry is None else f", retry {self.retry:.0f} ms"
        return f"{self.name}: first {self.first:.0f} ms{second} (limit {self.limit:.0f} ms)"


def median_of(measure: Callable[[], float], runs: int = RUNS) -> float:
    return statistics.median(measure() for _ in range(runs))


def settle(name: str, first: float, limit: float, *, again: Callable[[], float],
           log: Callable[[str], None] = print) -> Result:
    """Judge ``first`` against ``limit``; ``again`` measures once more and is called only for a near miss."""
    if first <= limit:
        return Result(name, first, None, limit)
    near = first <= limit * (1 + NEAR)
    r = Result(name, first, again() if near else None, limit)
    log(str(r))
    return r
