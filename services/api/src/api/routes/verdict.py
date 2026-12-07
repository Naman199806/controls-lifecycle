"""POST /verdict: deterministic replacement verdict from the rules engine. Never AI."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from rules import CandidatePart, Context, Verdict, default_rules, evaluate_replacement

from ..deps import check_auth
from ..schemas import VerdictRequest

router = APIRouter(dependencies=[Depends(check_auth)])


@router.post("/verdict", response_model=Verdict)
def verdict(body: VerdictRequest) -> Verdict:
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
            body.installed.to_device(), candidate, context, rules=default_rules()
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
