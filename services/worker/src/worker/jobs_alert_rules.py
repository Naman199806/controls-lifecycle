"""Line-owner alert evaluation (brief 129): read the plant's facts, let ``rules.alerting`` decide, store, push.

evaluate_alert_rules  For every tenant with line stewards (or one tenant): read stops, shift OEE, unapproved PLC changes,
                      reviews that wait and critical spares below minimum, then ask ``rules.alerting.plan`` who to tell.
                      The plan is stored once per event (a retried or overlapping run cannot double-send) and only new
                      alerts get a Web Push. No LLM, no network except the push service. Nothing is written to a plant
                      system: facts are read, alerts are ours.

Push goes through ``PushProvider``. The default does nothing but mark the alert ``none`` (it is still in the person's
inbox); a deployment with VAPID keys and ``pywebpush`` installed uses ``WebPushProvider``. Tests use ``FakePush``.
Run it every minute from beat: escalation is measured against when the first alert was stored.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Protocol, Sequence

from rules import alert_quality as aq
from rules import alerting
from rules.line_areas import split_line
from rules.review_routing import Steward

from worker import logs
from worker.alert_quality_apply import apply_quality, line_settings, threshold_for, to_mutes
from worker.app import app
from worker.jobs import _store_engine, run_job

log = logging.getLogger("worker.alert_rules")
MAX_PUSH_FAILURES_LOGGED = 20


class PushGone(Exception):
    """The push service says this subscription no longer exists (HTTP 404/410): forget it."""


class PushProvider(Protocol):
    def send(self, endpoint: str, p256dh: str, auth: str, payload: dict[str, Any]) -> None: ...


class NullPush:
    def send(self, endpoint: str, p256dh: str, auth: str, payload: dict[str, Any]) -> None:  # noqa: D102
        raise PushGone("no push provider configured")


@dataclass
class FakePush:
    """Collects what would have been pushed (tests)."""
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)

    def send(self, endpoint: str, p256dh: str, auth: str, payload: dict[str, Any]) -> None:
        if endpoint in self.gone:
            raise PushGone(endpoint)
        self.sent.append((endpoint, payload))


class WebPushProvider:
    """Web Push with VAPID via ``pywebpush`` (optional dependency; imported when used)."""

    def __init__(self, private_key: str, subject: str) -> None:
        self.private_key, self.subject = private_key, subject

    def send(self, endpoint: str, p256dh: str, auth: str, payload: dict[str, Any]) -> None:
        from pywebpush import WebPushException, webpush

        try:
            webpush(subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                    data=json.dumps(payload), vapid_private_key=self.private_key,
                    vapid_claims={"sub": self.subject}, timeout=10)
        except WebPushException as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in (404, 410):
                raise PushGone(endpoint) from exc
            raise


def push_provider() -> PushProvider:
    key, subject = os.environ.get("VAPID_PRIVATE_KEY"), os.environ.get("VAPID_SUBJECT")
    if key and subject:
        try:
            import pywebpush  # noqa: F401
        except ImportError:
            log.warning("VAPID keys set but pywebpush is not installed; alerts stay in the inbox")
        else:
            return WebPushProvider(key, subject)
    return NullPush()


def _areas_of(inputs, line_id) -> dict[str, frozenset[str]]:
    """area id -> its machines, for a line whose areas are offered (brief 346)."""
    got = inputs.areas.get(line_id)
    split = split_line(*got) if got else None
    return {a.id: frozenset(a.machine_ids) for a in split.areas} if split else {}


def build_people(inputs, line_id, line_thresholds: Optional[dict] = None) -> list[alerting.Person]:
    """The line's stewards with their saved rules over the role defaults (a kind with no row uses the default).
    ``line_thresholds`` (brief 240) replaces the owner's default threshold for the line (a backup's only if higher); a person's own saved rule wins."""
    saved: dict[tuple[Any, str], Any] = {(r.user_id, r.kind): r for r in inputs.rules if r.line_id == line_id}
    areas = _areas_of(inputs, line_id)
    out: list[alerting.Person] = []
    for st in (x for x in inputs.stewards if x.line_id == line_id):
        specs = []
        for kind in alerting.KINDS:
            r = saved.get((st.user_id, kind))
            base = alerting.default_rule(kind, st.role)
            if r is None and line_thresholds and kind in line_thresholds and base.threshold is not None:
                line_thr = line_thresholds[kind]
                # the owner hears at the line's number; a backup or reviewer never hears before their own (higher) default
                if st.role == "owner" or (kind != "oee_below_target" and line_thr > base.threshold):
                    base = alerting.RuleSpec(**{**base.model_dump(), "threshold": line_thr})
            specs.append(base if r is None else alerting.RuleSpec(
                kind=kind, threshold=r.threshold, enabled=r.enabled, channel=r.channel, quiet_start=r.quiet_start,
                quiet_end=r.quiet_end, utc_offset_minutes=r.utc_offset_minutes,
                escalate_after_minutes=r.escalate_after_minutes, daily_cap=r.daily_cap,
                # an area that is no longer approved means the whole line again: nobody silently loses an alert
                only_machines=areas.get(r.area_id) if r.area_id else None))
        out.append(alerting.Person(steward=Steward(user_id=str(st.user_id), role=st.role, display_name=st.display_name,
                                                   away_from=st.away_from, away_until=st.away_until), rules=specs))
    return out


