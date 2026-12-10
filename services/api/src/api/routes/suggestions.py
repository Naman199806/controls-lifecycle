"""Suggestions inbox (brief 154): scheduled analyses across the line, one inbox, a person accepts or rejects.

GET  /suggestions?status=open&line_id=&kind=     the inbox, newest first, with each card's line name (group by line)
                                                 and the open count per kind (the Review queue's filter chip)
GET  /suggestions/{id}                           one card
POST /suggestions/{id}/accept                    a person takes it: returns the page to open, pre-filled
POST /suggestions/{id}/reject  {reason}          a person says no, and why (the finding stays quiet for 28 days)
POST /lines/{id}/suggestions/run                 run the producers for one line now (202 + job id); the weekly run
                                                 is the worker's beat entry

Cards are made by ``worker.jobs_suggestions`` from existing rules (``rules.suggestions``): repeat stops worth a
problem report, PMs to change, spares at risk, what changed this week. Each cites its records. Nothing changes until
a person acts: accepting records the decision and opens the page where the person does the work; AI never decides a
card. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from rules import suggestions as rs

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["suggestions"])
log = logging.getLogger("api.suggestions")

JOB_KIND = "run_suggestions"
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
SuggestionKind = Literal["repeat_stop", "pm_change", "spare_at_risk", "week_change"]
SuggestionStatus = Literal["open", "accepted", "rejected", "expired"]


# ---- models (prefixed: OpenAPI names never collide) ----------------------------------------------------------

class SuggestionCitationOut(BaseModel):
    ref: str = Field(description="<table>:<id> of the record the card rests on")
    label: str


class SuggestionActionOut(BaseModel):
    label: str
    href: str = Field(description="An app page, pre-filled through its query string")


class SuggestionsInboxItem(BaseModel):
    id: UUID
    line_id: UUID
    line_name: Optional[str] = None
    kind: SuggestionKind
    kind_label: str
    title: str
    why: str
    citations: list[SuggestionCitationOut]
    action: SuggestionActionOut
    rule: str
    status: SuggestionStatus
    reject_reason: Optional[str] = None
    expired_reason: Optional[str] = None
    decided_at: Optional[datetime] = None
    expires_at: datetime
    last_seen_at: datetime
    created_at: datetime


class SuggestionCounts(BaseModel):
    all: int
    repeat_stop: int
    pm_change: int
    spare_at_risk: int
    week_change: int


class SuggestionPage(BaseModel):
    items: list[SuggestionsInboxItem]
    next_cursor: Optional[str] = None
    counts: SuggestionCounts = Field(description="Open cards per kind, across every line")


class SuggestionAcceptOut(BaseModel):
    item: SuggestionsInboxItem
    href: str = Field(description="Open this page: the action, pre-filled. Nothing else changed.")


class SuggestionRejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500, description="Why not; kept with the card")


class SuggestionRunOut(BaseModel):
    job_id: str
    line_id: UUID


# ---- helpers -------------------------------------------------------------------------------------------------

def _safe_href(href: object) -> str:
    """Only app-relative pages: a stored href that is not one ("//evil", "https://...") falls back to the inbox."""
    h = str(href or "")
    return h if h.startswith("/") and not h.startswith("//") and "\\" not in h else "/review?kind=suggestions"


def suggestion_out(x) -> SuggestionsInboxItem:
    action = x.action or {}
    return SuggestionsInboxItem(
        id=x.id, line_id=x.line_id, line_name=x.line_name, kind=x.kind, kind_label=rs.KIND_LABEL.get(x.kind, x.kind),
        title=x.title, why=x.why,
        citations=[SuggestionCitationOut(ref=str(c.get("ref") or ""), label=str(c.get("label") or ""))
                   for c in x.citations or [] if isinstance(c, dict)],
        action=SuggestionActionOut(label=str(action.get("label") or "Open"), href=_safe_href(action.get("href"))),
        rule=x.rule, status=x.status, reject_reason=x.reject_reason, expired_reason=x.expired_reason,
        decided_at=x.decided_at, expires_at=x.expires_at, last_seen_at=x.last_seen_at, created_at=x.created_at)


# ---- routes --------------------------------------------------------------------------------------------------

@router.get("/suggestions", response_model=SuggestionPage)
def list_suggestions(
    status: SuggestionStatus = "open",
    line_id: Optional[UUID] = None,
    kind: Optional[SuggestionKind] = None,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("review:read")),
) -> SuggestionPage:
    from store import suggestions as st

    with tenant_db(principal) as s:
        page = st.list_page(s, status=status, line_id=line_id, kind=kind, cursor=cursor, limit=limit)
        got = st.counts(s)
    counts = {k: int(got.get(k, 0)) for k in rs.KINDS}
    return SuggestionPage(items=[suggestion_out(x) for x in page.items], next_cursor=page.next_cursor,
                          counts=SuggestionCounts(all=sum(counts.values()), **counts))


@router.get("/suggestions/{suggestion_id}", response_model=SuggestionsInboxItem)
def get_suggestion(suggestion_id: UUID, principal=Depends(require("review:read"))) -> SuggestionsInboxItem:
    from store import suggestions as st

    with tenant_db(principal) as s:
        return suggestion_out(st.get(s, suggestion_id))


@router.post("/suggestions/{suggestion_id}/accept", response_model=SuggestionAcceptOut)
def accept_suggestion(suggestion_id: UUID, principal=Depends(require("review:write"))) -> SuggestionAcceptOut:
    from store import suggestions as st

    with tenant_db(principal) as s:
        out = suggestion_out(st.accept(s, suggestion_id))
    log.info("suggestion_accepted", extra={"event": "suggestion_accepted", "code": out.kind})
    return SuggestionAcceptOut(item=out, href=out.action.href)


@router.post("/suggestions/{suggestion_id}/reject", response_model=SuggestionsInboxItem)
def reject_suggestion(suggestion_id: UUID, body: SuggestionRejectIn,
                      principal=Depends(require("review:write"))) -> SuggestionsInboxItem:
    from store import suggestions as st

    with tenant_db(principal) as s:
        out = suggestion_out(st.reject(s, suggestion_id, reason=body.reason))
    log.info("suggestion_rejected", extra={"event": "suggestion_rejected", "code": out.kind})
    return out


@router.post("/lines/{line_id}/suggestions/run", response_model=SuggestionRunOut, status_code=202)
def run_line_suggestions(line_id: UUID, principal=Depends(require("review:write"))) -> SuggestionRunOut:
    """Queue the producers for one line, run as the person who asked (RLS). Same line within the hour: same job."""
    import store
    from jobqueue import submit

    from ..core import get_request_id

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                       # 404 for a missing or other-tenant line
    if principal.user_id is None:
        raise HTTPException(403, "Running suggestions needs a signed-in person")
    hour = datetime.now(timezone.utc).strftime("%Y%m%d%H")
    try:
        job_id = submit(JOB_KIND, {"line_id": str(line_id), "requested_by": str(principal.user_id)},
                        request_id=get_request_id() or "", tenant_id=str(principal.tenant_id),
                        idempotency_key=f"suggestions:{line_id}:{hour}")
    except ValueError:                                    # the kind is not registered with the job queue yet
        raise HTTPException(503, "Suggestions runs are not set up on this server yet") from None
    return SuggestionRunOut(job_id=job_id, line_id=line_id)


__all__ = ["JOB_KIND", "SuggestionsInboxItem", "router", "suggestion_out"]
