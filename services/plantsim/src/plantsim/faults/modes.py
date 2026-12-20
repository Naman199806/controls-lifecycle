"""The fault modes. Each keeps the ground truth and says which guards it expects to fire."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from plantsim.line import GroundTruth, LineSpec, simulate

from .stream import RawReading, clean_streams

UTC = timezone.utc
COUNTERS = ("GoodCount", "RejectCount")
ROLL_BACK_PARTS_16 = 20_000                      # a 16-bit counter this many parts from its top
ROLL_BACK_PARTS_32 = 15_000


@dataclass(frozen=True)
class FaultedRun:
    truth: GroundTruth
    streams: dict[str, list[RawReading]]         # arrival order, as the collector saw them
    fault: str = "none"
    expect: frozenset[str] = frozenset()         # guard codes that must fire (rules.ingest_guards.GUARDS)
    bits: Optional[int] = None                   # declared counter width, if the mode needs one
    scale: float = 1.0                           # counters arrive multiplied by 1/scale
    tick_seconds: float = 240.0
    outage: Optional[tuple[datetime, datetime]] = None      # a window the collector could not see, if any
    boundaries: tuple[datetime, ...] = ()        # shift changes the fault is aligned to
    local_zone: Optional[str] = None             # stamps are naive local wall-clock times in this zone
    note: str = ""

    @property
    def end(self) -> datetime:
        return self.truth.end


def clean_run(seed: int = 21, hours: float = 8.0, start: Optional[datetime] = None, **spec) -> FaultedRun:
    ls = LineSpec(seed=seed, hours=hours, **({"start": start} if start else {}), **spec)
    t = simulate(ls)
    return FaultedRun(t, clean_streams(t), tick_seconds=ls.tick_minutes * 60)


def _map(run: FaultedRun, tags, fn: Callable[[list[RawReading]], list[RawReading]]) -> dict[str, list[RawReading]]:
    return {k: (fn(v) if k in tags else v) for k, v in run.streams.items()}


def _at(run: FaultedRun, minutes: float) -> datetime:
    return run.truth.start + timedelta(minutes=minutes)


# ---- counters ----------------------------------------------------------------------------------------------------

def counter_rollover_16(run: FaultedRun, **_) -> FaultedRun:
    off = 65_536 - ROLL_BACK_PARTS_16
    s = _map(run, COUNTERS, lambda rs: [replace(r, value=(r.value + off) % 65_536) for r in rs])
    return replace(run, streams=s, fault="counter_rollover_16", bits=16, expect=frozenset({"counter_rollover"}),
                   note="16-bit counters start 20 000 parts below their top and wrap once in the shift")


def counter_rollover_32(run: FaultedRun, **_) -> FaultedRun:
    off = 2**32 - ROLL_BACK_PARTS_32
    s = _map(run, COUNTERS, lambda rs: [replace(r, value=(r.value + off) % 2**32) for r in rs])
    return replace(run, streams=s, fault="counter_rollover_32", bits=32, expect=frozenset({"counter_rollover"}),
                   note="32-bit counters start 15 000 parts below their top and wrap once in the shift")


def counter_shift_reset(run: FaultedRun, at_min: float = 240.0, **_) -> FaultedRun:
    """The PLC publishes its last count, then zeroes the counters at the shift change."""
    t = _at(run, at_min)

    def reset(rs: list[RawReading]) -> list[RawReading]:
        base = max((r.value for r in rs if r.ts <= t), default=0)
        out = [r for r in rs if r.ts <= t]
        out.append(RawReading(t + timedelta(seconds=1), 0, t + timedelta(seconds=1)))
        out += [replace(r, value=r.value - base) for r in rs if r.ts > t]
        return out
    return replace(run, streams=_map(run, COUNTERS, reset), fault="counter_shift_reset", boundaries=(t,),
                   expect=frozenset({"counter_reset"}), note="counters reset to zero at a shift change, a second after the last count")


def counter_backwards(run: FaultedRun, at_min: float = 200.0, **_) -> FaultedRun:
    """One reading comes back lower than the one before (a stale register): counted as nothing, never as negative."""
    t = _at(run, at_min)

    def back(rs: list[RawReading]) -> list[RawReading]:
        prior = [r for r in rs if r.ts <= t]
        stale = prior[-1]
        later = [r for r in rs if r.ts > t]
        return prior + [RawReading(t + timedelta(seconds=30), int(stale.value * 0.9), t + timedelta(seconds=30))] + later
    return replace(run, streams=_map(run, ("GoodCount",), back), fault="counter_backwards", expect=frozenset({"counter_backwards"}),
                   note="one count arrives 10 % lower than the one before it, then the counter carries on")


def plc_reboot(run: FaultedRun, at_min: float = 150.0, minutes: float = 10.0, **_) -> FaultedRun:
    """Every tag is Bad while the PLC restarts; on return the counters read 0 and the state is republished."""
    a, b = _at(run, at_min), _at(run, at_min + minutes)

    def reboot(rs: list[RawReading]) -> list[RawReading]:
        base = max((r.value for r in rs if r.ts <= b), default=0)
        out = [r for r in rs if r.ts < a]
        out += [RawReading(r.ts, None, r.ts) for r in rs if a <= r.ts < b] or [RawReading(a, None, a)]
        out.append(RawReading(b, 0, b))
        out += [replace(r, value=r.value - base) for r in rs if r.ts > b]
        return out

    def state_back(rs: list[RawReading]) -> list[RawReading]:
        held = [r for r in rs if r.ts <= b][-1]
        return [r for r in rs if r.ts < a] + [RawReading(a, None, a), RawReading(b, held.value, b)] + [r for r in rs if r.ts > b]
    s = _map(run, COUNTERS, reboot)
    s["State"] = state_back(run.streams["State"])
    return replace(run, streams=s, fault="plc_reboot", outage=(a, b), expect=frozenset({"counter_reset", "gap_unknown"}),
                   note=f"PLC restarts for {minutes:g} minutes: Bad quality, then counters from 0")


# ---- time --------------------------------------------------------------------------------------------------------

def clock_drift(run: FaultedRun, minutes: float = 7.0, **_) -> FaultedRun:
    d = timedelta(minutes=minutes)
    s = {k: [r.with_ts(r.ts + d) for r in v] for k, v in run.streams.items()}
    return replace(run, streams=s, fault="clock_drift", expect=frozenset({"clock_drift_corrected"}),
                   note=f"the PLC clock runs {minutes:g} minutes ahead of the collector's")


def duplicate_readings(run: FaultedRun, every: int = 3, **_) -> FaultedRun:
    def dup(rs: list[RawReading]) -> list[RawReading]:
        out: list[RawReading] = []
        for i, r in enumerate(rs):
            out.append(r)
            if i % every == 0:
                out.append(r)
        return out
    return replace(run, streams=_map(run, run.streams, dup), fault="duplicate_readings", expect=frozenset({"duplicate_dropped"}),
                   note=f"every {every}rd reading is delivered twice")


def out_of_order(run: FaultedRun, every: int = 5, **_) -> FaultedRun:
    def swap(rs: list[RawReading]) -> list[RawReading]:
        out = list(rs)
        for i in range(every, len(out) - 1, every):
            out[i], out[i + 1] = out[i + 1], out[i]
        return out
    return replace(run, streams=_map(run, run.streams, swap), fault="out_of_order", expect=frozenset({"out_of_order"}),
                   note=f"every {every}th reading arrives after the one that followed it")


# ---- units -------------------------------------------------------------------------------------------------------

def counts_in_tenths(run: FaultedRun, **_) -> FaultedRun:
    """The mapped tag carries scale 0.1: the PLC sends parts x 10."""
    s = _map(run, COUNTERS, lambda rs: [replace(r, value=r.value * 10) for r in rs])
    return replace(run, streams=s, fault="counts_in_tenths", scale=0.1, note="counters arrive as parts x 10; the tag's scale is 0.1")


def speed_unit_change(run: FaultedRun, at_min: float = 240.0, **_) -> FaultedRun:
    """From this moment Speed is sent in parts an hour instead of a minute (x60): out of the tag's physical range."""
    t = _at(run, at_min)
    s = dict(run.streams)
    s["Speed"] = [replace(r, value=r.value * 60) if r.ts >= t else r for r in run.streams["Speed"]]
    return replace(run, streams=s, fault="speed_unit_change", expect=frozenset({"value_suspect"}),
                   note="Speed switches from parts a minute to parts an hour mid-shift")


