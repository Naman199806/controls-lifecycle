"""Part and sensor selection (brief 79).

GET  /selection/options       form choices, policy and spec-catalog versions
POST /selection/requirement   free text -> proposed requirement fields, each quoting the text (AI, falls back
                              to a fixed keyword reader when no provider is configured)
POST /selection/match         confirmed requirement (+ optional plant) -> best 3 that meet the spec, why,
                              what is already on the shelf, lifecycle and lead time

Spec fit is decided by ``rules.selection`` (deterministic, every pass/fail line cites the datasheet field).
With a plant, the installed base, confirmed lifecycle records and storeroom stock are read through
``store.alerts.scan_facts``; only that plant's storerooms count. It never says a part is compatible or safe
to install: a person confirms the part. Read-only: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional
from uuid import UUID

from ai.features.selection import RequirementProposal, SelectionTextError, propose_requirement
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from rules import selection

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["selection"])
log = logging.getLogger("api.selection")

MAX_LIMIT = 10


class OptionsOut(BaseModel):
    policy_version: str
    catalog_version: str
    synthetic_catalog: bool
    part_count: int
    fields: list[str]
    sensing: list[str]
    outputs: list[str]
    connectors: list[str]
    ip_ratings: list[str]
    mountings: list[str]
    supply_types: list[str]


class RequirementTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000, description="What the part or sensor must do, in plain words")


class SelectionMatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: selection.Requirement
    plant_id: Optional[UUID] = Field(default=None, description="Prefer parts on this plant's shelf and machines")
    limit: int = Field(default=3, ge=1, le=MAX_LIMIT)


class SelectionMatchOut(selection.SelectionResult):
    plant_id: Optional[UUID] = None
    plant_name: Optional[str] = None


def get_selection_llm():
    """The provider, or None when none is configured (the keyword reader then proposes the fields)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def site_context(facts: Any, plant_id: UUID) -> selection.SiteContext:
    """The plant's shelf and installed base from store.alerts.ScanFacts (pure: unit-tested)."""
    shelf = [selection.ShelfItem(catalog_number=s.raw_catalog_number, quantity=max(0, s.quantity),
                                 location=s.storeroom_name)
             for s in facts.spares if s.plant_id == plant_id]
    installed = [selection.InstalledItem(catalog_number=d.raw_catalog_number, machine_name=d.machine_name,
                                         lifecycle_status=d.lifecycle_status, lifecycle_source_url=d.lifecycle_source_url)
                 for d in facts.devices if d.plant_id == plant_id]
    return selection.SiteContext(shelf=shelf, installed=installed)


def get_site_loader() -> Callable[[Any, UUID], tuple[str, selection.SiteContext]]:
    """Overridable in tests. Returns (principal, plant_id) -> (plant name, SiteContext)."""
    def _load(principal, plant_id: UUID):
        from store import alerts, plants

        with tenant_db(principal) as s:
            plant = plants.get(s, plant_id)  # 404 for a missing or other-tenant plant
            facts = alerts.scan_facts(s)
        return plant.name, site_context(facts, plant.id)
    return _load


@router.get("/selection/options", response_model=OptionsOut)
def selection_options(principal=Depends(require("plant:read"))) -> OptionsOut:
    cat = selection.default_spec_catalog()
    return OptionsOut(
        policy_version=selection.POLICY_VERSION, catalog_version=cat.version, synthetic_catalog=cat.synthetic,
        part_count=len(cat.parts), fields=list(selection.REQUIREMENT_FIELDS),
        sensing=[*selection.CATEGORIES, *selection.PRINCIPLES], outputs=list(selection.OUTPUTS),
        connectors=list(selection.CONNECTORS), ip_ratings=list(selection.IP_RATINGS),
        mountings=list(selection.MOUNTINGS), supply_types=["DC", "AC"])


@router.post("/selection/requirement", response_model=RequirementProposal)
def selection_requirement(body: RequirementTextIn, principal=Depends(require("ai:use")),
                          llm=Depends(get_selection_llm)) -> RequirementProposal:
    if not principal.has_scope("ai:use"):
        raise HTTPException(403, "Missing scope: ai:use")
    start = time.monotonic()
    try:
        proposal = propose_requirement(llm, body.text)
    except SelectionTextError as exc:
        raise HTTPException(422, exc.message) from None
    log.info("selection.requirement", extra={"event": "selection.requirement", "ai_status": proposal.ai_status,
                                             "fields": len(proposal.fields), "dropped": len(proposal.dropped),
                                             "duration_ms": round((time.monotonic() - start) * 1000)})
    return proposal


@router.post("/selection/match", response_model=SelectionMatchOut)
def selection_match(body: SelectionMatchIn, principal=Depends(require("plant:read")),
                    loader=Depends(get_site_loader)) -> SelectionMatchOut:
    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")
    name: Optional[str] = None
    site = None
    if body.plant_id is not None:
        name, site = loader(principal, body.plant_id)
    try:
        result = selection.match_parts(body.requirement, site=site, limit=body.limit)
    except selection.SelectionInputError as exc:
        raise HTTPException(422, exc.message) from None
    log.info("selection.match", extra={"event": "selection.match", "meets_spec": result.counts.meets_spec,
                                       "checked": result.counts.checked})
    return SelectionMatchOut(**result.model_dump(), plant_id=body.plant_id, plant_name=name)
