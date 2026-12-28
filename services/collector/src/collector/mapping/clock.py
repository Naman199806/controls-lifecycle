"""The difference between when a value arrived and the time it carries, per source (brief 366).

Only a fresh change from a live subscription is counted. Left out: the first value of each address after subscribing
(a snapshot, unchanged for who knows how long), everything for SETTLE_S after (re)subscribing (a queue or a broker's
backlog being handed over), and values the source itself marks as not live (historical, stamped by this PC). The
server's rule (``rules.source_clock``) decides what the numbers mean. Nothing here changes a value or sets a clock.
"""
from __future__ import annotations

import statistics
from typing import Any

from collector.sources.base import Value

SETTLE_S = 10.0
STRETCH_S = 10.0
WINDOW_S = 900.0
MAX_ADDRESSES = 5_000


class ClockMeter:
    def __init__(self, method: str) -> None:
        self.method = method                     # subscription | query | none (the source sends no time of its own)
        self._seen: set[str] = set()
        self._from = 0.0                         # monotonic: nothing counts before this
        self._stretches: dict[int, list[float]] = {}     # stretch -> [smallest difference, values]

    def hold(self, mono: float) -> None:
        """The subscription is starting again (or the link was lost): what arrives next may be old."""
        self._seen.clear()
        self._from = mono + SETTLE_S

    def note(self, v: Value, received: float, mono: float) -> None:
        """`received` is the arrival in epoch seconds on the server's clock."""
        if not v.live or not v.good:
            return
        if v.address not in self._seen:
            if len(self._seen) < MAX_ADDRESSES:
                self._seen.add(v.address)
            return
        if mono < self._from:
            return
        d = received - v.ts.timestamp()
        got = self._stretches.get(int(mono // STRETCH_S))
        if got is None:
            self._stretches[int(mono // STRETCH_S)] = [d, 1]
            self._drop(mono)
        else:
            got[0] = min(got[0], d)
            got[1] += 1

    def _drop(self, mono: float) -> None:
        old = int((mono - WINDOW_S) // STRETCH_S)
        for k in [k for k in self._stretches if k <= old]:
            del self._stretches[k]

    def report(self, mono: float) -> dict[str, Any]:
        self._drop(mono)
        keys = sorted(self._stretches)
        lows = sorted(self._stretches[k][0] for k in keys)
        return {"method": self.method, "values": int(sum(self._stretches[k][1] for k in keys)), "buckets": len(keys),
                "span_s": (keys[-1] - keys[0]) * STRETCH_S if keys else 0.0,
                "low_s": round(lows[len(lows) // 10], 1) if lows else None,
                "typical_s": round(statistics.median(lows), 1) if lows else None}


__all__ = ["ClockMeter", "SETTLE_S"]
