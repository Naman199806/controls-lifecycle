"""Is the collector still being given values? (brief 333)

A link that answers says nothing about a subscription: it can be dead while ``Source.check`` passes. Two rules, both on
the monotonic clock so a moved PC clock cannot fool them, and neither compares timestamps across clocks:

* ``compare`` (sources with a direct read): a tag whose current value differs from the last one delivered, and for which
  nothing at all arrives for ``grace_s``, is not being delivered. A constant tag never differs, so it never trips this.
* ``silent`` (sources whose read only repeats what was delivered, i.e. MQTT): every tag that normally changes has been
  quiet longer than any of them ever was (at least ``quiet_floor_s``). It fires once until something arrives again.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from collector.sources.base import Value

MIN_CHANGES = 5            # value changes before a tag counts as one that normally changes
QUIET_FACTOR = 3.0         # times the longest quiet spell it ever had


@dataclass
class _Tag:
    value: Any = None
    ts: Any = None
    at: Optional[float] = None          # monotonic time of the last delivery
    changes: int = 0
    longest: float = 0.0                # longest wait between two deliveries
    suspect_since: Optional[float] = None


def _usable(v: Value) -> bool:
    return v.good and not (isinstance(v.value, float) and not math.isfinite(v.value))


class DeliveryWatch:
    def __init__(self, *, clock: Callable[[], float], grace_s: float = 10.0, quiet_floor_s: float = 600.0,
                 quiet_after_s: float = 120.0) -> None:
        self._clock = clock
        self.grace_s, self.quiet_floor_s, self.quiet_after_s = grace_s, quiet_floor_s, quiet_after_s
        self._tags: dict[str, _Tag] = {}
        self._last = clock()            # last delivery, or the first subscription
        self._fired = False
        self._any = False

    def subscribed(self, addresses: Sequence[str]) -> None:
        """A (new) subscription to these addresses. What was delivered before is kept."""
        self._tags = {a: self._tags.get(a) or _Tag() for a in addresses}
        for t in self._tags.values():
            t.suspect_since = None
        if not self._any:
            self._last = self._clock()

    def delivered(self, v: Value) -> None:
        t = self._tags.get(v.address)
        if t is None:
            return
        if t.at is not None and v.ts == t.ts and v.value == t.value:
            return                      # sent again (retained, or a new subscription's first values): nothing new
        now = self._clock()
        if t.at is not None:
            t.longest = max(t.longest, now - t.at)
            if v.value != t.value:
                t.changes += 1
        t.value, t.ts, t.at, t.suspect_since = v.value, v.ts, now, None
        self._last, self._fired, self._any = now, False, True

    def compare(self, current: Sequence[Value]) -> Optional[str]:
        """``current`` is a direct read of the subscribed addresses. Why delivery has stopped, or None."""
        now = self._clock()
        stuck: list[str] = []
        for v in current:
            t = self._tags.get(v.address)
            if t is None or not _usable(v):
                continue
            behind = t.at is None or (v.value != t.value and v.ts != t.ts
                                      and (v.ts > t.ts or now - t.at >= self.grace_s))
            if behind and t.suspect_since is None:
                t.suspect_since = now
            elif t.suspect_since is not None and now - t.suspect_since >= self.grace_s:
                stuck.append(v.address)
        if not stuck:
            return None
        return (f"the server holds newer values than were delivered for {len(stuck)} tag(s), first {stuck[0]}; "
                f"nothing arrived for them in {self.grace_s:g} s")

    def silent(self) -> Optional[str]:
        now = self._clock()
        normal = [t for t in self._tags.values() if t.changes >= MIN_CHANGES]
        if self._fired or not normal:
            return None
        allowed = max(self.quiet_floor_s, QUIET_FACTOR * max(t.longest for t in normal))
        quiet = now - self._last
        if quiet <= allowed:
            return None
        self._fired = True
        return (f"no new value from any of {len(normal)} tag(s) that normally change for {quiet:.0f} s "
                f"(the longest quiet before was {max(t.longest for t in normal):.0f} s)")

    def quiet_for(self) -> Optional[float]:
        """Seconds since anything was delivered, once that is more than ``quiet_after_s``; else None."""
        quiet = self._clock() - self._last
        return quiet if self._tags and quiet > self.quiet_after_s else None


__all__ = ["DeliveryWatch"]
