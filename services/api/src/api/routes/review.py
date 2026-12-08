"""Review queue: proposals (AI or parser) wait here until a person confirms or rejects them.

Only a confirmed, verified lifecycle proposal reaches the shared catalog, and it always carries
its source URL. The extraction row records who confirmed it and points at the catalog row.
AI never decides here: confirm is a person's action, gated by deterministic checks.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

import store.catalog  # noqa: F401  (registers store.catalog until store exports it; see PR notes)
from fastapi import APIRouter, Depends, Query

from .. import db
from ..db import tenant_db
from ..deps import require
from ..schemas.review import ConfirmOut, RejectBody, ReviewItemOut, ReviewPage, is_verified, review_item_out

router = APIRouter(tags=["review"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
LIFECYCLE = ("web_page", "lifecycle_record")


def _date(v):
    """ISO date from a proposal payload, or None (bad or missing dates are ignored, never guessed)."""
    from datetime import date
    try:
        return date.fromisoformat(str(v)) if v else None
    except ValueError:
        return None
# The agent's quote supports a lifecycle status, not interchangeability: successors are always
# recorded with the most conservative kind. A person can tighten it later through the catalog.
SUCCESSOR_KIND = "needs_migration"


def _not_confirmable(x, message: str, **details):
    from store import StoreInvalidTransition

    return StoreInvalidTransition(message, details={"id": str(x.id), "to": "confirmed", **details})


def _check_confirmable(x) -> dict:
    """Deterministic gate before anything touches the catalog. Returns the lifecycle payload."""
    if x.status != "proposed":
        raise _not_confirmable(x, f"proposal is {x.status}, not proposed", **{"from": x.status})
    if (x.source_kind, x.target_table) != LIFECYCLE:
        raise _not_confirmable(x, f"confirm is not supported for {x.source_kind} -> {x.target_table}")
    p = x.payload or {}
    if not is_verified(x):
        raise _not_confirmable(x, "proposal failed verification and can only be rejected",
                               reasons=list(p.get("reasons") or []))
    missing = [k for k in ("manufacturer", "catalog_number", "lifecycle_status", "source_url") if not p.get(k)]
    if missing:
        raise _not_confirmable(x, "proposal is missing required fields", missing=missing)
    return p


@router.get("/review/pending", response_model=ReviewPage)
def list_pending(
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("review:read")),
) -> ReviewPage:
    from store import extractions

    with tenant_db(principal) as s:
        # Lifecycle proposals only: asset and manual proposals are reviewed on their own pages.
        page = extractions.list_pending(s, cursor=cursor, limit=limit, only=LIFECYCLE)
        return ReviewPage(items=[review_item_out(x) for x in page.items], next_cursor=page.next_cursor)


@router.get("/review/{extraction_id}", response_model=ReviewItemOut)
def get_item(extraction_id: UUID, principal=Depends(require("review:read"))) -> ReviewItemOut:
    from store import extractions

    with tenant_db(principal) as s:
        return review_item_out(extractions.get(s, extraction_id))


@router.post("/review/{extraction_id}/confirm", response_model=ConfirmOut)
def confirm(extraction_id: UUID, principal=Depends(require("review:write"))) -> ConfirmOut:
    from store import catalog, extractions, service_session

    with tenant_db(principal) as s:  # 404 for a missing or other-tenant proposal
        p = _check_confirmable(extractions.get(s, extraction_id))
    reviewer = UUID(str(principal.user_id))
    # The catalog write commits only after the tenant-side confirm succeeded (row lock + status check
    # in extractions.confirm), so a concurrent confirm/reject leaves no orphan catalog row.
    with service_session(db.get_engine()) as svc:
        rec = catalog.record_lifecycle(svc, manufacturer=p["manufacturer"], catalog_number=p["catalog_number"],
                                       status=p["lifecycle_status"], source_url=p["source_url"],
                                       last_time_buy=_date(p.get("last_time_buy_date")),
                                       end_of_service=_date(p.get("end_of_service_date")))
        links = []
        for succ in p.get("successor_catalog_numbers") or []:
            to_part = catalog.ensure_part(svc, p["manufacturer"], succ)
            if to_part != rec.catalog_part_id:
                links.append(catalog.link_successor(svc, from_part_id=rec.catalog_part_id, to_part_id=to_part,
                                                    kind=SUCCESSOR_KIND, source_url=p["source_url"]))
        with tenant_db(principal) as s:
            done = extractions.confirm(s, extraction_id, reviewer, target_id=rec.id)
    return ConfirmOut(item=review_item_out(done), lifecycle_record_id=str(rec.id),
                      successor_link_ids=[str(link.id) for link in links], source_url=rec.source_url,
                      confirmed_by=str(reviewer))


@router.post("/review/{extraction_id}/reject", response_model=ReviewItemOut)
def reject(extraction_id: UUID, body: RejectBody, principal=Depends(require("review:write"))) -> ReviewItemOut:
    from store import extractions

    with tenant_db(principal) as s:
        return review_item_out(
            extractions.reject(s, extraction_id, UUID(str(principal.user_id)), reason=body.reason))
