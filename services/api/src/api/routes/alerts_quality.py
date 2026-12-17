"""Alerts people trust (brief 240): alert health, mutes with an audit, per-line settings, resolve.

GET    /alerts/health?line_id=&plant_id=&hours=   alerts per person per hour, ten noisiest rules, chattering, standing
GET    /alerts/mutes?line_id=                     rules that are muted right now, with who, why and until when
POST   /alerts/mutes                              mute one rule (or all) on a line for N hours, with a reason (audited)
POST   /alerts/mutes/{id}/end                     un-mute early (audited)
GET    /alerts/mutes/audit?line_id=               who muted what, why, and when (newest first)
GET    /alerts/line-settings/{line_id}            thresholds, quiet hours by shift, dedupe window, chatter limit
PUT    /alerts/line-settings/{line_id}            save them
POST   /me/alerts/{id}/resolve                    mine: the cause is dealt with (acknowledge is in alerts_rules)

What counts as chattering, standing or too many per hour is ``rules.alert_quality`` (fixed, cited). These are Racklore's
own notifications: nothing here reads or writes a PLC, MES or CMMS.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import alert_quality as aq

from ..db import tenant_db
from ..deps import require
from .alerts_rules import AlertEventOut, event_out

router = APIRouter(tags=["alerts-quality"])

Kind = Literal["line_down", "oee_below_target", "unapproved_plc_change", "review_waiting", "critical_spare_below_min"]
_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- shapes ----------------------------------------------------------------------------------------

class AlertPersonLoadOut(BaseModel):
    user_id: str
    name: str
    alerts: int
    per_hour: float
    over_target: bool


class AlertNoisyRuleOut(BaseModel):
    kind: Kind
    label: str
    line_id: UUID
    line_name: str
    count: int
    tune_link: str


class AlertChatteringOut(BaseModel):
    kind: Kind
    label: str
    line_id: UUID
    line_name: str
    fires_last_hour: int
    tune_link: str


class AlertStandingOut(BaseModel):
    id: UUID
    kind: Kind
    label: str
    line_id: UUID
    line_name: str
    recipient: str
    open_hours: float
    tune_link: str


class AlertMuteOut(BaseModel):
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    kind: Optional[Kind] = Field(description="None = every rule on the line")
    label: str
    reason: str
    muted_by: UUID
    muted_at: datetime
    muted_until: datetime
    text: str


class AlertHealthOut(BaseModel):
    window_hours: int
    target_per_hour: float
    people: list[AlertPersonLoadOut]
    noisiest: list[AlertNoisyRuleOut]
    chattering: list[AlertChatteringOut]
    standing: list[AlertStandingOut]
    muted: list[AlertMuteOut]
    source: str


class AlertMuteIn(BaseModel):
    line_id: UUID
    kind: Optional[Kind] = None
    reason: str = Field(min_length=3, max_length=200)
    hours: float = Field(gt=0, le=24 * aq.MAX_MUTE_DAYS)


class AlertMuteAuditOut(BaseModel):
    id: UUID
    line_id: UUID
    kind: Optional[str]
    action: Literal["mute", "unmute"]
    actor: UUID
    reason: str
    muted_until: Optional[datetime]
    at: datetime


class AlertQuietWindowBody(BaseModel):
    shift: str = Field(min_length=1, max_length=40)
    start: str = Field(pattern=_HHMM)
    end: str = Field(pattern=_HHMM)


class AlertLineSettingsBody(BaseModel):
    dedupe_window_minutes: int = Field(default=aq.DEFAULT_DEDUPE_MINUTES, ge=1, le=aq.MAX_DEDUPE_MINUTES)
    chatter_limit_per_hour: int = Field(default=aq.DEFAULT_CHATTER_PER_HOUR, ge=1, le=600)
    manager_escalate_minutes: int = Field(default=aq.DEFAULT_MANAGER_ESCALATE_MINUTES, ge=1, le=10080)
    utc_offset_minutes: int = Field(default=0, ge=-840, le=840)
    thresholds: dict[Kind, float] = Field(default_factory=dict)
    quiet_windows: list[AlertQuietWindowBody] = Field(default_factory=list, max_length=6)


class AlertLineSettingsOut(AlertLineSettingsBody):
    line_id: UUID
    saved: bool = Field(description="False = the plant defaults, nothing saved for this line yet")
    source: str = aq.SOURCE


# ---- mapping ---------------------------------------------------------------------------------------

def mute_out(m) -> AlertMuteOut:
    rule = aq.Mute(kind=m.kind, line_id=str(m.line_id), until=m.muted_until, reason=m.reason, by=str(m.muted_by))
    return AlertMuteOut(id=m.id, line_id=m.line_id, line_name=m.line_name, kind=m.kind,  # type: ignore[arg-type]
                   label=aq.LABELS.get(m.kind, "All rules") if m.kind else "All rules", reason=m.reason, muted_by=m.muted_by,
                   muted_at=m.muted_at, muted_until=m.muted_until, text=aq.mute_label(rule))


def build_health(rows, fires, mutes, names: dict[UUID, str], now: datetime, hours: int, chatter_limit: int) -> AlertHealthOut:
    """Pure: store rows in, ``rules.alert_quality.health`` decides, API shape out."""
    who = {str(r.recipient_id): (r.recipient_name or f"Person {str(r.recipient_id)[:8]}") for r in rows}
    h = aq.health(
        [aq.HealthEvent(id=str(r.id), recipient=str(r.recipient_id), kind=r.kind, line_id=str(r.line_id), count=r.count,
                        state=r.state, created_at=r.created_at, last_fired_at=r.last_fired_at) for r in rows],
        [aq.Fire(kind=f.kind, line_id=str(f.line_id), machine_id=None if f.machine_id is None else str(f.machine_id),
                 at=f.fired_at, key=f.fact_key) for f in fires],
        now, window_hours=hours, chatter_limit=chatter_limit)
    name = lambda line_id: names.get(UUID(line_id), "Line")                                     # noqa: E731
    return AlertHealthOut(
        window_hours=h.window_hours, target_per_hour=h.target_per_hour,
        people=[AlertPersonLoadOut(user_id=p.user, name=who.get(p.user, p.user[:8]), alerts=p.alerts, per_hour=round(p.per_hour, 2),
                          over_target=p.over_target) for p in h.people],
        noisiest=[AlertNoisyRuleOut(kind=n.kind, label=n.label, line_id=UUID(n.line_id), line_name=name(n.line_id),  # type: ignore[arg-type]
                               count=n.count, tune_link=n.tune_link) for n in h.noisiest],
        chattering=[AlertChatteringOut(kind=c.kind, label=c.label, line_id=UUID(c.line_id), line_name=name(c.line_id),  # type: ignore[arg-type]
                                  fires_last_hour=c.fires_last_hour, tune_link=c.tune_link) for c in h.chattering],
        standing=[AlertStandingOut(id=UUID(s.id), kind=s.kind, label=s.label, line_id=UUID(s.line_id), line_name=name(s.line_id),  # type: ignore[arg-type]
                              recipient=who.get(s.recipient, s.recipient[:8]), open_hours=round(s.open_hours, 1),
                              tune_link=s.tune_link) for s in h.standing],
        muted=[mute_out(m) for m in mutes], source=h.source)


# ---- routes ----------------------------------------------------------------------------------------

@router.get("/alerts/health", response_model=AlertHealthOut)
def alert_health(line_id: Optional[UUID] = None, plant_id: Optional[UUID] = None,
                 hours: int = Query(24, ge=1, le=aq.MAX_HEALTH_HOURS), principal=Depends(require("plant:read"))) -> AlertHealthOut:
    from store import alerts
    from store._sql import require_visible
    now = _now()
    with tenant_db(principal) as s:
        if line_id is not None:
            require_visible(s, "line", line_id)
        if plant_id is not None:
            require_visible(s, "plant", plant_id)
        rows = alerts.health_rows(s, now - timedelta(hours=hours), line_id=line_id, plant_id=plant_id)
        fires = alerts.health_fires(s, now - timedelta(hours=1), line_id=line_id, plant_id=plant_id)
        mutes = alerts.list_mutes(s, now, line_id=line_id)
        limit = alerts.get_line_setting(s, line_id).chatter_limit_per_hour if line_id else aq.DEFAULT_CHATTER_PER_HOUR
        ids = {r.line_id for r in rows} | {f.line_id for f in fires}
        names = alerts.line_names(s, ids)
    return build_health(rows, fires, mutes, names, now, hours, limit)


@router.get("/alerts/mutes", response_model=list[AlertMuteOut])
def list_mutes(line_id: Optional[UUID] = None, principal=Depends(require("plant:read"))) -> list[AlertMuteOut]:
    from store import alerts
    with tenant_db(principal) as s:
        return [mute_out(m) for m in alerts.list_mutes(s, _now(), line_id=line_id)]


@router.get("/alerts/mutes/audit", response_model=list[AlertMuteAuditOut])
def mute_audit(line_id: UUID, limit: int = Query(50, ge=1, le=200), principal=Depends(require("plant:read"))) -> list[AlertMuteAuditOut]:
    from store import alerts
    from store._sql import require_visible
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        return [AlertMuteAuditOut(id=a.id, line_id=a.line_id, kind=a.kind, action=a.action, actor=a.actor, reason=a.reason,  # type: ignore[arg-type]
                             muted_until=a.muted_until, at=a.at) for a in alerts.mute_audit(s, line_id, limit)]


@router.post("/alerts/mutes", response_model=AlertMuteOut, status_code=201)
def mute(body: AlertMuteIn, principal=Depends(require("plant:write"))) -> AlertMuteOut:
    from store import alerts
    from store._sql import require_visible
    now = _now()
    until = now + timedelta(hours=body.hours)
    errors = aq.validate_mute(reason=body.reason, until=until, now=now)
    if errors:
        raise HTTPException(status_code=422, detail=errors[0])
    with tenant_db(principal) as s:
        require_visible(s, "line", body.line_id)
        return mute_out(alerts.set_mute(s, body.line_id, body.kind, body.reason, until, now))


@router.post("/alerts/mutes/{mute_id}/end", response_model=AlertMuteOut)
def end_mute(mute_id: UUID, principal=Depends(require("plant:write"))) -> AlertMuteOut:
    from store import alerts
    with tenant_db(principal) as s:
        return mute_out(alerts.end_mute(s, mute_id, _now()))


def settings_out(row) -> AlertLineSettingsOut:
    return AlertLineSettingsOut(line_id=row.line_id, saved=row.saved, dedupe_window_minutes=row.dedupe_window_minutes,
                           chatter_limit_per_hour=row.chatter_limit_per_hour, manager_escalate_minutes=row.manager_escalate_minutes,
                           utc_offset_minutes=row.utc_offset_minutes, thresholds=row.thresholds,
                           quiet_windows=[AlertQuietWindowBody(**w) for w in row.quiet_windows])


@router.get("/alerts/line-settings/{line_id}", response_model=AlertLineSettingsOut)
def get_line_settings(line_id: UUID, principal=Depends(require("plant:read"))) -> AlertLineSettingsOut:
    from store import alerts
    from store._sql import require_visible
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        return settings_out(alerts.get_line_setting(s, line_id))


@router.put("/alerts/line-settings/{line_id}", response_model=AlertLineSettingsOut)
def put_line_settings(line_id: UUID, body: AlertLineSettingsBody, principal=Depends(require("plant:write"))) -> AlertLineSettingsOut:
    from store import alerts
    from store._sql import require_visible
    try:                                                    # the rule module is the one place that says what is valid
        aq.LineSettings(dedupe_window_minutes=body.dedupe_window_minutes, chatter_limit_per_hour=body.chatter_limit_per_hour,
                        manager_escalate_minutes=body.manager_escalate_minutes, utc_offset_minutes=body.utc_offset_minutes,
                        thresholds=body.thresholds,
                        quiet_windows=[aq.QuietWindow(w.shift, w.start, w.end) for w in body.quiet_windows])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        return settings_out(alerts.save_line_setting(
            s, line_id, dedupe_window_minutes=body.dedupe_window_minutes, chatter_limit_per_hour=body.chatter_limit_per_hour,
            manager_escalate_minutes=body.manager_escalate_minutes, utc_offset_minutes=body.utc_offset_minutes,
            thresholds=dict(body.thresholds), quiet_windows=[w.model_dump() for w in body.quiet_windows]))


@router.post("/me/alerts/{alert_id}/resolve", response_model=AlertEventOut)
def resolve_alert(alert_id: UUID, principal=Depends(require("plant:read"))) -> AlertEventOut:
    from store import alerts
    with tenant_db(principal) as s:
        return event_out(alerts.resolve_event(s, alert_id))
