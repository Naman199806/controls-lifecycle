"""Which records a job brief may use: a fixed rule, no LLM (brief 155).

Input is plain facts the caller read from the store (past stops of the same machine, the fault-code manual row,
storeroom bins, the machine's LOTO procedure, brief 152's back-up time when it is wired). Output is a short list of
:class:`BriefRecord`, each in one of five slots. The writer (:mod:`.brief`) may only cite these records; a slot with
no record gets no line ("no record, no line").

The rule, in order:

* **Past stops**: resolved or closed stops (incidents, or closed corrective work orders) on the *same machine* with
  the *same fault code* (punctuation and case ignored), started within 365 days before this stop, newest first,
  at most 20. The stop itself is never its own history.
* **meaning**: the confirmed fault-code manual row for the code (page cited), and the most recent past stop
  (what it was, when). Up to two records.
* **fixes**: what fixed those past stops (a confirmed job summary wins over the raw "what fixed it" text), grouped
  by the same fix written the same way, the most recently used first; at most three distinct fixes, each citing
  its most recent stop and counting how often it was used.
* **part**: the first part fitted on the most recent past stop that fitted one, and the storeroom row holding that
  catalog number (bin and quantity) when there is one.
* **back_up**: brief 152's estimate, verbatim, when the caller passes one.
* **safety**: the machine's LOTO procedure (energy sources on file), when there is one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Mapping, Optional, Sequence

Slot = Literal["meaning", "fixes", "part", "back_up", "safety"]
SLOTS: tuple[Slot, ...] = ("meaning", "fixes", "part", "back_up", "safety")
WINDOW_DAYS = 365
MAX_PAST = 20
MAX_FIXES = 3
MAX_TEXT = 400
RULE = "job_brief.select.v1"


def fault_key(code: Optional[str]) -> Optional[str]:
    """'F-231', 'f 231', 'F231' -> 'F231'. None for an empty code."""
    k = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return k or None


def _clip(v: Optional[str], n: int = MAX_TEXT) -> str:
    return re.sub(r"\s+", " ", v or "").strip()[:n]


# ---- inputs (plain facts read by the caller) ---------------------------------------------------

@dataclass(frozen=True)
class StopFacts:
    """The open stop or work order the brief is for."""
    ref: str                                   # "incident:<id>" or "work_order:<id>"
    machine_id: Optional[str]
    machine: Optional[str]
    fault_code: Optional[str]
    started_at: datetime
    title: str = ""


@dataclass(frozen=True)
class PartUse:
    catalog: str                               # base catalog number (normalized by the store)
    qty: int = 1
    event_id: Optional[str] = None


@dataclass(frozen=True)
class PastStop:
    ref: str                                   # "incident:<id>" or "work_order:<id>"
    href: str
    machine_id: Optional[str]
    fault_code: Optional[str]
    started_at: datetime
    title: str
    fix_text: Optional[str] = None
    confirmed_summary: Optional[str] = None    # a confirmed job summary (filed to line main)
    summary_href: Optional[str] = None
    parts: tuple[PartUse, ...] = ()
    status: str = "resolved"


@dataclass(frozen=True)
class FaultMeaning:
    ref: str                                   # "fault_code:<id>"
    href: str
    code: str
    meaning: Optional[str]
    page: Optional[int] = None
    source: Optional[str] = None               # manual filename


@dataclass(frozen=True)
class Bin:
    ref: str                                   # "storeroom_item:<id>"
    href: str
    catalog: str
    bin: Optional[str]
    on_hand: int


@dataclass(frozen=True)
class LotoProcedure:
    ref: str                                   # "loto_template:<id>"
    href: str
    energy_sources: int
    kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class BackUpTime:
    """Brief 152's estimate, passed through verbatim (this module never computes one)."""
    ref: str
    href: str
    sentence: str
    count: int


# ---- output --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BriefRecord:
    ref: str
    slot: Slot
    kind: str                                  # incident | work_order | fault_code | storeroom_item | loto_template | back_up_time
    title: str
    href: str
    facts: Mapping[str, object] = field(default_factory=dict)
    at: Optional[datetime] = None


def _kind(ref: str) -> str:
    return ref.split(":", 1)[0]


