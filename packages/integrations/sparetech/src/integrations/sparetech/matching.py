"""Match SPARETECH records to our storeroom parts. Fixed rules, no AI; conflicts go to a person.

Rule SPARETECH-MATCH-1: a record and a storeroom item are the same part when their catalog numbers are
equal after `parser.normalize_catalog_number` (base number; the series letter is compared separately).
The link is made automatically only when nothing disagrees. It goes to review (never applied silently) when:

* both have a series letter and they differ;
* both name a manufacturer and the names differ (after folding case and punctuation; one name may
  extend the other, e.g. "Siemens" / "Siemens AG");
* SPARETECH has more than one record (different manufacturers) for the item's catalog number.

Nothing here changes a storeroom item: SPARETECH's values are kept beside it as a cited source.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Literal, Optional
from uuid import UUID

from parser import normalize_catalog_number

from .models import MaterialRecord, fold

RULE = "SPARETECH-MATCH-1"
Outcome = Literal["linked", "needs_review"]


@dataclass(frozen=True)
class StoreItem:
    id: UUID
    part_number: Optional[str]
    manufacturer: Optional[str] = None


@dataclass(frozen=True)
class Match:
    record: MaterialRecord
    item_id: UUID
    status: Outcome
    reasons: tuple[str, ...] = ()
    rule: str = RULE


def same_manufacturer(a: Optional[str], b: Optional[str]) -> bool:
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return True                                  # nothing to disagree with
    return fa == fb or fa.startswith(fb) or fb.startswith(fa)


def match(records: Iterable[MaterialRecord], items: Iterable[StoreItem]) -> tuple[list[Match], int]:
    """(matches, records that matched no item). Deterministic order (record ref, item id)."""
    by_cat: dict[str, list[MaterialRecord]] = defaultdict(list)
    for r in records:
        by_cat[r.catalog_number].append(r)
    out: list[Match] = []
    matched: set[str] = set()
    for item in items:
        if not item.part_number or not item.part_number.strip():
            continue
        base, series = normalize_catalog_number(item.part_number)
        candidates = by_cat.get(base) or []
        for r in candidates:
            reasons: list[str] = []
            if series and r.series and series != r.series:
                reasons.append(f"series differs: ours {series}, SPARETECH {r.series}")
            if not same_manufacturer(item.manufacturer, r.manufacturer):
                reasons.append(f"manufacturer differs: ours {item.manufacturer!r}, SPARETECH {r.manufacturer!r}")
            if len(candidates) > 1:
                reasons.append(f"SPARETECH has {len(candidates)} records for catalog number {base}")
            out.append(Match(r, item.id, "needs_review" if reasons else "linked", tuple(reasons)))
            matched.add(r.ref)
    unmatched = sum(1 for rs in by_cat.values() for r in rs if r.ref not in matched)
    out.sort(key=lambda m: (m.record.ref, str(m.item_id)))
    return out, unmatched


__all__ = ["RULE", "Match", "StoreItem", "match", "same_manufacturer"]
