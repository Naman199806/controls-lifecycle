"""Is a source's clock wrong? (brief 366). Fixed rule, no LLM, no network, no clock (the caller passes ``now``).

The collector measures, per source, ``received - value time`` in seconds (its own receive time, put on the server's
clock). Only a fresh change delivered by a live subscription says anything about the source's clock: a catch-up or a
history read is old on purpose. A delay can only make a value look older, never newer.

The measurement is summarised over the last ``WINDOW`` of receiving, in 10 second stretches: ``low_s`` is the
difference of the freshest values (10th percentile of each stretch's smallest), ``typical_s`` the median of those.

The rule, with its numbers:

  ahead        ``typical_s`` <= -LIMIT_S. A value cannot arrive before it happened, so this holds for any method.
  behind       a live subscription, ``low_s`` >= LIMIT_S, and steady (``typical_s - low_s`` <= STEADY_S).
  ok           a live subscription, steady, and within LIMIT_S either way.
  jumping      a wrong clock whose difference changed by about whole hours (JUMP_S), or changed MOVES times or more,
               within HOLD (drift, a daylight saving hour, a time zone set wrong).
  cannot_tell  everything else: an older collector, a source read by query, too little heard (fewer than
               MIN_STRETCHES stretches or less than MIN_SPAN_S), or an uneven delay. Never "ok".

A reading stands for HOLD while nothing new can be told (a stopped machine sends nothing).

What it cannot see: a gateway that holds every value back by the same time and does not mark it as old looks exactly
like a clock that is behind.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

LIMIT_S = 120.0                      # the same limit data health uses for the collector's own clock
MIN_STRETCHES = 6                    # 10 s stretches in which something fresh arrived
MIN_SPAN_S = 300.0                   # first to last of them: one burst of late values is not five minutes
STEADY_S = 60.0
JUMP_S = 120.0
MOVES = 2                            # this many changes within HOLD is a clock that does not stay
HOUR_S = 3600.0
HOLD = timedelta(hours=24)

MIN_CORRECTION_S = 60.0
MAX_CORRECTION_S = 26 * HOUR_S       # further than any two time zones
MAX_BACK = timedelta(days=14)        # how far back a correction may start: the numbers from there are worked out again

WRONG = ("behind", "ahead", "jumping")


def wrong(verdict: str) -> bool:
    return verdict in WRONG


def _hint(offset: float) -> Optional[str]:
    """A difference of (nearly) whole hours is a time zone or daylight saving setting, not a clock that lost time."""
    hours = round(offset / HOUR_S)
    return "zone_or_dst" if hours and abs(offset - hours * HOUR_S) <= JUMP_S else None


def _read(m: Mapping[str, Any]) -> tuple[str, Optional[float], Optional[str]]:
    """(verdict, difference, why it cannot be told) of one measurement."""
    method, low, typical = m.get("method"), m.get("low_s"), m.get("typical_s")
    if method == "none":
        return "cannot_tell", None, "collector_time"
    enough = low is not None and typical is not None and m.get("buckets", 0) >= MIN_STRETCHES
    if enough and typical <= -LIMIT_S:
        return "ahead", float(typical), None
    if method != "subscription":
        return "cannot_tell", None, "history"
    if not enough or m.get("span_s", 0.0) < MIN_SPAN_S:
        return "cannot_tell", None, "too_few"
    if typical - low > STEADY_S:
        return "cannot_tell", None, "uneven"
    if low >= LIMIT_S:
        return "behind", float(low), None
    return "ok", float(typical), None


def judge(previous: Optional[Mapping[str, Any]], measured: Optional[Mapping[str, Any]], now: datetime) -> dict[str, Any]:
    """The source's clock after this heartbeat. `previous` is what this returned last time; `measured` is None from a
    collector that does not measure. The answer is plain JSON."""
    base: dict[str, Any] = {"verdict": "cannot_tell", "offset_s": None, "reason": None, "hint": None,
                            "method": None, "measured_at": None, "levels": []}
    if measured is None:
        return {**base, "reason": "older_collector"}
    prev = dict(previous or {})
    levels = [(at, off) for at, off in prev.get("levels") or [] if now - datetime.fromisoformat(at) <= HOLD]
    verdict, offset, reason = _read(measured)
    if offset is None:
        at = prev.get("measured_at")
        if at and prev.get("verdict") != "cannot_tell" and now - datetime.fromisoformat(at) <= HOLD:
            return {**prev, "levels": levels}
        return {**base, "reason": reason, "method": measured.get("method"), "levels": levels}
    offset = round(offset, 1)
    if not levels or abs(offset - levels[-1][1]) >= JUMP_S:
        levels.append((now.isoformat(), offset))
    levels = levels[-10:]
    hint = None
    if verdict in ("behind", "ahead"):
        hint = _hint(offset)
        before = levels[-2][1] if len(levels) > 1 else None
        step = None if before is None else _hint(offset - before)
        if len(levels) > MOVES or step:
            verdict, hint = "jumping", step or hint
    return {"verdict": verdict, "offset_s": offset, "reason": None, "hint": hint, "method": measured.get("method"),
            "measured_at": now.isoformat(), "levels": [list(x) for x in levels]}


def about(seconds: float) -> str:
    """"40 s", "7 min", "1 h 5 min": the size of a difference in round words."""
    s = abs(seconds)
    if s < 90:
        return f"{s:.0f} s"
    h, m = divmod(round(s / 60), 60)
    return f"{m} min" if not h else f"{h} h" if not m else f"{h} h {m} min"


FIX_AT_PLANT = ("At the plant: set that PLC or server to sync with your time server (NTP), and check its time zone. "
                "Racklore never sets a clock.")


def describe(label: str, verdict: str, offset: float, hint: Optional[str]) -> str:
    """One warning in plain words, with what to do (data health; the web says the same in its own words)."""
    what = (f"its clock is behind by about {about(offset)}, so its stops show too early" if verdict == "behind" else
            f"its clock is ahead by about {about(offset)}, so its stops show too late" if verdict == "ahead" else
            f"its clock keeps changing (about {about(offset)} {'behind' if offset > 0 else 'ahead'} now), so the "
            "times of its stops cannot be trusted")
    zone = " The difference is close to whole hours: look at the time zone and daylight saving settings." \
        if hint == "zone_or_dst" else ""
    return f"{label}: {what}.{zone} {FIX_AT_PLANT}"


def order_uncertain(a: datetime, a_offset: Optional[float], b: datetime, b_offset: Optional[float]) -> bool:
    """Whether which of two times came first depends on clocks that differ by more than the gap between them. An
    unknown difference counts as none: nothing is known against the order."""
    return abs((a_offset or 0.0) - (b_offset or 0.0)) > abs((b - a).total_seconds())


# ---- the correction a person accepted -------------------------------------------------------------

@dataclass(frozen=True)
class Correction:
    """Add `seconds` to the source's own times from `from_ts` up to `until_ts` (set once the clock was set right).
    Stored values are never changed: this is applied while the numbers are worked out."""
    seconds: float
    from_ts: datetime
    until_ts: Optional[datetime] = None

    def covers(self, ts: datetime) -> bool:
        return ts >= self.from_ts and (self.until_ts is None or ts < self.until_ts)

    def apply(self, ts: datetime) -> datetime:
        return ts + timedelta(seconds=self.seconds) if self.covers(ts) else ts

    def invert(self, shown: datetime) -> datetime:
        """The source's own time behind a corrected one."""
        own = shown - timedelta(seconds=self.seconds)
        return own if self.covers(own) else shown


