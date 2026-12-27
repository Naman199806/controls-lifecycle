"""The weekly line review (brief 212): one page per line per week.

GET /lines/{line_id}/weekly-review?week=YYYY-MM-DD   the review of the week containing that day (default: the last finished week)

The page shows the frozen snapshot when the worker has made one (Monday 06:00 plant time), the live numbers otherwise,
and the list of figures that "changed since snapshot". Every figure carries its source link and row count; a week with a
data gap, sample data or low reason coverage says "not yet trusted". Read-only: nothing here writes to a PLC, MES or CMMS,
and no model decides anything. Action items from the meeting are made with the existing ``POST /plants/{id}/tickets``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["weekly-review"])
WEEKS_LISTED = 12


class WeekRef(BaseModel):
    monday: str
    label: str
    snapshot: bool


class Frozen(BaseModel):
    frozen_at: datetime
    report: dict[str, Any]


class ChangedFigure(BaseModel):
    key: str
    was: Optional[float]
    now: Optional[float]


class WeeklyReviewOut(BaseModel):
    line_id: str
    plant_id: str
    line_name: str
    week: dict[str, Any]
    source: str                          # snapshot | live
    in_progress: bool                    # the week has not finished yet: the numbers are live and will move
    report: dict[str, Any]               # what the meeting reads: the snapshot when frozen, else the live numbers
    frozen_at: Optional[datetime]
    changed: list[ChangedFigure]         # live against the snapshot; empty when there is no snapshot
    weeks: list[WeekRef]                 # the last weeks, newest first, with which have a snapshot
    next_snapshot_at: Optional[datetime]


class Source(Protocol):
    def load(self, principal: Any, line_id: UUID, when: Optional[date], now: datetime) -> Optional[dict[str, Any]]: ...


class SqlSource:
    def load(self, principal: Any, line_id: UUID, when: Optional[date], now: datetime) -> Optional[dict[str, Any]]:
        import store
        from rules import weekly_review as wr
        from store import weekly_review as sw

        with tenant_db(principal) as s:
            try:
                line = sw.line_ref(s, line_id)
            except store.StoreNotFound:
                return None
            latest = wr.snapshot_week(now, line.tz)
            week = wr.week_of(when, line.tz) if when else latest
            inputs = sw.read_inputs(s, line, start=week.start, end=week.end, due_before=week.monday + timedelta(days=7))
            snap = sw.get_snapshot(s, line_id, week.monday)
            have = {w["week_start"] for w in sw.list_snapshots(s, line_id, limit=WEEKS_LISTED + 2)}
            return {"line": line, "week": week, "latest": latest, "inputs": inputs, "snapshot": snap, "have": have}


def _source() -> Source:
    return SqlSource()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def assemble(loaded: dict[str, Any], now: datetime) -> WeeklyReviewOut:
    """Pure: stored rows -> the page. Unit-tested with in-memory rows."""
    from rules import weekly_review as wr
    from store.not_read import merge_not_read

    line, week, latest, snap = loaded["line"], loaded["week"], loaded["latest"], loaded["snapshot"]
    live = wr.from_store(loaded["inputs"], week, generated_at=now)
    in_progress = week.end > now
    changed = [ChangedFigure(**c) for c in wr.changed_since_snapshot(snap["report"], live)] if snap else []
    weeks = [WeekRef(monday=w.monday.isoformat(), label=w.label, snapshot=w.monday in loaded["have"])
             for w in (wr.shifted(latest, -i) for i in range(WEEKS_LISTED))]
    report = live
    if snap:      # a published review keeps its line, and says what has become known to be missing since
        report = wr.with_not_read(snap["report"], merge_not_read(snap["report"].get("not_read"), live.get("not_read")))
    return WeeklyReviewOut(
        line_id=str(line.id), plant_id=str(line.plant_id), line_name=line.name, week=week.as_dict(),
        source="snapshot" if snap else "live", in_progress=in_progress, report=report,
        frozen_at=snap["frozen_at"] if snap else None, changed=changed, weeks=weeks,
        next_snapshot_at=wr.snapshot_instant(week) if not snap and week.end <= now + timedelta(days=7) else None)


@router.get("/lines/{line_id}/weekly-review", response_model=WeeklyReviewOut)
def weekly_review(line_id: UUID, week: Optional[date] = Query(default=None, description="Any day of the week; default the last finished week"),
                  principal=Depends(require("plant:read"))) -> WeeklyReviewOut:
    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")
    now = _now()
    loaded = _source().load(principal, line_id, week, now)
    if loaded is None:
        raise HTTPException(404, "Line not found")
    return assemble(loaded, now)


from . import weekly_review_meeting  # noqa: E402,F401  (adds the meeting endpoints, brief 241, to this router)

__all__ = ["router"]
