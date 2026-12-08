"""Troubleshoot ranking (brief 108): every fault finds its fix, in one fixed order, and each item says why.

Order (``TIERS``), best first:

1. **OEM fault-code entries** for this code: the OEM's own published fault-code set first, then the fault table
   read from the OEM manual and confirmed by a person, then rows an AI read from a manual (also confirmed by a
   person). Same order as ``store.oem.ORIGIN_RANK``.
2. **The plant's own fixes** from resolved and closed incidents with this code, one item per fix (the same fix
   written twice counts twice): the fix that cleared the fault most often first, then the one with fewer failed
   tries before it, then the most recent, then this machine before another machine of the same model.
3. **Manual pages** that mention the code and are not already cited above, by manual title then page.

Pure and deterministic: no clock, no I/O, no model calls. Same inputs, same order. Nothing here says a part is
compatible or safe to install; a ranked item is a place to look, and a person decides what to do.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional, Sequence

POLICY_VERSION = "fault-rank-1.0"
SOURCE = ("Ranking policy fault-rank-1.0 (brief 108, docs/integration-map.md): the equipment maker's documented "
          "remedy first (OEM publication, then the confirmed fault table of the OEM manual), then the plant's own "
          "recorded fixes from resolved incidents, then other manual pages that mention the code.")

Tier = Literal["oem", "plant", "manual"]
TIERS: tuple[str, ...] = ("oem", "plant", "manual")
ORIGINS: dict[str, int] = {"oem": 0, "rule": 1, "ai": 2}
MAX_ITEMS = 100
DEFAULT_LIMIT = 30


class FaultRankInputError(ValueError):
    """An input this rule cannot use. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


@dataclass(frozen=True)
class OemEntry:
    """One fault-code entry for the machine's model."""
    ref: str                                   # publication id (oem) or fault_code id (rule / ai)
    code: str
    origin: str                                # "oem" | "rule" | "ai"
    source_label: str                          # "Published by Krones" or the manual's file name
    meaning: Optional[str] = None
    causes: tuple[str, ...] = ()
    remedy: Optional[str] = None
    model: Optional[str] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None


@dataclass(frozen=True)
class PlantFix:
    """What fixed one resolved or closed incident."""
    incident_id: str
    title: str
    fault_code: Optional[str]
    fix_text: str
    resolved_at: datetime
    same_machine: bool = True                  # False: another machine of the same model
    failed_tries: int = 0                      # tries recorded as "did not work" before the fix


@dataclass(frozen=True)
class ManualHit:
    """A manual page whose text mentions the code."""
    document_id: str
    title: str
    page: int
    quote: str


@dataclass(frozen=True)
class RankedFix:
    position: int
    tier: str
    kind: str                                  # "oem_fault_code" | "plant_fix" | "manual_page"
    title: str
    detail: Optional[str]
    reason: str
    source: str                                # what a person opens to check it
    ref: str                                   # publication / fault_code / incident / document id
    origin: Optional[str] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None
    times_fixed: int = 0
    last_fixed_on: Optional[str] = None
    incident_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Ranking:
    code: Optional[str]
    items: tuple[RankedFix, ...]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE
    counts: dict[str, int] = field(default_factory=dict)


def code_key(raw: Optional[str]) -> Optional[str]:
    """Same rule as store.oem.code_key: upper case, letters and digits, leading zeros dropped. "f-214" -> "F214"."""
    if raw is None:
        return None
    key = re.sub(r"[^A-Z0-9]", "", str(raw).upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", key) or None


def _fix_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower()).rstrip(" .;:!")


def _times(n: int) -> str:
    return f"{n} time" if n == 1 else f"{n} times"


def _oem_reason(e: OemEntry) -> str:
    if e.origin == "oem":
        model = f" for {e.model}" if e.model else ""
        label = e.source_label[:1].lower() + e.source_label[1:] if e.source_label.startswith("Published") \
            else f"published by {e.source_label}"
        return f"OEM fault-code entry: {label}{model}, ranked first"
    where = f"{e.source_label} p. {e.page}" if e.page else e.source_label
    if e.origin == "rule":
        return f"OEM fault-code entry: fault table in {where}, confirmed by a person"
    return f"OEM fault-code entry read by AI from {where}, confirmed by a person; ranked below the fault table"


def _oem_items(want: Optional[str], oem: Sequence[OemEntry]) -> list[OemEntry]:
    for i, e in enumerate(oem):
        if e.origin not in ORIGINS:
            raise FaultRankInputError(f"unknown fault-code origin {e.origin!r}", field=f"oem[{i}].origin")
    seen: set[tuple[str, str]] = set()
    out = []
    for e in oem:
        if want and code_key(e.code) != want:
            continue
        k = (e.origin, e.ref)
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    out.sort(key=lambda e: (ORIGINS[e.origin], e.source_label.lower(), e.page or 0, e.ref))
    return out