# ---- gaps --------------------------------------------------------------------------------------------------------

def link_gap(run: FaultedRun, at_min: float = 100.0, minutes: float = 25.0, **_) -> FaultedRun:
    """Nothing arrives for a while (no Bad readings, the cable is just out). The state is republished when it returns."""
    a, b = _at(run, at_min), _at(run, at_min + minutes)
    s = {k: [r for r in v if not (a < r.ts < b)] for k, v in run.streams.items()}
    held = [r for r in run.streams["State"] if r.ts <= b][-1]
    s["State"] = sorted(s["State"] + [RawReading(b, held.value, b)], key=lambda r: r.ts)
    return replace(run, streams=s, fault="link_gap", outage=(a, b), expect=frozenset({"gap_unknown"}),
                   note=f"nothing arrives for {minutes:g} minutes; the counters carry on and the state is republished")


# ---- clock changes -----------------------------------------------------------------------------------------------

def dst_night(local_date: date, zone: str = "America/Chicago", seed: int = 5) -> FaultedRun:
    """A 22:00-06:00 night shift that starts on ``local_date``, stamped in plant wall-clock time with no zone."""
    tz = ZoneInfo(zone)
    a = datetime.combine(local_date, time(22, 0), tzinfo=tz).astimezone(UTC)
    b = datetime.combine(local_date + timedelta(days=1), time(6, 0), tzinfo=tz).astimezone(UTC)
    run = clean_run(seed=seed, hours=(b - a).total_seconds() / 3600, start=a)
    naive = lambda t: t.astimezone(tz).replace(tzinfo=None)  # noqa: E731
    s = {k: [RawReading(naive(r.ts), r.value, r.received_at) for r in v] for k, v in run.streams.items()}
    return replace(run, streams=s, fault="dst_night", local_zone=zone, note=f"night shift of {local_date} in {zone}, stamped in local time")


