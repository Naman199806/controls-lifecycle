"""Ground truth versus what the API stored. Deterministic, no network.

A stop in the truth is matched to the stored stops that overlap it. It is *lost* if nothing overlaps it, *deviating*
if it is stored with the wrong start, end or reason, and *duplicated* if it is stored more than once. Stored stops
that match no true stop are *extra*. A scenario can declare gap windows: time in which the plant data legitimately
did not reach us (a cable pulled, a PLC restarting). A stop that lies entirely inside a gap is "missing, as expected"
(marked as missing, never filled in); a stop that starts inside a gap may be stored starting late, up to the end of
the gap. Nothing else is forgiven.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Sequence

Window = tuple[datetime, datetime]


@dataclass(frozen=True)
class StoredStop:
    start: datetime
    end: datetime
    reason_code: Optional[str] = None
    state: Optional[str] = None


@dataclass(frozen=True)
class TrueStop:
    start: datetime
    end: datetime
    reason_code: Optional[str] = None


@dataclass
class StopComparison:
    truth: int = 0
    stored: int = 0
    matched: int = 0
    lost: list[str] = field(default_factory=list)
    missing_in_gap: list[str] = field(default_factory=list)
    late_in_gap: list[str] = field(default_factory=list)
    deviating: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.lost or self.deviating or self.duplicates or self.extra)

    def summary(self) -> str:
        parts = [f"{self.matched}/{self.truth} true stops stored"]
        for name in ("lost", "missing_in_gap", "late_in_gap", "deviating", "duplicates", "extra"):
            v = getattr(self, name)
            if v:
                parts.append(f"{len(v)} {name.replace('_', ' ')}: " + "; ".join(v[:3]) + (" ..." if len(v) > 3 else ""))
        return ", ".join(parts)


def _t(d: datetime) -> str:
    return d.strftime("%H:%M:%S")


def _inside(a: datetime, b: datetime, w: Window) -> bool:
    return w[0] <= a and b <= w[1]


def compare_stops(truth: Sequence[TrueStop], stored: Sequence[StoredStop], *, tol_s: float = 5.0,
                  gaps: Sequence[Window] = (), shift_s: float = 0.0, check_reason: bool = True) -> StopComparison:
    tol, shift = timedelta(seconds=tol_s), timedelta(seconds=shift_s)
    res = StopComparison(truth=len(truth), stored=len(stored))
    used: set[int] = set()
    for t in sorted(truth, key=lambda x: x.start):
        ts, te = t.start + shift, t.end + shift
        cands = [i for i, s in enumerate(stored) if s.start < te + tol and s.end > ts - tol]
        label = f"{_t(t.start)}-{_t(t.end)} {t.reason_code or 'idle'}"
        gap = next((w for w in gaps if w[0] - tol <= t.start and t.start <= w[1]), None)
        if not cands:
            if gap is not None or any(_inside(t.start, t.end, w) for w in gaps):
                res.missing_in_gap.append(label)
            else:
                res.lost.append(label)
            continue
        used.update(cands)
        best = min(cands, key=lambda i: abs(stored[i].start - ts))
        s = stored[best]
        late = s.start - ts
        end_off = abs(s.end - te)
        start_ok = abs(late) <= tol or (gap is not None and timedelta(0) <= late <= gap[1] - gap[0] + tol)
        end_ok = end_off <= tol or any(w[0] - tol <= t.end <= w[1] + tol for w in gaps)
        reason_ok = (not check_reason) or (s.reason_code or None) == (t.reason_code or None) or \
            (gap is not None and late > tol)               # a late start inside a gap may not have its reason
        if not (start_ok and end_ok and reason_ok):
            why = []
            if not start_ok:
                why.append(f"start off by {late.total_seconds():+.0f}s")
            if not end_ok:
                why.append(f"end off by {(s.end - te).total_seconds():+.0f}s")
            if not reason_ok:
                why.append(f"reason {s.reason_code!r} not {t.reason_code!r}")
            res.deviating.append(f"{label} ({', '.join(why)})")
        else:
            res.matched += 1
            if abs(late) > tol:
                res.late_in_gap.append(f"{label} (start {late.total_seconds():+.0f}s)")
        if len(cands) > 1:
            res.duplicates.append(f"{label} stored {len(cands)} times")
    for i, s in enumerate(stored):
        if i not in used:
            res.extra.append(f"{_t(s.start)}-{_t(s.end)} {s.reason_code or 'idle'}")
    return res


def stopped_seconds(stops: Sequence[tuple[datetime, datetime]], start: datetime, end: datetime,
                    exclude: Sequence[Window] = ()) -> tuple[float, float]:
    """(stopped, observed) seconds in [start, end), leaving out the exclude windows from both."""
    cuts = sorted((max(a, start), min(b, end)) for a, b in exclude if b > start and a < end)
    merged: list[list[datetime]] = []
    for a, b in cuts:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    observed = (end - start).total_seconds() - sum((b - a).total_seconds() for a, b in merged)
    stopped = 0.0
    for a, b in stops:
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        stopped += (b - a).total_seconds()
        for ca, cb in merged:
            stopped -= max(0.0, (min(b, cb) - max(a, ca)).total_seconds())
    return stopped, observed


def availability(stops: Sequence[tuple[datetime, datetime]], start: datetime, end: datetime,
                 exclude: Sequence[Window] = ()) -> float:
    stopped, observed = stopped_seconds(stops, start, end, exclude)
    return 1.0 if observed <= 0 else 1.0 - stopped / observed


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    expected_gap: str = ""         # the documented, expected difference (empty = none)

    def to_json(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "expected_gap": self.expected_gap}


def check_stops(name: str, truth: Sequence[TrueStop], stored: Sequence[StoredStop], **kw) -> Check:
    c = compare_stops(truth, stored, **kw)
    gap = ""
    if c.missing_in_gap or c.late_in_gap:
        gap = (f"{len(c.missing_in_gap)} stop(s) fell inside the outage and are marked missing, never filled in; "
               f"{len(c.late_in_gap)} started inside it and are stored starting when data returned")
    return Check(name, c.ok, c.summary(), gap)


def check_availability(name: str, truth: float, stored: float, *, points: float = 1.0) -> Check:
    diff = abs(truth - stored) * 100
    return Check(name, diff <= points, f"truth {truth * 100:.2f}% stored {stored * 100:.2f}% (off by {diff:.2f} points, "
                                       f"allowed {points:g})")


def check_count(name: str, truth: int, stored: int, *, allowed_missing: int = 0, points: float = 1.0) -> Check:
    diff = truth - stored
    pct = abs(diff) / truth * 100 if truth else 0.0
    ok = (0 <= diff <= allowed_missing) or pct <= points
    gap = f"up to {allowed_missing} parts made while the PLC was not readable cannot be counted" if allowed_missing else ""
    return Check(name, ok, f"truth {truth} stored {stored} (short by {diff}, {pct:.2f}%)", gap if diff > 0 and pct > points else "")


__all__ = ["Check", "StopComparison", "StoredStop", "TrueStop", "Window", "availability", "check_availability",
           "check_count", "check_stops", "compare_stops", "stopped_seconds"]
