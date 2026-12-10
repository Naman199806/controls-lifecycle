"""Which fixes are proven enough to become an SOP: one fixed rule, no model, no clock, no I/O.

A candidate is the same fault on the same machine fixed the same way (same part fitted, or the same confirmed
job summary from brief 155) at least ``MIN_FIXES`` times within ``WINDOW_DAYS`` before ``now``, on a machine
and fault that has no SOP yet. The fixes that make the candidate are the only ones a draft may cite.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Literal, Optional

from parser.core import normalize_catalog_number

RULE_ID = "sop_from_fix.repeat_fix.v1"
MIN_FIXES = 3
WINDOW_DAYS = 183            # six months
RULE_SOURCE = ("Racklore rule sop_from_fix.repeat_fix.v1 (brief 158): the same fault on the same machine fixed the "
               "same way (the same part fitted, or the same confirmed job summary) at least 3 times in 183 days, with "
               "no SOP for that machine and fault yet. A method that worked more than once on that machine is the one "
               "to standardise (TWI Job Instruction: standardise the method that works; an engineer approves it).")
MAX_CITED = 20               # fixes cited by one candidate (newest first)

Source = Literal["incident", "work_order"]
Way = Literal["part", "summary"]


@dataclass(frozen=True)
class ManualPage:
    """A manual page a fix cited (through a confirmed fault-code row: document + page)."""
    document_id: str
    page: int
    filename: Optional[str] = None
    code: Optional[str] = None


@dataclass(frozen=True)
class Fix:
    """One fix from the plant's own record. ``id`` is what a draft cites: "inc:<uuid>" or "wo:<uuid>"."""
    id: str
    source: Source
    machine_id: str
    fault_code: Optional[str]
    fixed_at: datetime
    title: str = ""
    notes: tuple[str, ...] = ()
    parts: tuple[str, ...] = ()            # catalog numbers as recorded
    tools: tuple[str, ...] = ()
    minutes: Optional[int] = None          # stop to running again, when recorded
    summary: Optional[str] = None          # a CONFIRMED job summary only (brief 155); never a draft
    manual_pages: tuple[ManualPage, ...] = ()
    href: Optional[str] = None


@dataclass(frozen=True)
class Candidate:
    machine_id: str
    fault_code: str                        # as most recently recorded
    fault_key: str
    way: Way
    way_value: str                         # the part (normalized) or the summary as confirmed
    fixes: tuple[Fix, ...]                 # newest first, at most MAX_CITED
    count: int
    first_at: datetime
    last_at: datetime
    median_minutes: Optional[int]
    rule_id: str = RULE_ID

    @property
    def reason(self) -> str:
        how = f"with part {self.way_value}" if self.way == "part" else "the same way (confirmed summary)"
        return (f"Fault {self.fault_code} fixed {how} {self.count} times between {self.first_at.date().isoformat()} "
                f"and {self.last_at.date().isoformat()}, and this machine has no SOP for it yet.")


def fault_key(code: Optional[str]) -> str:
    """'E-0101', 'e 101' and 'E101' are one fault: letters and digits only, upper case, leading zeros dropped."""
    k = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", k)


def part_label(raw: str) -> str:
    """The catalog number as shown: normalized by parser.core."""
    base = normalize_catalog_number(raw or "")[0]
    return (base or "").strip().upper()


def part_key(raw: str) -> str:
    """The catalog number as compared: 'VC-40', 'vc 40' and 'VC40' are one part."""
    return re.sub(r"[^A-Z0-9]", "", part_label(raw))


def summary_key(text: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def most_common(values: Sequence[str]) -> str:
    """The spelling used most often; on a tie, the first given (callers pass newest first)."""
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return max(counts, key=lambda v: (counts[v], -values.index(v)))


def _ways(f: Fix) -> list[tuple[Way, str, str]]:
    """(way, key, shown value) for each way this fix was done."""
    out: list[tuple[Way, str, str]] = []
    seen: set[str] = set()
    for p in f.parts:
        k = part_key(p)
        if k and k not in seen:
            seen.add(k)
            out.append(("part", k, part_label(p)))
    if f.summary and summary_key(f.summary):
        out.append(("summary", summary_key(f.summary), f.summary.strip()))
    return out


def find_candidates(fixes: Iterable[Fix], *, existing_sops: Iterable[tuple[str, Optional[str]]], now: datetime,
                    min_fixes: int = MIN_FIXES, window_days: int = WINDOW_DAYS) -> list[Candidate]:
    """Candidates by the rule, most fixes first. ``existing_sops`` is (machine id, fault code) of every SOP already
    written (any status): such a machine and fault is never a candidate."""
    covered = {(str(m), fault_key(c)) for m, c in existing_sops if fault_key(c)}
    since = now - timedelta(days=window_days)
    groups: dict[tuple[str, str], list[Fix]] = {}
    for f in fixes:
        k = fault_key(f.fault_code)
        if not k or not (since <= f.fixed_at <= now) or (str(f.machine_id), k) in covered:
            continue
        groups.setdefault((str(f.machine_id), k), []).append(f)
    out: list[Candidate] = []
    for (machine_id, k), group in groups.items():
        by_way: dict[tuple[Way, str], list[Fix]] = {}
        labels: dict[tuple[Way, str], list[str]] = {}
        for f in sorted(group, key=lambda x: (x.fixed_at, x.id), reverse=True):
            for way, key, value in _ways(f):
                by_way.setdefault((way, key), []).append(f)
                labels.setdefault((way, key), []).append(value)
        shown = {k: most_common(v) for k, v in labels.items()}
        best: Optional[tuple[Way, str]] = None
        for wk, fs in sorted(by_way.items(), key=lambda kv: (-len({f.id for f in kv[1]}), kv[0][0] != "part", kv[0][1])):
            if len({f.id for f in fs}) >= min_fixes:
                best = wk
                break
        if best is None:
            continue
        uniq = {f.id: f for f in by_way[best]}
        fs_sorted = sorted(uniq.values(), key=lambda f: (f.fixed_at, f.id), reverse=True)
        mins = [f.minutes for f in fs_sorted if isinstance(f.minutes, int) and f.minutes >= 0]
        out.append(Candidate(
            machine_id=machine_id, fault_code=(fs_sorted[0].fault_code or "").strip(), fault_key=k, way=best[0],
            way_value=shown[best], fixes=tuple(fs_sorted[:MAX_CITED]), count=len(fs_sorted),
            first_at=fs_sorted[-1].fixed_at, last_at=fs_sorted[0].fixed_at,
            median_minutes=int(round(median(mins))) if mins else None))
    return sorted(out, key=lambda c: (-c.count, -c.last_at.timestamp(), c.machine_id, c.fault_key))


def candidate_for(fixes: Sequence[Fix], *, machine_id: str, fault_code: str, existing_sops: Iterable[tuple[str, Optional[str]]],
                  now: datetime) -> Optional[Candidate]:
    """The candidate for one machine and fault, or None when the rule does not hold (any more)."""
    want = fault_key(fault_code)
    for c in find_candidates(fixes, existing_sops=existing_sops, now=now):
        if c.machine_id == str(machine_id) and c.fault_key == want:
            return c
    return None