def plan_tenant(inputs, now: datetime, settings: Optional[dict] = None, absorbed: Optional[dict] = None) -> alerting.Plan:
    """Pure: one ``alerting.plan`` per line, merged. ``settings`` maps line id (str) to ``alert_quality.LineSettings``.
    ``absorbed`` maps a fact key to the people whose open alert already counted it: for them it is a known event, so it
    neither comes round as a new alert after the dedupe window nor makes a phantom alert that swallows a real one."""
    sends: list[alerting.Send] = []
    held: list[alerting.Suppressed] = []
    for line_id in sorted({s.line_id for s in inputs.stewards}, key=str):
        st = (settings or {}).get(str(line_id)) or aq.LineSettings()
        people = build_people(inputs, line_id, dict(st.thresholds))
        facts = [alerting.Fact(kind=f.kind, line_id=str(f.line_id), key=f.key, value=f.value, limit=f.limit,
                               occurred_at=f.occurred_at, title=f.title, detail=f.detail, deep_link=f.deep_link,
                               machine_id=str(f.machine_id) if f.machine_id else None)
                 for f in inputs.facts if f.line_id == line_id]
        existing = [alerting.Existing(recipient=str(e.recipient_id), event_key=e.event_key, kind=e.kind,
                                      line_id=str(e.line_id), created_at=e.created_at, acknowledged=e.acknowledged,
                                      is_escalation=e.is_escalation, escalated=e.escalated, title=e.title,
                                      deep_link=e.deep_link)
                    for e in inputs.existing if e.line_id == line_id]
        for f in (x for x in inputs.facts if x.line_id == line_id):
            for who in sorted((absorbed or {}).get(f.key, ())):
                existing.append(alerting.Existing(recipient=who, event_key=f.key, kind=f.kind, line_id=str(line_id),
                                                  created_at=f.occurred_at, acknowledged=True))
        p = alerting.plan(facts, people, existing, now, now.date(), window_minutes=st.dedupe_window_minutes)
        sends += p.sends
        held += p.suppressed
    return alerting.Plan(sends=sends, suppressed=held)


def payload_for(e, deep_link: str) -> dict[str, Any]:
    return {"title": e.title, "body": e.detail, "url": deep_link or e.deep_link, "tag": e.event_key,
            "alert_id": str(e.id), "kind": e.kind, "escalated": e.escalated_from is not None}


def _push_events(engine, tenant_id, stored, push: PushProvider) -> tuple[int, int]:
    """Web Push for alerts that were new this run. Returns (pushed, failed)."""
    import store
    from store import alerts as repo

    pushed = failed = 0
    for e in stored:
        if e.channel != "push":
            continue
        with store.service_session(engine) as sv:
            targets = repo.push_targets(sv, tenant_id, e.recipient_id)
        ok = False
        for t in targets:
            try:
                push.send(t.endpoint, t.p256dh, t.auth, payload_for(e, e.deep_link))
                ok = True
            except PushGone:
                with store.service_session(engine) as sv:
                    repo.drop_push_endpoint(sv, t.endpoint)
            except Exception as exc:  # noqa: BLE001 - one bad endpoint never blocks the rest
                failed += 1
                logs.log_event("alert_push_failed", logging.WARNING, error_class=type(exc).__name__)
        with store.service_session(engine) as sv:
            repo.mark_push(sv, e.id, "sent" if ok else ("failed" if targets else "none"))
        pushed += 1 if ok else 0
    return pushed, failed


def escalate_to_managers(engine, tenant_id, now: datetime, settings: dict, mutes: list) -> tuple[list, int]:
    """ALERT-ESCALATE-2: an open alert past the line's time goes once to its owner's manager (brief 223's org chart).
    No manager on the chart: nothing is sent and nothing is claimed (it escalates when one is set). Returns (events, no_manager)."""
    import store
    from store import alerts as repo

    with store.service_session(engine) as sv:
        open_events = repo.open_events_for_escalation(sv, tenant_id, now - timedelta(minutes=1))
    sent, no_manager = [], 0
    for ev in open_events:
        st = settings.get(str(ev.line_id)) or aq.LineSettings()
        due = aq.should_escalate(aq.EscalationInput(
            state=ev.state, created_at=ev.created_at, escalated_at=ev.escalated_to_manager_at,
            after_minutes=st.manager_escalate_minutes,
            muted=aq.active_mute(mutes, ev.kind, str(ev.line_id), now) is not None), now)
        if not due:
            continue
        with store.service_session(engine) as sv:
            manager = repo.manager_of(sv, tenant_id, ev.recipient_id)
            if manager is None:
                no_manager += 1
                continue
            made = repo.escalate_to_manager(sv, ev, manager, now)
        if made is not None:
            sent.append(made)
    return sent, no_manager


