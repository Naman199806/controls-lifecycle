"""Where thresholds come from. Fixed arithmetic; each function returns the number AND its cited source."""
from __future__ import annotations

import math
from typing import Optional, Sequence

from .model import Source

VERSION = "live-alerts-1.0.0"
HISTORY_WEEKS = 4
MIN_STOPS_FOR_P90 = 5                  # fewer past stops than this and the line's default applies (nothing is guessed)
DEFAULT_STOP_MINUTES = 15.0
OEE_WINDOW_MINUTES = 30
REPEAT_FAULT_COUNT = 3
QUIET_TAG_MINUTES = 10
PUSH_SOURCE = "Racklore live alert rules " + VERSION + " (packages/rules/src/rules/live_alerts)"


def p90(values: Sequence[float]) -> Optional[float]:
    """Nearest-rank 90th percentile (the value at rank ceil(0.9 n)); None for no data."""
    xs = sorted(v for v in values if v is not None and v >= 0)
    if not xs:
        return None
    return xs[max(1, math.ceil(0.9 * len(xs))) - 1]


def stop_threshold(past_minutes: Sequence[float], *, default_minutes: float = DEFAULT_STOP_MINUTES,
                   reason: str = "this stop reason") -> tuple[float, Source]:
    """Usual longest stop for a reason: p90 of the last 4 weeks, or the line default with too little history."""
    xs = [m for m in past_minutes if m > 0]
    if len(xs) >= MIN_STOPS_FOR_P90:
        v = p90(xs)
        assert v is not None
        return v, Source("LIVE-STOP-1", f"90th percentile of {len(xs)} stops for {reason} in the last "
                                        f"{HISTORY_WEEKS} weeks ({v:.0f} min)")
    return default_minutes, Source("LIVE-STOP-1", f"Line default of {default_minutes:.0f} min: only {len(xs)} past stops "
                                                  f"for {reason} in the last {HISTORY_WEEKS} weeks (need {MIN_STOPS_FOR_P90})")
