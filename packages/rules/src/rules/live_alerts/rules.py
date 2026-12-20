"""The four live alert rules (brief 290, point 1). Deterministic: no model, no clock, no I/O, no plant writes.

* ``LIVE-STOP-1``   a machine stopped (not planned) longer than the p90 of the last 4 weeks of stops for that reason.
* ``LIVE-OEE-1``    OEE below the shift target for the whole of the last 30 minutes (every sample, not an average).
* ``LIVE-REPEAT-1`` the same fault code on the same machine 3 times in one shift.
* ``LIVE-QUIET-1``  a tag that normally reports has sent nothing for 10 minutes while its machine is running.
  A tag that is noisy (flips value constantly) is NOT an alert: noise is not silence, and a noisy tag is handled by
  the one-per-cause-per-hour rule in ``quiet``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Sequence

from . import thresholds as th
from .model import Candidate, Source


@dataclass(frozen=True)
class StopFact:
    machine_id: str
    machine_name: str
    reason: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    planned: bool = False


@dataclass(frozen=True)
class OeeSample:
    at: datetime
    oee_pct: float


@dataclass(frozen=True)
class FaultFact:
    machine_id: str
    machine_name: str
    code: str
    at: datetime


@dataclass(frozen=True)
class TagFact:
    tag_id: str
    name: str
    machine_id: Optional[str]
    last_value_at: Optional[datetime]
    machine_running: bool
    reports_every_seconds: Optional[float] = None     # None = we have not learned its rhythm yet


def long_stops(line_id: str, stops: Sequence[StopFact], history_minutes: dict[str, Sequence[float]], now: datetime, *,
               default_minutes: float = th.DEFAULT_STOP_MINUTES) -> list[Candidate]:
    out: list[Candidate] = []
    for st in stops:
        if st.planned or st.ended_at is not None:
            continue
        minutes = (now - st.started_at).total_seconds() / 60
        limit, src = th.stop_threshold(history_minutes.get(f"{st.machine_id}|{st.reason}", ()),
                                       default_minutes=default_minutes, reason=st.reason)
        if minutes > limit:
            out.append(Candidate(
                kind="long_stop", line_id=line_id, cause_key=f"{st.machine_id}|{st.reason}", at=now,
                machine_id=st.machine_id, title=f"{st.machine_name} stopped {minutes:.0f} min: {st.reason}",
                value=round(minutes, 1), threshold=round(limit, 1), unit="minute",
                why=f"{st.machine_name} has been stopped for {st.reason} for {minutes:.0f} min; usual longest is {limit:.0f} min.",
                source=src, link=f"/machines/{st.machine_id}", department="maintenance",
                detail={"reason": st.reason, "since": st.started_at.isoformat()}))
    return out


def oee_below_target(line_id: str, samples: Sequence[OeeSample], target_pct: float, now: datetime) -> list[Candidate]:
    """Every sample of the last 30 minutes is below target, and the samples reach back across the whole window."""
    start = now - timedelta(minutes=th.OEE_WINDOW_MINUTES)
    window = sorted((x for x in samples if start <= x.at <= now), key=lambda x: x.at)
    if len(window) < 2 or window[0].at > start + timedelta(minutes=5) or window[-1].at < now - timedelta(minutes=5):
        return []                                          # not enough evidence to say "for 30 minutes"
    if any(x.oee_pct >= target_pct for x in window):
        return []
    worst = max(x.oee_pct for x in window)                 # the best it did in the window: still below target
    return [Candidate(
        kind="oee_below_target", line_id=line_id, cause_key="oee", at=now, machine_id=None,
        title=f"OEE under {target_pct:.0f}% for {th.OEE_WINDOW_MINUTES} min", value=round(worst, 1),
        threshold=round(target_pct, 1), unit="percent",
        why=f"OEE stayed below the shift target of {target_pct:.0f}% for {th.OEE_WINDOW_MINUTES} min (best reading {worst:.0f}%).",
        source=Source("LIVE-OEE-1", f"The line's shift target ({target_pct:.0f}%), held for {th.OEE_WINDOW_MINUTES} minutes"),
        link=f"/lines/{line_id}/live", department="production")]


def repeat_faults(line_id: str, faults: Sequence[FaultFact], shift_start: datetime, now: datetime) -> list[Candidate]:
    counts: dict[tuple[str, str], list[FaultFact]] = {}
    for f in faults:
        if shift_start <= f.at <= now:
            counts.setdefault((f.machine_id, f.code), []).append(f)
    out: list[Candidate] = []
    for (mid, code), fs in sorted(counts.items()):
        if len(fs) >= th.REPEAT_FAULT_COUNT:
            name = fs[0].machine_name
            out.append(Candidate(
                kind="repeat_fault", line_id=line_id, cause_key=f"{mid}|{code}", at=now, machine_id=mid,
                title=f"{name}: fault {code} {len(fs)} times this shift", value=float(len(fs)),
                threshold=float(th.REPEAT_FAULT_COUNT), unit="time",
                why=f"Fault {code} on {name} came {len(fs)} times this shift; the rule is {th.REPEAT_FAULT_COUNT}.",
                source=Source("LIVE-REPEAT-1", f"The same fault {th.REPEAT_FAULT_COUNT} times in one shift"),
                link=f"/machines/{mid}", department="maintenance", detail={"code": code}))
    return out


def quiet_tags(line_id: str, tags: Sequence[TagFact], now: datetime) -> list[Candidate]:
    out: list[Candidate] = []
    for t in tags:
        if not t.machine_running:
            continue                                       # a stopped machine is allowed to go quiet
        gap = (now - t.last_value_at).total_seconds() if t.last_value_at else None
        if gap is None or gap < th.QUIET_TAG_MINUTES * 60:
            continue
        out.append(Candidate(
            kind="tag_quiet", line_id=line_id, cause_key=t.tag_id, at=now, machine_id=t.machine_id,
            title=f"Tag {t.name} sent nothing for {gap / 60:.0f} min", value=round(gap / 60, 1),
            threshold=float(th.QUIET_TAG_MINUTES), unit="minute",
            why=f"Tag {t.name} has not reported for {gap / 60:.0f} min while its machine runs; the rule is {th.QUIET_TAG_MINUTES} min.",
            source=Source("LIVE-QUIET-1", f"No value for {th.QUIET_TAG_MINUTES} minutes while the machine is running"),
            link=f"/lines/{line_id}/live", department="maintenance"))
    return out
