"""Deterministic alarm rules (brief 282): events -> occurrences, first-out join to a stop, trained text map, ISA-18.2 KPIs.

Pure functions, no database and no AI. Alarm text comes from the HMI; a suggestion is a proposal that a person confirms
or changes (it never decides anything by itself). Read-only toward plant systems.

Sources and thresholds (all values are the defaults and can be passed in):
  * first-out: the earliest alarm of the cascade that started the stop. Window: 120 s before the stop's start to 10 s
    after (clock skew between HMI and PLC). An alarm that was already standing when the stop began is not a cause.
  * flood: ISA-18.2 / IEC 62682 define an alarm flood as more than 10 alarm activations in 10 minutes (per operator);
    it ends when the rate falls to 5 or fewer in 10 minutes.
  * standing (stale) alarm: active for more than 24 hours (ISA-18.2 stale alarm guidance).
  * chattering: 3 or more activations of the same alarm within 1 minute (the usual EEMUA 191 / ISA-18.2 practice).
  * rate bands per 10 minutes (EEMUA 191): up to 1 acceptable, up to 2 manageable, above 2 over capacity.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Mapping, Optional, Sequence

KINDS = ("raised", "acked", "cleared")
FIRST_OUT_BEFORE = timedelta(seconds=120)
FIRST_OUT_AFTER = timedelta(seconds=10)
FLOOD_START = 10               # more than this many activations ...
FLOOD_END = 5                  # ... ends at this many or fewer ...
FLOOD_WINDOW = timedelta(minutes=10)   # ... in a trailing window this long
STANDING_AFTER = timedelta(hours=24)
CHATTER_COUNT = 3
CHATTER_WITHIN = timedelta(minutes=1)
TOP_N = 5
MIN_CONFIRMATIONS = 2          # a text -> reason pair is used only after this many confirmations ...
MIN_SHARE = 0.6                # ... and when it holds at least this share of that text's confirmations


@dataclass(frozen=True)
class AlarmEventRec:
    key: str
    kind: str
    ts: datetime
    text: str = ""
    severity: Optional[int] = None
    source: str = ""


@dataclass(frozen=True)
class Occurrence:
    """One time an alarm went active, with when it was acknowledged and cleared (None = not yet)."""
    key: str
    text: str
    raised_at: datetime
    acked_at: Optional[datetime] = None
    cleared_at: Optional[datetime] = None
    severity: Optional[int] = None
    source: str = ""

    def active_at(self, t: datetime) -> bool:
        return self.raised_at <= t and (self.cleared_at is None or self.cleared_at > t)


def fold_occurrences(events: Iterable[AlarmEventRec]) -> list[Occurrence]:
    """Raise opens an occurrence; the next ack and clear of that alarm attach to it. A second raise while one is open
    is a repeat of the active state and changes nothing. An ack or clear with no open occurrence (its raise is before
    the window we hold) is dropped: we never invent a start time."""
    by_key: dict[tuple[str, str], list[AlarmEventRec]] = defaultdict(list)
    for e in events:
        if e.kind in KINDS:
            by_key[(e.source, e.key)].append(e)
    out: list[Occurrence] = []
    order = {"raised": 0, "acked": 1, "cleared": 2}
    for evs in by_key.values():
        open_: Optional[dict] = None
        for e in sorted(evs, key=lambda x: (x.ts, order[x.kind])):
            if e.kind == "raised":
                if open_ is None:
                    open_ = dict(key=e.key, text=e.text, raised_at=e.ts, severity=e.severity, source=e.source)
            elif open_ is not None:
                if e.kind == "acked" and open_.get("acked_at") is None:
                    open_["acked_at"] = e.ts
                elif e.kind == "cleared":
                    open_["cleared_at"] = e.ts
                    out.append(Occurrence(**open_))
                    open_ = None
        if open_ is not None:
            out.append(Occurrence(**open_))
    return sorted(out, key=lambda o: (o.raised_at, o.key))


def first_out(occurrences: Sequence[Occurrence], stop_start: datetime, *, before: timedelta = FIRST_OUT_BEFORE,
              after: timedelta = FIRST_OUT_AFTER) -> Optional[Occurrence]:
    """The earliest alarm raised from `before` ahead of the stop to `after` past its start. Ties: higher severity,
    then text, so the answer never depends on input order."""
    lo, hi = stop_start - before, stop_start + after
    inside = [o for o in occurrences if lo <= o.raised_at <= hi]
    if not inside:
        return None
    return min(inside, key=lambda o: (o.raised_at, -(o.severity or 0), o.text, o.key))


_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DIGITS = re.compile(r"\d+")


def normalize_alarm_text(text: str) -> str:
    """Case, spacing and punctuation do not matter: 'Guard Door  OPEN!' == 'guard door open'."""
    return _NON_ALNUM.sub(" ", (text or "").casefold()).strip()


def generalize_alarm_text(text: str) -> str:
    """The same with number runs masked, so 'Jam at PE12' also learns from 'Jam at PE13'."""
    return _DIGITS.sub("#", normalize_alarm_text(text))


def pick_reason(counts: Mapping[str, int], *, min_confirmations: int = MIN_CONFIRMATIONS,
                min_share: float = MIN_SHARE) -> Optional[str]:
    """The trained reason for one alarm text: the most confirmed one, if confirmed enough times and clearly ahead.
    `counts` = reason_id -> how many people confirmed it for this text. Ties never pick one."""
    total = sum(c for c in counts.values() if c > 0)
    if not total:
        return None
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    top_id, top = ranked[0]
    if top < min_confirmations or top / total < min_share:
        return None
    if len(ranked) > 1 and ranked[1][1] == top:
        return None
    return top_id


# ---- ISA-18.2 KPIs ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FloodPeriod:
    start: datetime
    end: datetime
    peak: int            # most activations seen in one trailing 10 minutes


@dataclass(frozen=True)
class AlarmCount:
    key: str
    text: str
    count: int
    share: float


@dataclass(frozen=True)
class AlarmKpis:
    window_start: datetime
    window_end: datetime
    activations: int
    rate_per_hour: float
    rate_per_10min: float
    rate_band: str                       # acceptable | manageable | over_capacity | no_data
    peak_10min: int
    flood_periods: tuple[FloodPeriod, ...]
    flood_minutes: float
    pct_time_in_flood: float
    standing: tuple[Occurrence, ...]
    chattering: tuple[AlarmCount, ...]
    top_alarms: tuple[AlarmCount, ...]
    top_share: float                     # share of all activations held by the top alarms


def rate_band(per_10min: float, activations: int = 1) -> str:
    if activations == 0:
        return "no_data"
    return "acceptable" if per_10min <= 1 else "manageable" if per_10min <= 2 else "over_capacity"


def _floods(times: Sequence[datetime], window: timedelta, start_n: int, end_n: int,
            window_end: datetime) -> tuple[list[FloodPeriod], int]:
    """Replay activations in time order; count those in the trailing window at each activation and each expiry."""
    ts = sorted(times)
    points = sorted({t for t in ts} | {t + window for t in ts})
    periods: list[FloodPeriod] = []
    cur_start: Optional[datetime] = None
    peak = best = 0
    for p in points:
        n = sum(1 for t in ts if p - window < t <= p)        # trailing window (p - 10 min, p]
        best = max(best, n)
        if cur_start is None and n > start_n:
            cur_start, peak = p, n
        elif cur_start is not None:
            peak = max(peak, n)
            if n <= end_n:
                periods.append(FloodPeriod(cur_start, p, peak))
                cur_start = None
    if cur_start is not None:
        periods.append(FloodPeriod(cur_start, window_end, peak))
    return periods, best


def compute_kpis(occurrences: Sequence[Occurrence], window_start: datetime, window_end: datetime, *,
                 standing_after: timedelta = STANDING_AFTER, chatter_count: int = CHATTER_COUNT,
                 chatter_within: timedelta = CHATTER_WITHIN, top_n: int = TOP_N) -> AlarmKpis:
    """ISA-18.2 style numbers for [window_start, window_end). Activations are the raises inside the window."""
    if window_end <= window_start:
        raise ValueError("window_end must be after window_start")
    hours = (window_end - window_start).total_seconds() / 3600
    acts = [o for o in occurrences if window_start <= o.raised_at < window_end]
    rate_h = len(acts) / hours
    rate_10 = rate_h / 6
    periods, peak = _floods([o.raised_at for o in acts], FLOOD_WINDOW, FLOOD_START, FLOOD_END, window_end)
    periods = [FloodPeriod(max(p.start, window_start), min(p.end, window_end), p.peak) for p in periods]
    flood_min = sum((p.end - p.start).total_seconds() for p in periods) / 60

    standing = tuple(sorted((o for o in occurrences if o.raised_at < window_end
                             and (o.cleared_at is None or o.cleared_at >= window_end)
                             and window_end - o.raised_at > standing_after), key=lambda o: o.raised_at))

    by_key: dict[str, list[Occurrence]] = defaultdict(list)
    for o in acts:
        by_key[o.key].append(o)
    chatter: list[AlarmCount] = []
    for k, os_ in by_key.items():
        ts = [o.raised_at for o in os_]
        if any(ts[i + chatter_count - 1] - ts[i] <= chatter_within for i in range(len(ts) - chatter_count + 1)):
            chatter.append(AlarmCount(k, os_[0].text, len(os_), len(os_) / len(acts)))
    counts = Counter({k: len(v) for k, v in by_key.items()})
    top = [AlarmCount(k, by_key[k][0].text, n, n / len(acts)) for k, n in
           sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]] if acts else []
    return AlarmKpis(
        window_start=window_start, window_end=window_end, activations=len(acts), rate_per_hour=round(rate_h, 2),
        rate_per_10min=round(rate_10, 2), rate_band=rate_band(rate_10, len(acts)), peak_10min=peak,
        flood_periods=tuple(periods), flood_minutes=round(flood_min, 1),
        pct_time_in_flood=round(100 * flood_min / (hours * 60), 1),
        standing=standing, chattering=tuple(sorted(chatter, key=lambda c: (-c.count, c.key))),
        top_alarms=tuple(top), top_share=round(sum(c.share for c in top), 3))


__all__ = [
    "AlarmCount", "AlarmEventRec", "AlarmKpis", "FloodPeriod", "Occurrence", "compute_kpis", "first_out",
    "fold_occurrences", "generalize_alarm_text", "normalize_alarm_text", "pick_reason", "rate_band",
]
