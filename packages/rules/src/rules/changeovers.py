"""Changeover detection, step timing and the before/after check (brief 216). Fixed rules only, no LLM. Pure functions.

A changeover starts at the last good part of the old product and ends at the first good part of the new product made
at 90% or more of the ideal rate (a plant setting). Source of the idea: single-minute exchange of die (Shingo, *A
Revolution in Manufacturing: The SMED System*, 1985: changeover time runs from last good piece to first good piece);
"at rate" is this product's own stricter reading of "good".

Detection rules, in order:
1. A product/recipe tag change (a value that lasts under a minute is flicker, not a change) is a changeover.
2. A stop with a changeover reason is a changeover. One within ``pair_minutes`` of a tag change is the same changeover,
   and the stop (not the tag) marks the end of the old product, because a recipe is often picked in advance.
3. Start = end of the last count interval with output that began before the tag change / stop.
4. End = start of the first count interval at >= ``target_pct`` of the ideal rate that holds for ``sustain_minutes``.
   A run that never gets there has no end and no minutes: "in progress", or "never reached rate" once the next
   changeover starts or ``max_hours`` have passed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from statistics import median, pstdev
from typing import Any, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

BLIP = timedelta(seconds=60)
MAX_SAMPLE_GAP = timedelta(minutes=10)   # output over a longer silence says nothing about the rate
MIN_STEP_SAMPLES = 3
TOP_VARIABLE = 3
VERIFY_MIN_BEFORE, VERIFY_MIN_AFTER, VERIFY_MIN_DAYS, VERIFY_WORKING = 2, 3, 14, 0.8


@dataclass(frozen=True)
class Sample:
    """One reading of the good-parts counter."""
    ts: datetime
    value: float


@dataclass(frozen=True)
class ProductEvent:
    ts: datetime
    product: str


@dataclass(frozen=True)
class ChangeStop:
    id: str
    start: datetime
    end: Optional[datetime]


@dataclass(frozen=True)
class Settings:
    ideal_rate_per_min: float
    target_pct: float = 90.0
    sustain_minutes: float = 5.0
    pair_minutes: float = 30.0
    max_hours: float = 12.0
    ideal_by_product: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Changeover:
    from_product: Optional[str]
    to_product: Optional[str]
    start: datetime
    end: Optional[datetime]
    status: str                      # done | in_progress | never_reached_rate | no_count_data
    trigger: str                     # tag | stop | tag_and_stop
    stop_ids: tuple[str, ...] = ()

    @property
    def minutes(self) -> Optional[float]:
        return None if self.end is None else round((self.end - self.start).total_seconds() / 60, 1)


@dataclass(frozen=True)
class _Interval:
    t0: datetime
    t1: datetime
    units: float

    @property
    def minutes(self) -> float:
        return (self.t1 - self.t0).total_seconds() / 60


def _intervals(counts: Sequence[Sample]) -> list[_Interval]:
    ordered = sorted(counts, key=lambda c: c.ts)
    out = []
    for a, b in zip(ordered, ordered[1:]):
        if b.ts <= a.ts:
            continue
        delta = b.value - a.value
        out.append(_Interval(a.ts, b.ts, b.value if delta < 0 else delta))     # a reset counter starts again at 0
    return out


def tag_changes(events: Sequence[ProductEvent]) -> list[tuple[datetime, str, str]]:
    """(time, from, to) for every real product change. Repeats and blips under a minute are dropped."""
    ordered = sorted((e for e in events if e.product.strip()), key=lambda e: e.ts)
    kept: list[ProductEvent] = []
    for i, e in enumerate(ordered):
        if i + 1 < len(ordered) and ordered[i + 1].ts - e.ts < BLIP:
            continue
        if not kept or kept[-1].product != e.product.strip():
            kept.append(ProductEvent(e.ts, e.product.strip()))
    return [(b.ts, a.product, b.product) for a, b in zip(kept, kept[1:])]


@dataclass
class _Anchor:
    old_until: datetime              # output before this is the old product
    search_from: datetime
    from_product: Optional[str]
    to_product: Optional[str]
    trigger: str
    stops: list[ChangeStop]


def _anchors(events: Sequence[ProductEvent], stops: Sequence[ChangeStop], cfg: Settings) -> list[_Anchor]:
    pair = timedelta(minutes=cfg.pair_minutes)
    groups: list[list[ChangeStop]] = []
    for s in sorted(stops, key=lambda s: s.start):
        last = groups[-1] if groups else None
        if last is not None and last[-1].end is not None and s.start - last[-1].end <= pair:
            last.append(s)
        else:
            groups.append([s])
    changes = tag_changes(events)
    out: list[_Anchor] = []
    used: set[int] = set()
    for when, a, b in changes:
        hit = next((i for i, g in enumerate(groups) if i not in used and g[0].start - pair <= when
                    and (g[-1].end is None or when <= g[-1].end + pair)), None)
        if hit is None:
            out.append(_Anchor(when, when, a, b, "tag", []))
            continue
        used.add(hit)
        g = groups[hit]
        end = g[-1].end
        out.append(_Anchor(g[0].start, max(when, end or g[0].start), a, b, "tag_and_stop", g))
    for i, g in enumerate(groups):
        if i in used:
            continue
        before = [e for e in events if e.ts <= g[0].start and e.product.strip()]
        current = max(before, key=lambda e: e.ts).product.strip() if before else None
        out.append(_Anchor(g[0].start, g[-1].end or g[0].start, current, current, "stop", g))
    return sorted(out, key=lambda a: a.old_until)


def _first_at_rate(ivs: Sequence[_Interval], need_per_min: float, since: datetime, until: datetime,
                   sustain: float) -> Optional[datetime]:
    run_start: Optional[datetime] = None
    held = 0.0
    last_end: Optional[datetime] = None
    for iv in ivs:
        if iv.t0 < since:
            continue
        if iv.t0 >= until:
            break
        ok = iv.t1 - iv.t0 <= MAX_SAMPLE_GAP and iv.units / iv.minutes >= need_per_min - 1e-9
        if not ok:
            run_start, held = None, 0.0
            continue
        if run_start is None or last_end != iv.t0:
            run_start, held = iv.t0, 0.0
        held += iv.minutes
        last_end = iv.t1
        if held >= sustain - 1e-9:
            return run_start
    return None


def detect(events: Sequence[ProductEvent], counts: Sequence[Sample], stops: Sequence[ChangeStop], cfg: Settings,
           *, now: datetime) -> list[Changeover]:
    ivs = _intervals(counts)
    anchors = _anchors(events, stops, cfg)
    out: list[Changeover] = []
    for i, a in enumerate(anchors):
        producing = [iv for iv in ivs if iv.units > 0 and iv.t0 < a.old_until]
        start = min(producing[-1].t1, a.old_until) if producing else a.old_until
        nxt = anchors[i + 1].old_until if i + 1 < len(anchors) else None
        deadline = start + timedelta(hours=cfg.max_hours)
        limit = min(x for x in (nxt, deadline) if x is not None)
        ids = tuple(s.id for s in a.stops)
        still_stopped = bool(a.stops) and a.stops[-1].end is None
        ideal = cfg.ideal_by_product.get(a.to_product or "", cfg.ideal_rate_per_min)
        end = None
        if not still_stopped:
            end = _first_at_rate(ivs, ideal * cfg.target_pct / 100, a.search_from, limit, cfg.sustain_minutes)
        if end is not None:
            status = "done"
        elif not any(iv.t1 > a.old_until for iv in ivs) and not still_stopped:
            status = "no_count_data"
        elif nxt is not None or now >= deadline:
            status = "never_reached_rate"
        else:
            status = "in_progress"
        out.append(Changeover(a.from_product, a.to_product, start, end, status, a.trigger, ids))
    return out


# ---- steps ----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Tap:
    step_id: str
    at: datetime
    undo: bool = False


def done_times(taps: Sequence[Tap]) -> dict[str, datetime]:
    """When each step was marked done. The latest tap or undo of a step wins."""
    out: dict[str, datetime] = {}
    for t in sorted(taps, key=lambda t: t.at):
        if t.undo:
            out.pop(t.step_id, None)
        else:
            out[t.step_id] = t.at
    return out


def step_minutes(started_at: datetime, taps: Sequence[Tap]) -> dict[str, float]:
    """A step's time runs from the tap before it (the first: from the start of the changeover) to its own tap.
    A step ticked before the start (external work done early) is not timed."""
    out: dict[str, float] = {}
    prev = started_at
    for step, when in sorted(done_times(taps).items(), key=lambda kv: kv[1]):
        if when < started_at:
            continue
        out[step] = round((when - prev).total_seconds() / 60, 1)
        prev = when
    return out


def step_stats(steps: Sequence[tuple[str, str, str, Optional[float]]], runs: Sequence[Mapping[str, float]]) -> list[dict[str, Any]]:
    """Per step (id, name, internal|external, target): samples, median, best, target and spread (standard deviation)."""
    out = []
    for sid, name, kind, target in steps:
        got = [r[sid] for r in runs if sid in r]
        out.append({"id": sid, "name": name, "kind": kind, "target": target, "samples": len(got),
                    "median": round(median(got), 1) if got else None, "best": min(got) if got else None,
                    "spread": round(pstdev(got), 1) if len(got) >= MIN_STEP_SAMPLES else None})
    return out


def most_variable(stats: Sequence[Mapping[str, Any]], n: int = TOP_VARIABLE) -> list[str]:
    varying = [s for s in stats if s["spread"]]
    return [s["id"] for s in sorted(varying, key=lambda s: -s["spread"])][:n]


# ---- trend and before / after ----------------------------------------------------------------------------------------

def weekly(items: Sequence[tuple[datetime, float]], tz: str = "UTC") -> list[dict[str, Any]]:
    """Changeover minutes per week (Monday, plant time), oldest first."""
    zone = ZoneInfo(tz)
    weeks: dict[date, list[float]] = {}
    for when, minutes in items:
        d = when.astimezone(zone).date()
        weeks.setdefault(d - timedelta(days=d.weekday()), []).append(minutes)
    return [{"week": w.isoformat(), "count": len(v), "total_minutes": round(sum(v), 1),
             "average_minutes": round(sum(v) / len(v), 1)} for w, v in sorted(weeks.items())]


def verify(before: Sequence[tuple[datetime, float]], after: Sequence[tuple[datetime, float]], done_on: date,
           *, now: datetime) -> dict[str, Any]:
    """Did the SMED project work (the brief 185 states, on minutes per changeover)? "Working" = the median changeover
    after is at most 80% of the median before. It reports numbers and never names a cause."""
    done = datetime(done_on.year, done_on.month, done_on.day, tzinfo=timezone.utc)
    b = [m for t, m in before if t < done]
    a = [m for t, m in after if done <= t <= now]
    elapsed = max(0, (now - done).days)
    mb, ma = (round(median(b), 1) if b else None), (round(median(a), 1) if a else None)
    if len(b) < VERIFY_MIN_BEFORE:
        state, words = "no_baseline", f"Nothing to compare: fewer than {VERIFY_MIN_BEFORE} timed changeovers before the project closed."
    elif len(a) < VERIFY_MIN_AFTER or elapsed < VERIFY_MIN_DAYS:
        state = "too_early"
        words = f"Too early: {len(a)} of {VERIFY_MIN_AFTER} changeovers and {min(elapsed, VERIFY_MIN_DAYS)} of {VERIFY_MIN_DAYS} days since it closed."
    elif ma <= mb * VERIFY_WORKING:
        state, words = "working", f"Working: median {ma:g} min after (was {mb:g} min)."
    else:
        state, words = "not_working", f"Not working: median {ma:g} min after (was {mb:g} min)."
    return {"state": state, "text": words, "before_count": len(b), "after_count": len(a), "before_median": mb, "after_median": ma}