def dst_march(**kw) -> FaultedRun:
    return dst_night(date(2026, 3, 7), **kw)       # 2026-03-08 02:00 does not exist: a 7-hour night


def dst_november(**kw) -> FaultedRun:
    return dst_night(date(2026, 10, 31), **kw)     # 2026-11-01 01:00 happens twice: a 9-hour night


MODES: dict[str, Callable[..., FaultedRun]] = {
    "counter_rollover_16": counter_rollover_16, "counter_rollover_32": counter_rollover_32,
    "counter_shift_reset": counter_shift_reset, "counter_backwards": counter_backwards, "plc_reboot": plc_reboot,
    "clock_drift": clock_drift, "duplicate_readings": duplicate_readings, "out_of_order": out_of_order,
    "counts_in_tenths": counts_in_tenths, "speed_unit_change": speed_unit_change, "link_gap": link_gap,
}


def apply_fault(name: str, run: Optional[FaultedRun] = None, **params) -> FaultedRun:
    if name in ("dst_march", "dst_november"):
        return {"dst_march": dst_march, "dst_november": dst_november}[name](**params)
    if name not in MODES:
        raise KeyError(f"unknown fault mode {name!r}; choose from {sorted(MODES) + ['dst_march', 'dst_november']}")
    return MODES[name](run or clean_run(), **params)
