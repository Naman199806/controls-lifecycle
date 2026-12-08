"""Downsample a series for a chart without hiding spikes: min/max per bucket, plus required points."""
from __future__ import annotations

from collections.abc import Iterable, Sequence


def downsample(values: Sequence[float], max_points: int, keep: Iterable[int] = ()) -> list[int]:
    """Indices (sorted) of the points to draw. Each bucket keeps its lowest and highest value, the
    first and last points are always kept, and so is every index in `keep` (e.g. flagged samples)."""
    n = len(values)
    if n == 0:
        return []
    if n <= max_points:
        return list(range(n))
    out = {0, n - 1, *(i for i in keep if 0 <= i < n)}
    buckets = max(1, (max_points - 2) // 2)
    size = n / buckets
    for b in range(buckets):
        lo, hi = int(b * size), min(n, int((b + 1) * size))
        if lo >= hi:
            continue
        chunk = range(lo, hi)
        out.add(min(chunk, key=values.__getitem__))
        out.add(max(chunk, key=values.__getitem__))
    return sorted(out)


__all__ = ["downsample"]
