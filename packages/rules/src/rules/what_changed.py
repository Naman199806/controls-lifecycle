"""What changed this week, and why (brief 157): a fixed rule, never a guess.

A CMMS can say *what* changed on a line. We can also say *why from the records*, because we see the fault codes,
the PLC program versions (brief 97), the work orders and the production runs. This module computes both, with no
LLM: AI may only reword the card it produces (``ai.features.what_changed``), and a person decides what to do.

**Windows.** This week is the 7 days ending on ``as_of`` (both included). The baseline is the 28 days before it,
compared as a weekly average (baseline total / 4).

**What changed** (brief 140's definitions, from ``rules.impact``): per line, downtime minutes, MTTR and repeat
stops (same fault on the same machine within 14 days, counted inside each window); per machine, its stops; per
fault code on one machine, its stops. Stops with no end time are left out, as in brief 140.

**Threshold** (fixed): a figure counts as a change only when

* at least ``MIN_STOPS`` (3) stops sit behind it, this week or in an average baseline week (for repeat stops:
  3 repeat stops), and
* it moved by ``MIN_PCT`` (30%) or more, or, for figures in minutes (downtime, MTTR), by ``MIN_MINUTES`` (60) or
  more. Something with none in the baseline and at least 3 this week counts ("up from none").

**Why, from records.** For each change, these rules link drivers. Each driver is a record with a date and an id:

* ``fault_code``: a fault code on one machine that itself passed the threshold in the same direction;
* ``plc_change``: a PLC program change on that machine at most ``DRIVER_DAYS`` (7) days before the rise (the
  first stop of the week for that machine or fault, or the week's start when it fell to none), and not after it;
* ``part_swap``: a work order on that machine that recorded a part, in the same 7 days before the rise;
* ``new_shift`` / ``new_product``: a shift or product name in this week's production runs that no baseline run
  had, only when the baseline runs carry that field (otherwise the data cannot tell).

A line change cites the fault codes that moved the same way (largest first, at most 3) with their machine records,
and the PLC changes and part swaps behind machines whose stops moved the same way. A machine change cites its own
fault codes and records. With none: "No driver found in the records." Read-only: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from . import impact
from .impact import ImpactStop, ImpactWindow, round_half

METHOD_VERSION = "what-changed-1"
WEEK_DAYS = 7
BASELINE_WEEKS = 4
MIN_STOPS = 3
MIN_PCT = 30.0
MIN_MINUTES = 60.0
DRIVER_DAYS = 7
MAX_FAULT_DRIVERS = 3
MAX_REFS = 50
NO_DRIVER = "No driver found in the records."
NO_CHANGE = (f"No change passed the threshold this week (at least {MIN_STOPS} stops and {MIN_PCT:.0f}% or "
             f"{MIN_MINUTES:.0f} minutes).")
METHOD_SOURCE = (
    f"Racklore what-changed rule {METHOD_VERSION}: this week (7 days) against the {BASELINE_WEEKS * WEEK_DAYS} days "
    f"before it as a weekly average; downtime, MTTR and repeat stops as in the impact rule {impact.METHOD_VERSION} "
    f"({impact.METHOD_DOC}). A change needs at least {MIN_STOPS} stops and a move of {MIN_PCT:.0f}% or more (or "
    f"{MIN_MINUTES:.0f} minutes or more for minute figures). Drivers are records: a fault code that rose on one "
    f"machine, a PLC change or a part swap on that machine within {DRIVER_DAYS} days before the rise, a new shift "
    "or product in the production runs.")

Scope = Literal["line", "machine", "fault"]
Metric = Literal["downtime", "mttr", "repeat_stops", "machine_stops", "fault_stops"]
DriverKind = Literal["fault_code", "plc_change", "part_swap", "new_shift", "new_product"]


# ---- inputs -----------------------------------------------------------------------------------------
# Stops are ``rules.impact.ImpactStop`` (start, end, machine, fault code, ref), the same shape the impact rule takes.

@dataclass(frozen=True)
class WhatChangedPlcChange:
    """A new PLC program version against the one before, on one machine (brief 97)."""
    ref: str
    machine: str
    at: datetime
    rungs: tuple[int, ...] = ()            # rung numbers that changed (after the change)
    citations: tuple[str, ...] = ()        # "MainProgram/Faults rung 14"
    by: Optional[str] = None               # who imported the version, as the plant names them
    note: Optional[str] = None


@dataclass(frozen=True)
class WhatChangedPartSwap:
    """A work order on one machine that recorded a part."""
    ref: str
    machine: str
    at: datetime
    part: str
    work_order: str = ""


@dataclass(frozen=True)
class WhatChangedRun:
    """A production run; shift and product only when the data has them."""
    ref: str
    start: datetime
    shift: Optional[str] = None
    product: Optional[str] = None


# ---- outputs ----------------------------------------------------------------------------------------

class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class WhatChangedWindow(_Frozen):
    start: date
    end: date                              # inclusive
    days: int


class WhatChangedDriver(_Frozen):
    kind: DriverKind
    ref: str                               # the record: stop, plc change, work order or production run id
    at: datetime
    day: date
    machine: Optional[str] = None
    fault_code: Optional[str] = None
    text: str
    rule: str
    rungs: list[int] = []
    citations: list[str] = []
    by: Optional[str] = None
    part: Optional[str] = None


class WhatChangedChange(_Frozen):
    key: str
    scope: Scope
    metric: Metric
    label: str
    unit: str                              # min | stops
    machine: Optional[str] = None
    fault_code: Optional[str] = None
    before: float                          # baseline weekly average
    after: float                           # this week
    delta: float
    pct: Optional[float]                   # None: none in the baseline
    direction: Literal["up", "down"]
    stops_before: float                    # baseline weekly average of the stops behind it
    stops_after: int
    rise_at: datetime                      # first stop of the week behind it, or the week's start
    why_counted: str
    headline: str
    drivers: list[WhatChangedDriver]
    no_driver: Optional[str] = None
    refs: list[str] = []                   # this week's stops behind it (first MAX_REFS)


class WhatChangedCard(_Frozen):
    text: str
    change_key: Optional[str]
    driver_refs: list[str]
    label: str = "Rule result"


class WhatChangedResult(_Frozen):
    line: str
    as_of: date
    week: WhatChangedWindow
    baseline: WhatChangedWindow
    stops_week: int
    stops_baseline: int
    excluded_missing_end: int
    changes: list[WhatChangedChange]
    card: WhatChangedCard
    thresholds: str = NO_CHANGE
    method_version: str = METHOD_VERSION
    method_source: str = METHOD_SOURCE


class WhatChangedSuggestion(_Frozen):
    """The shape brief 154's suggestions inbox takes from a producer (kind, line, title, why, records, action)."""
    kind: Literal["what_changed"] = "what_changed"
    line: str
    title: str
    why: str
    cites: list[str]
    action_label: str
    action_href: str
    dedupe_key: str
    week_end: date


