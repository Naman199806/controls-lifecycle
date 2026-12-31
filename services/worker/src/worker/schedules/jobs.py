"""Celery tasks and the store-backed adapters for the notification schedules.

``worker.notifications_tick`` runs every 5 minutes (celery beat; see the PR's integration notes for the beat
entry): for every tenant it runs ``run.run_tick`` as one of the tenant's owners (RLS) with the delivery log
written through the service role, then the OEM monthly stats. One tenant failing never stops the others.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator, Optional, Sequence
from uuid import UUID

from ai.core import switch as ai_switch

from worker import logs
from worker.app import app
from worker.schedules.channels import real_sink
from worker.schedules.run import Tick, run_oem_tick, run_tick

UTC = timezone.utc
_clock: Optional[Callable[[], datetime]] = None


def now() -> datetime:
    return (_clock or (lambda: datetime.now(UTC)))()


def set_clock(clock: Optional[Callable[[], datetime]]) -> None:
    """Freeze time (tests/dev). ``set_clock(None)`` restores the wall clock."""
    global _clock
    _clock = clock


def app_url() -> str:
    return os.environ.get("APP_URL", "http://localhost:3000")


def signing_key() -> str:
    """Signs the unsubscribe links in emails (shared with the API through the environment, never stored)."""
    return os.environ.get("NOTIFY_SIGNING_KEY", "")


def platform_email_config() -> Optional[dict[str, Any]]:
    """SMTP for OEM portal users (no tenant settings apply to them): NOTIFY_SMTP_HOST/PORT/SENDER/USERNAME, the
    password from NOTIFY_SMTP_PASSWORD (read by name, never stored)."""
    host, sender = os.environ.get("NOTIFY_SMTP_HOST"), os.environ.get("NOTIFY_SMTP_SENDER")
    if not host or not sender:
        return None
    return {"host": host, "port": int(os.environ.get("NOTIFY_SMTP_PORT", "587")), "sender": sender,
            "username": os.environ.get("NOTIFY_SMTP_USERNAME") or None, "password_env": "NOTIFY_SMTP_PASSWORD",
            "starttls": os.environ.get("NOTIFY_SMTP_STARTTLS", "1") != "0"}


def _llm() -> Optional[Any]:
    """The configured provider, or None: the reports never depend on the model."""
    from worker import deps

    try:
        return deps.llm()
    except Exception:  # noqa: BLE001 - not configured or unavailable
        return None


# ---- adapters -----------------------------------------------------------------------------------------------

class StoreRepo:
    """``run.Repo`` over ``store.notifications`` (or a stand-in with the same functions) with service sessions."""

    def __init__(self, service_session: Callable[[], Any], tenant_id: UUID | str, module: Any = None):
        import store.notifications as real

        self._svc = service_session
        self.tenant_id = UUID(str(tenant_id))
        self.n = module or real

    def recipients(self):
        with self._svc() as s:
            return self.n.recipients(s, self.tenant_id)

    def channel_configs(self):
        with self._svc() as s:
            return self.n.channel_configs(s, self.tenant_id)

    def claim(self, d):
        with self._svc() as s:
            return self.n.claim(s, d)

    def finish(self, delivery_id, status, *, attempts, error=None, next_attempt_at=None):
        with self._svc() as s:
            self.n.finish(s, delivery_id, status, attempts=attempts, error=error, next_attempt_at=next_attempt_at)

    def with_status(self, status, *, kind=None, user_id=None):
        with self._svc() as s:
            return self.n.deliveries_with_status(s, self.tenant_id, status, kind=kind, user_id=user_id)

    def alerts_since(self, user_id, since):
        with self._svc() as s:
            return self.n.alerts_since(s, self.tenant_id, user_id, since)


class StoreEventRepo:
    """Brief 204: events, modes, the retry queue and digest facts, over ``store.notification_events`` with service
    sessions (the worker reads every tenant's rows; each call is scoped to one tenant)."""

    def __init__(self, service_session: Callable[[], Any], tenant_id: UUID | str, *, line_book: Any = None):
        import store.notification_events as ne
        import store.notifications as n

        self._svc = service_session
        self.tenant_id = UUID(str(tenant_id))
        self.ne, self.n = ne, n
        self._line_book = line_book          # optional: a callable (service session, tenant, user) -> [str]

    def open_events(self):
        with self._svc() as s:
            return self.ne.open_events(s, self.tenant_id)

    def mark_processed(self, event_id):
        with self._svc() as s:
            self.ne.mark_processed(s, event_id)

    def modes(self):
        with self._svc() as s:
            return self.ne.service_modes(s, self.tenant_id)

    def settings(self):
        with self._svc() as s:
            return self.ne.service_settings(s, self.tenant_id)

    def due(self, now):
        with self._svc() as s:
            return self.n.due_deliveries(s, self.tenant_id, now)

    def sent_count_since(self, channel, since):
        with self._svc() as s:
            return self.n.sent_count_since(s, self.tenant_id, channel, since)

    def saved_channel_config(self, channel):
        with self._svc() as s:
            return self.n.saved_channel_config(s, self.tenant_id, channel)

    def record_test(self, channel, ok, error=None):
        with self._svc() as s:
            self.n.record_test(s, self.tenant_id, channel, ok, error)

    def open_tickets(self):
        with self._svc() as s:
            return self.ne.open_tickets(s, self.tenant_id)

    def teams_with_shifts(self):
        with self._svc() as s:
            return self.ne.teams_with_shifts(s, self.tenant_id)

    def open_signoffs_by_team(self):
        with self._svc() as s:
            return self.ne.open_signoffs_by_team(s, self.tenant_id)

    def member_teams(self):
        with self._svc() as s:
            return self.ne.member_teams(s, self.tenant_id)

    def line_book_to_acknowledge(self, user_id):
        """Line book changes this person must acknowledge (brief 202). Empty until the line book registers a reader."""
        if self._line_book is None:
            return []
        with self._svc() as s:
            return list(self._line_book(s, self.tenant_id, user_id))


class StoreOemRepo:
    def __init__(self, service_session: Callable[[], Any], module: Any = None):
        import store.notifications as real

        self._svc = service_session
        self.n = module or real

    def ai_off_for(self, oem_org_id) -> bool:
        from store import ai_switch as setting

        with self._svc() as s:
            return setting.any_shared_company_off(s, oem_org_id)

    def oem_recipients(self):
        with self._svc() as s:
            return self.n.oem_recipients(s)

    def oem_stats(self, oem_org_id):
        with self._svc() as s:
            return self.n.oem_stats(s, oem_org_id)

    def claim(self, d):
        with self._svc() as s:
            return self.n.claim(s, d)

    def finish(self, delivery_id, status, *, attempts, error=None):
        with self._svc() as s:
            self.n.finish(s, delivery_id, status, attempts=attempts, error=error)


def to_periods(runs: Sequence[Any]):
    from rules.kpi import Period

    return [Period(line_id=str(r.line_id) if r.line_id else None, machine_id=str(r.machine_id) if r.machine_id else None,
                   shift=r.shift, start=r.started_at, end=r.ended_at, good=r.good, scrap=r.scrap,
                   ideal_cycle_seconds=r.ideal_cycle_seconds, ref=f"{r.source_file} row {r.source_row}") for r in runs]


def downtime_stops(chosen: Any):
    """A ``rules.downtime`` choice's counted stops, as ``rules.kpi`` takes them (the API's ``downtime.kpi_stops``)."""
    from rules.kpi import Stop

    return [Stop(line_id=x.line_id, machine_id=x.machine_id, start=x.started_at, end=x.ended_at, planned=False,
                 reason_code=x.reason_code, reason_text=x.reason_text, ref=x.id) for x in chosen.records]


def to_stops(events: Sequence[Any]):
    from rules.kpi import Stop

    return [Stop(line_id=str(e.line_id) if e.line_id else None, machine_id=str(e.machine_id) if e.machine_id else None,
                 start=e.started_at, end=e.ended_at, planned=e.planned, reason_code=e.reason_code,
                 reason_text=e.reason_text, ref=f"{e.source_file} row {e.source_row}") for e in events]


def plant_pc_problems(s: Any, *, now: datetime, store_module: Any = None) -> list[Any]:
    """Brief 367: the open plant PC problems that may be told now: none at night unless urgent."""
    from rules import plant_pc as rules
    from worker.schedules.content import PlantPcProblem

    st = store_module
    if st is None:
        import store.collector_pc as st
    out: list[Any] = []
    for row in st.list_rows(s):
        if now - row.reported_at > timedelta(days=7):                   # a PC taken out of service
            continue
        offset = int(row.facts.get("utc_offset_min") or 0)
        for kind, kept in row.problems.items():
            problem = rules.as_problem(kind, kept)
            if rules.may_notify(problem.urgent, now, offset):
                out.append(PlantPcProblem(row.tenant_id, row.site, kind, kept["opened_at"],
                                          problem.urgent or bool(kept.get("told_urgent")), rules.message(problem),
                                          rules.STEPS[problem.code]))
    return out


MAX_CONNECTION_PAGES = 20


def connections_down(s: Any, *, now: datetime, store_module: Any = None) -> list[Any]:
    """Live connections (brief 113) that are on and down, the same rule as GET /connections/{id}/health: the
    collector reported down, or no mapped signal sent anything within ``rules.signals.STALE_AFTER``. ``since`` is
    the latest "down" event (collector) or the last value seen (silence), so one outage is one alert."""
    from rules import signals as sg
    from worker.schedules.content import ConnectionDown

    st = store_module
    if st is None:
        import store.connections as st
    out: list[Any] = []
    cursor = None
    for _ in range(MAX_CONNECTION_PAGES):
        page = st.list_connections(s, cursor=cursor, limit=200)
        for c in page.items:
            if c.status != "on":
                continue
            health = c.health or {}
            if health.get("collector") == "down":
                downs = [e.at for e in st.list_events(s, c.id, limit=20) if e.kind == "down"]
                err = health.get("error")
                reason = f"the collector reports: {err}" if err else "the collector reports it is down"
                out.append(ConnectionDown(id=c.id, line_id=c.line_id, line_name=c.line_name,
                                          endpoint_label=c.endpoint_label, since=max(downs) if downs else None,
                                          reason=reason))
                continue
            last = {str(i): r.last_seen for i, r in enumerate(st.get_map(s, c.id)) if r.last_seen is not None}
            h = sg.assess_health(last_seen=last, timestamps={}, clock_drift_seconds=None, now=now)
            if h.status == "down":
                mins = int(sg.STALE_AFTER.total_seconds() // 60)
                since = h.last_seen or c.last_seen
                reason = (f"nothing arrived from the plant for over {mins} min" if since
                          else "nothing has arrived from the plant since it was turned on")
                out.append(ConnectionDown(id=c.id, line_id=c.line_id, line_name=c.line_name,
                                          endpoint_label=c.endpoint_label, since=since, reason=reason))
        cursor = page.next_cursor
        if not cursor:
            break
    return out


IDENTITY_LOOKBACK = timedelta(days=7)


def identity_changes(s: Any, *, now: datetime, store_module: Any = None) -> list[Any]:
    """Sources that changed who they say they are (brief 377), on connections that are on."""
    from worker.schedules.content import IdentityChanged

    st = store_module
    if st is None:
        import store.source_identity as st
    return [IdentityChanged(x.record.connection_id, x.line_id, x.line_name, x.endpoint_label, x.record.changed_at,
                            x.record.change_kind, x.record.previous or {}, x.record.identity)
            for x in st.changed_since(s, now - IDENTITY_LOOKBACK)]


class StoreFacts:
    """``run.Facts`` over the store readers, each call in its own tenant session (RLS)."""

    def __init__(self, tenant_session: Callable[[], Any]):
        self._ts = tenant_session

    @contextmanager
    def _s(self) -> Iterator[Any]:
        with self._ts() as s:
            yield s

    def calendars(self):
        import store.notifications as n
        with self._s() as s:
            return n.calendars(s)

    def lines(self):
        import store.notifications as n
        with self._s() as s:
            return n.lines(s)

    def production(self, line_ids, start, end):
        from store import kpis
        runs, events = [], []
        with self._s() as s:
            for lid in line_ids:
                runs += kpis.runs_for_line(s, lid, start, end)
                events += kpis.events_for_line(s, lid, start, end)
        return to_periods(runs), to_stops(events)

    def unread(self, line_ids, start, end):
        """Parts made while not read that touch [start, end) (brief 383)."""
        from store import kpis
        with self._s() as s:
            return [r for lid in line_ids for r in kpis.unread_rows(s, lid, start, end)]

    def downtime(self, line_ids, start, end):
        from rules import downtime as dt
        from store import downtime as read
        with self._s() as s:
            got = read.records(s, line_ids, start, end)
        return [dt.choose(recs, start, end) for recs in got.values()]

    def incident_counts(self, line_ids, start, end):
        import store.notifications as n
        with self._s() as s:
            return n.incident_counts(s, line_ids, start, end)

    def voice_entries(self, line_ids, start, end):
        import store.notifications as n
        with self._s() as s:
            return n.voice_entries(s, line_ids, start, end)

    def work_today(self, line_ids, day):
        import store.notifications as n
        with self._s() as s:
            return n.work_today(s, line_ids, day)

    def critical_faults(self, since, until):
        import store.notifications as n
        with self._s() as s:
            return n.critical_faults(s, since, until)

    def spares_below_min(self):
        import store.notifications as n
        with self._s() as s:
            return n.spares_below_min(s)

    def bulletins(self, since):
        import store.notifications as n
        with self._s() as s:
            return n.bulletins(s, since)

    def connections_down(self):
        with self._s() as s:
            return connections_down(s, now=now())

    def identity_changes(self):
        with self._s() as s:
            return identity_changes(s, now=now())

    def plant_pc(self):
        with self._s() as s:
            return plant_pc_problems(s, now=now())


# ---- jobs ---------------------------------------------------------------------------------------------------

def tick_all(engine, *, at: Optional[datetime] = None, sink_factory=real_sink, llm: Any = "default") -> dict:
    """One tick over every tenant, then the OEM monthly stats. Returns counts only (no customer data)."""
    import store
    import store.alerts as alerts

    at = at or now()
    model = _llm() if llm == "default" else llm
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: dict[str, int] = {"tenants": 0, "tenant_errors": 0}
    for tgt in targets:
        try:
            t = Tick(tenant_id=tgt.tenant_id, now=at,
                     repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id)),
                     sink_factory=sink_factory, llm=model, app_url=app_url(), signing_key=signing_key(),
                     events=StoreEventRepo(lambda: store.service_session(engine), tgt.tenant_id))
            with ai_switch.company(str(tgt.tenant_id)):  # brief 321: this company's wording only if AI is on
                ticked = run_tick(t)
            for k, v in ticked.items():
                totals[k] = totals.get(k, 0) + v
            totals["tenants"] += 1
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("notifications_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    oem_repo = StoreOemRepo(lambda: store.service_session(engine))
    oem = run_oem_tick(oem_repo, at, sink_factory=sink_factory, ai_off_for=oem_repo.ai_off_for,
                       email_config=platform_email_config(), llm=model, app_url=app_url())
    for k, v in oem.items():
        totals[f"oem_{k}"] = v
    logs.log_event("notifications_tick", logging.INFO, **totals)
    return totals


def queue_tick_all(engine, *, at: Optional[datetime] = None, sink_factory=real_sink) -> dict:
    """The fast path (every minute): events, retries with backoff, test messages. Counts only."""
    import store
    import store.alerts as alerts

    from .events import run_queue

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: dict[str, int] = {"tenants": 0, "tenant_errors": 0}
    for tgt in targets:
        try:
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=None, sink_factory=sink_factory, app_url=app_url(), signing_key=signing_key(),
                     events=StoreEventRepo(lambda: store.service_session(engine), tgt.tenant_id))
            for k, v in run_queue(t).items():
                totals[k] = totals.get(k, 0) + v
            totals["tenants"] += 1
        except Exception as e:  # noqa: BLE001
            totals["tenant_errors"] += 1
            logs.log_event("notifications_queue_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    return totals


@app.task(name="worker.notifications_queue_tick", acks_late=True)
def notifications_queue_tick() -> dict:
    from worker.jobs import _store_engine

    return queue_tick_all(_store_engine())


@app.task(name="worker.notifications_tick", acks_late=True)
def notifications_tick() -> dict:
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["StoreEventRepo", "StoreFacts", "StoreOemRepo", "StoreRepo", "app_url", "connections_down", "identity_changes", "notifications_queue_tick", "notifications_tick", "now", "queue_tick_all", "signing_key", "platform_email_config",
           "set_clock", "tick_all", "to_periods", "to_stops"]
