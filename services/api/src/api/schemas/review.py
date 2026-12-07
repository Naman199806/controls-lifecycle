"""Schemas for the review queue: AI/parser proposals awaiting a person's decision."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class EvidenceOut(BaseModel):
    id: str
    kind: str
    locator: dict[str, Any]
    excerpt: Optional[str] = None


class ReviewItemOut(BaseModel):
    id: str
    source_kind: str
    target_table: str
    target_id: Optional[str] = None
    status: str
    confidence: float
    model: Optional[str] = None
    payload: dict[str, Any]
    evidence: list[EvidenceOut]
    verified: bool = Field(description="True when the proposal passed its deterministic checks; "
                                       "unverified proposals can only be rejected.")
    created_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None


class ReviewPage(BaseModel):
    items: list[ReviewItemOut]
    next_cursor: Optional[str] = None


class RejectBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class ConfirmOut(BaseModel):
    item: ReviewItemOut
    lifecycle_record_id: str
    successor_link_ids: list[str] = []
    source_url: str
    confirmed_by: str


def _s(v) -> Optional[str]:
    return None if v is None else str(v)


def is_verified(x) -> bool:
    """Lifecycle proposals carry the agent's own verification result in their payload."""
    payload = x.payload or {}
    return bool(payload.get("verified")) and payload.get("status") == "proposed"


def review_item_out(x) -> ReviewItemOut:
    return ReviewItemOut(
        id=str(x.id), source_kind=x.source_kind, target_table=x.target_table, target_id=_s(x.target_id),
        status=x.status, confidence=float(x.confidence), model=x.model, payload=dict(x.payload or {}),
        evidence=[EvidenceOut(id=str(e.id), kind=e.kind, locator=dict(e.locator), excerpt=e.excerpt)
                  for e in x.evidence],
        verified=is_verified(x), created_at=x.created_at, reviewed_by=_s(x.reviewed_by),
        reviewed_at=x.reviewed_at, review_reason=getattr(x, "review_reason", None),
    )
