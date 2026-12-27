"""send_cockpit_digest: the line owner's cockpit as a morning card at the start of the line's day (brief 137,
follow-up of brief 123).

When the first shift of a line's production day starts (the line's shift calendar, brief 93), every OWNER of that line
gets the cockpit as a short card: subject + plain text from ``rules.today.digest`` (OEE against target, the biggest
losses in minutes and dollars, the ranked "do today" list with each item's reason), one screen, no attachments, and a
link back to the cockpit. It reuses the brief 109 schedules: the owner's "daily line digest" preference turns it on
or off and picks the channels (in-app, email, Teams, Slack), quiet hours hold the email (the 109 tick sends it once
they end), and every send is claimed in the delivery log first, so overlapping ticks send once a day.

Numbers come from fixed rules (``rules.kpi``, ``rules.today``) over the store; no model is called. Read-only toward
the plant: nothing is written to a PLC, MES or CMMS.

Runs as ``worker.send_cockpit_digest`` every few minutes (celery beat, like ``worker.notifications_tick``; see the PR
integration notes for the beat entry and the ``KINDS`` entry).
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Protocol, Sequence
from urllib.parse import quote
from uuid import UUID

from worker import logs
from worker.app import app
from worker.schedules import content as C
from worker.schedules.run import PERSONAL, TEAM, Tick, _record
from worker.schedules.timing import CATCH_UP, in_quiet

KIND = "send_cockpit_digest"
VARIANT = "cockpit_digest"
# The delivery log accepts brief 109's kinds only (0042 check constraint). The card IS the owner's daily line digest
# in cockpit form, so it is logged as ``line_daily`` with ``data.variant = "cockpit_digest"`` (integration notes).
DELIVERY_KIND = "line_daily"
PREF_KIND = "line_daily"
WEEK = timedelta(days=7)
UTC = timezone.utc

log = logging.getLogger("worker.cockpit_digest")


@dataclass(frozen=True)
class CockpitCard:
    line_id: UUID
    line_name: str
    subject: str
    text: str
    link: str


class CockpitSource(Protocol):
    def calendars(self) -> list[Any]: ...
    def card(self, line_id: UUID, now: datetime, app_url: str) -> Optional[CockpitCard]: ...


# ---- timing (pure) ------------------------------------------------------------------------------------------

def shift_start_due(cal: Any, now: datetime, catch_up: timedelta = CATCH_UP) -> Optional[tuple[datetime, str, str]]:
    """(start, production day, shift name) when the FIRST shift of a production day (by local clock time) started
    within ``catch_up`` before ``now``; else None. A bad stored calendar is None, never an error."""
    from rules import shift as rs

    try:
        rcal = C.rules_calendar(cal)
        rs.validate_calendar(rcal)
        windows = rs.shift_windows(rcal, now - timedelta(days=2), now + timedelta(seconds=1))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    first_of_day: dict[Any, Any] = {}
    order = {s.name: (s.start.hour, s.start.minute) for s in rcal.shifts}
    for w in windows:
        cur = first_of_day.get(w.day)
        if cur is None or order[w.name] < order[cur.name]:
            first_of_day[w.day] = w
    for w in sorted(first_of_day.values(), key=lambda x: x.start, reverse=True):
        if w.start <= now < w.start + catch_up:
            return w.start, w.day.isoformat(), w.name
    return None


# ---- delivery -----------------------------------------------------------------------------------------------

def _delivery(t: Tick, card: CockpitCard, *, period: str, shift: str, channel: str, user_id: Optional[UUID],
              status: str, held_reason: Optional[str]):
    from store.notifications import DeliveryIn

    who = f"team:{channel}" if user_id is None else f"{user_id}:{channel}"
    data = {"variant": VARIANT, "line_id": str(card.line_id), "line": card.line_name, "period": period,
            "shift": shift, "link": card.link, "title": card.subject}
    if held_reason:
        data["held_reason"] = held_reason
    return DeliveryIn(kind=DELIVERY_KIND, channel=channel, dedupe_key=f"{VARIANT}:{card.line_id}:{period}:{who}"[:300],
                      subject=card.subject[:300], body=card.text, data=data, user_id=user_id, tenant_id=t.tenant_id,
                      status=status)


def _send_card(t: Tick, card: CockpitCard, recipient: Any, channels: Sequence[str], *, period: str, shift: str) -> None:
    prefs = recipient.prefs
    quiet = in_quiet(t.now, prefs.quiet_start, prefs.quiet_end, prefs.tz)
    for ch in channels:
        if ch in TEAM:
            _record(t, _delivery(t, card, period=period, shift=shift, channel=ch, user_id=None, status="pending",
                                 held_reason=None), to=None)
        elif ch in PERSONAL:
            hold = quiet and ch == "email"
            _record(t, _delivery(t, card, period=period, shift=shift, channel=ch, user_id=recipient.user_id,
                                 status="held" if hold else "pending", held_reason="quiet" if hold else None),
                    to=recipient.email)


def run_digests(t: Tick, source: CockpitSource) -> dict[str, int]:
    """Every cockpit card due for one tenant at ``t.now``. One failing line is counted and skipped."""
    stats: Counter = Counter()
    due = {}
    for cal in source.calendars():
        hit = shift_start_due(cal, t.now)
        if hit:
            due[cal.line_id] = hit
    if not due:
        return {}
    cards: dict[UUID, Optional[CockpitCard]] = {}
    for r in t.repo.recipients():
        pref = r.prefs.get(PREF_KIND)
        if not pref.enabled:
            continue
        for line_id in r.owned_lines:
            if line_id not in due:
                continue
            if line_id not in cards:
                try:
                    cards[line_id] = source.card(line_id, t.now, t.app_url.rstrip("/"))
                except Exception as e:  # noqa: BLE001 - one line never blocks the others
                    cards[line_id] = None
                    stats["cockpit_digest_errors"] += 1
                    log.warning("cockpit_digest_line_failed", extra={"fields": {"error_class": type(e).__name__}})
                    continue
                if cards[line_id] is not None:
                    stats["cockpit_digests"] += 1
            card = cards[line_id]
            if card is None:
                continue
            _, period, shift = due[line_id]
            _send_card(t, card, r, pref.channels, period=period, shift=shift)
    for k, v in t.stats.items():
        stats[k] += v
    return dict(stats)


# ---- the store-backed cockpit (same rules as GET /lines/{id}/cockpit/digest) ---------------------------------

def _enc(v: Any) -> str:
    return quote(str(v), safe="")


def _losses(s: Any, line_id: UUID, now: datetime, rate: float) -> tuple[Optional[float], list[dict[str, Any]]]:
    from rules import today as td
    from rules import downtime as dt
    from rules.kpi import oee, pareto
    from store import downtime as dt_read
    from store import kpis

    from worker.schedules.jobs import downtime_stops, to_periods, to_stops

    start = now - WEEK
    periods = to_periods(kpis.runs_for_line(s, line_id, start, now))
    stops = to_stops(kpis.events_for_line(s, line_id, start, now))
    week = [p for p in periods if start <= p.start < now]
    wk_stops = downtime_stops(dt.choose(dt_read.line_records(s, line_id, start, now, now=now), start, now))
    day_start = datetime.combine(now.date(), datetime.min.time(), tzinfo=UTC)
    headline = oee(week, stops, key="week").oee
    if headline is None:
        headline = oee([p for p in periods if day_start <= p.start < now], stops, key="today").oee
    rows = [{"key": p.key, "label": p.reason_text or p.reason_code or p.label, "minutes": float(p.minutes),
             "machine_id": p.machine_id, "machine_name": None}
            for p in (pareto(wk_stops, "machine_reason", start=start, end=now) if wk_stops else [])]
    return headline, td.top_losses(rows, cost_per_hour=rate)


def _candidates(s: Any, line_id: UUID, now: datetime) -> list[Any]:
    """The cockpit's "do today" inputs (brief 123). Discontinued parts with no spare need the line health report
    (API side) and are shown on the cockpit itself, not in the card."""
    from rules import today as td
    from store import cockpit as ck

    as_of = now.date()
    base = f"/lines/{_enc(line_id)}"
    out: list[Any] = []
    for i in ck.open_incidents(s, line_id):
        out.append(td.Candidate(kind="incident", ref=str(i.id), title=i.title, href=f"/incidents/{_enc(i.id)}",
                                machine=i.machine, severity=i.severity,
                                since_days=max((now - i.started_at).days, 0), evidence=(f"incident:{i.id}",)))
    for r in ck.reviews_waiting(s, line_id):
        out.append(td.Candidate(kind="review_waiting", ref=str(r.id), title=r.title,
                                href=f"{base}/hub/changes/{_enc(r.id)}", safety=r.safety,
                                waiting_days=max((now - r.created_at).days, 0), evidence=(f"change_request:{r.id}",)))
    for p in ck.pm_due(s, line_id, as_of):
        out.append(td.Candidate(kind="pm_due", ref=str(p.id), title=p.title, href=f"/machines/{_enc(p.machine_id)}/pm",
                                machine=p.machine, due_on=p.due_on, evidence=(f"pm_task:{p.id}",)))
    for m in ck.meeting_actions(s, line_id):
        out.append(td.Candidate(kind="meeting_action", ref=str(m.id), title=m.title, href=f"{base}/meeting",
                                due_on=m.due_on, owner=m.owner_name, evidence=(f"meeting_action:{m.id}",)))
    for m in ck.milestones_due(s, line_id, as_of) or []:
        out.append(td.Candidate(kind="milestone_due", ref=str(m.id), title=f"{m.project}: {m.title}",
                                href=f"{base}/projects", due_on=m.due_on, evidence=(f"milestone:{m.id}",)))
    return out


def build_card(s: Any, line_id: UUID, now: datetime, app_url: str) -> CockpitCard:
    """The morning card for one line, in a tenant session (RLS)."""
    import store
    from rules import line_health as lh
    from rules import today as td
    from store import pilot as pilot_store

    line = store.lines.get(s, line_id)
    p = pilot_store.pilot_for_line(s, line_id)
    rate = float(p.cost_per_hour) if p and p.cost_per_hour is not None else lh.DEFAULT_COST_PER_HOUR
    headline, losses = _losses(s, line_id, now, rate)
    ranked = td.rank_today(_candidates(s, line_id, now), as_of=now.date())
    link = f"{app_url.rstrip('/')}/lines/{_enc(line_id)}"
    d = td.digest(line=line.name, as_of=now.date(), oee=headline, target=None, items=ranked,
                  losses=[{"label": x["label"], "minutes": x["minutes"], "dollars": x["dollars"]} for x in losses],
                  link=link)
    return CockpitCard(line_id=line_id, line_name=line.name, subject=d.subject, text=d.text, link=link)


class StoreCockpitSource:
    """``CockpitSource`` over the store, each call in its own tenant session (RLS as a tenant owner)."""

    def __init__(self, tenant_session: Callable[[], Any]):
        self._ts = tenant_session

    def calendars(self):
        import store.notifications as n

        with self._ts() as s:
            return n.calendars(s)

    def card(self, line_id, now, app_url):
        with self._ts() as s:
            return build_card(s, line_id, now, app_url)


# ---- job ----------------------------------------------------------------------------------------------------

def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only (no customer data)."""
    import store
    import store.alerts as alerts
    from worker.schedules.channels import real_sink
    from worker.schedules.jobs import StoreRepo, StoreFacts, app_url, now

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        try:
            ts = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(ts), sink_factory=sink_factory or real_sink, app_url=app_url())
            for k, v in run_digests(t, StoreCockpitSource(ts)).items():
                totals[k] += v
            totals["tenants"] += 1
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("cockpit_digest_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("cockpit_digest_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def send_cockpit_digest(**_ignored: Any) -> dict[str, int]:
    """Beat entry (every 5 minutes). Extra kwargs (request_id, tenant_id, job_id from ``jobqueue.submit``) are
    accepted so the job can also be run by hand through the queue."""
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["DELIVERY_KIND", "KIND", "VARIANT", "CockpitCard", "CockpitSource", "StoreCockpitSource", "build_card",
           "run_digests", "send_cockpit_digest", "shift_start_due", "tick_all"]
