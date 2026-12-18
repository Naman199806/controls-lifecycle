"""Reports that send themselves (brief 244): subscribe to a pack, preview it, see what was sent.

GET    /report-schedules                      the packs (and whether you may subscribe), your subscriptions, which channels are on
PUT    /report-schedules/subscriptions        subscribe, or change day, time, zone and channel (turns a paused one back on)
POST   /report-schedules/subscriptions/{id}   pause, resume or unsubscribe one of your own
GET    /report-schedules/preview              the pack as YOU would get it today (json, or ``format=pdf``)
GET    /report-schedules/sends                what was sent to you (admins: ``everyone=true``)
POST   /report-schedules/sends/{id}/retry     queue a failed send again
GET    /report-schedules/defaults             admin: default subscriptions per role
PUT    /report-schedules/defaults             admin: set one (audited)
DELETE /report-schedules/defaults/{id}        admin: remove one (audited)
GET    /public/report-schedules/link?token=   no login: what the pause or unsubscribe link in a message does (changes nothing)
POST   /public/report-schedules/link          no login: do it

A pack is built AS THE CALLER: a tenant session as that person, the org chart (``can_see``) and the access matrix decide
what is in it (``reports.packs``). Nothing here sends: the worker does (``worker.jobs_report_schedules``). Fixed rules, no
AI; read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, time, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from reports import packs

from ..core.rate_limit import InMemoryTokenBucket
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(prefix="/report-schedules", tags=["report-schedules"])
public_router = APIRouter(tags=["report-schedules"])        # no login: the links in a message
_bucket = InMemoryTokenBucket()

Channel = Literal["email", "teams", "slack"]
PackKey = Literal["line_owner_weekly", "department_weekly", "plant_monthly", "pilot_weekly"]
Status = Literal["active", "paused", "unsubscribed"]


class PackOut(BaseModel):
    key: str
    title: str
    audience: str
    cadence: Literal["weekly", "monthly"]
    description: str
    allowed: bool
    why: Optional[str]
    default_weekday: int
    default_month_day: int
    default_time: str


class SubscriptionOut(BaseModel):
    id: str
    pack_key: str
    channel: str
    weekday: Optional[int]
    month_day: Optional[int]
    time: str
    tz: str
    status: Status
    source: Literal["self", "default"]
    next_text: str


class SubscriptionIn(BaseModel):
    pack_key: PackKey
    channel: Channel = "email"
    weekday: Optional[int] = Field(default=None, ge=0, le=6)
    month_day: Optional[int] = Field(default=None, ge=1, le=28)
    time: str = Field(default="07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    tz: str = Field(default="UTC", max_length=64)


class StatusIn(BaseModel):
    status: Status


class SchedulesOut(BaseModel):
    packs: list[PackOut]
    subscriptions: list[SubscriptionOut]
    channels: dict[str, bool]                  # which channels a plant admin has turned on (and tested)
    tz: str
    is_admin: bool
    departments: list[str]


class SendOut(BaseModel):
    id: str
    user_id: str
    pack_key: str
    channel: str
    period_key: str
    status: Literal["pending", "sent", "failed"]
    attempts: int
    error: Optional[str]
    subject: str
    size_bytes: Optional[int]
    scheduled_for: datetime
    sent_at: Optional[datetime]


class SendsOut(BaseModel):
    sends: list[SendOut]


class DefaultIn(SubscriptionIn):
    role_key: str = Field(default="*", max_length=40)


class DefaultOut(BaseModel):
    id: str
    role_key: str
    pack_key: str
    channel: str
    weekday: Optional[int]
    month_day: Optional[int]
    time: str


class DefaultsOut(BaseModel):
    defaults: list[DefaultOut]


class LinkIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class LinkOut(BaseModel):
    action: Literal["pause", "unsubscribe"]
    pack_title: str
    channel: str
    done: bool


def _hm(t: time) -> str:
    return t.strftime("%H:%M")


def _when(pack_key: str, weekday: Optional[int], month_day: Optional[int], at: time, tz: str) -> str:
    if packs.PACKS[pack_key].cadence == "monthly":
        day = month_day or 1
        return f"Day {day} of each month at {_hm(at)} ({tz})"
    names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    return f"Every {names[weekday or 0]} at {_hm(at)} ({tz})"


def _sub_out(x: Any) -> SubscriptionOut:
    return SubscriptionOut(id=str(x.id), pack_key=x.pack_key, channel=x.channel, weekday=x.weekday, month_day=x.month_day,
                           time=_hm(x.send_at), tz=x.tz, status=x.status, source=x.source,
                           next_text=_when(x.pack_key, x.weekday, x.month_day, x.send_at, x.tz))


def _send_out(x: Any) -> SendOut:
    return SendOut(id=str(x.id), user_id=str(x.user_id), pack_key=x.pack_key, channel=x.channel, period_key=x.period_key,
                   status=x.status, attempts=x.attempts, error=x.error, subject=x.subject, size_bytes=x.size_bytes,
                   scheduled_for=x.scheduled_for, sent_at=x.sent_at)


def _default_out(x: Any) -> DefaultOut:
    return DefaultOut(id=str(x.id), role_key=x.role_key, pack_key=x.pack_key, channel=x.channel, weekday=x.weekday,
                      month_day=x.month_day, time=_hm(x.send_at))


def _in(body: SubscriptionIn) -> Any:
    from store import report_schedules as rs

    h, m = body.time.split(":")
    return rs.SubscriptionIn(body.pack_key, body.channel, body.weekday, body.month_day, time(int(h), int(m)), body.tz)


# ---- the source: one tenant session per request; tests swap it for a fake with the same methods -----------------------------

def _rules() -> Any:
    from rules import data_quality as dq
    from rules import goals as goal_rules
    from rules import my_lines, my_team, pilot_ready
    from store import report_pack_data as data

    return data.Rules(card=my_lines.card, result_facts=my_team.result_facts, pilot_check=pilot_ready.check,
                      pilot_input=pilot_ready.PilotReadyInput, pilot_status=pilot_ready.line_status,
                      trust=lambda s, line_id, now: data.pilot_trust(s, line_id, now, dq.assess_inputs), goal_rules=goal_rules)


class SqlSource:
    def __init__(self, s: Any):
        from store import org as org_store

        self.s = s
        self.org = org_store.Org(s).snapshot

    def access(self) -> dict[str, str]:
        from rules import access as R
        from store import access as store_access

        f = store_access.facts(self.s, self.org)
        v = R.viewer_for(department=f.department, level=f.level, persona=f.persona, org_configured=f.org_configured, admin=f.admin,
                         has_reports=f.has_reports, contribution_off=f.contribution_off)
        grants = [R.Grant(g.page_key, g.department, g.level, g.access) for g in store_access.grants(self.s)]
        out = {k: R.access_for(d.page_key, v, grants) for k, d in packs.PACKS.items()}
        for k, d in packs.PACKS.items():
            if d.needs_department and f.department is None:
                out[k] = R.NONE
        return out

    def is_admin(self) -> bool:
        from store import report_schedules as rs

        return rs._is_admin(self.s)

    def tz(self) -> str:
        from store import notifications

        return notifications.get_prefs(self.s).tz

    def channels(self) -> dict[str, bool]:
        import store
        from store import report_schedules as rs

        with store.service_session(get_engine()) as ss:         # names only: a member may know a channel is on
            live = rs.live_channels(ss, self.s.tenant_id)
        return {c: c in live for c in packs.CHANNELS}

    def departments(self) -> list[str]:
        from store import org as org_store

        return [d.key for d in self.org.departments if not d.hidden] or list(org_store.DEPARTMENT_KEYS)

    def subscriptions(self):
        from store import report_schedules as rs

        return rs.my_subscriptions(self.s)

    def subscribe(self, i):
        from store import report_schedules as rs

        return rs.subscribe(self.s, i)

    def set_status(self, sid, status):
        from store import report_schedules as rs

        return rs.set_status(self.s, sid, status)

    def sends(self, everyone: bool):
        from store import report_schedules as rs

        return rs.list_sends(self.s, everyone=everyone)

    def retry(self, sid):
        from store import report_schedules as rs

        return rs.request_retry(self.s, sid)

    def defaults(self):
        from store import report_schedules as rs

        return rs.list_defaults(self.s)

    def set_default(self, role, i):
        from store import report_schedules as rs

        return rs.set_default(self.s, role, i)

    def delete_default(self, did):
        from store import report_schedules as rs

        rs.delete_default(self.s, did)

    def build(self, pack_key: str, now: datetime) -> dict[str, Any]:
        from store import report_pack_data as data

        uid = str(self.s.user_id)
        lines, people = data.scope_inputs(self.s, self.org)
        scope = packs.scope_for(self.org, uid, lines=lines, people=people)
        period = packs.period_for(pack_key, now.date())
        payload = data.payload(self.s, self.org, uid, pack_key, now, period, _rules(), line_ok=scope.line_ok)
        return packs.build_pack(pack_key, payload, scope=scope, recipient=data.recipient(self.org, uid), period=period, now=now)


@contextmanager
def _source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


def get_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


def _me(principal: Any) -> str:
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "Report schedules are for signed-in people.")
    return str(principal.user_id)


def _why(pack_key: str, level: str) -> Optional[str]:
    if level != "none":
        return None
    d = packs.PACKS[pack_key]
    return ("This report is for people with a department in the org chart." if d.needs_department
            else "Your role does not open this report's page. Ask a plant admin.")


# ---- routes ---------------------------------------------------------------------------------------------------------------

@router.get("", response_model=SchedulesOut)
def schedules(principal=Depends(require("plant:read"))) -> SchedulesOut:
    _me(principal)
    with _source(principal) as src:
        level = src.access()
        return SchedulesOut(
            packs=[PackOut(key=d.key, title=d.title, audience=d.audience, cadence=d.cadence, description=d.description,
                           allowed=level[d.key] != "none", why=_why(d.key, level[d.key]), default_weekday=d.default_weekday,
                           default_month_day=d.default_month_day, default_time=f"{d.default_hour:02d}:00")
                   for d in packs.PACKS.values()],
            subscriptions=[_sub_out(x) for x in src.subscriptions()], channels=src.channels(), tz=src.tz(),
            is_admin=src.is_admin(), departments=src.departments())


@router.put("/subscriptions", response_model=SubscriptionOut)
def subscribe(body: SubscriptionIn, principal=Depends(require("plant:read"))) -> SubscriptionOut:
    _me(principal)
    with _source(principal) as src:
        if src.access()[body.pack_key] == "none":
            raise HTTPException(403, _why(body.pack_key, "none"))
        return _sub_out(src.subscribe(_in(body)))


@router.post("/subscriptions/{subscription_id}", response_model=SubscriptionOut)
def set_status(subscription_id: UUID, body: StatusIn, principal=Depends(require("plant:read"))) -> SubscriptionOut:
    _me(principal)
    with _source(principal) as src:
        return _sub_out(src.set_status(subscription_id, body.status))


@router.get("/preview", responses={200: {"content": {"application/pdf": {}, "application/json": {}}}})
def preview(pack: PackKey, format: Literal["json", "pdf"] = "json", principal=Depends(require("plant:read")),  # noqa: A002
            now: datetime = Depends(get_now)) -> Any:
    """The pack as the caller would get it now. Built in the caller's own session: a preview shows what a send would."""
    _me(principal)
    with _source(principal) as src:
        if src.access()[pack] == "none":
            raise HTTPException(403, _why(pack, "none"))
        try:
            built = src.build(pack, now)
        except packs.PackNotAllowed as e:
            raise HTTPException(403, str(e)) from e
    if format == "pdf":
        return Response(content=packs.render_pdf(built), media_type="application/pdf", headers={
            "Content-Disposition": f'inline; filename="{packs.pack_stem(built)}.pdf"', "Cache-Control": "no-store"})
    return built


