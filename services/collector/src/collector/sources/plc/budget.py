"""Gentle-on-the-controller limits shared by every PLC driver. Defaults are safe for a running line."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class PollBudget:
    max_requests_per_s: float = 5.0     # request packets per second, per PLC
    max_tags_per_packet: int = 20       # tags / registers batched into one request
    max_connections: int = 1            # simultaneous sessions to this PLC
    backoff_initial_s: float = 1.0
    backoff_max_s: float = 60.0

    def __post_init__(self) -> None:
        if self.max_requests_per_s <= 0 or self.max_requests_per_s > 100:
            raise ValueError("max_requests_per_s must be between 0 and 100")
        if self.max_tags_per_packet < 1:
            raise ValueError("max_tags_per_packet must be >= 1")
        if not 1 <= self.max_connections <= 4:
            raise ValueError("max_connections must be 1..4")

    def chunks(self, items: Sequence[T]) -> list[list[T]]:
        n = self.max_tags_per_packet
        return [list(items[i:i + n]) for i in range(0, len(items), n)]

    def requests_per_poll(self, tags: int) -> int:
        return max(1, -(-tags // self.max_tags_per_packet))

    def load(self, tags: int, period_s: float) -> float:
        """Requests per second the configured poll adds to the PLC."""
        return self.requests_per_poll(tags) / max(period_s, 0.001)


class Throttle:
    """Spaces requests so the PLC sees at most `rate` per second, and backs off after errors."""

    def __init__(self, budget: PollBudget, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self.budget, self._clock, self._sleep = budget, clock, sleep
        self._next = 0.0
        self._failures = 0
        self._blocked_until = 0.0
        self._sem = asyncio.Semaphore(budget.max_connections)

    @property
    def failures(self) -> int:
        return self._failures

    def backoff_s(self) -> float:
        if not self._failures:
            return 0.0
        return min(self.budget.backoff_max_s, self.budget.backoff_initial_s * 2 ** (self._failures - 1))

    def failed(self) -> None:
        self._failures += 1
        self._blocked_until = self._clock() + self.backoff_s()

    def ok(self) -> None:
        self._failures = 0
        self._blocked_until = 0.0

    async def slot(self) -> None:
        """Wait for the next permitted request time (rate limit plus any error back-off)."""
        now = self._clock()
        at = max(self._next, self._blocked_until, now)
        self._next = at + 1.0 / self.budget.max_requests_per_s
        if at > now:
            await self._sleep(at - now)

    @property
    def connection(self) -> asyncio.Semaphore:
        return self._sem
