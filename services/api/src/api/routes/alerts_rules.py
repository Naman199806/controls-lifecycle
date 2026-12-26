"""Line owner on the phone (brief 129): alert rules, push subscriptions and my alert inbox.

GET    /lines/{id}/alert-rules          my rules for a line: saved ones over the defaults for my role on that line
PUT    /lines/{id}/alert-rules          save thresholds, channel, quiet hours, escalate-after, daily cap (mine only)
GET    /me/alerts?open_only=            my alerts, newest first (cursor)
GET    /me/alerts/count                 how many I have not acknowledged
GET    /me/alerts/{id}                  one alert; when it is about a review, with the change request to open
POST   /me/alerts/{id}/ack              seen: stops the escalation to the backup steward
POST   /me/push-subscriptions           remember this phone for Web Push
DELETE /me/push-subscriptions           forget it (body: endpoint)

Who gets which alert is decided by ``rules.alerting`` in the worker (fixed thresholds, quiet hours, escalation to the
backup, no duplicates, a daily cap). Approving or requesting changes on a review is the brief 121 endpoint
``POST /change-requests/{id}/reviews``: the alert only deep-links to it. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import alert_quality, alerting

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["alerts-mobile"])

Kind = Literal["line_down", "oee_below_target", "unapproved_plc_change", "review_waiting", "critical_spare_below_min"]
Channel = Literal["push", "in_app"]
_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
_CR_LINK = re.compile(r"/hub/changes/([0-9a-fA-F-]{36})$")
LABELS = {"line_down": "Line down", "oee_below_target": "OEE below target", "unapproved_plc_change": "PLC change not approved",
          "review_waiting": "Review waiting", "critical_spare_below_min": "Critical spare below minimum"}


# these are about the line as a whole (its OEE, a review of it): no area to limit them to
LINE_WIDE_KINDS = ("oee_below_target", "review_waiting")


class AlertRuleBody(BaseModel):
    kind: Kind
    threshold: Optional[float] = Field(default=None, ge=0, le=100000)
    enabled: bool = True
    channel: Channel = "push"
    quiet_start: Optional[str] = Field(default=None, pattern=_HHMM)
    quiet_end: Optional[str] = Field(default=None, pattern=_HHMM)
    utc_offset_minutes: int = Field(default=0, ge=-840, le=840)
    escalate_after_minutes: int = Field(default=alerting.DEFAULT_ESCALATE_MINUTES, ge=1, le=1440)
    daily_cap: int = Field(default=alerting.DEFAULT_DAILY_CAP, ge=1, le=alerting.MAX_DAILY_CAP)
    area_id: Optional[str] = Field(default=None, min_length=1, max_length=64,
                                   description="One approved area of the line (brief 346); null = the whole line")


class AlertRulesIn(BaseModel):
    rules: list[AlertRuleBody] = Field(max_length=len(alerting.KINDS))


class AlertRuleOut(AlertRuleBody):
    label: str
    unit: str
    saved: bool = Field(description="False = the default for the role, nothing saved yet")


class AlertRulesOut(BaseModel):
    line_id: UUID
    role: str
    rules: list[AlertRuleOut]
    source: str = alerting.ALERT_SOURCE


class AlertEventOut(BaseModel):
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    kind: Kind
    label: str
    title: str
    detail: str
    deep_link: str
    change_request_id: Optional[UUID] = Field(description="Set when the alert is a review waiting: approve from the phone")
    escalated: bool = Field(description="True when this reached you because the line owner did not respond")
    reason_note: str
    rule: str
    source: str
    created_at: datetime
    acknowledged_at: Optional[datetime]
    # brief 240: open -> acknowledged -> resolved, grouping, and "why did this fire"
    state: Literal["open", "acknowledged", "resolved"] = "open"
    occurrence_count: int = Field(default=1, description="How many times the rule fired inside the dedupe window")
    last_fired_at: Optional[datetime] = None
    chattering: bool = False
    trip_value: Optional[float] = Field(default=None, description="The number that tripped the rule")
    threshold_value: Optional[float] = Field(default=None, description="What it was compared with")
    why: str = Field(default="", description="The rule, the number, the threshold, in one sentence")
    why_rule_id: str = ""
    tune_link: str = Field(default="", description="Where to change this rule's threshold")
    escalated_to_manager: bool = False


class AlertEventPage(BaseModel):
    items: list[AlertEventOut]
    next_cursor: Optional[str] = None
    unread: int


class CountOut(BaseModel):
    unread: int


class PushIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000, pattern=r"^https://")
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)
    user_agent: Optional[str] = Field(default=None, max_length=300)


class PushDeleteIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)


class PushOut(BaseModel):
    ok: bool = True


def event_out(e) -> AlertEventOut:
    m = _CR_LINK.search(e.deep_link or "")
    return AlertEventOut(id=e.id, line_id=e.line_id, line_name=e.line_name, kind=e.kind, label=LABELS[e.kind],
                         title=e.title, detail=e.detail, deep_link=e.deep_link,
                         change_request_id=UUID(m.group(1)) if m and e.kind == "review_waiting" else None,
                         escalated=e.escalated_from is not None, reason_note=e.reason_note, rule=e.rule,
                         source=e.source, created_at=e.created_at, acknowledged_at=e.acknowledged_at, state=getattr(e, "state", "open"),
                         occurrence_count=getattr(e, "occurrence_count", 1), last_fired_at=getattr(e, "last_fired_at", None),
                         chattering=getattr(e, "chattering", False), trip_value=getattr(e, "trip_value", None),
                         threshold_value=getattr(e, "threshold_value", None), **_why(e),
                         escalated_to_manager=getattr(e, "escalated_to_manager_at", None) is not None)


def _why(e) -> dict:
    """Every alert says why: the rule, the number that tripped it, the threshold and where to tune it."""
    tune = alert_quality.tune_link(e.kind, str(e.line_id))
    if getattr(e, "trip_value", None) is None:                      # alerts stored before brief 240 carry no number: say what we do know
        return {"why": f"{LABELS[e.kind]}. Rule {e.rule}.", "why_rule_id": e.rule, "tune_link": tune}
    w = alert_quality.why(e.kind, e.trip_value, e.threshold_value, rule_id=e.rule, link=e.deep_link, line_id=str(e.line_id))
    return {"why": w.text, "why_rule_id": w.rule_id, "tune_link": w.tune_link}


def rules_out(line_id: UUID, role: str, saved: list) -> AlertRulesOut:
    """Saved rules over the role's defaults, one row per kind, in a fixed order."""
    by = {r.kind: r for r in saved}
    out: list[AlertRuleOut] = []
    for kind in alerting.KINDS:
        r = by.get(kind)
        base = alerting.default_rule(kind, role)
        src = r if r is not None else base
        out.append(AlertRuleOut(
            kind=kind, threshold=src.threshold, enabled=src.enabled, channel=src.channel,  # type: ignore[arg-type]
            quiet_start=src.quiet_start, quiet_end=src.quiet_end, utc_offset_minutes=src.utc_offset_minutes,
            escalate_after_minutes=src.escalate_after_minutes, daily_cap=src.daily_cap,
            area_id=getattr(r, "area_id", None),
            label=LABELS[kind], unit=alerting.UNITS[kind], saved=r is not None))
    return AlertRulesOut(line_id=line_id, role=role, rules=out)


