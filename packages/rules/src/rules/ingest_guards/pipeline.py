"""The guards in their fixed order for one tag (brief 292): drift -> order and duplicates -> scale and range -> counter
steps -> gaps. Returns the clean readings, the counter steps that may be counted, and the log of every guard that fired.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Optional, Sequence

from .counters import CounterRule, CounterStep, normalise_counter
from .gaps import Gap, find_gaps, in_gap
from .models import GuardLog, Reading
from .timeline import correct_drift, order_and_dedupe
from .units import TagSpec, apply_spec

if TYPE_CHECKING:
    from ..live_kpi import MachineLive, StateSpan


@dataclass
class GuardedCounter:
    readings: list[Reading]
    steps: list[CounterStep]
    gaps: list[Gap]
    counted: float                               # parts that can be placed in time
    unattributed: float                          # parts across a gap that were not added
    log: GuardLog = field(default_factory=GuardLog)


def guard_counter(readings: Sequence[Reading], *, tag: str = "", spec: Optional[TagSpec] = None, rule: CounterRule = CounterRule(),
                  interval_s: Optional[float] = None, window_end: Optional[datetime] = None,
                  log: Optional[GuardLog] = None) -> GuardedCounter:
    log = log if log is not None else GuardLog()
    rs = correct_drift(readings, tag=tag, log=log)
    rs = order_and_dedupe(rs, tag=tag, log=log)
    if spec is not None:
        rs = apply_spec(spec, rs, log).used
    gaps = find_gaps(rs, interval_s=interval_s, window_end=window_end, tag=tag, log=log)
    steps = normalise_counter(rs, rule, tag=tag, log=log)
    counted = unattributed = 0.0
    for s in steps:
        # a reset step is what the counter shows since it came back, which lies after the gap
        if s.kind != "reset" and in_gap(s.start, s.ts, gaps):
            unattributed += s.delta
            if s.delta:
                log.add("counts_in_gap", s.ts, tag, "step_spans_gap", f"{s.delta:g} counted across a gap of unknown time: not added", amount=s.delta)
        else:
            counted += s.delta
    return GuardedCounter(rs, steps, gaps, counted, unattributed, log)


@dataclass
class GuardedMachine:
    machine: "MachineLive"
    gaps: list[Gap]
    unknown_minutes: float
    unattributed: float
    log: GuardLog
    speed: list[Reading] = field(default_factory=list)      # speed readings in engineering units, suspect ones held back


def _spans(machine_id: str, states: Sequence[Reading], window_end: datetime) -> list["StateSpan"]:
    from ..live_kpi import StateSpan
    good = [r for r in states if r.value is not None]
    out: list[StateSpan] = []
    for r in good:
        if out and out[-1].state == r.value:
            continue
        if out:
            out[-1] = StateSpan(machine_id, out[-1].state, out[-1].start, r.ts)
        out.append(StateSpan(machine_id, str(r.value), r.ts, None))
    return out


def guard_machine(machine_id: str, *, states: Sequence[Reading], good: Sequence[Reading], reject: Sequence[Reading],
                  window_end: datetime, ideal_cycle_seconds: float, interval_s: Optional[float] = None,
                  good_spec: Optional[TagSpec] = None, reject_spec: Optional[TagSpec] = None,
                  good_rule: CounterRule = CounterRule(), reject_rule: CounterRule = CounterRule(),
                  speed: Sequence[Reading] = (), speed_spec: Optional[TagSpec] = None, name: str = "") -> GuardedMachine:
    """Everything the live OEE needs for one machine, from raw readings: guarded counts, state spans with unknown cut in."""
    from ..live_kpi import MachineLive
    from .gaps import spans_with_unknown, unknown_minutes
    log = GuardLog()
    g = guard_counter(good, tag="GoodCount", spec=good_spec, rule=good_rule, interval_s=interval_s, window_end=window_end, log=log)
    s = guard_counter(reject, tag="RejectCount", spec=reject_spec, rule=reject_rule, interval_s=interval_s, window_end=window_end, log=log)
    st = order_and_dedupe(correct_drift(states, tag="State", log=log), tag="State", log=log)
    spans = spans_with_unknown(_spans(machine_id, st, window_end), g.gaps, window_end)
    m = MachineLive(machine_id=machine_id, spans=spans, good=round(g.counted), scrap=round(s.counted),
                    ideal_cycle_seconds=ideal_cycle_seconds, name=name)
    sp = order_and_dedupe(correct_drift(speed, tag="Speed", log=log), tag="Speed", log=log) if speed else []
    if speed_spec is not None:
        sp = apply_spec(speed_spec, sp, log).used
    return GuardedMachine(m, g.gaps, unknown_minutes(spans, machine_id), g.unattributed, log, sp)
