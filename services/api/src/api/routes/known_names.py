"""Names we know (brief 329): a file calls a line or a machine something else; a person says whether it is the same.

POST /known-names/check   what each name in a file is: ours exactly, answered before, a question, or nothing we have
POST /known-names         a person's answer, yes or no, kept for every later file

Fixed rules (store.known_names), no model. Nothing is merged without a "yes". Read-only toward plant systems.
"""
from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["known-names"])

Kind = Literal["line", "machine"]
MAX_NAMES = 200


class NamesIn(BaseModel):
    kind: Kind
    names: list[str] = Field(max_length=MAX_NAMES)
    line_id: Optional[UUID] = Field(default=None, description="Look for machines of this line only")
    plant_id: Optional[UUID] = Field(default=None, description="Look in this plant only")


class OptionOut(BaseModel):
    id: UUID
    name: str
    line_id: UUID
    line_name: str
    plant_id: UUID


class NameOut(BaseModel):
    name: str
    status: Literal["exact", "known", "ask", "none"]
    target: Optional[OptionOut] = Field(description="The one it is (exact, known) or might be (ask)")


class NamesOut(BaseModel):
    items: list[NameOut]
    options: list[OptionOut] = Field(description="What a person may choose from")


class AnswerIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=200)
    target_id: UUID
    same: bool


class AnswerOut(BaseModel):
    saved: bool = True


@router.post("/known-names/check", response_model=NamesOut)
def check_names(body: NamesIn, principal=Depends(require("plant:read"))) -> NamesOut:
    from store import known_names

    with tenant_db(principal) as s:
        got = known_names.check(s, body.kind, body.names, line_id=body.line_id, plant_id=body.plant_id)
        opts = got[0].options if got else known_names.options(s, body.kind, line_id=body.line_id,
                                                              plant_id=body.plant_id)
    return NamesOut(
        items=[NameOut(name=c.name, status=c.status, target=OptionOut(**vars(c.target)) if c.target else None)
               for c in got],
        options=[OptionOut(**vars(o)) for o in opts])


@router.post("/known-names", response_model=AnswerOut)
def answer(body: AnswerIn, principal=Depends(require("ingest:write"))) -> AnswerOut:
    from store import known_names

    with tenant_db(principal) as s:
        known_names.remember(s, body.kind, body.name, body.target_id, body.same)
    return AnswerOut()