# ---- helpers ----------------------------------------------------------------------------------------

def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _key(s: Optional[str]) -> str:
    return " ".join((s or "").split()).upper()


def _minutes(s: ImpactStop) -> Optional[float]:
    if s.end is None:
        return None
    m = (_utc(s.end) - _utc(s.start)).total_seconds() / 60.0
    return m if m >= 0 else None


def _num(x: float) -> str:
    v = round_half(x, 1)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.1f}"


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _pct(before: float, after: float) -> Optional[float]:
    return None if before == 0 else round_half((after - before) / before * 100.0, 1)


def _join(items: Sequence[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def windows(as_of: date) -> tuple[ImpactWindow, ImpactWindow]:
    """(baseline, week): the 28 days before this week, and the 7 days ending on ``as_of``."""
    week = ImpactWindow(start=as_of - timedelta(days=WEEK_DAYS - 1), end=as_of)
    base = ImpactWindow(start=week.start - timedelta(days=WEEK_DAYS * BASELINE_WEEKS),
                        end=week.start - timedelta(days=1))
    return base, week


def threshold(*, stops_before: float, stops_after: float, before: float, after: float,
              minutes: bool) -> tuple[bool, str]:
    """The fixed threshold. ``minutes``: the figure is in minutes, so a 60-minute move also counts."""
    sample = max(stops_before, stops_after)
    pct = _pct(before, after)
    if sample < MIN_STOPS:
        return False, (f"{_num(stops_after)} this week and {_num(stops_before)} in an average baseline week: fewer "
                       f"than {MIN_STOPS}, too few to call a change.")
    if before == after:
        return False, "No change."
    if pct is None:
        return True, f"None in the baseline and {_num(after)} this week ({_num(sample)} or more; at least {MIN_STOPS})."
    if abs(pct) >= MIN_PCT:
        return True, (f"{_num(before)} to {_num(after)} is {pct:+.1f}% (at least {MIN_PCT:.0f}%), with "
                      f"{_num(sample)} stops behind it (at least {MIN_STOPS}).")
    if minutes and abs(after - before) >= MIN_MINUTES:
        return True, (f"{_num(before)} to {_num(after)} min is {after - before:+.0f} min (at least "
                      f"{MIN_MINUTES:.0f} min), with {_num(sample)} stops behind it (at least {MIN_STOPS}).")
    return False, (f"{_num(before)} to {_num(after)} is {pct:+.1f}%: under {MIN_PCT:.0f}%"
                   + (f" and under {MIN_MINUTES:.0f} min." if minutes else "."))


def _ratio_word(before: float, after: float, pct: Optional[float]) -> str:
    if pct is None:
        return "up from none"
    if after < before:
        return "stopped" if after == 0 else f"down {abs(round_half(pct, 0)):.0f}%"
    r = after / before
    for n, word in ((2, "doubled"), (3, "tripled")):
        if abs(r - n) <= 0.05 * n:
            return word
    return f"up {round_half(pct, 0):.0f}%"


# ---- the groups behind each figure ------------------------------------------------------------------

@dataclass
class _Group:
    stops_b: list[tuple[ImpactStop, float]]
    stops_w: list[tuple[ImpactStop, float]]
    machine: Optional[str] = None
    fault: Optional[str] = None

    def rise(self, week_start: datetime) -> datetime:
        return min((_utc(s.start) for s, _ in self.stops_w), default=week_start)

    def refs(self) -> list[str]:
        return [s.ref for s, _ in sorted(self.stops_w, key=lambda x: (_utc(x[0].start), x[0].ref))][:MAX_REFS]


def _group(stops: Sequence[ImpactStop], base: ImpactWindow, week: ImpactWindow, key) -> dict[tuple, _Group]:
    out: dict[tuple, _Group] = {}
    for s in stops:
        m = _minutes(s)
        k = key(s)
        if m is None or k is None:
            continue
        in_b, in_w = base.holds(s.start), week.holds(s.start)
        if not (in_b or in_w):
            continue
        g = out.setdefault(k, _Group([], [], machine=(s.machine or "").strip() or None,
                                     fault=(s.fault_code or "").strip() or None))
        (g.stops_b if in_b else g.stops_w).append((s, m))
    return out


# ---- drivers ----------------------------------------------------------------------------------------

def _plc_driver(c: WhatChangedPlcChange) -> WhatChangedDriver:
    at = _utc(c.at)
    bits = []
    if c.rungs:
        nums = [str(n) for n in sorted(set(c.rungs))]
        bits.append(("rung " if len(nums) == 1 else "rungs ") + _join(nums[:3] + ([f"{len(nums) - 3} more"]
                                                                                  if len(nums) > 3 else [])))
    if c.by:
        bits.append(f"by {c.by}")
    return WhatChangedDriver(
        kind="plc_change", ref=c.ref, at=at, day=at.date(), machine=c.machine,
        text=f"PLC change on {c.machine} on {_day(at.date())}" + (f" ({', '.join(bits)})" if bits else ""),
        rule=f"A PLC program change on this machine within {DRIVER_DAYS} days before the rise.",
        rungs=sorted(set(c.rungs)), citations=list(c.citations)[:10], by=c.by)


def _part_driver(p: WhatChangedPartSwap) -> WhatChangedDriver:
    at = _utc(p.at)
    wo = f", work order {p.work_order}" if p.work_order else ""
    return WhatChangedDriver(
        kind="part_swap", ref=p.ref, at=at, day=at.date(), machine=p.machine, part=p.part,
        text=f"Part swap on {p.machine} on {_day(at.date())} ({p.part}{wo})",
        rule=f"A work order on this machine that recorded a part, within {DRIVER_DAYS} days before the rise.")


def _machine_records(machine: str, rise: datetime, plc: Sequence[WhatChangedPlcChange],
                     parts: Sequence[WhatChangedPartSwap]) -> list[WhatChangedDriver]:
    lo = rise - timedelta(days=DRIVER_DAYS)
    mk = _key(machine)
    got = [_plc_driver(c) for c in plc if _key(c.machine) == mk and lo <= _utc(c.at) <= rise]
    got += [_part_driver(p) for p in parts if _key(p.machine) == mk and lo <= _utc(p.at) <= rise]
    return sorted(got, key=lambda d: (-d.at.timestamp(), d.kind, d.ref))      # closest to the rise first


def _line_wide(runs: Sequence[WhatChangedRun], base: ImpactWindow, week: ImpactWindow) -> list[WhatChangedDriver]:
    out = []
    for field, kind in (("shift", "new_shift"), ("product", "new_product")):
        seen = {_key(getattr(r, field)) for r in runs if base.holds(r.start) and getattr(r, field)}
        if not seen:
            continue                                         # the baseline does not carry it: cannot tell
        first: dict[str, WhatChangedRun] = {}
        for r in sorted((r for r in runs if week.holds(r.start) and getattr(r, field)),
                        key=lambda r: (_utc(r.start), r.ref)):
            k = _key(getattr(r, field))
            if k not in seen and k not in first:
                first[k] = r
        for r in first.values():
            at = _utc(r.start)
            name = getattr(r, field).strip()
            out.append(WhatChangedDriver(
                kind=kind, ref=r.ref, at=at, day=at.date(),  # type: ignore[arg-type]
                text=f"New {field} ({name}) from {_day(at.date())}",
                rule=f"A {field} in this week's production runs that no baseline run had."))
    return out


def _fault_driver(c: WhatChangedChange, first_ref: str) -> WhatChangedDriver:
    return WhatChangedDriver(
        kind="fault_code", ref=first_ref, at=c.rise_at, day=c.rise_at.date(), machine=c.machine,
        fault_code=c.fault_code,
        text=(f"{c.fault_code} on {c.machine}: {_num(c.after)} stops this week, {_num(c.before)} in an average "
              f"baseline week"),
        rule="A fault code on one machine that passed the threshold in the same direction.")


def _dedupe(ds: Sequence[WhatChangedDriver]) -> list[WhatChangedDriver]:
    seen, out = set(), []
    for d in ds:
        if (d.kind, d.ref) not in seen:
            seen.add((d.kind, d.ref))
            out.append(d)
    return out


# ---- card -------------------------------------------------------------------------------------------

def _after(d: WhatChangedDriver, with_machine: bool) -> str:
    if d.kind == "plc_change":
        bits = []
        if d.rungs:
            nums = [str(n) for n in d.rungs]
            bits.append(("rung " if len(nums) == 1 else "rungs ") + _join(nums[:3] + ([f"{len(nums) - 3} more"]
                                                                                      if len(nums) > 3 else [])))
        if d.by:
            bits.append(f"by {d.by}")
        where = f" on {d.machine}" if with_machine else ""
        return f"after a PLC change{where} on {_day(d.day)}" + (f" ({', '.join(bits)})" if bits else "")
    if d.kind == "part_swap":
        where = f" on {d.machine}" if with_machine else ""
        return f"after a part swap{where} on {_day(d.day)} ({d.part})"
    noun = "shift" if d.kind == "new_shift" else "product"
    name = d.text.split("(", 1)[1].split(")", 1)[0] if "(" in d.text else ""
    return f"after a new {noun} ({name}) from {_day(d.day)}"


def _card(changes: Sequence[WhatChangedChange], fault_words: dict[str, str]) -> WhatChangedCard:
    if not changes:
        return WhatChangedCard(text=NO_CHANGE, change_key=None, driver_refs=[])
    c = changes[0]
    if not c.drivers:
        return WhatChangedCard(text=f"{c.headline}. {NO_DRIVER}", change_key=c.key, driver_refs=[])
    fault = next((d for d in c.drivers if d.kind == "fault_code"), None)
    refs: list[str] = []
    if fault is not None:
        refs.append(fault.ref)
        word = fault_words.get(f"{_key(fault.machine)}|{_key(fault.fault_code)}", "changed")
        phrase = f"{fault.machine} {fault.fault_code} {word}"
        rec = next((d for d in c.drivers if d.kind in ("plc_change", "part_swap")
                    and _key(d.machine) == _key(fault.machine)), None)
        if rec is not None:
            refs.append(rec.ref)
            phrase += " " + _after(rec, with_machine=False)
    else:
        rec = c.drivers[0]
        refs.append(rec.ref)
        phrase = _after(rec, with_machine=c.scope == "line")
        phrase = phrase[0].upper() + phrase[1:]
    return WhatChangedCard(text=f"{c.headline}: {phrase}.", change_key=c.key, driver_refs=refs)


# ---- the rule ---------------------------------------------------------------------------------------

_ORDER = {"downtime": 0, "mttr": 1, "repeat_stops": 2, "machine_stops": 3, "fault_stops": 4}


def compute(*, as_of: date, stops: Sequence[ImpactStop], line: str = "",
            plc_changes: Sequence[WhatChangedPlcChange] = (), part_swaps: Sequence[WhatChangedPartSwap] = (),
            runs: Sequence[WhatChangedRun] = ()) -> WhatChangedResult:
    """This week against the 4 weeks before it for one line: what changed, and the records that explain it."""
    base, week = windows(as_of)
    week_start = datetime.combine(week.start, time.min, tzinfo=timezone.utc)
    sides = impact.compute(baseline=base, pilot=week, stops=stops)
    b, w = sides.baseline, sides.pilot
    wk = float(BASELINE_WEEKS)
    line_wide = _line_wide(runs, base, week)

    # faults first: line and machine changes cite them
    faults: list[tuple[WhatChangedChange, str]] = []
    fault_words: dict[str, str] = {}
    for _, g in sorted(_group(stops, base, week, lambda s: (_key(s.machine), _key(s.fault_code))
                              if _key(s.machine) and _key(s.fault_code) else None).items()):
        nb, nw = len(g.stops_b) / wk, len(g.stops_w)
        ok, why = threshold(stops_before=nb, stops_after=nw, before=nb, after=nw, minutes=False)
        if not ok:
            continue
        rise = g.rise(week_start)
        pct = _pct(nb, nw)
        word = _ratio_word(nb, nw, pct)
        fault_words[f"{_key(g.machine)}|{_key(g.fault)}"] = word
        drivers = _machine_records(g.machine or "", rise, plc_changes, part_swaps) + line_wide
        refs = g.refs()
        ch = WhatChangedChange(
            key=f"fault|{_key(g.machine)}|{_key(g.fault)}", scope="fault", metric="fault_stops",
            label=f"{g.fault} on {g.machine}", unit="stops", machine=g.machine, fault_code=g.fault,
            before=round_half(nb, 2), after=float(nw), delta=round_half(nw - nb, 2), pct=pct,
            direction="up" if nw > nb else "down", stops_before=round_half(nb, 2), stops_after=nw, rise_at=rise,
            why_counted=why, headline=f"{g.fault} on {g.machine} {word} ({_num(nb)} to {_num(nw)} stops a week)",
            drivers=_dedupe(drivers), no_driver=None if drivers else NO_DRIVER, refs=refs)
        faults.append((ch, refs[0] if refs else f"{ch.key}|{week.start.isoformat()}"))

    def fault_drivers(direction: str, machine: Optional[str] = None) -> list[WhatChangedDriver]:
        same = [(c, r) for c, r in faults if c.direction == direction
                and (machine is None or _key(c.machine) == _key(machine))]
        same.sort(key=lambda x: (-abs(x[0].delta), x[0].key))
        out: list[WhatChangedDriver] = []
        for c, r in same[:MAX_FAULT_DRIVERS]:
            out.append(_fault_driver(c, r))
            out += [d for d in c.drivers if d.kind in ("plc_change", "part_swap")]
        return out

    changes: list[WhatChangedChange] = []
    # machine figures
    for _, g in sorted(_group(stops, base, week, lambda s: (_key(s.machine),) if _key(s.machine) else None).items()):
        nb, nw = len(g.stops_b) / wk, len(g.stops_w)
        ok, why = threshold(stops_before=nb, stops_after=nw, before=nb, after=nw, minutes=False)
        if not ok:
            continue
        rise = g.rise(week_start)
        pct = _pct(nb, nw)
        direction = "up" if nw > nb else "down"
        drivers = _dedupe(fault_drivers(direction, g.machine) + _machine_records(g.machine or "", rise, plc_changes,
                                                                                part_swaps) + line_wide)
        changes.append(WhatChangedChange(
            key=f"machine|{_key(g.machine)}", scope="machine", metric="machine_stops", label=f"Stops on {g.machine}",
            unit="stops", machine=g.machine, before=round_half(nb, 2), after=float(nw), delta=round_half(nw - nb, 2),
            pct=pct, direction=direction, stops_before=round_half(nb, 2), stops_after=nw, rise_at=rise,
            why_counted=why,
            headline=f"Stops on {g.machine} {_ratio_word(nb, nw, pct)} ({_num(nb)} to {_num(nw)} a week)",
            drivers=drivers, no_driver=None if drivers else NO_DRIVER, refs=g.refs()))

    machines = list(changes)
    lines: list[WhatChangedChange] = []
    # line figures
    line_refs = [s.ref for s in sorted((s for s in stops if week.holds(s.start) and _minutes(s) is not None),
                                       key=lambda s: (_utc(s.start), s.ref))][:MAX_REFS]
    line_rise = min((_utc(s.start) for s in stops if week.holds(s.start) and _minutes(s) is not None),
                    default=week_start)
    nb_line = b.stops / wk
    mb = None if b.mttr_minutes is None else float(b.mttr_minutes)
    ma = None if w.mttr_minutes is None else float(w.mttr_minutes)
    line_figs: list[tuple[Metric, str, str, float, float, float, float, bool]] = [
        ("downtime", "Downtime", "min", b.downtime_minutes / wk, w.downtime_minutes, nb_line, w.stops, True),
        ("repeat_stops", "Repeat stops", "stops", b.repeat_stops / wk, w.repeat_stops, b.repeat_stops / wk,
         w.repeat_stops, False),
    ]
    if mb is not None and ma is not None:
        line_figs.insert(1, ("mttr", "MTTR", "min", mb, ma, nb_line, w.stops, True))
    for metric, label, unit, before, after, sb, sa, is_min in line_figs:
        before = round_half(before, 2)
        ok, why = threshold(stops_before=sb, stops_after=sa, before=before, after=after, minutes=is_min)
        if not ok:
            continue
        pct = _pct(before, after)
        direction = "up" if after > before else "down"
        word = f"{direction} {abs(round_half(pct, 0)):.0f}%" if pct is not None else "up from none"
        tail = " min" if unit == "min" else " a week"
        machine_recs = [d for m in machines if m.direction == direction for d in m.drivers
                        if d.kind in ("plc_change", "part_swap")]
        drivers = _dedupe(fault_drivers(direction) + machine_recs + line_wide)
        lines.append(WhatChangedChange(
            key=f"line|{metric}", scope="line", metric=metric, label=label, unit=unit, before=before,
            after=float(after), delta=round_half(after - before, 2), pct=pct, direction=direction,
            stops_before=round_half(nb_line, 2), stops_after=w.stops, rise_at=line_rise, why_counted=why,
            headline=f"{label} {word} ({_num(before)} to {_num(after)}{tail})", drivers=drivers,
            no_driver=None if drivers else NO_DRIVER, refs=line_refs))

    changes += lines
    changes += [c for c, _ in faults]
    changes.sort(key=lambda c: (_ORDER[c.metric], -abs(c.delta), c.key))
    return WhatChangedResult(
        line=line, as_of=as_of,
        week=WhatChangedWindow(start=week.start, end=week.end, days=week.days),
        baseline=WhatChangedWindow(start=base.start, end=base.end, days=base.days),
        stops_week=w.stops, stops_baseline=b.stops,
        excluded_missing_end=b.excluded_missing_end + w.excluded_missing_end,
        changes=changes, card=_card(changes, fault_words))


def suggestion(r: WhatChangedResult, *, line_href: str) -> Optional[WhatChangedSuggestion]:
    """Brief 154 adapter: the week's headline change as one suggestion, or None when nothing passed the threshold.

    The rule decides; the title is the card text. The dedupe key holds the line, the change and the week, so the
    same finding is not suggested twice while it is open."""
    if not r.changes or r.card.change_key is None:
        return None
    c = next(x for x in r.changes if x.key == r.card.change_key)
    cites = list(dict.fromkeys(c.refs[:10] + [d.ref for d in c.drivers]))
    return WhatChangedSuggestion(
        line=r.line, title=r.card.text[:300], why=f"A fixed rule ({METHOD_VERSION}): {c.why_counted}",
        cites=cites, action_label="Open what changed on the line", action_href=line_href,
        dedupe_key=f"what_changed|{_key(r.line)}|{c.key}|{r.week.end.isoformat()}", week_end=r.week.end)


__all__ = [
    "BASELINE_WEEKS", "DRIVER_DAYS", "METHOD_SOURCE", "METHOD_VERSION", "MIN_MINUTES", "MIN_PCT", "MIN_STOPS",
    "NO_CHANGE", "NO_DRIVER", "WEEK_DAYS", "WhatChangedCard", "WhatChangedChange", "WhatChangedDriver",
    "WhatChangedPartSwap", "WhatChangedPlcChange", "WhatChangedResult", "WhatChangedRun", "WhatChangedSuggestion",
    "WhatChangedWindow", "compute", "suggestion", "threshold", "windows",
]