@dataclass
class _Group:
    key: str
    fixes: list[PlantFix]

    @property
    def newest(self) -> PlantFix:
        return max(self.fixes, key=lambda f: (f.resolved_at, f.incident_id))

    @property
    def failed(self) -> int:
        return sum(max(0, f.failed_tries) for f in self.fixes)

    @property
    def same_machine(self) -> bool:
        return any(f.same_machine for f in self.fixes)


def _plant_groups(want: Optional[str], plant: Sequence[PlantFix]) -> list[_Group]:
    groups: dict[str, _Group] = {}
    for f in plant:
        if not f.fix_text or not f.fix_text.strip():
            continue
        if want and code_key(f.fault_code) != want:
            continue
        k = _fix_key(f.fix_text)
        groups.setdefault(k, _Group(k, [])).fixes.append(f)
    out = list(groups.values())
    out.sort(key=lambda g: (-len(g.fixes), g.failed, -g.newest.resolved_at.timestamp(), not g.same_machine, g.key))
    return out


def _plant_reason(g: _Group, shown_code: Optional[str]) -> str:
    what = shown_code or "this"
    bits = f"Plant fix: fixed {what} here {_times(len(g.fixes))}, last on {g.newest.resolved_at.date().isoformat()}"
    if g.failed:
        bits += f", {g.failed} failed tries before it"
    if not g.same_machine:
        bits += " (same model, another machine)"
    return bits


def rank(code: Optional[str], *, oem: Sequence[OemEntry] = (), plant: Sequence[PlantFix] = (),
         manual: Sequence[ManualHit] = (), limit: int = DEFAULT_LIMIT) -> Ranking:
    """Rank everything known about a fault code for one machine. ``code`` None: nothing is filtered by code."""
    if not isinstance(limit, int) or not 1 <= limit <= MAX_ITEMS:
        raise FaultRankInputError(f"limit must be 1 to {MAX_ITEMS}", field="limit")
    want = code_key(code)
    shown = code.strip() if code and code.strip() else None
    shown_key = (want if shown and code_key(shown) == want else shown)
    display = shown_key.upper() if shown_key else None
    items: list[RankedFix] = []

    oem_rows = _oem_items(want, oem)
    cited = {(e.document_id, e.page) for e in oem_rows if e.document_id and e.page}
    for e in oem_rows:
        items.append(RankedFix(
            position=0, tier="oem", kind="oem_fault_code", title=e.meaning or e.code, detail=e.remedy,
            reason=_oem_reason(e), source=e.source_label + (f" p. {e.page}" if e.page else ""), ref=e.ref,
            origin=e.origin, document_id=e.document_id, page=e.page, quote=e.quote))

    for g in _plant_groups(want, plant):
        newest = g.newest
        ids = tuple(f.incident_id for f in sorted(g.fixes, key=lambda f: (f.resolved_at, f.incident_id),
                                                  reverse=True))
        items.append(RankedFix(
            position=0, tier="plant", kind="plant_fix", title=newest.fix_text.strip(), detail=newest.title,
            reason=_plant_reason(g, display), source=f"Incident: {newest.title}", ref=newest.incident_id,
            times_fixed=len(g.fixes), last_fixed_on=newest.resolved_at.date().isoformat(), incident_ids=ids))

    seen_pages: set[tuple[str, int]] = set()
    pages = []
    for h in sorted(manual, key=lambda h: (h.title.lower(), h.page, h.document_id)):
        k = (h.document_id, h.page)
        if k in seen_pages or k in cited:
            continue
        seen_pages.add(k)
        pages.append(h)
    for h in pages:
        mention = display or "this fault"
        items.append(RankedFix(
            position=0, tier="manual", kind="manual_page", title=f"{h.title} p. {h.page}", detail=h.quote,
            reason=f"Manual page: {h.title} p. {h.page} mentions {mention}", source=f"{h.title} p. {h.page}",
            ref=h.document_id, document_id=h.document_id, page=h.page, quote=h.quote))

    items = items[:limit]
    numbered = tuple(RankedFix(**{**i.__dict__, "position": n}) for n, i in enumerate(items, start=1))
    counts = {t: sum(1 for i in numbered if i.tier == t) for t in TIERS}
    return Ranking(code=display, items=numbered, counts=counts)


__all__ = ["DEFAULT_LIMIT", "FaultRankInputError", "ManualHit", "OemEntry", "PlantFix", "POLICY_VERSION",
           "RankedFix", "Ranking", "SOURCE", "TIERS", "code_key", "rank"]
