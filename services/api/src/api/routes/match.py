"""POST /match."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from parser import match_installed_base

from ..deps import check_auth
from ..schemas import MatchOut, MatchRequest, MatchResponse

router = APIRouter(dependencies=[Depends(check_auth)])


@router.post("/match", response_model=MatchResponse)
def match(body: MatchRequest) -> MatchResponse:
    matches = match_installed_base(
        [d.to_device() for d in body.devices], [i.to_item() for i in body.items]
    )
    return MatchResponse(matches=[MatchOut(**m.to_dict()) for m in matches])