@router.get("/sends", response_model=SendsOut)
def sends(everyone: bool = False, principal=Depends(require("plant:read"))) -> SendsOut:
    _me(principal)
    with _source(principal) as src:
        if everyone and not src.is_admin():
            raise HTTPException(403, "Only plant admins see everyone's report sends.")
        return SendsOut(sends=[_send_out(x) for x in src.sends(everyone)])


@router.post("/sends/{send_id}/retry", response_model=SendOut)
def retry(send_id: UUID, principal=Depends(require("plant:read"))) -> SendOut:
    _me(principal)
    with _source(principal) as src:
        return _send_out(src.retry(send_id))


@router.get("/defaults", response_model=DefaultsOut)
def defaults(principal=Depends(require("plant:read"))) -> DefaultsOut:
    _me(principal)
    with _source(principal) as src:
        return DefaultsOut(defaults=[_default_out(x) for x in src.defaults()])


@router.put("/defaults", response_model=DefaultOut)
def set_default(body: DefaultIn, principal=Depends(require("plant:read"))) -> DefaultOut:
    _me(principal)
    with _source(principal) as src:
        return _default_out(src.set_default(body.role_key, _in(body)))


@router.delete("/defaults/{default_id}", status_code=204)
def delete_default(default_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    _me(principal)
    with _source(principal) as src:
        src.delete_default(default_id)
    return Response(status_code=204)


# ---- the links in a message: no login, a signed token -----------------------------------------------------------------------

def _limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    ok, _ = _bucket.take(f"report-link:{ip}", 30, 30 / 60.0)
    if not ok:
        raise HTTPException(429, "Too many requests. Try again in a minute.")


def _verify(token: str) -> tuple[UUID, UUID, str]:
    from store import report_schedules as rs

    got = rs.verify_link(os.environ.get("NOTIFY_SIGNING_KEY", ""), token)
    if got is None:
        raise HTTPException(404, "This link is not valid.")       # one answer for forged, cut off or unsigned tokens
    return got


@public_router.get("/public/report-schedules/link", response_model=LinkOut)
def link_preview(token: str, request: Request) -> LinkOut:
    """What the link would do. Changes nothing: mail scanners open links."""
    import store
    from store import report_schedules as rs

    _limit(request)
    tenant_id, sub_id, action = _verify(token)
    with store.service_session(get_engine()) as ss:
        sub = rs.subscription_by_id(ss, tenant_id, sub_id)
    if sub is None:
        raise HTTPException(404, "This link is not valid.")
    return LinkOut(action=action, pack_title=packs.PACKS[sub.pack_key].title, channel=sub.channel, done=sub.status != "active")


@public_router.post("/public/report-schedules/link", response_model=LinkOut)
def link_apply(body: LinkIn, request: Request) -> LinkOut:
    import store
    from store import report_schedules as rs

    _limit(request)
    tenant_id, sub_id, action = _verify(body.token)
    with store.service_session(get_engine()) as ss:
        sub = rs.apply_link(ss, tenant_id, sub_id, action)
    if sub is None:
        raise HTTPException(404, "This link is not valid.")
    return LinkOut(action=action, pack_title=packs.PACKS[sub.pack_key].title, channel=sub.channel, done=True)


__all__ = ["get_now", "public_router", "router"]
