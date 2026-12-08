"""Review queue: proposals (AI or parser) wait here until a person confirms or rejects them.

One queue for every kind a person confirms here (brief 69):

* lifecycle   (web_page -> lifecycle_record): a verified status reaches the shared catalog with its
  source URL, plus successor links recorded as "needs migration";
* asset       (asset_register -> machine): manufacturer, model and category applied to the machine
  through ``store.assets.accept_proposal``;
* manual_part (manual_pdf -> machine_spare_part): the part becomes a catalog part on the machine's
  spare-parts list through the manuals confirm path (``routes.manuals.confirm_manual_part``).

Confirm is a person's action behind the same deterministic gate for every kind: still proposed,
verified, required fields present. AI never decides here. Reject works for any kind.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

import store.catalog  # noqa: F401  (registers store.catalog until store exports it; see PR notes)
from fastapi import APIRouter, Depends, HTTPException, Query

from .. import db
from ..db import tenant_db
from ..deps import require
from ..schemas.review import (
    KIND_PAIRS, ConfirmIn, ConfirmOut, KindFilter, RejectBody, ReviewCounts, ReviewItemOut, ReviewPage, correctable,
    kind_of, missing_fields, review_item_out, verification_reasons,
)

router = APIRouter(tags=["review"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
LIFECYCLE = KIND_PAIRS["lifecycle"]
# The agent's quote supports a lifecycle status, not interchangeability: successors are always
# recorded with the most conservative kind. A person can tighten it later through the catalog.
SUCCESSOR_KIND = "needs_migration"


def _date(v):
    """ISO date from a proposal payload, or None (bad or missing dates are ignored, never guessed)."""
    from datetime import date
    try:
        return date.fromisoformat(str(v)) if v else None
    except ValueError:
        return None


def _not_confirmable(x, message: str, **details):
    from store import StoreInvalidTransition

    return StoreInvalidTransition(message, details={"id": str(x.id), "to": "confirmed", **details})


def _check_confirmable(x, corrections: Optional[ConfirmIn]) -> str:
    """Deterministic gate before anything is applied. Same for every kind. Returns the kind."""
    kind = kind_of(x)
    if x.status != "proposed":
        raise _not_confirmable(x, f"proposal is {x.status}, not proposed", **{"from": x.status})
    if kind == "other":
        raise _not_confirmable(x, f"confirm is not supported for {x.source_kind} -> {x.target_table}; "
                                  "only lifecycle, asset, manual part and fault code proposals are confirmed here",
                               source_kind=x.source_kind, target_table=x.target_table)
    reasons = verification_reasons(x)
    if reasons:
        raise _not_confirmable(x, "proposal failed verification and can only be rejected", reasons=reasons)
    if corrections is not None:
        extra = [f for f, v in corrections.model_dump().items() if v is not None and f not in correctable(kind)]
        if extra:
            raise HTTPException(422, f"{kind} proposals are confirmed as proposed; cannot change {', '.join(extra)}")
    missing = missing_fields(x, corrections)
    if missing:
        raise _not_confirmable(x, f"proposal is missing required fields: {', '.join(missing)}", missing=missing)
    return kind


def _kinds(kind: str) -> list[tuple[str, str]]:
    return list(KIND_PAIRS.values()) if kind == "all" else [KIND_PAIRS[kind]]


@router.get("/review/pending", response_model=ReviewPage)
def list_pending(
    kind: KindFilter = "all",
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("review:read")),
) -> ReviewPage:
    from store import extractions

    with tenant_db(principal) as s:
        page = extractions.list_pending(s, cursor=cursor, limit=limit, kinds=_kinds(kind))
        got = extractions.count_pending(s, list(KIND_PAIRS.values()))
        counts = {k: got.get(pair, 0) for k, pair in KIND_PAIRS.items()}
        return ReviewPage(items=[review_item_out(x) for x in page.items], next_cursor=page.next_cursor,
                          counts=ReviewCounts(all=sum(counts.values()), **counts))


@router.get("/review/{extraction_id}", response_model=ReviewItemOut)
def get_item(extraction_id: UUID, principal=Depends(require("review:read"))) -> ReviewItemOut:
    from store import extractions

    with tenant_db(principal) as s:
        return review_item_out(extractions.get(s, extraction_id))


@router.post("/review/{extraction_id}/confirm", response_model=ConfirmOut)
def confirm(extraction_id: UUID, body: Optional[ConfirmIn] = None,
            principal=Depends(require("review:write"))) -> ConfirmOut:
    from store import extractions

    with tenant_db(principal) as s:  # 404 for a missing or other-tenant proposal
        x = extractions.get(s, extraction_id)
    kind = _check_confirmable(x, body)
    reviewer = UUID(str(principal.user_id))
    if kind == "lifecycle":
        return _confirm_lifecycle(principal, x, reviewer)
    if kind == "asset":
        return _confirm_asset(principal, x, reviewer, body or ConfirmIn())
    if kind == "fault_code":
        return _confirm_fault_code(principal, x, reviewer)
    return _confirm_manual_part(principal, x, reviewer, body or ConfirmIn())


def _confirm_lifecycle(principal, x, reviewer: UUID) -> ConfirmOut:
    from store import catalog, extractions, service_session

    p = x.payload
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
            done = extractions.confirm(s, x.id, reviewer, target_id=rec.id)
    return ConfirmOut(item=review_item_out(done), kind="lifecycle", target_id=str(rec.id),
                      lifecycle_record_id=str(rec.id), successor_link_ids=[str(link.id) for link in links],
                      source_url=rec.source_url, confirmed_by=str(reviewer))


def _confirm_asset(principal, x, reviewer: UUID, body: ConfirmIn) -> ConfirmOut:
    """store.assets.accept_proposal applies the values to the machine and confirms, in one transaction."""
    from store import assets

    with tenant_db(principal) as s:
        machine, done = assets.accept_proposal(s, x.id, reviewer, manufacturer=body.manufacturer,
                                               model=body.model, category=body.category)
    return ConfirmOut(item=review_item_out(done), kind="asset", target_id=str(machine.id),
                      machine_id=str(machine.id), confirmed_by=str(reviewer))


def _confirm_manual_part(principal, x, reviewer: UUID, body: ConfirmIn) -> ConfirmOut:
    """The manuals confirm path: its own checks, catalog part, then the tenant-side confirm."""
    from store import extractions

    from .manuals import ConfirmManualPartIn, confirm_manual_part

    machine_id = UUID(str(x.payload["machine_id"]))
    out = confirm_manual_part(machine_id, x.id, ConfirmManualPartIn(manufacturer=body.manufacturer),
                              principal=principal)
    with tenant_db(principal) as s:
        done = extractions.get(s, x.id)
    return ConfirmOut(item=review_item_out(done), kind="manual_part", target_id=str(out.catalog_part_id),
                      machine_id=str(machine_id), catalog_part_id=str(out.catalog_part_id),
                      confirmed_by=str(reviewer))


def _confirm_fault_code(principal, x, reviewer: UUID) -> ConfirmOut:
    """Writes the fault-code library row and confirms the extraction in one transaction."""
    from store import extractions, fault_codes

    with tenant_db(principal) as s:
        row = fault_codes.confirm(s, x.id, reviewer)
        done = extractions.get(s, x.id)
    return ConfirmOut(item=review_item_out(done), kind="fault_code", target_id=str(row.id),
                      machine_id=str(x.payload["machine_id"]), confirmed_by=str(reviewer))


@router.post("/review/{extraction_id}/reject", response_model=ReviewItemOut)
def reject(extraction_id: UUID, body: RejectBody, principal=Depends(require("review:write"))) -> ReviewItemOut:
    from store import extractions

    with tenant_db(principal) as s:
        return review_item_out(
            extractions.reject(s, extraction_id, UUID(str(principal.user_id)), reason=body.reason))
