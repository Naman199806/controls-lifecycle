"""my_lines_weekly_summary: the opt-in Monday message to a line owner (brief 233, through 204's delivery log).

Beat runs it hourly on Monday (UTC). For each person who opted in it builds the same cards as /my-lines, as that person
(RLS applies), and writes ``rules.my_lines.summary``. It goes to the in-app inbox, and by email when the tenant has the
email channel on; quiet hours hold the email. Each send is claimed once per person and week. Fixed rules, no model;
read-only toward the plant.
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

KIND = "my_lines_weekly_summary"
DELIVERY_KIND = "digest"                # brief 204's delivery kinds only; ``data.variant`` says which digest
VARIANT = "my_lines_week"

log = logging.getLogger("worker.my_lines")


def send_summaries(t: Tick, users: list[UUID], cards_for: Callable[[UUID, datetime], list[dict[str, Any]]]) -> int:
    from rules import my_lines as R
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
            note = R.summary(cards_for(user, t.now), app_url=t.app_url)
            if note is None:
                continue
            subject, body = note
            held = in_quiet(t.now, person.prefs.quiet_start, person.prefs.quiet_end, person.prefs.tz)
            for channel in ["in_app"] + (["email"] if "email" in t.configs() else []):
                status = "held" if held and channel == "email" else "pending"
                data = {"variant": VARIANT, "link": "/my-lines", "title": subject,
                        **({"held_reason": "quiet"} if status == "held" else {})}
                _record(t, DeliveryIn(kind=DELIVERY_KIND, channel=channel, subject=subject[:300], body=body, data=data,
                                      dedupe_key=f"{VARIANT}:{week}:{user}:{channel}", user_id=user,
                                      tenant_id=t.tenant_id, status=status), to=person.email)
                sent += 1
        except Exception as e:  # noqa: BLE001 - one person never blocks the others
            t.stats["summary_errors"] += 1
            log.warning("my_lines_summary_failed", extra={"fields": {"error_class": type(e).__name__}})
    return sent


def cards(session: Any, user: UUID, now: datetime) -> list[dict[str, Any]]:
    """The person's cards, in page order, read in their own session."""
    from rules import my_lines as R
    from store import my_lines as st

    org = st.load_org(session)
    owned = st.lines(session, st.owned_line_ids(org, str(user)))
    return R.rank(R.card(st.line_facts(session, org, x, now=now), now) for x in owned)


def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only."""
    import store
    import store.alerts as alerts
    from store import my_lines as st
    from worker.schedules.channels import real_sink
    from worker.schedules.jobs import StoreFacts, StoreRepo, app_url, now

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        try:
            with store.service_session(engine) as svc:
                users = st.summary_users(svc, tgt.tenant_id)
            if not users:
                continue

            def cards_for(user, when, tenant=tgt.tenant_id):
                with store.tenant_session(engine, tenant, user) as s:
                    return cards(s, user, when)

            ts = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(ts), sink_factory=sink_factory or real_sink, app_url=app_url())
            totals["summaries"] += send_summaries(t, users, cards_for)
            totals.update(t.stats)
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("my_lines_summary_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("my_lines_summary_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def my_lines_weekly_summary(**_ignored: Any) -> dict[str, int]:
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["DELIVERY_KIND", "KIND", "VARIANT", "cards", "my_lines_weekly_summary", "send_summaries", "tick_all"]
