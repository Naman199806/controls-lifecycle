"""The clean stream a PLC publishes for one simulated line: State, GoodCount, RejectCount and Speed (parts a minute)."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Optional

from plantsim.line import GroundTruth

TAGS = ("State", "GoodCount", "RejectCount", "Speed")


@dataclass(frozen=True)
class RawReading:
    ts: datetime                                 # what the PLC stamped
    value: Any                                   # None = Bad quality
    received_at: Optional[datetime] = None       # what the collector's clock said on arrival

    def with_ts(self, ts: datetime) -> "RawReading":
        return replace(self, ts=ts)


def clean_streams(truth: GroundTruth) -> dict[str, list[RawReading]]:
    out: dict[str, list[RawReading]] = {t: [] for t in TAGS}
    rate = truth.spec.rate_per_min
    for e in truth.events:
        if e.kind == "count" and e.good is not None:
            out["GoodCount"].append(RawReading(e.ts, e.good, e.ts))
            out["RejectCount"].append(RawReading(e.ts, e.reject, e.ts))
    for s in truth.segments:
        out["State"].append(RawReading(s.start, s.state, s.start))
        out["Speed"].append(RawReading(s.start, rate if s.state == "running" else 0.0, s.start))
    return out
