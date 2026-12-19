"""Confirm a mapping with live values (brief 281): watch the candidates for a window (10 minutes by default).

Pure function over recorded samples, so it is the same code for the collector's watch, a replay and the tests.
A running bit that toggles with the count, and a count that only goes up, is confirmed. Anything contradictory
is flagged with the reason. Read-only: it never talks to a plant system; the samples come from the collector.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional, Sequence

WINDOW_MINUTES = 10
MIN_SAMPLES = 5

Sample = tuple[datetime, Any]


@dataclass
class Check:
    role: str
    status: str                      # confirmed | flagged | insufficient | no_data
    reasons: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class MachineCheck:
    checks: dict[str, Check]

    @property
    def status(self) -> str:
        sts = {c.status for c in self.checks.values()}
        for s in ("flagged", "no_data", "insufficient"):
            if s in sts:
                return s
        return "confirmed" if sts else "no_data"


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "on"):
            return 1.0
        if s in ("false", "off"):
            return 0.0
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _clean(samples: Sequence[Sample]) -> list[tuple[datetime, float]]:
    out = [(t, n) for t, v in samples if (n := _num(v)) is not None]
    out.sort(key=lambda x: x[0])
    return out


def _at(series: list[tuple[datetime, float]], t: datetime) -> Optional[float]:
    """Last value at or before t (a step function)."""
    last = None
    for ts, v in series:
        if ts > t:
            break
        last = v
    return last


def _transitions(series: list[tuple[datetime, float]]) -> int:
    return sum(1 for a, b in zip(series, series[1:]) if (a[1] != 0) != (b[1] != 0))


def _coverage(series, window: timedelta) -> float:
    return (series[-1][0] - series[0][0]) / window if len(series) > 1 else 0.0


def confirm_machine(signals: Mapping[str, Sequence[Sample]], *, window_minutes: float = WINDOW_MINUTES,
                    polarity: Optional[Mapping[str, str]] = None) -> MachineCheck:
    """`signals` is {role: samples} for one machine; `polarity` is the e-stop polarity from the suggestion."""
    window = timedelta(minutes=window_minutes)
    data = {r: _clean(s) for r, s in signals.items()}
    checks: dict[str, Check] = {}

    def need(role: str) -> Optional[Check]:
        s = data.get(role)
        if not s:
            return Check(role, "no_data", ["No values were read for this tag."])
        if len(s) < MIN_SAMPLES or _coverage(s, window) < 0.9:
            return Check(role, "insufficient", [f"Watched {int(_coverage(s, window) * window_minutes)} of "
                                                f"{window_minutes:g} minutes ({len(s)} values). Keep watching."],
                         {"samples": len(s)})
        return None

    run = data.get("run_state") or []
    for role in signals:
        pre = need(role)
        if pre:
            checks[role] = pre
            continue
        s = data[role]
        vals = [v for _, v in s]
        reasons: list[str] = []
        stats: dict[str, Any] = {"samples": len(s)}
        if role in ("run_state", "cycle_complete", "e_stop") and any(v not in (0.0, 1.0) for v in vals):
            reasons.append("Values other than 0 and 1 appear; this is not a yes/no signal.")
        if role == "run_state":
            tr = _transitions(s)
            stats.update(transitions=tr, running_fraction=round(sum(1 for v in vals if v) / len(vals), 3))
            if tr == 0:
                reasons.append("Never changed during the watch: always "
                               + ("on" if vals[0] else "off") + ". A running bit should toggle.")
        elif role == "good_count":
            drops = [(a, b) for a, b in zip(s, s[1:]) if b[1] < a[1]]
            rise = s[-1][1] - s[0][1]
            stats.update(increase=rise, drops=len(drops))
            if drops:
                reasons.append(f"Went down {len(drops)} time(s) (for example {drops[0][0][1]:g} to {drops[0][1][1]:g}). "
                               "A good count only goes up.")
            if all(v == vals[0] for v in vals):
                reasons.append("Never changed during the watch.")
            if any(v != int(v) for v in vals):
                reasons.append("Has fractions; a part count is a whole number.")
        elif role == "fault_code":
            if any(v != int(v) for v in vals):
                reasons.append("Has fractions; a fault code is a whole number.")
            stats.update(codes=sorted({int(v) for v in vals if v == int(v)})[:10])
        elif role == "cycle_complete":
            rises = sum(1 for a, b in zip(s, s[1:]) if a[1] == 0 and b[1] != 0)
            stats.update(pulses=rises)
            if rises == 0:
                reasons.append("No pulse seen during the watch.")
            elif sum(1 for v in vals if v) > len(vals) * 0.5:
                reasons.append("Stays on more than half the time; a cycle pulse should be short.")
        elif role == "e_stop":
            tr = _transitions(s)
            stats["transitions"] = tr
            ok_true = (polarity or {}).get("e_stop") == "true_means_ok"
            stopped_true = (polarity or {}).get("e_stop") == "true_means_stopped"
            if run and (ok_true or stopped_true):
                bad = [t for t, v in s if (v == 0 if ok_true else v != 0) and (_at(run, t) or 0) != 0]
                if bad:
                    reasons.append(f"Shows 'e-stop active' while the machine is running ({len(bad)} values). "
                                   "The polarity may be backwards.")
        checks[role] = Check(role, "flagged" if reasons else "confirmed", reasons, stats)

    # cross checks: the running bit and the count have to agree
    rc, cc = checks.get("run_state"), checks.get("good_count")
    if rc and cc and rc.status != "insufficient" and cc.status != "insufficient" and "run_state" in data \
            and "good_count" in data and data["run_state"] and data["good_count"]:
        cnt = data["good_count"]
        up_total = up_idle = 0.0
        for (t0, v0), (t1, v1) in zip(cnt, cnt[1:]):
            d = v1 - v0
            if d <= 0:
                continue
            up_total += d
            if not (_at(data["run_state"], t0) or _at(data["run_state"], t1) or 0):
                up_idle += d
        run_frac = rc.stats.get("running_fraction", 0)
        if up_total == 0 and run_frac > 0.2:
            if cc.status != "flagged":
                _flag(cc, "The machine was running but the count never moved.")
            _flag(rc, "The count did not move while this bit said running; one of the two is the wrong tag.")
        elif up_total and up_idle / up_total > 0.2:
            _flag(cc, f"{up_idle / up_total:.0%} of the increase happened while the running bit was off.")
            _flag(rc, "The count rises while this bit says stopped; this may not be the running bit.")
    return MachineCheck(checks)


def _flag(c: Check, reason: str) -> None:
    c.status = "flagged"
    if reason not in c.reasons:
        c.reasons.append(reason)
