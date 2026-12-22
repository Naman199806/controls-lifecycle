"""Papercuts and my wins (brief 264).

POST  /papercuts                      flag one line of friction: text, page, role, optional screenshot (any signed-in user)
GET   /me/papercuts                   my own papercuts with their status and any reply (own rows only)
POST  /me/papercuts/seen              I have read the replies
GET   /papercuts                      owners and admins: every papercut, newest first (?status=&cursor=&limit=)
GET   /papercuts/{id}/screenshot      the image: its reporter, or an owner or admin
PATCH /papercuts/{id}                 owners and admins: set a status and/or reply (the reporter sees it)
GET   /me/wins?week=2026-W51          what I closed in that week, and the downtime minutes my projects recovered

Wins are personal: the route takes no person id, so nobody can ask for anyone else's, and nothing here ranks or compares
people. Read-only toward PLCs, MES and CMMS; no model writes any of it.
"""
from __future__ import annotations

import base64
from datetime import date, datetime
from typing import Literal, Optional
from uuid import UUID

import store
import store.papercuts  # noqa: F401  (registers store.papercuts; store/__init__.py is lead-owned)
import store.wins  # noqa: F401  (registers store.wins; store/__init__.py is lead-owned)
from fastapi import APIRouter, Depends, Query, Response
from parser.core import clean_image
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["papercuts"])
Status = Literal["new", "seen", "planned", "fixed", "wont_fix"]


class PapercutIn(BaseModel):
    text: str = Field(min_length=1, max_length=500, description="One line")
    page: str = Field(min_length=1, max_length=300, description="The app path it was flagged from")
    role: str = Field(min_length=1, max_length=60)
    screenshot: Optional[str] = Field(default=None, max_length=400_000, description="image data URL; inputs masked")


class PapercutOut(BaseModel):
    id: UUID
    text: str
    page: str
    role: str
    has_screenshot: bool
    status: Status
    reply: Optional[str]
    replied_at: Optional[datetime]
    reply_seen: bool
    created_at: datetime
    mine: bool


class PapercutList(BaseModel):
    items: list[PapercutOut]
    next_cursor: Optional[str] = None
    unread_replies: int = 0


class PapercutPatch(BaseModel):
    status: Optional[Status] = None
    reply: Optional[str] = Field(default=None, max_length=1000)


class WinOut(BaseModel):
    key: str
    label: str
    count: int
    href: Optional[str]


class RecoveredProject(BaseModel):
    title: str
    href: str
    minutes_per_month: float


class WinsOut(BaseModel):
    week: str
    start: date
    end: date
    items: list[WinOut]
    recovered_minutes_per_month: Optional[float]
    recovered_projects: list[RecoveredProject]
    explain: str = Field(description="How the recovered minutes were measured")
    sentence: str
    personal: bool = Field(default=True, description="Only you see this, unless you share your one-pager")


def _out(p, me) -> PapercutOut:
    return PapercutOut(id=p.id, text=p.text, page=p.page, role=p.role, has_screenshot=p.has_screenshot, status=p.status,
                       reply=p.reply, replied_at=p.replied_at, reply_seen=p.reply_seen, created_at=p.created_at,
                       mine=str(p.user_id) == str(me))


def _clean_shot(url: Optional[str]) -> Optional[str]:
    """The screenshot without hidden data (brief 323). A browser makes it, but the server does not take that on trust.
    Anything that is not a base64 data URL is left for the store to refuse."""
    head, sep, data = (url or "").partition(";base64,")
    if not sep:
        return url
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        return url
    clean = clean_image(raw)
    return url if clean is raw else f"{head}{sep}{base64.b64encode(clean).decode()}"


@router.post("/papercuts", response_model=PapercutOut, status_code=201)
def flag(body: PapercutIn, principal=Depends(require("plant:read"))) -> PapercutOut:
    """Own row: flagging friction is open to every signed-in person, like picking your persona."""
    shot = _clean_shot(body.screenshot)
    with tenant_db(principal) as s:
        p = store.papercuts.create(s, store.papercuts.PapercutIn(body.text, body.page, body.role, shot))
        return _out(p, s.user_id)


@router.get("/me/papercuts", response_model=PapercutList)
def mine(limit: int = Query(50, ge=1, le=100), principal=Depends(require("plant:read"))) -> PapercutList:
    with tenant_db(principal) as s:
        got = store.papercuts.list_mine(s, limit)
        items = [_out(p, s.user_id) for p in got]
        return PapercutList(items=items, unread_replies=sum(1 for p in got if p.reply and not p.reply_seen))


@router.post("/me/papercuts/seen", status_code=204)
def seen(principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        store.papercuts.mark_replies_seen(s)
    return Response(status_code=204)


@router.get("/papercuts", response_model=PapercutList)
def all_papercuts(status: Optional[Status] = None, cursor: Optional[UUID] = None,
                  limit: int = Query(50, ge=1, le=100), principal=Depends(require("plant:read"))) -> PapercutList:
    """Owners and admins (the store refuses anyone else with a 403)."""
    with tenant_db(principal) as s:
        got = store.papercuts.list_all(s, status, limit + 1, cursor)
        page = got[:limit]
        return PapercutList(items=[_out(p, s.user_id) for p in page],
                            next_cursor=str(page[-1].id) if len(got) > limit else None)


@router.get("/papercuts/{papercut_id}/screenshot", response_class=Response)
def screenshot(papercut_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        url = store.papercuts.get_screenshot(s, papercut_id)
    head, _, data = url.partition(",")
    media = head[len("data:"):].split(";")[0]
    return Response(content=base64.b64decode(data), media_type=media, headers={"Cache-Control": "private, max-age=300"})


@router.patch("/papercuts/{papercut_id}", response_model=PapercutOut)
def answer(papercut_id: UUID, body: PapercutPatch, principal=Depends(require("plant:read"))) -> PapercutOut:
    with tenant_db(principal) as s:
        return _out(store.papercuts.respond(s, papercut_id, body.status, body.reply), s.user_id)


@router.get("/me/wins", response_model=WinsOut)
def my_wins(week: Optional[str] = Query(None, max_length=8), principal=Depends(require("plant:read"))) -> WinsOut:
    with tenant_db(principal) as s:
        w = store.wins.for_me(s, week)
    return WinsOut(week=w.week, start=w.start, end=w.end,
                   items=[WinOut(key=i.key, label=i.label, count=i.count, href=i.href) for i in w.items],
                   recovered_minutes_per_month=w.recovered_minutes_per_month,
                   recovered_projects=[RecoveredProject(title=t, href=h, minutes_per_month=m)
                                       for t, h, m in w.recovered_projects],
                   explain=w.explain, sentence=w.sentence)
