"""POST /verdict: deterministic replacement verdict from the rules engine. Never AI."""
from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from rules import CandidatePart, Context, RuleSet, Verdict, default_rules, evaluate_replacement

from ..schemas import VerdictRequest


@lru_cache(maxsize=1)
def get_rules_dep() -> RuleSet:
    """Production rules only; tests override this to supply the synthetic seed."""
    return default_rules()


from ..deps import require

router = APIRouter(dependencies=[Depends(require("rules:read"))])


@router.post("/verdict", response_model=Verdict)
def verdict(body: VerdictRequest, rule_set: RuleSet = Depends(get_rules_dep)) -> Verdict:
    try:
        candidate = CandidatePart(
            catalog_number=body.candidate.catalog_number,
            series=body.candidate.series,
            firmware=body.candidate.firmware,
            vendor=body.candidate.manufacturer,
        )
        context = Context(
            controller_firmware=body.context.controller_firmware if body.context else None
        )
        return evaluate_replacement(
            body.installed.to_device(), candidate, context, rules=rule_set
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
