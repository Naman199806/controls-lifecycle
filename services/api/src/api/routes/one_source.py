"""One source at a time (brief 373): which source a line's numbers come from, and a person's choice of the export.

GET  /lines/{id}/data-source                          what counts in a period, where it changes, the choices made
POST /lines/{id}/data-source/choices                  count the plant's export for a stretch (name and reason kept)
POST /lines/{id}/data-source/choices/{choice}/undo    undo that choice (kept, with who undid it)

Which source counts is decided in the database (migration 0373), for every number alike; nothing here computes a
number. Writes only the choice itself; nothing toward the plant. No LLM.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from rules import one_source as rule
from store import one_source as repo

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["data source"])

DEFAULT_DAYS = 7
MAX_DAYS = 400


class SourceStretch(BaseModel):
    source: Literal["live", "export"]
    start: datetime
    end: datetime
    chosen: bool = Field(description="A person chose the export here")


class SourceChoice(BaseModel):
    id: UUID
    start: datetime
    end: datetime
    reason: str
    name: str
    at: datetime
    undone_at: Optional[datetime] = None
    undone_by: Optional[str] = None


class DataSourceOut(BaseModel):
    line_id: UUID
    start: datetime
    end: datetime
    source: Literal["live", "export", "both", "none"]
    stretches: list[SourceStretch] = Field(description="Oldest first; a new one where the source changes")
    export_present: bool = Field(description="The plant's export has something in the period, counted or not")
    choices: list[SourceChoice] = Field(description="Newest first, undone ones included")


class ChoiceIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    start: AwareDatetime = Field(alias="from")
    end: AwareDatetime = Field(alias="to")
    reason: str = Field(min_length=1, max_length=500)
    name: str = Field(min_length=1, max_length=120)


class UndoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)


def get_now() -> datetime:          # overridden in tests
    return datetime.now(timezone.utc)


def _out(s, line_id: UUID, start: datetime, end: datetime) -> DataSourceOut:
    pieces = repo.pieces(s, line_id, start, end)             # 404 for another tenant's line
    made = repo.choices(s, line_id)
    got = rule.describe(pieces, [(c.start, c.end) for c in made if c.undone_at is None])
    return DataSourceOut(
        line_id=line_id, start=start, end=end, source=got.source,  # type: ignore[arg-type]
        stretches=[SourceStretch(source=x.source, start=x.start, end=x.end, chosen=x.chosen)  # type: ignore[arg-type]
                   for x in got.stretches],
        export_present=repo.export_present(s, line_id, start, end),
        choices=[SourceChoice(id=c.id, start=c.start, end=c.end, reason=c.reason, name=c.chosen_by, at=c.created_at,
                              undone_at=c.undone_at, undone_by=c.undone_by) for c in made])


@router.get("/lines/{line_id}/data-source", response_model=DataSourceOut)
def data_source(line_id: UUID,
                frm: Optional[AwareDatetime] = Query(default=None, alias="from",
                                                     description="ISO 8601 with offset; default 7 days before to"),
                to: Optional[AwareDatetime] = Query(default=None, description="Default now"),
                principal=Depends(require("plant:read")), now: datetime = Depends(get_now)) -> DataSourceOut:
    end = to or now
    start = frm or end - timedelta(days=DEFAULT_DAYS)
    if end <= start or end - start > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"to must be after from, at most {MAX_DAYS} days")
    with tenant_db(principal) as s:
        return _out(s, line_id, start, end)


@router.post("/lines/{line_id}/data-source/choices", response_model=DataSourceOut, status_code=201)
def choose_export(line_id: UUID, body: ChoiceIn, principal=Depends(require("plant:write"))) -> DataSourceOut:
    if body.end - body.start > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"at most {MAX_DAYS} days")
    with tenant_db(principal) as s:
        repo.choose_export(s, line_id, body.start, body.end, reason=body.reason, name=body.name)
        return _out(s, line_id, body.start, body.end)


@router.post("/lines/{line_id}/data-source/choices/{choice_id}/undo", response_model=DataSourceOut)
def undo_choice(line_id: UUID, choice_id: UUID, body: UndoIn, principal=Depends(require("plant:write")),
                now: datetime = Depends(get_now)) -> DataSourceOut:
    with tenant_db(principal) as s:
        repo.undo(s, line_id, choice_id, name=body.name)
        return _out(s, line_id, now - timedelta(days=DEFAULT_DAYS), now)
