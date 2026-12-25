"""Bad-day drills (brief 305): the deterministic part. Count what arrived against what the simulated plant published,
judge each check, write the report. No Docker, no network (``test_core.py``)."""
from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

RECOVER_LIMIT_S = 120.0

NO_LOSS = "every reading stored exactly once"
RECOVER = "live numbers back within 2 min"
ALERT = "ops alert fires and clears"
WORDS = "plant sees plain words, no error page"
GAPS = "what could not be read is recorded as a gap, and only that"

# Gaps the drills found in the product. Each is reported as KNOWN GAP instead of failing the run, so the nightly run stays
# useful; the fix is outside brief 305's files (see its PR). Remove the line with the fix. Lost data is never excused.
KNOWN_GAPS: dict[tuple[str, str], str] = {
    ("network_drop", RECOVER): "after a long outage the collector waits out its upload back-off (up to 15 min) even though "
                               "its health reports already get through (collector/mapping/uplink.py)",
    ("disk_full", ALERT): "no ops alert watches the plant PC's free disk space; the heartbeat does not report it",
}


@dataclass
class Comparison:
    published: int
    stored: int
    lost: list[int]
    duplicated: list[int]
    wrong_time: list[int]
    unobserved: list[int]      # published while the plant PC was off: nothing was there to read them
    unknown: list[int]         # stored but never published
    gapped: list[int] = field(default_factory=list)   # not stored, and inside a gap the product recorded

    @property
    def data_lost(self) -> int:
        return len(self.lost)

    @property
    def exactly_once(self) -> bool:
        return not (self.lost or self.duplicated or self.wrong_time or self.unknown)


def compare(truth: Iterable[tuple[int, datetime]], stored: Iterable[tuple[int, datetime]],
            *, unobserved: Optional[tuple[datetime, datetime]] = None,
            gaps: Iterable[tuple[datetime, datetime]] = (),
            tolerance: timedelta = timedelta(milliseconds=2)) -> Comparison:
    """``truth`` and ``stored`` are (counter value, source time). The counter is unique, so it names a reading."""
    published = dict(truth)
    rows = list(stored)
    times = Counter(k for k, _ in rows)
    missing = sorted(k for k in published if k not in times)
    off = [k for k in missing if unobserved and unobserved[0] <= published[k] <= unobserved[1]]
    spans = list(gaps)
    named = [k for k in missing if k not in set(off) and any(a <= published[k] <= b for a, b in spans)]
    return Comparison(
        published=len(published), stored=len(rows),
        lost=[k for k in missing if k not in set(off) | set(named)], gapped=named,
        duplicated=sorted(k for k, n in times.items() if n > 1),
        wrong_time=sorted({k for k, ts in rows if k in published and times[k] == 1 and abs(ts - published[k]) > tolerance}),
        unobserved=off,
        unknown=sorted(k for k in times if k not in published))


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class DrillResult:
    drill: str
    title: str
    detect_s: Optional[float] = None
    recover_s: Optional[float] = None
    published: int = 0
    lost: Optional[int] = None
    duplicated: Optional[int] = None
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def check(self, name: str, ok: bool, detail: str) -> bool:
        self.checks.append(Check(name, bool(ok), detail))
        return bool(ok)

    def status(self, c: Check) -> str:
        if c.ok:
            return "pass"
        return "known gap" if (self.drill, c.name) in KNOWN_GAPS else "fail"

    @property
    def failed(self) -> bool:
        return not self.checks or any(self.status(c) == "fail" for c in self.checks)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> "DrillResult":
        d = json.loads(text)
        d["checks"] = [Check(**c) for c in d["checks"]]
        return cls(**d)


def caught_up(truth: Iterable[tuple[int, datetime]], stored: Iterable[tuple[int, datetime]], cut: datetime,
              since: datetime, booted: bool = False) -> bool:
    """Is everything published after ``since`` and up to ``cut`` stored, with at least one reading after ``since``?
    ``booted``: the plant PC was off, so count from the first reading it took once it was back. Nothing can
    read what the plant published while the PC was still starting; those are counted apart (``unobserved``)."""
    rows = list(stored)
    after = [ts for _, ts in rows if ts > since]
    if not after:
        return False
    start = min(after) if booted else since
    have = {k for k, _ in rows}
    return all(k in have for k, ts in truth if start < ts <= cut)


def set_clock(path: Path, offset: str) -> None:
    """Move the plant PC's faked clock, in one step. libfaketime reads this file on every clock call; a read while it
    is being written in place makes libfaketime end the collector ("failed to parse FAKETIME"): clock_race.py."""
    new = path.with_name(path.name + ".new")
    new.write_text(offset + "\n")
    os.replace(new, path)


def duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "not detected"
    s = int(round(seconds))
    return f"{s} s" if s < 120 else f"{s // 60} min {s % 60} s"


def markdown(results: list[DrillResult]) -> str:
    out = ["## Bad-day drills (SIMULATED line, sample data)", "",
           "| Drill | Time to detect | Time to recover | Data lost | Duplicated | Result |", "|---|---|---|---|---|---|"]
    for r in results:
        gap = any(r.status(c) == "known gap" for c in r.checks)
        verdict = "FAIL" if r.failed else ("pass, with a KNOWN GAP" if gap else "pass")
        num = lambda v: "not counted" if v is None else str(v)  # noqa: E731
        recover = "not recovered" if r.recover_s is None else duration(r.recover_s)
        out.append(f"| {r.title} | {duration(r.detect_s)} | {recover} | {num(r.lost)} | {num(r.duplicated)} | {verdict} |")
    for r in results:
        out += ["", f"### {r.title}", ""]
        for c in r.checks:
            status = r.status(c)
            line = f"- **{status.upper()}** {c.name}: {c.detail}"
            if status == "known gap":
                line += f". Gap: {KNOWN_GAPS[(r.drill, c.name)]}"
            elif c.ok and (r.drill, c.name) in KNOWN_GAPS:
                line += ". This was a known gap and now passes: remove it from KNOWN_GAPS"
            out.append(line)
        out += [f"- {n}" for n in r.notes]
    return "\n".join(out) + "\n"
