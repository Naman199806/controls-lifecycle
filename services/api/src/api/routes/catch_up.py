"""The line's "catching up" answer (brief 363).

GET /lines/{line_id}/catch-up   whether a collector of the line is still sending what it kept while it was offline, how
                                far the numbers have got, and the time left at the measured rate (none without one).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import catch_up as cu
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["connections"])


class CatchUpOut(BaseModel):
    catching_up: bool
    values_up_to: Optional[datetime] = None      # the line's numbers include the values up to here
    seconds_left: Optional[int] = None           # at the measured rate; null while there is none


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/lines/{line_id}/catch-up", response_model=CatchUpOut)
def line_catch_up(line_id: UUID, principal=Depends(require("plant:read"))) -> CatchUpOut:
    import store
    from store import catch_up as repo

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                          # 404 for another company's line
        rows = repo.open_for_line(s, line_id)
    got = cu.line_summary(rows, _now())
    return CatchUpOut(catching_up=got.catching_up, values_up_to=got.upto, seconds_left=got.seconds_left)