def evaluate_tenant(engine, tenant_id, *, now: Optional[datetime] = None,
                    push: Optional[PushProvider] = None) -> dict[str, int]:
    """Evaluate one tenant. Safe to run twice at once or to retry."""
    import store
    from store import alerts as repo

    now = now or datetime.now(timezone.utc)
    push = push if push is not None else push_provider()
    with store.service_session(engine) as sv:
        inputs = repo.evaluation_inputs(sv, tenant_id, now)
        rows_ = repo.line_settings_for_tenant(sv, tenant_id)
        mute_rows = repo.list_mutes(sv, now, tenant_id=tenant_id)
        absorbed = repo.absorbed_fires(sv, tenant_id, [f.key for f in inputs.facts])
    settings = {str(k): line_settings(v) for k, v in rows_.items()}
    mutes = to_mutes(mute_rows)
    plan = plan_tenant(inputs, now, settings, absorbed)
    applied = apply_quality(plan, inputs, settings, mutes, now, absorbed)
    facts = {f.key: f for f in inputs.facts}

    def trip(x) -> tuple[Optional[float], Optional[float], Optional[Any]]:
        f = facts.get(x.event_key)
        if f is None or x.escalated_from is not None:
            return None, None, None
        return f.value, threshold_for(inputs, settings, x.recipient, x.line_id, x.kind, f), f.machine_id

    sends = []
    for x in applied.sends:
        tv, th, mid = trip(x)
        sends.append(repo.SendIn(recipient_id=_uuid(x.recipient), line_id=_uuid(x.line_id), kind=x.kind, event_key=x.event_key,
                                 title=x.title, detail=x.detail, deep_link=x.deep_link, channel=x.channel, rule=x.rule,
                                 source=x.source, reason_note=x.reason_note, escalated_from=x.escalated_from,
                                 machine_id=mid, trip_value=tv, threshold_value=th))
    with store.service_session(engine) as sv:
        stored = repo.record_sends(sv, tenant_id, sends, now)
        repo.record_fires(sv, tenant_id, [repo.FireIn(
            line_id=f.line_id, kind=f.kind, fact_key=f.fact_key, fired_at=f.fired_at, machine_id=f.machine_id, muted=f.muted,
            bump_recipients=tuple(f.bump_recipients)) for f in applied.fires], now)
        for line_id, kind in sorted({(f.line_id, f.kind) for f in applied.fires if not f.muted}, key=str):
            limit = (settings.get(str(line_id)) or aq.LineSettings()).chatter_limit_per_hour
            times = repo.fire_times(sv, tenant_id, line_id, kind, now - timedelta(hours=1))
            repo.set_chattering(sv, tenant_id, line_id, kind, aq.is_chattering(times, now, limit))
    escalated, no_manager = escalate_to_managers(engine, tenant_id, now, settings, mutes)
    pushed, failed = _push_events(engine, tenant_id, [*stored, *escalated], push)
    held: dict[str, int] = {}
    for h in plan.suppressed:
        held[h.reason] = held.get(h.reason, 0) + 1
    if applied.muted:
        held["muted"] = applied.muted
    if applied.quiet_held:
        held["quiet_shift"] = applied.quiet_held
    return {"alerts": len(stored), "pushed": pushed, "push_failed": failed, "held": sum(held.values()),
            "escalated_to_manager": len(escalated), "no_manager": no_manager,
            **{f"held_{k}": v for k, v in sorted(held.items())}}


def _uuid(v):
    from uuid import UUID
    return UUID(str(v))


def evaluate_all(engine, *, now: Optional[datetime] = None, push: Optional[PushProvider] = None,
                 tenants: Optional[Sequence] = None) -> dict[str, int]:
    """Every tenant with stewards; one failing is logged and skipped."""
    import store
    from store import alerts as repo

    if tenants is None:
        with store.service_session(engine) as sv:
            tenants = repo.alert_tenants(sv)
    total: dict[str, int] = {"tenants": 0, "failed": 0, "alerts": 0, "pushed": 0}
    for t in tenants:
        try:
            r = evaluate_tenant(engine, t, now=now, push=push)
            total["tenants"] += 1
            total["alerts"] += r["alerts"]
            total["pushed"] += r["pushed"]
        except Exception as exc:  # noqa: BLE001
            total["failed"] += 1
            logs.log_event("alert_rules_failed", logging.ERROR, error_class=type(exc).__name__, tenant_id=str(t))
    return total


@app.task(bind=True, name="worker.evaluate_alert_rules", acks_late=True)
def evaluate_alert_rules(self, request_id: str, tenant_id: Optional[str] = None, job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        eng = _store_engine()
        return evaluate_tenant(eng, tenant_id) if tenant_id else evaluate_all(eng)
    return run_job(self, "evaluate_alert_rules", job_id, request_id, tenant_id or "all", work)
