"""Teams, routing and access (brief 200): every ticket reaches the right team and person.

GET    /plants/{plant_id}/routing                    teams, ordered rules, machine owners and settings (seeds the defaults once)
POST   /plants/{plant_id}/teams                      add a team (admin)
PUT    /teams/{team_id}                              rename, lead and members (admin)
DELETE /teams/{team_id}                              remove a team; refused while a rule still sends to it (admin)
PUT    /plants/{plant_id}/routing/rules              the ordered rules; first match wins (admin)
PUT    /plants/{plant_id}/routing/owners             who owns a machine on a shift, and the backup (admin)
PUT    /plants/{plant_id}/routing/settings           escalation window, channel switches, shifts, people off today (admin)
POST   /tickets/{id}/route                           route it: team, person, reason
POST   /tickets/{id}/take | /hand-back | /reassign | /hand-off     act on it; each is in the ticket's history
POST   /ticket-signoffs/{id}/release                 the signing team releases it; the item returns to the asking team
POST   /plants/{plant_id}/routing/escalate           escalate every high or urgent item nobody accepted in time
GET|POST /plants/{plant_id}/access-links, DELETE /access-links/{id}      the shift board token and guest links (admin)
GET    /public/board/{token}                         the shift board, no login (token, revocable, rate limited)
GET    /public/guest/{token}, POST /public/guest/{token}/comments        one ticket for an outside tech: read and comment

Routing is deterministic (store.routing): no AI decides it. Email, SMS and Teams or Slack messages are a preview until a
channel is configured; this module sends nothing. Read-only toward PLCs, MES and CMMS. The router is not registered in
api.main yet (lead-owned): see the PR's integration notes.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.rate_limit import InMemoryTokenBucket
from ..core.people import require_members
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["routing"])
public_router = APIRouter(tags=["routing"])
log = logging.getLogger("api.routing")

Kind = Literal["work_order", "quality_hold", "rework", "controls_check", "follow_up", "improvement"]
Mode = Literal["signoff", "send"]


# ---- schemas ----------------------------------------------------------------------------------------

class PersonIn(BaseModel):
    user_id: UUID
    name: str = Field(min_length=1, max_length=120)


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    lead: Optional[PersonIn] = None
    members: list[PersonIn] = Field(default_factory=list, max_length=200)


class RuleIn(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    kinds: list[Kind] = Field(default_factory=list, max_length=6)
    fault_patterns: list[str] = Field(default_factory=list, max_length=20)
    team_id: UUID
    source: str = Field(default="Added by an admin", max_length=200)


class RulesIn(BaseModel):
    rules: list[RuleIn] = Field(max_length=100)


class OwnerIn(BaseModel):
    machine_id: UUID
    team_id: UUID
    shift_id: str = Field(default="*", min_length=1, max_length=40)
    owner: Optional[PersonIn] = None
    backup: Optional[PersonIn] = None


class ShiftIn(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=60)
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SettingsIn(BaseModel):
    escalation_minutes: Optional[int] = Field(default=None, ge=5, le=480)
    channels: Optional[dict[str, bool]] = None
    shifts: Optional[list[ShiftIn]] = Field(default=None, min_length=1, max_length=8)
    unavailable: Optional[list[UUID]] = Field(default=None, max_length=500)


class ByIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120, description="Shown on the timeline as who did it")


class ReasonIn(ByIn):
    reason: str = Field(min_length=1, max_length=300)


class ReassignIn(ReasonIn):
    to: PersonIn


class HandOffIn(ByIn):
    team_id: UUID
    mode: Mode = "send"
    label: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)


class LinkIn(ByIn):
    kind: Literal["board", "guest"]
    ticket_id: Optional[UUID] = None
    label: str = Field(default="", max_length=60)
    days: int = Field(default=3, ge=1, le=14)


class GuestCommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class LinkOut(BaseModel):
    id: UUID
    kind: str
    ticket_id: Optional[UUID] = None
    label: str
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    token: Optional[str] = Field(default=None, description="Shown once, when the link is made")
    path: Optional[str] = Field(default=None, description="The page address for this token (web path)")


# ---- helpers ----------------------------------------------------------------------------------------

def _repo():
    from store import routing

    return routing


def _by(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), name.strip()


def _person(p: Optional[PersonIn]) -> Optional[tuple[UUID, str]]:
    return (p.user_id, p.name.strip()) if p else None


@contextmanager
def _db(principal: Any, scope: str, *, admin: bool = False) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        if admin:
            _repo().require_admin(s)
        yield s


def _jsonable(x: Any) -> Any:
    """Config rows hold UUIDs and datetimes: FastAPI encodes those; make sure nested lists of tuples become lists."""
    if isinstance(x, tuple):
        return [_jsonable(i) for i in x]
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_jsonable(i) for i in x]
    return x


# ---- setup (admin) ----------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/routing")
def get_routing(plant_id: UUID, principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with _db(principal, "plant:read") as s:
        return _jsonable(_repo().config(s, plant_id))


@router.post("/plants/{plant_id}/teams", status_code=201)
def add_team(plant_id: UUID, body: TeamIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write", admin=True) as s:
        require_members(s, [body.lead.user_id if body.lead else None, *[m.user_id for m in body.members]])
        tid = _repo().save_team(s, plant_id, name=body.name, lead=_person(body.lead), members=[_person(m) for m in body.members])  # type: ignore[misc]
        return {"id": str(tid)}


@router.put("/plants/{plant_id}/teams/{team_id}")
def edit_team(plant_id: UUID, team_id: UUID, body: TeamIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write", admin=True) as s:
        require_members(s, [body.lead.user_id if body.lead else None, *[m.user_id for m in body.members]],
                        keep=_repo().team_people(s, team_id))
        _repo().save_team(s, plant_id, name=body.name, team_id=team_id, lead=_person(body.lead), members=[_person(m) for m in body.members])  # type: ignore[misc]
        return {"id": str(team_id)}


@router.delete("/teams/{team_id}", status_code=204)
def remove_team(team_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write", admin=True) as s:
        _repo().delete_team(s, team_id)


@router.put("/plants/{plant_id}/routing/rules")
def put_rules(plant_id: UUID, body: RulesIn, principal=Depends(require("plant:write"))) -> list[dict[str, Any]]:
    with _db(principal, "plant:write", admin=True) as s:
        return _jsonable(_repo().save_rules(s, plant_id, [r.model_dump() for r in body.rules]))


@router.put("/plants/{plant_id}/routing/owners", status_code=204)
def put_owner(plant_id: UUID, body: OwnerIn, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write", admin=True) as s:
        require_members(s, [p.user_id for p in (body.owner, body.backup) if p is not None],
                        keep=_repo().machine_people(s, body.machine_id))
        _repo().set_machine_owner(s, plant_id, machine_id=body.machine_id, team_id=body.team_id, shift_id=body.shift_id,
                                  owner=_person(body.owner), backup=_person(body.backup))


@router.put("/plants/{plant_id}/routing/settings")
def put_settings(plant_id: UUID, body: SettingsIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write", admin=True) as s:
        return _jsonable(_repo().save_settings(
            s, plant_id, escalation_minutes=body.escalation_minutes, channels=body.channels,
            shifts=[x.model_dump() for x in body.shifts] if body.shifts is not None else None, unavailable=body.unavailable))


# ---- acting on a ticket -----------------------------------------------------------------------------

def _ticket_out(t: dict[str, Any]) -> dict[str, Any]:
    from .tickets import detail_out

    out = detail_out(t).model_dump(mode="json")
    out["team_id"] = str(t["team_id"]) if t.get("team_id") else None
    out["routing"] = t.get("routing")
    return out


@router.post("/tickets/{ticket_id}/route")
def route_ticket(ticket_id: UUID, body: ByIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().route_ticket(s, ticket_id, _by(principal, body.your_name)))


@router.post("/tickets/{ticket_id}/take")
def take_ticket(ticket_id: UUID, body: ByIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().take(s, ticket_id, _by(principal, body.your_name), admin=_repo().is_admin(s)))


@router.post("/tickets/{ticket_id}/hand-back")
def hand_back_ticket(ticket_id: UUID, body: ReasonIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().hand_back(s, ticket_id, _by(principal, body.your_name), body.reason, admin=_repo().is_admin(s)))


@router.post("/tickets/{ticket_id}/reassign")
def reassign_ticket(ticket_id: UUID, body: ReassignIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().reassign(s, ticket_id, _person(body.to), _by(principal, body.your_name), body.reason,  # type: ignore[arg-type]
                                            admin=_repo().is_admin(s)))


@router.post("/tickets/{ticket_id}/hand-off")
def hand_off_ticket(ticket_id: UUID, body: HandOffIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().hand_off(s, ticket_id, body.team_id, _by(principal, body.your_name), mode=body.mode,
                                            label=body.label, note=body.note))


@router.post("/ticket-signoffs/{signoff_id}/release")
def release_signoff(signoff_id: UUID, body: ByIn, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        return _ticket_out(_repo().release_and_return(s, signoff_id, _by(principal, body.your_name), admin=_repo().is_admin(s)))


@router.post("/plants/{plant_id}/routing/escalate")
def escalate(plant_id: UUID, principal=Depends(require("plant:write"))) -> dict[str, Any]:
    with _db(principal, "plant:write") as s:
        moved = _repo().escalate_due(s, plant_id)
    log.info("escalated", extra={"event": "routing_escalated", "count": len(moved)})
    return {"escalated": [{"ticket_id": str(m["ticket_id"]), "level": m["level"], "role": m["role"], "to": str(m["to"][0])} for m in moved]}


# ---- links (admin) ----------------------------------------------------------------------------------

def _path(kind: str, token: str) -> str:
    return f"/tickets/{'board' if kind == 'board' else 'guest'}/{token}"


@router.get("/plants/{plant_id}/access-links", response_model=list[LinkOut])
def list_links(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[LinkOut]:
    with _db(principal, "plant:read", admin=True) as s:
        return [LinkOut(**{k: x[k] for k in ("id", "kind", "ticket_id", "label", "created_at", "expires_at")}) for x in _repo().list_links(s, plant_id)]


@router.post("/plants/{plant_id}/access-links", response_model=LinkOut, status_code=201)
def make_link(plant_id: UUID, body: LinkIn, principal=Depends(require("plant:write"))) -> LinkOut:
    with _db(principal, "plant:write", admin=body.kind == "board") as s:
        # A guest link is for one ticket; any member who can open that ticket may share it. Row-level security hides
        # a restricted ticket from everyone else, and the store refuses to share a restricted one at all.
        made = _repo().create_link(s, plant_id, kind=body.kind, by=_by(principal, body.your_name), label=body.label,
                                   ticket_id=body.ticket_id, days=body.days)
    return LinkOut(id=made["id"], kind=made["kind"], ticket_id=body.ticket_id, label=body.label or body.kind.title(),
                   expires_at=made["expires_at"], token=made["token"], path=_path(body.kind, made["token"]))


@router.delete("/access-links/{link_id}", status_code=204)
def revoke_link(link_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write", admin=True) as s:
        _repo().revoke_link(s, link_id)


# ---- public (no login: the token is the access) -----------------------------------------------------

_bucket = InMemoryTokenBucket()
PUBLIC_PER_MIN = 60


def _limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    ok, _wait = _bucket.take(f"routing-public:{ip}", PUBLIC_PER_MIN, PUBLIC_PER_MIN / 60.0)
    if not ok:
        raise HTTPException(429, "Too many requests. Try again in a minute.")


def _resolve(token: str, kind: str) -> dict[str, Any]:
    from store import service_session

    with service_session(get_engine()) as ss:
        link = _repo().resolve_link(ss, token)
    if link is None or link["kind"] != kind:
        # One answer for unknown, revoked and expired, so a token cannot be probed.
        raise HTTPException(404, "This link is not valid.")
    return link


@public_router.get("/public/board/{token}")
def public_board(token: str, request: Request) -> dict[str, Any]:
    _limit(request)
    from store import service_session

    link = _resolve(token, "board")
    with service_session(get_engine()) as ss:
        items = _repo().board(ss, link["tenant_id"], link["plant_id"])
    return _jsonable({"items": [{**i, "id": str(i["id"])} for i in items]})


@public_router.get("/public/guest/{token}")
def public_guest(token: str, request: Request) -> dict[str, Any]:
    _limit(request)
    from store import service_session

    link = _resolve(token, "guest")
    with service_session(get_engine()) as ss:
        t = _repo().guest_ticket(ss, link)
    return _jsonable({**t, "comments": [{"id": str(c["id"]), "at": c["at"].isoformat(), "by": c["by_name"], "text": c["body"]} for c in t["comments"]],
                      "shared_with": link["label"], "expires_at": link["expires_at"].isoformat() if link["expires_at"] else None})


@public_router.post("/public/guest/{token}/comments", status_code=201)
def public_guest_comment(token: str, body: GuestCommentIn, request: Request) -> dict[str, Any]:
    _limit(request)
    from store import service_session

    link = _resolve(token, "guest")
    with service_session(get_engine()) as ss:
        eid = _repo().guest_comment(ss, link, body.text)
    return {"id": str(eid)}
