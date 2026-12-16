"""onboarding_people: send queued invite emails and nudge people who have not done step 3 (brief 228, through 204).

Beat runs it every ten minutes. A nudge goes to someone who signed in two or more days ago and has not done their department's one
real action; a second one two days later; never a third (store.person_onboarding, and a database check). It goes to the
in-app inbox, and by email when the tenant has the email channel on; quiet hours hold the email. Invite emails are sent
directly, not through the delivery log, so the invite link is not stored there. Fixed rules, no model.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from typing import Any, Optional

from worker import logs
from worker.app import app
from worker.schedules.channels import OutMessage
from worker.schedules.run import Tick, _record
from worker.schedules.timing import in_quiet

KIND = "onboarding_people"
DELIVERY_KIND = "digest"                # brief 204's delivery kinds only; ``data.variant`` says which one
VARIANT = "onboarding_nudge"
LINK = "/welcome"

log = logging.getLogger("worker.onboarding")


def nudge_text(app_url: str, action_title: str, number: int) -> tuple[str, str]:
    again = " (last reminder)" if number >= 2 else ""
    return (f"Your first step is waiting: {action_title}"[:300],
            f"{action_title}. It takes a few minutes and uses your own plant's data.{again}\n\n{app_url}{LINK}")


def send_invites(t: Tick, session: Any) -> int:
    """``session()`` opens a tenant session as a tenant admin. The link is emptied from the outbox either way."""
    from store import person_onboarding as ob

    cfg = t.configs().get("email")
    sent = 0
    with session() as s:
        for m in ob.due_emails(s):
            ok = False
            if cfg is not None:
                try:
                    t.sink_factory("email", cfg).send(OutMessage(
                        channel="email", subject=m["subject"], text=m["body"].replace("{app_url}", t.app_url),
                        to=m["email"]))
                    ok = True
                except Exception as e:  # noqa: BLE001 - one address never blocks the others
                    log.warning("onboarding_invite_failed", extra={"fields": {"error_class": type(e).__name__}})
            ob.finish_email(s, m["id"], ok)
            t.stats["invites_sent" if ok else "invites_failed"] += 1
            sent += ok
    return sent


def send_nudges(t: Tick, session: Any) -> int:
    from store import person_onboarding as ob
    from store.notifications import DeliveryIn

    people = {str(r.user_id): r for r in t.repo.recipients()}
    sent = 0
    with session() as s:
        for p in ob.due_nudges(s, t.now):
            person = people.get(p["person_id"])
            action = ob.ACTIONS.get(p["department_key"])
            if person is None or action is None or not ob.mark_nudged(s, p["person_id"], t.now):
                continue
            number = p["nudges_sent"] + 1
            subject, body = nudge_text(t.app_url, action.title, number)
            held = in_quiet(t.now, person.prefs.quiet_start, person.prefs.quiet_end, person.prefs.tz)
            for channel in ["in_app"] + (["email"] if "email" in t.configs() else []):
                status = "held" if held and channel == "email" else "pending"
                data = {"variant": VARIANT, "link": LINK, "title": subject,
                        **({"held_reason": "quiet"} if status == "held" else {})}
                _record(t, DeliveryIn(kind=DELIVERY_KIND, channel=channel, subject=subject, body=body, data=data,
                                      dedupe_key=f"{VARIANT}:{p['person_id']}:{number}:{channel}",
                                      user_id=person.user_id, tenant_id=t.tenant_id, status=status), to=person.email)
            sent += 1
    return sent


def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only."""
    import store
    import store.alerts as alerts
    from worker.schedules.channels import real_sink
    from worker.schedules.jobs import StoreFacts, StoreRepo, app_url, now

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        try:
            session = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(session), sink_factory=sink_factory or real_sink, app_url=app_url())
            totals["invites"] += send_invites(t, session)
            totals["nudges"] += send_nudges(t, session)
            totals.update(t.stats)
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("onboarding_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("onboarding_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def onboarding_people(**_ignored: Any) -> dict[str, int]:
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["DELIVERY_KIND", "KIND", "VARIANT", "nudge_text", "onboarding_people", "send_invites", "send_nudges", "tick_all"]
