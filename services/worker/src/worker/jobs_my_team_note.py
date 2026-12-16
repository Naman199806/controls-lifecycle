"""my_team_weekly_note: the opt-in weekly note to a manager about their subtree (brief 226, through 204's delivery log).

Beat runs it hourly on Monday (UTC). For each person who opted in it writes what ``rules.my_team.weekly_note`` says:
what moved, goals at risk, projects that went off track and missing check-ins, in name order. It goes to the in-app
inbox, and by email when the tenant has the email channel on; quiet hours hold the email. Each send is claimed once per
person and week. Until the org chart (brief 223) is installed it does nothing. Fixed rules, no model; read-only toward
the plant.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Callable, Optional
from uuid import UUID

from worker import logs
from worker.app import app
from worker.schedules.run import Tick, _record
from worker.schedules.timing import in_quiet

KIND = "my_team_weekly_note"
DELIVERY_KIND = "digest"                # brief 204's delivery kinds only; ``data.variant`` says which digest
VARIANT = "my_team_week"

log = logging.getLogger("worker.my_team_note")


def send_notes(t: Tick, users: list[UUID], reader_for: Callable[[UUID], Any]) -> int:
    """``reader_for(user)`` is a context manager giving that person's reader, so RLS applies as them."""
    from rules import my_team as R
    from store.notifications import DeliveryIn

    today = t.now.date()
    week = (today - timedelta(days=today.weekday())).isoformat()
    people = {r.user_id: r for r in t.repo.recipients()}
    sent = 0
    for user in users:
        person = people.get(user)
        if person is None:
            continue
        try:
            with reader_for(user) as reader:
                note = R.weekly_note(reader, str(user), today=today, app_url=t.app_url)
            if note is None:
                continue
            subject, body = note
            held = in_quiet(t.now, person.prefs.quiet_start, person.prefs.quiet_end, person.prefs.tz)
            channels = ["in_app"] + (["email"] if "email" in t.configs() else [])
            for channel in channels:
                status = "held" if held and channel == "email" else "pending"
                data = {"variant": VARIANT, "link": "/team", "title": subject,
                        **({"held_reason": "quiet"} if status == "held" else {})}
                _record(t, DeliveryIn(kind=DELIVERY_KIND, channel=channel, subject=subject[:300], body=body, data=data,
                                      dedupe_key=f"{VARIANT}:{week}:{user}:{channel}", user_id=user,
                                      tenant_id=t.tenant_id, status=status), to=person.email)
                sent += 1
        except Exception as e:  # noqa: BLE001 - one person never blocks the others
            t.stats["note_errors"] += 1
            log.warning("my_team_note_failed", extra={"fields": {"error_class": type(e).__name__}})
    return sent


def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only."""
    from contextlib import contextmanager

    import store
    import store.alerts as alerts
    from rules import my_team as R
    from store import manager_views as mv
    from worker.schedules.channels import real_sink
    from worker.schedules.jobs import StoreFacts, StoreRepo, app_url, now

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        try:
            with store.service_session(engine) as svc:
                users = mv.weekly_note_users(svc, tgt.tenant_id)
            if not users:
                continue

            @contextmanager
            def reader_for(user, tenant=tgt.tenant_id):
                with store.tenant_session(engine, tenant, user) as s:
                    yield mv.Readers(s, kpi_def=R.library_def, result_facts=R.result_facts)

            ts = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(ts), sink_factory=sink_factory or real_sink, app_url=app_url())
            totals["notes"] += send_notes(t, users, reader_for)
            totals.update(t.stats)
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("my_team_note_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("my_team_note_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def my_team_weekly_note(**_ignored: Any) -> dict[str, int]:
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["DELIVERY_KIND", "KIND", "VARIANT", "my_team_weekly_note", "send_notes", "tick_all"]
