"""Shared shapes for the ingest guards (brief 292): a reading, a guard that fired, and the log that collects them."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Optional

Severity = Literal["note", "problem"]

# code -> (guard, title, the fixed rule it applies). Shown on the data-quality page, so the wording is plain.
GUARDS: dict[str, tuple[str, str, str]] = {
    "counter_rollover": ("counters", "Counter wrapped around",
                         "A counter near its 16- or 32-bit maximum that drops to near zero has wrapped: the wrap is counted as production."),
    "counter_reset": ("counters", "Counter reset to zero",
                      "A counter that falls to 10 % of its last value or less was reset (shift reset or PLC restart): only what it shows after the reset is counted."),
    "counter_backwards": ("counters", "Counter went backwards",
                          "A counter that falls but is neither a wrap nor a reset is not counted (no negative production) and is a problem to check."),
    "counter_jump": ("counters", "Implausible jump held back",
                     "A step larger than the line's top speed allows for that time is not counted as production."),
    "clock_drift_corrected": ("time", "Device clock corrected",
                              "When the median of device time minus collector time is 30 s or more, every stamp is moved by that much."),
    "duplicate_dropped": ("time", "Duplicate reading dropped",
                          "A reading with the same time and value as one already kept is dropped, so receiving it twice changes nothing."),
    "out_of_order": ("time", "Late reading put back in order",
                     "Readings are ordered by their source time, so a late arrival lands where it happened."),
    "local_time_ambiguous": ("time", "Repeated local hour resolved",
                             "A local time without a zone that falls in the hour that repeats at the autumn clock change is read as the first pass, then the second when the series would go back."),
    "local_time_missing": ("time", "Skipped local hour moved forward",
                           "A local time without a zone inside the hour that does not exist at the spring clock change is moved forward by that hour."),
    "value_suspect": ("units", "Value outside its physical range",
                      "A value outside the tag's physical range (after its scale) is held as suspect and not used."),
    "gap_unknown": ("gaps", "Data missing, shown as unknown",
                    "No reading for more than three usual intervals: the time is unknown, never stopped and never running."),
    "counts_in_gap": ("gaps", "Counts across a gap not attributed",
                      "The counter step that spans a gap cannot be placed in time, so it is reported, not added to the shift."),
}


@dataclass(frozen=True)
class Reading:
    ts: datetime
    value: Any                                   # a number, text, or None (the source said Bad)
    received_at: Optional[datetime] = None


@dataclass(frozen=True)
class Fired:
    code: str
    ts: datetime
    tag: str
    reason: str                                  # a short machine-readable reason (shift_reset, restart, 16_bit ...)
    detail: str                                  # plain words
    severity: Severity = "note"
    amount: Optional[float] = None               # parts, seconds or readings, whichever the code is about

    @property
    def guard(self) -> str:
        return GUARDS[self.code][0]

    @property
    def title(self) -> str:
        return GUARDS[self.code][1]

    @property
    def rule(self) -> str:
        return GUARDS[self.code][2]


@dataclass
class GuardLog:
    fired: list[Fired] = field(default_factory=list)

    def add(self, code: str, ts: datetime, tag: str, reason: str, detail: str, *, severity: Severity = "note",
            amount: Optional[float] = None) -> None:
        if code not in GUARDS:
            raise KeyError(code)
        self.fired.append(Fired(code, ts, tag, reason, detail, severity, amount))

    def extend(self, other: "GuardLog") -> None:
        self.fired.extend(other.fired)

    def counts(self) -> dict[str, int]:
        return dict(Counter(f.code for f in self.fired))

    def codes(self) -> set[str]:
        return {f.code for f in self.fired}

    def reasons(self, code: str) -> list[str]:
        return [f.reason for f in self.fired if f.code == code]


def health_rows(log: GuardLog) -> list[dict]:
    """One row per guard code that fired, for the data-quality page: what, how often, first and last time, the rule."""
    rows = []
    for code in sorted(log.codes(), key=lambda c: (list(GUARDS).index(c))):
        fs = sorted((f for f in log.fired if f.code == code), key=lambda f: f.ts)
        rows.append({"code": code, "guard": fs[0].guard, "title": fs[0].title, "rule": fs[0].rule,
                     "count": len(fs), "severity": "problem" if any(f.severity == "problem" for f in fs) else "note",
                     "first": fs[0].ts.isoformat().replace("+00:00", "Z"), "last": fs[-1].ts.isoformat().replace("+00:00", "Z"),
                     "tags": sorted({f.tag for f in fs}), "reasons": sorted({f.reason for f in fs}), "latest_detail": fs[-1].detail})
    return rows