def _my_role(s, line_id: UUID) -> str:
    from store import line_hub as hub
    mine = next((x for x in hub.list_stewards(s, line_id) if x.user_id == s.user_id), None)
    return mine.role if mine else "reviewer"


@router.get("/lines/{line_id}/alert-rules", response_model=AlertRulesOut)
def get_alert_rules(line_id: UUID, principal=Depends(require("plant:read"))) -> AlertRulesOut:
    from store import alerts
    from store._sql import require_visible
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        return rules_out(line_id, _my_role(s, line_id), alerts.list_alert_rules(s, line_id))


@router.put("/lines/{line_id}/alert-rules", response_model=AlertRulesOut)
def put_alert_rules(line_id: UUID, body: AlertRulesIn, principal=Depends(require("plant:read"))) -> AlertRulesOut:
    from store import alerts
    from store._sql import require_visible
    items = [alerts.AlertRuleIn(kind=r.kind, threshold=r.threshold, enabled=r.enabled, channel=r.channel,
                                quiet_start=r.quiet_start, quiet_end=r.quiet_end, utc_offset_minutes=r.utc_offset_minutes,
                                escalate_after_minutes=r.escalate_after_minutes, daily_cap=r.daily_cap,
                                area_id=None if r.kind in LINE_WIDE_KINDS else r.area_id)
             for r in body.rules]
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        saved = alerts.save_alert_rules(s, line_id, items)
        return rules_out(line_id, _my_role(s, line_id), saved)


@router.get("/me/alerts", response_model=AlertEventPage)
def my_alerts(open_only: bool = False, cursor: Optional[str] = None, limit: int = Query(30, ge=1, le=100),
              principal=Depends(require("plant:read"))) -> AlertEventPage:
    from store import alerts
    with tenant_db(principal) as s:
        page = alerts.list_my_events(s, open_only=open_only, limit=limit, cursor=cursor)
        return AlertEventPage(items=[event_out(e) for e in page.items], next_cursor=page.next_cursor,
                              unread=alerts.unread_alert_count(s))


@router.get("/me/alerts/count", response_model=CountOut)
def my_alert_count(principal=Depends(require("plant:read"))) -> CountOut:
    from store import alerts
    with tenant_db(principal) as s:
        return CountOut(unread=alerts.unread_alert_count(s))


@router.get("/me/alerts/{alert_id}", response_model=AlertEventOut)
def my_alert(alert_id: UUID, principal=Depends(require("plant:read"))) -> AlertEventOut:
    from store import alerts
    with tenant_db(principal) as s:
        return event_out(alerts.get_my_event(s, alert_id))


@router.post("/me/alerts/{alert_id}/ack", response_model=AlertEventOut)
def ack_alert(alert_id: UUID, principal=Depends(require("plant:read"))) -> AlertEventOut:
    from store import alerts
    with tenant_db(principal) as s:
        return event_out(alerts.acknowledge_event(s, alert_id))


@router.post("/me/push-subscriptions", response_model=PushOut, status_code=201)
def add_push(body: PushIn, principal=Depends(require("plant:read"))) -> PushOut:
    from store import alerts
    with tenant_db(principal) as s:
        alerts.add_push_subscription(s, endpoint=body.endpoint, p256dh=body.p256dh, auth=body.auth,
                                     user_agent=body.user_agent)
    return PushOut()


@router.delete("/me/push-subscriptions", response_model=PushOut)
def remove_push(body: PushDeleteIn, principal=Depends(require("plant:read"))) -> PushOut:
    from store import alerts
    with tenant_db(principal) as s:
        if not alerts.remove_push_subscription(s, body.endpoint):
            raise HTTPException(status_code=404, detail="Subscription not found")
    return PushOut()