def past_stops(stop: StopFacts, history: Sequence[PastStop]) -> list[PastStop]:
    """Same machine, same fault code, resolved or closed, in the window, newest first, at most 20."""
    key = fault_key(stop.fault_code)
    if not stop.machine_id or key is None:
        return []
    since = stop.started_at - timedelta(days=WINDOW_DAYS)
    got = [p for p in history
           if p.ref != stop.ref and p.machine_id == stop.machine_id and fault_key(p.fault_code) == key
           and p.status in ("resolved", "closed") and since <= p.started_at <= stop.started_at]
    got.sort(key=lambda p: (p.started_at, p.ref), reverse=True)
    return got[:MAX_PAST]


def _fix_of(p: PastStop) -> Optional[str]:
    return _clip(p.confirmed_summary) or _clip(p.fix_text) or None


def select_records(stop: StopFacts, history: Sequence[PastStop], *, meanings: Sequence[FaultMeaning] = (),
                   bins: Mapping[str, Bin] | None = None, loto: Optional[LotoProcedure] = None,
                   back_up: Optional[BackUpTime] = None) -> list[BriefRecord]:
    """The records a brief may cite, in slot order. Deterministic: same input, same output."""
    out: list[BriefRecord] = []
    past = past_stops(stop, history)
    key = fault_key(stop.fault_code)

    # meaning: the manual row, then the last time it happened
    m = next((x for x in meanings if fault_key(x.code) == key and _clip(x.meaning)), None) if key else None
    if m is not None:
        out.append(BriefRecord(ref=m.ref, slot="meaning", kind=_kind(m.ref), title=f"Fault code {m.code}",
                               href=m.href, facts={"code": m.code, "meaning": _clip(m.meaning), "page": m.page,
                                                   "source": m.source}))
    if past:
        last = past[0]
        out.append(BriefRecord(ref=last.ref, slot="meaning", kind=_kind(last.ref), title=_clip(last.title, 200),
                               href=last.href, at=last.started_at,
                               facts={"code": last.fault_code, "what": _clip(last.title, 200),
                                      "date": last.started_at.date().isoformat()}))

    # fixes that worked: grouped by the same words, most recently used first
    groups: dict[str, list[PastStop]] = {}
    order: list[str] = []
    for p in past:
        fix = _fix_of(p)
        if not fix:
            continue
        g = fix.lower().rstrip(".")
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(p)
    for g in order[:MAX_FIXES]:
        ps = groups[g]
        p = ps[0]
        out.append(BriefRecord(ref=p.ref, slot="fixes", kind=_kind(p.ref), title=_clip(p.title, 200),
                               href=p.summary_href if p.confirmed_summary and p.summary_href else p.href,
                               at=p.started_at,
                               facts={"fix": _fix_of(p), "times": len(ps), "last": p.started_at.date().isoformat(),
                                      "confirmed": bool(p.confirmed_summary)}))

    # the part swapped last time, and where the spare is
    with_part = next((p for p in past if p.parts), None)
    if with_part is not None:
        part = with_part.parts[0]
        href = with_part.href + (f"#event-{part.event_id}" if part.event_id else "")
        out.append(BriefRecord(ref=with_part.ref, slot="part", kind=_kind(with_part.ref),
                               title=_clip(with_part.title, 200), href=href, at=with_part.started_at,
                               facts={"catalog": part.catalog, "qty": part.qty,
                                      "date": with_part.started_at.date().isoformat()}))
        b = (bins or {}).get(part.catalog)
        if b is not None:
            out.append(BriefRecord(ref=b.ref, slot="part", kind=_kind(b.ref), title=f"Storeroom {b.catalog}",
                                   href=b.href, facts={"catalog": b.catalog, "bin": b.bin, "on_hand": b.on_hand}))

    if back_up is not None and _clip(back_up.sentence):
        out.append(BriefRecord(ref=back_up.ref, slot="back_up", kind="back_up_time", title="Expected back-up time",
                               href=back_up.href, facts={"sentence": _clip(back_up.sentence), "count": back_up.count}))

    if loto is not None and loto.energy_sources > 0:
        out.append(BriefRecord(ref=loto.ref, slot="safety", kind=_kind(loto.ref), title="LOTO procedure",
                               href=loto.href, facts={"energy_sources": loto.energy_sources,
                                                      "kinds": list(loto.kinds)}))
    return out


__all__ = ["RULE", "SLOTS", "WINDOW_DAYS", "BackUpTime", "Bin", "BriefRecord", "FaultMeaning", "LotoProcedure",
           "PartUse", "PastStop", "Slot", "StopFacts", "fault_key", "past_stops", "select_records"]