def check_correction(seconds: float, from_ts: datetime, *, now: datetime) -> None:
    if not MIN_CORRECTION_S <= abs(seconds) <= MAX_CORRECTION_S:
        raise ValueError("a correction is between 1 minute and 26 hours")
    if from_ts.tzinfo is None:
        raise ValueError("the date needs a time zone")
    if from_ts < now - MAX_BACK:
        raise ValueError("a correction starts at most 14 days back")
    if from_ts > now.astimezone(timezone.utc) + timedelta(minutes=5):
        raise ValueError("a correction cannot start in the future")


# ---- reading stored values with a correction (the API and the daily job read them the same way) ----------

@dataclass(frozen=True)
class Read:
    address: str
    ts: datetime                 # corrected
    value: Any
    stored: datetime             # as the source sent it


def of(row: Any) -> Optional[Correction]:
    return None if row is None else Correction(seconds=row.seconds, from_ts=row.from_ts, until_ts=row.until_ts)


class Corrected:
    def __init__(self, st: Any, fix: Correction) -> None:
        self._st, self.fix = st, fix
        self._reach = timedelta(seconds=abs(fix.seconds))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._st, name)

    def _read(self, r: Any) -> Read:
        return Read(r.address, self.fix.apply(r.ts), r.value, r.ts)

    def signals_between(self, s: Any, cid: UUID, start: datetime, end: datetime, *,
                        addresses: Optional[Sequence[str]] = None) -> list[Read]:
        got = [self._read(r) for r in self._st.signals_between(s, cid, start - self._reach, end + self._reach,
                                                              addresses=addresses)]
        return sorted((r for r in got if start <= r.ts < end), key=lambda r: (r.ts, r.address))

    def last_before(self, s: Any, cid: UUID, at: datetime, addresses: Sequence[str]) -> list[Read]:
        """The newest value of each address before `at` in corrected time. Values within the correction's reach of
        `at` may land either side, so they are read and sorted here."""
        near = [self._read(r) for r in self._st.last_before(s, cid, at - self._reach, addresses)]
        near += [self._read(r) for r in self._st.signals_between(s, cid, at - self._reach, at + self._reach,
                                                                addresses=addresses)]
        # an ended or newly started correction leaves a boundary where own time and corrected time cross
        for edge in (self.fix.from_ts, self.fix.until_ts):
            if edge is not None and edge < at - self._reach:
                near += [self._read(r) for r in self._st.last_before(s, cid, edge, addresses)]
        best: dict[str, Read] = {}
        for r in near:
            if r.ts < at and (r.address not in best or r.ts > best[r.address].ts):
                best[r.address] = r
        return sorted(best.values(), key=lambda r: (r.ts, r.address))

    def gaps_between(self, s: Any, cid: UUID, start: datetime, end: datetime) -> list[Any]:
        from dataclasses import replace

        got = [replace(g, start=self.fix.apply(g.start), end=self.fix.apply(g.end))
               for g in self._st.gaps_between(s, cid, start - self._reach, end + self._reach)]
        return [g for g in got if g.end > start and g.start < end and g.end > g.start]

    def last_signal_at(self, s: Any, cid: UUID) -> Optional[datetime]:
        t = self._st.last_signal_at(s, cid)
        return None if t is None else self.fix.apply(t)

    def any_signal_between(self, s: Any, cid: UUID, start: datetime, end: datetime) -> bool:
        """Only values that are inside whichever way the correction moved them."""
        return self._st.any_signal_between(s, cid, start + self._reach, end - self._reach)

    def source_lag(self, s: Any, cid: UUID, since: datetime, enough: Optional[float] = None) -> Optional[float]:
        taken = self.fix.seconds if self.fix.until_ts is None else 0.0
        lag = self._st.source_lag(s, cid, since - self._reach, None if enough is None else enough + taken)
        return None if lag is None else lag - taken


__all__ = ["Corrected", "Read", "of", "Correction", "FIX_AT_PLANT", "about", "describe", "JUMP_S", "LIMIT_S", "MAX_BACK", "MAX_CORRECTION_S", "MIN_CORRECTION_S", "MIN_SPAN_S",
           "MIN_STRETCHES", "STEADY_S", "WRONG", "check_correction", "judge", "order_uncertain", "wrong"]
