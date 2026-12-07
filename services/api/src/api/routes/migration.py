"""POST /migration/plan: rank replacement candidates and write a migration plan.

Every verdict comes from ``rules.evaluate_replacement`` here, before the AI feature runs.
The AI only explains. When AI is not configured the route answers 503 *with* the full body:
the deterministic ranking and plan.
"""
from __future__ import annotations

from typing import Optional

from ai.core.llm import LLMClient
from ai.features.migration import MigrationCandidate, plan_migration
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from rules import CandidatePart, Context, RuleSet, evaluate_replacement

from ..deps import get_llm_dep, require
from ..schemas.migration import MigrationPlanRequest, MigrationPlanResponse, RankedOptionOut
from .verdict import get_rules_dep

router = APIRouter(dependencies=[Depends(require("ai:use"))])


def optional_llm(request: Request) -> Optional[LLMClient]:
    """The configured LLM, or None (the route then degrades to the deterministic plan).

    Resolves ``get_llm_dep`` through the app's dependency overrides so tests can inject FakeLLM.
    """
    provider = request.app.dependency_overrides.get(get_llm_dep, get_llm_dep)
    try:
        return provider()
    except HTTPException:
        return None


def _label(catalog_number: str, series: Optional[str]) -> str:
    if series and "/" not in catalog_number:
        return f"{catalog_number}/{series}"
    return catalog_number


@router.post(
    "/migration/plan",
    response_model=MigrationPlanResponse,
    responses={503: {"model": MigrationPlanResponse,
                     "description": "AI not configured: deterministic ranking and plan"}},
)
def migration_plan(
    body: MigrationPlanRequest,
    rule_set: RuleSet = Depends(get_rules_dep),
    llm: Optional[LLMClient] = Depends(optional_llm),
):
    installed = body.installed.to_device()
    context = Context(controller_firmware=body.context.controller_firmware if body.context else None)
    candidates: list[MigrationCandidate] = []
    try:
        for c in body.candidates:
            part = CandidatePart(catalog_number=c.catalog_number, series=c.series,
                                 firmware=c.firmware, vendor=c.manufacturer)
            verdict = evaluate_replacement(installed, part, context, rules=rule_set)
            candidates.append(MigrationCandidate(catalog_number=_label(c.catalog_number, c.series),
                                                 verdict=verdict))
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    plan = plan_migration(llm, installed, candidates, body.logic_refs, body.matches)
    out = MigrationPlanResponse(
        ranked=[RankedOptionOut(**r.model_dump()) for r in plan.ranked],
        plan_markdown=plan.plan_markdown,
        warnings=plan.warnings,
    )
    if llm is None:
        return JSONResponse(status_code=503, content=out.model_dump(mode="json"))
    return out
