"""Schemas for the review queue: AI/parser proposals awaiting a person's decision.

One queue for every kind a person can confirm here (brief 69). Each kind has its own deterministic
checks (``verification_reasons``) and required fields (``missing_fields``); both are plain rules, no AI.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

ReviewKind = Literal["lifecycle", "asset", "manual_part", "fault_code", "other"]
KindFilter = Literal["all", "lifecycle", "asset", "manual_part", "fault_code"]

# (source_kind, target_table) of each kind a person can confirm in the review queue.
KIND_PAIRS: dict[str, tuple[str, str]] = {
    "lifecycle": ("web_page", "lifecycle_record"),
    "asset": ("asset_register", "machine"),
    "manual_part": ("manual_pdf", "machine_spare_part"),
    "fault_code": ("manual_pdf", "fault_code"),
}
_PAIR_KIND = {pair: kind for kind, pair in KIND_PAIRS.items()}

AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Read from parts table · needs review"
FAULT_RULE_LABEL = "Read from fault table · needs review"


class EvidenceOut(BaseModel):
    id: str
    kind: str
    locator: dict[str, Any]
    excerpt: Optional[str] = None


class ReviewItemOut(BaseModel):
    id: str
    kind: ReviewKind = Field(description="lifecycle, asset, manual_part or fault_code; other kinds cannot be confirmed here")
    source_kind: str
    target_table: str
    target_id: Optional[str] = None
    status: str
    origin: Literal["ai", "rule"] = Field(description="ai: proposed by a model; rule: read by fixed rules")
    label: str = Field(description="Trust label to show next to the proposal")
    confidence: float
    model: Optional[str] = None
    payload: dict[str, Any]
    evidence: list[EvidenceOut]
    verified: bool = Field(description="True when the proposal passed its deterministic checks; "
                                       "unverified proposals can only be rejected.")
    reasons: list[str] = Field(default_factory=list, description="Why the deterministic checks failed")
    missing_fields: list[str] = Field(default_factory=list,
                                      description="Required fields the proposal lacks; confirm must supply them")
    created_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None


class ReviewCounts(BaseModel):
    all: int = 0
    lifecycle: int = 0
    asset: int = 0
    manual_part: int = 0
    fault_code: int = 0


class ReviewPage(BaseModel):
    items: list[ReviewItemOut]
    next_cursor: Optional[str] = None
    counts: ReviewCounts = Field(default_factory=ReviewCounts,
                                 description="Pending proposals per kind, whatever the filter")


class RejectBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class ConfirmIn(BaseModel):
    """Optional corrections by the person confirming. Asset proposals take manufacturer, model and category;
    manual part rows take manufacturer (required when the manual does not name it). Lifecycle takes none."""
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    model: Optional[str] = Field(default=None, max_length=200)
    category: Optional[str] = Field(default=None, max_length=40)


class ConfirmOut(BaseModel):
    item: ReviewItemOut
    kind: ReviewKind
    target_id: str = Field(description="The row the proposal was applied to")
    confirmed_by: str
    lifecycle_record_id: Optional[str] = None
    successor_link_ids: list[str] = []
    source_url: Optional[str] = None
    machine_id: Optional[str] = Field(default=None, description="asset and manual_part: the machine")
    catalog_part_id: Optional[str] = Field(default=None, description="manual_part: the catalog part recorded")


def _s(v) -> Optional[str]:
    return None if v is None else str(v)


def kind_of(x) -> str:
    return _PAIR_KIND.get((x.source_kind, x.target_table), "other")


def _text_quote(x) -> Optional[str]:
    return next((e.excerpt for e in x.evidence or [] if e.kind == "text_span" and e.excerpt), None)


def _squash(s: str) -> str:
    return "".join(s.split()).upper()


def verification_reasons(x) -> list[str]:
    """Deterministic checks per kind. Empty means verified."""
    p = x.payload or {}
    kind = kind_of(x)
    if kind == "lifecycle":
        if bool(p.get("verified")) and p.get("status") == "proposed":
            return []
        return [str(r) for r in p.get("reasons") or []] or ["the research agent did not verify this proposal"]
    if kind == "asset":
        from parser.assets import MACHINE_CATEGORIES

        out = []
        if p.get("status") != "proposed":
            out.append(f"proposal status is {p.get('status')!r}, not proposed")
        if not _text_quote(x):
            out.append("no asset register row text on file")
        if p.get("category") and p["category"] not in MACHINE_CATEGORIES:
            out.append(f"category {p['category']!r} is not in the equipment taxonomy")
        return out
    if kind == "manual_part":
        from parser.documents import is_part_number

        out = []
        pn = str(p.get("part_number") or "")
        quote = _text_quote(x)
        if not is_part_number(pn):
            out.append("no valid part number")
        if not p.get("page"):
            out.append("no manual page on file")
        if not quote or not pn or _squash(pn) not in _squash(quote):
            out.append("no quoted line from the manual names the part number")
        return out
    if kind == "fault_code":
        out = []
        if not str(p.get("code") or "").strip():
            out.append("no fault code")
        if not p.get("page"):
            out.append("no manual page on file")
        if not _text_quote(x):
            out.append("no quoted line from the manual")
        return out
    return [f"confirm is not supported for {x.source_kind} -> {x.target_table}"]


def is_verified(x) -> bool:
    return not verification_reasons(x)


REQUIRED = {
    "lifecycle": ("manufacturer", "catalog_number", "lifecycle_status", "source_url"),
    "asset": ("machine_id", "manufacturer"),
    "manual_part": ("machine_id", "part_number", "manufacturer"),
    "fault_code": ("machine_id", "code", "page"),
}
_CORRECTABLE = {"asset": ("manufacturer", "model", "category"), "manual_part": ("manufacturer",)}


def missing_fields(x, corrections: Optional[ConfirmIn] = None) -> list[str]:
    """Required fields still empty after the reviewer's corrections (fixed list per kind)."""
    p = dict(x.payload or {})
    kind = kind_of(x)
    if corrections is not None:
        for f in _CORRECTABLE.get(kind, ()):
            v = getattr(corrections, f)
            if v is not None and v.strip():
                p[f] = v.strip()
    return [f for f in REQUIRED.get(kind, ()) if not p.get(f)]


def correctable(kind: str) -> tuple[str, ...]:
    return _CORRECTABLE.get(kind, ())


def review_item_out(x) -> ReviewItemOut:
    p = dict(x.payload or {})
    kind = kind_of(x)
    origin = "rule" if kind in ("manual_part", "fault_code") and p.get("origin") != "ai" else "ai"
    rule_label = FAULT_RULE_LABEL if kind == "fault_code" else RULE_LABEL
    if p.get("from_scan"):
        rule_label = "Read from a scan · needs review"
    return ReviewItemOut(
        id=str(x.id), kind=kind, source_kind=x.source_kind, target_table=x.target_table, target_id=_s(x.target_id),
        status=x.status, origin=origin, label=rule_label if origin == "rule" else AI_LABEL,
        confidence=float(x.confidence), model=x.model, payload=p,
        evidence=[EvidenceOut(id=str(e.id), kind=e.kind, locator=dict(e.locator), excerpt=e.excerpt)
                  for e in x.evidence],
        verified=is_verified(x), reasons=verification_reasons(x), missing_fields=missing_fields(x),
        created_at=x.created_at, reviewed_by=_s(x.reviewed_by),
        reviewed_at=x.reviewed_at, review_reason=getattr(x, "review_reason", None),
    )
