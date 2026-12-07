"""POST /match."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from parser import match_installed_base

from ..schemas import MatchOut, MatchRequest, MatchResponse

from ..deps import require

router = APIRouter(dependencies=[Depends(require("inventory:write"))])


@router.post("/match", response_model=MatchResponse)
def match(body: MatchRequest) -> MatchResponse:
    matches = match_installed_base(
        [d.to_device() for d in body.devices], [i.to_item() for i in body.items]
    )
    return MatchResponse(matches=[MatchOut(**m.to_dict()) for m in matches])
