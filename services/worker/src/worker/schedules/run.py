"""One notifications tick for one tenant: decide what is due, build it with fixed rules, deliver it.

Order of a tick (every few minutes, frozen ``now`` in tests):

1. retries: deliveries an admin queued again (or a crashed tick left pending) are sent again;
2. end-of-shift reports: every line whose shift ended within ``CATCH_UP``, to the line's owners and members
   (the next shift) who keep ``shift_end`` on;
3. daily line digest, weekly plant story, "my work today": each member whose schedule fired, in their time zone;
4. alerts (critical fault, OEM service bulletin, spare below minimum, live connection down): immediately, except
   * more than 5 alerts to one member within an hour: the rest are held and folded into ONE digest an hour later;
   * quiet hours hold the member's email (critical faults excepted); in-app stays silent anyway, and team
     channels (Teams/Slack) are not personal so personal quiet hours do not apply to them;
5. held messages whose reason has passed are sent (reports) or bundled into a digest (alerts).

Every message is claimed in the delivery log first (dedupe key = kind + subject + period + recipient + channel),
so overlapping or retried ticks never send twice. A failing channel is recorded as failed and the tick carries on:
a dead webhook never blocks the job. Nothing reads a reply; nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import hashlib
import logging
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence
from uuid import UUID

from worker.schedules import content as C
from worker.schedules.channels import OutMessage, SendError, Sink, real_sink
from worker.schedules.timing import CATCH_UP, due, in_quiet, local_date

UTC = timezone.utc
FLOOD_LIMIT = 5
FLOOD_WINDOW = timedelta(hours=1)
CRITICAL_LOOKBACK = timedelta(hours=24)
BULLETIN_LOOKBACK = timedelta(days=7)
MAX_ATTEMPTS = 2
PERSONAL = ("in_app", "email")
TEAM = ("teams", "slack")

log = logging.getLogger("worker.schedules")


class Repo(Protocol):
    """Tenant-bound view of ``store.notifications`` (service role)."""
    def recipients(self) -> list[Any]: ...
    def channel_configs(self) -> dict[str, dict[str, Any]]: ...
    def claim(self, d: Any) -> Optional[UUID]: ...
    def finish(self, delivery_id: UUID, status: str, *, attempts: int, error: Optional[str] = None) -> None: ...
    def with_status(self, status: str, *, kind: Optional[str] = None, user_id: Optional[UUID] = None) -> list[Any]: ...
    def alerts_since(self, user_id: Optional[UUID], since: datetime) -> int: ...


class Facts(Protocol):
    """The tenant's plant data the reports count from (store readers, RLS as a tenant owner)."""
    def calendars(self) -> list[Any]: ...
    def lines(self) -> list[Any]: ...
    def production(self, line_ids: Sequence[UUID], start: datetime, end: datetime) -> tuple[list, list]: ...
    def downtime(self, line_ids: Sequence[UUID], start: datetime, end: datetime) -> list: ...
    def incident_counts(self, line_ids: Sequence[UUID], start: datetime, end: datetime) -> Any: ...
    def voice_entries(self, line_ids: Sequence[UUID], start: datetime, end: datetime) -> int: ...
    def work_today(self, line_ids: Sequence[UUID], day: Any) -> Any: ...
    def critical_faults(self, since: datetime, until: datetime) -> list[Any]: ...
    def spares_below_min(self) -> list[Any]: ...
    def bulletins(self, since: datetime) -> list[Any]: ...
    def connections_down(self) -> list[Any]: ...      # optional: live connections that are on and down (brief 113)
    def identity_changes(self) -> list[Any]: ...      # optional: sources that say they are something else (brief 377)
    def plant_pc(self) -> list[Any]: ...              # optional: open problems of the collector PCs (brief 367)
    def unread(self, line_ids: Sequence[UUID], start: datetime, end: datetime) -> list[Any]: ...  # optional (brief 383)


@dataclass
class Tick:
    tenant_id: UUID
    now: datetime
    repo: Repo
    facts: Facts
    sink_factory: Callable[[str, Mapping[str, Any]], Sink] = real_sink
    llm: Optional[Any] = None
    app_url: str = "http://localhost:3000"
    events: Optional[Any] = None             # brief 204: the event/digest repo (None: only the scheduled reports run)
    signing_key: str = ""                    # signs unsubscribe links (NOTIFY_SIGNING_KEY); no key, no link
    stats: Counter = field(default_factory=Counter)
    _configs: Optional[dict] = None
    _worded: dict = field(default_factory=dict)

    def configs(self) -> dict[str, dict[str, Any]]:
        if self._configs is None:
            self._configs = self.repo.channel_configs()
        return self._configs


def _short(ids: Sequence[Any]) -> str:
    return hashlib.sha1(",".join(sorted(str(x) for x in ids)).encode()).hexdigest()[:12]


def _delivery_in(t: Tick, *, kind: str, channel: str, key: str, report: C.Report, user_id: Optional[UUID],
                 status: str, data_extra: Optional[dict] = None):
    from store.notifications import DeliveryIn

    data = report.data()
    data.update(data_extra or {})
    return DeliveryIn(kind=kind, channel=channel, dedupe_key=key[:300], subject=report.title[:300],
                      body=C.render_text(report, t.app_url), data=data, user_id=user_id, tenant_id=t.tenant_id,
                      status=status)


def _send(t: Tick, channel: str, subject: str, body: str, to: Optional[str]) -> tuple[str, int, Optional[str]]:
    """Send through the channel's sink. Returns (status, attempts, error); never raises."""
    if channel == "in_app":
        return "sent", 0, None
    cfg = t.configs().get(channel)
    if cfg is None:
        return "failed", 0, f"{channel} is not configured for this company"
    if channel == "email" and not to:
        return "failed", 0, "no email address for this member"
    msg = OutMessage(channel=channel, subject=subject, text=body, to=to)
    error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            t.sink_factory(channel, cfg).send(msg)
            return "sent", attempt, None
        except SendError as e:
            error = str(e)[:500]
        except Exception as e:  # noqa: BLE001 - a broken channel never stops the tick
            error = f"{channel}: {type(e).__name__}"
    return "failed", MAX_ATTEMPTS, error


def _record(t: Tick, d: Any, *, to: Optional[str]) -> Optional[str]:
    """Claim the delivery and, unless it is held or in-app, send it. Returns the final status, or None when the
    delivery already existed (nothing sent)."""
    status = d.status
    claim_as = "held" if status == "held" else ("sent" if d.channel == "in_app" else "pending")
    did = t.repo.claim(replace(d, status=claim_as))
    if did is None:
        t.stats["duplicate"] += 1
        return None
    if status == "held":
        t.stats["held"] += 1
        return "held"
    if d.channel == "in_app":
        t.stats["sent"] += 1
        return "sent"
    final, attempts, error = _send(t, d.channel, d.subject, d.body, to)
    t.repo.finish(did, final, attempts=attempts, error=error)
    t.stats[final] += 1
    if final == "failed":
        log.warning("notification_failed", extra={"fields": {"kind": d.kind, "channel": d.channel,
                                                             "error": error}})
    return final


def deliver(t: Tick, report: C.Report, *, key: str, recipient: Any, channels: Sequence[str],
            bypass_quiet: bool = False, hold_reason: Optional[str] = None) -> None:
    """One report to one member on their channels; team channels get it once per report."""
    prefs = recipient.prefs
    quiet = (not bypass_quiet) and in_quiet(t.now, prefs.quiet_start, prefs.quiet_end, prefs.tz)
    for ch in channels:
        if ch in TEAM:
            d = _delivery_in(t, kind=report.kind, channel=ch, key=f"{report.kind}:{key}:team:{ch}", report=report,
                             user_id=None, status="pending")
            _record(t, d, to=None)
            continue
        reason = hold_reason or ("quiet" if quiet and ch == "email" else None)
        d = _delivery_in(t, kind=report.kind, channel=ch, key=f"{report.kind}:{key}:{recipient.user_id}:{ch}",
                         report=report, user_id=recipient.user_id, status="held" if reason else "pending",
                         data_extra={"held_reason": reason} if reason else None)
        _record(t, d, to=recipient.email)


def _worded(t: Tick, cache_key: str, report: C.Report) -> C.Report:
    if cache_key not in t._worded:
        t._worded[cache_key] = C.word(report, t.llm)
    return t._worded[cache_key]


# ---- schedules ----------------------------------------------------------------------------------------------

def shift_end(t: Tick, recipients: Sequence[Any]) -> None:
    from rules import shift as rs

    for cal in t.facts.calendars():
        try:
            rcal = C.rules_calendar(cal)
            w = rs.last_ended(rcal, t.now)
        except (ValueError, KeyError, TypeError):
            t.stats["bad_calendar"] += 1
            continue
        if w is None or t.now - w.end >= CATCH_UP:
            continue
        audience = [r for r in recipients if cal.line_id in r.lines and r.prefs.get("shift_end").enabled]
        if not audience:
            continue
        line = [cal.line_id]
        periods, stops = t.facts.production(line, w.start, w.end)
        report = C.shift_end_report(line_id=cal.line_id, line_name=cal.line_name, shift_name=w.name,
                                    shift_day=w.day.isoformat(), start=w.start, end=w.end, periods=periods,
                                    stops=stops, planned=rs.planned_for(rcal, w.start, w.end),
                                    counts=t.facts.incident_counts(line, w.start, w.end),
                                    voice=t.facts.voice_entries(line, w.start, w.end),
                                    down=t.facts.downtime(line, w.start, w.end),
                                    unread=_unread(t, line, w.start, w.end))
        key = f"{cal.line_id}:{w.start.isoformat()}"
        report = _worded(t, f"shift_end:{key}", report)
        for r in audience:
            deliver(t, report, key=key, recipient=r, channels=r.prefs.get("shift_end").channels)
        t.stats["shift_end_reports"] += 1


def _calendar_by_line(t: Tick) -> dict[Any, Any]:
    out = {}
    for cal in t.facts.calendars():
        try:
            out[cal.line_id] = C.rules_calendar(cal)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _planned(cals: Mapping[Any, Any], line_ids: Sequence[Any], start: datetime, end: datetime) -> Optional[int]:
    from rules import shift as rs

    got = [rs.planned_for(cals[x], start, end) for x in line_ids if x in cals]
    got = [x for x in got if x is not None]
    return sum(got) if got else None


def _sched(kind: str, pref: Any):
    from store.notifications import parse_schedule

    try:
        return parse_schedule(kind, pref.schedule)
    except Exception:  # noqa: BLE001 - a bad stored schedule skips that member, never the tick
        return None


def _unread(t: Tick, ids: Sequence[UUID], start: datetime, end: datetime) -> list[Any]:
    """Parts made while not read (brief 383)."""
    read = getattr(t.facts, "unread", None)
    return read(ids, start, end) if read else []


def line_daily(t: Tick, recipients: Sequence[Any]) -> None:
    lines = {x.id: x for x in t.facts.lines()}
    cals = None
    for r in recipients:
        pref = r.prefs.get("line_daily")
        sched = _sched("line_daily", pref) if pref.enabled else None
        hit = due(sched, r.prefs.tz, t.now) if sched else None
        mine = [lines[x] for x in r.lines if x in lines]
        if not hit or not mine:
            continue
        moment, period = hit
        start, end = moment - timedelta(days=1), moment
        cals = cals if cals is not None else _calendar_by_line(t)
        per_line = []
        for i, ln in enumerate(mine, 1):
            periods, stops = t.facts.production([ln.id], start, end)
            figs = C.production_figures(periods, stops, start=start, end=end, planned=_planned(cals, [ln.id], start, end),
                                        down=t.facts.downtime([ln.id], start, end), prefix=f"l{i}-",
                                        unread=_unread(t, [ln.id], start, end))
            figs += C.incident_figures(t.facts.incident_counts([ln.id], start, end),
                                       t.facts.voice_entries([ln.id], start, end), prefix=f"l{i}-")
            per_line.append((ln, figs))
        key = f"{period}:{_short([x.id for x in mine])}"
        report = _worded(t, f"line_daily:{key}", C.line_daily_report(per_line=per_line, start=start, end=end,
                                                                     period=period))
        deliver(t, report, key=key, recipient=r, channels=pref.channels)


def plant_weekly(t: Tick, recipients: Sequence[Any]) -> None:
    plants: dict[Any, list[Any]] = {}
    for ln in t.facts.lines():
        plants.setdefault(ln.plant_id, []).append(ln)
    cals = None
    for r in recipients:
        pref = r.prefs.get("plant_weekly")
        sched = _sched("plant_weekly", pref) if pref.enabled else None
        hit = due(sched, r.prefs.tz, t.now) if sched else None
        if not hit:
            continue
        moment, period = hit
        start, end = moment - timedelta(days=7), moment
        cals = cals if cals is not None else _calendar_by_line(t)
        for plant_id, plines in sorted(plants.items(), key=lambda kv: kv[1][0].plant_name):
            ids = [x.id for x in plines]
            periods, stops = t.facts.production(ids, start, end)
            figs = C.production_figures(periods, stops, start=start, end=end, planned=_planned(cals, ids, start, end),
                                        down=t.facts.downtime(ids, start, end), unread=_unread(t, ids, start, end))
            figs += C.incident_figures(t.facts.incident_counts(ids, start, end), t.facts.voice_entries(ids, start, end))
            per_line = []
            for ln in plines:
                minutes, _ = C.downtime_totals(t.facts.downtime([ln.id], start, end))
                per_line.append((ln, minutes, t.facts.incident_counts([ln.id], start, end).opened))
            key = f"{plant_id}:{period}"
            report = _worded(t, f"plant_weekly:{key}", C.plant_weekly_report(
                plant_name=plines[0].plant_name, plant_id=plant_id, plant_figs=figs, per_line=per_line,
                period=period, start=start, end=end))
            deliver(t, report, key=key, recipient=r, channels=pref.channels)


def my_work(t: Tick, recipients: Sequence[Any]) -> None:
    lines = {x.id: x for x in t.facts.lines()}
    for r in recipients:
        pref = r.prefs.get("my_work")
        sched = _sched("my_work", pref) if pref.enabled else None
        hit = due(sched, r.prefs.tz, t.now) if sched else None
        mine = [x for x in r.lines if x in lines]
        if not hit or not mine:
            continue
        _, period = hit
        day = local_date(t.now, r.prefs.tz)
        report = C.my_work_report(work=t.facts.work_today(mine, day), day=day.isoformat(),
                                  line_names=[lines[x].name for x in mine])
        report = _worded(t, f"my_work:{r.user_id}:{period}", report)
        deliver(t, report, key=f"{period}:{r.user_id}", recipient=r, channels=pref.channels)


# ---- alerts -------------------------------------------------------------------------------------------------

URGENT = ("critical_fault", "plant_pc_urgent")          # sent through quiet hours


def _alert_audience(a: C.Alert, r: Any) -> bool:
    if not r.prefs.get("alert").enabled:
        return False
    if a.type.startswith("plant_pc"):                 # the plant's admins only (brief 367)
        return r.role in ("owner", "admin")
    if not a.line_ids or r.prefs.persona == "manager":
        return True
    return bool(set(a.line_ids) & {str(x) for x in r.lines})


def alerts(t: Tick, recipients: Sequence[Any]) -> None:
    found = [C.critical_fault_alert(f) for f in t.facts.critical_faults(t.now - CRITICAL_LOOKBACK,
                                                                         t.now + timedelta(seconds=1))]
    found += [C.bulletin_alert(b) for b in t.facts.bulletins(t.now - BULLETIN_LOOKBACK)]
    found += [C.spare_alert(sp) for sp in t.facts.spares_below_min()]
    down = getattr(t.facts, "connections_down", None)       # Facts written before brief 113 have no reader
    if down is not None:
        found += [C.connection_down_alert(c) for c in down()]
    changed = getattr(t.facts, "identity_changes", None)    # brief 377: the same people as a connection that is down
    if changed is not None:
        found += [C.identity_changed_alert(c) for c in changed()]
    pc = getattr(t.facts, "plant_pc", None)                 # brief 367
    if pc is not None:
        found += [C.plant_pc_alert(p) for p in pc()]
    if not found:
        return
    for r in recipients:
        mine = [a for a in found if _alert_audience(a, r)]
        if not mine:
            continue
        sent_recently = t.repo.alerts_since(r.user_id, t.now - FLOOD_WINDOW)
        channels = r.prefs.get("alert").channels
        for a in mine:
            report = C.alert_report(a)
            flood = sent_recently >= FLOOD_LIMIT
            before = t.stats["duplicate"]
            deliver(t, report, key=a.group, recipient=r, channels=[c for c in channels if c in PERSONAL],
                    bypass_quiet=a.type in URGENT,
                    hold_reason="flood" if flood and a.type != "plant_pc_urgent" else None)
            if t.stats["duplicate"] == before:          # a new alert for this member: it counts toward the flood
                sent_recently += 1
        team = [c for c in channels if c in TEAM]
        for a in mine:
            if team:
                deliver(t, C.alert_report(a), key=a.group, recipient=r, channels=team)


def flush_held(t: Tick, recipients: Sequence[Any]) -> None:
    """Send held reports once quiet hours are over; fold held alerts into one digest per channel."""
    for r in recipients:
        held = t.repo.with_status("held", user_id=r.user_id)
        if not held:
            continue
        quiet = in_quiet(t.now, r.prefs.quiet_start, r.prefs.quiet_end, r.prefs.tz)
        by_channel: dict[str, list[Any]] = {}
        for d in held:
            if d.kind in ("event", "digest"):
                continue                                # released by events.flush_held_events
            if d.channel == "email" and quiet:
                continue
            if d.kind == "alert":
                by_channel.setdefault(d.channel, []).append(d)
                continue
            final, attempts, error = _send(t, d.channel, d.subject, d.body, r.email)       # a held report
            t.repo.finish(d.id, final, attempts=attempts, error=error)
            t.stats[final] += 1
        for ch, items in by_channel.items():
            items.sort(key=lambda d: d.created_at)
            flood = [d for d in items if (d.data or {}).get("held_reason") == "flood"]
            if flood and t.now - flood[0].created_at < FLOOD_WINDOW:
                continue                                                       # the hour is not over yet
            reason = "flood" if flood else "quiet"
            report = C.alert_digest_report(items, reason=reason)
            d = _delivery_in(t, kind="alert_digest", channel=ch, key=f"alert_digest:{r.user_id}:{ch}:{items[0].id}",
                             report=report, user_id=r.user_id, status="pending")
            _record(t, d, to=r.email)
            for x in items:
                t.repo.finish(x.id, "bundled", attempts=0)
            t.stats["bundled"] += len(items)


def retry_pending(t: Tick, recipients: Sequence[Any]) -> None:
    emails = {r.user_id: r.email for r in recipients}
    for d in t.repo.with_status("pending"):
        if d.kind in ("event", "digest", "test"):
            continue                                    # brief 204's queue retries these with backoff (events.py)
        final, attempts, error = _send(t, d.channel, d.subject, d.body, emails.get(d.user_id))
        t.repo.finish(d.id, final, attempts=(d.attempts or 0) + attempts, error=error)
        t.stats["retried"] += 1
        t.stats[final] += 1


def run_tick(t: Tick) -> dict[str, int]:
    """Everything due for one tenant at ``t.now``. Each step is isolated: one failing step is logged and the
    others still run."""
    recipients = t.repo.recipients()
    steps: tuple = (retry_pending, shift_end, line_daily, plant_weekly, my_work, alerts, flush_held)
    if t.events is not None:
        from . import digests, events

        steps += (events.process_events, events.flush_held_events, digests.person_digests, digests.team_digests,
                  events.send_due)
    for step in steps:
        try:
            step(t, recipients)
        except Exception as e:  # noqa: BLE001
            t.stats[f"error_{step.__name__}"] += 1
            log.warning("notification_step_failed", extra={"fields": {"step": step.__name__,
                                                                      "error_class": type(e).__name__}})
    return dict(t.stats)


# ---- OEM monthly stats (OEM portal users, not tenant members) -----------------------------------------------

class OemRepo(Protocol):
    def oem_recipients(self) -> list[Any]: ...
    def oem_stats(self, oem_org_id: UUID) -> list[Any]: ...
    def claim(self, d: Any) -> Optional[UUID]: ...
    def finish(self, delivery_id: UUID, status: str, *, attempts: int, error: Optional[str] = None) -> None: ...


def run_oem_tick(repo: OemRepo, now: datetime, *, sink_factory=real_sink, email_config: Optional[dict] = None,
                 llm: Optional[Any] = None, app_url: str = "http://localhost:3000",
                 ai_off_for: Optional[Callable[[Any], bool]] = None) -> dict[str, int]:
    """Monthly field stats to every active OEM portal user (in-app and email), on the 1st at 08:00 UTC."""
    from store.notifications import OEM_MONTHLY_SCHEDULE, DeliveryIn, parse_schedule

    stats: Counter = Counter()
    hit = due(parse_schedule("oem_monthly", OEM_MONTHLY_SCHEDULE), "UTC", now)
    if not hit:
        return {}
    _, period = hit
    reports: dict[Any, C.Report] = {}
    for r in repo.oem_recipients():
        if r.oem_org_id not in reports:
            reports[r.oem_org_id] = C.word(C.oem_monthly_report(org_name=r.org_name, stats=repo.oem_stats(r.oem_org_id),
                                                                period=period),
                                           None if ai_off_for and ai_off_for(r.oem_org_id) else llm)
        report = reports[r.oem_org_id]
        for ch in ("in_app", "email"):
            d = DeliveryIn(kind="oem_monthly", channel=ch, dedupe_key=f"oem_monthly:{period}:{r.user_id}:{ch}",
                           subject=report.title, body=C.render_text(report, app_url), data=report.data(),
                           user_id=r.user_id, oem_org_id=r.oem_org_id, status="sent" if ch == "in_app" else "pending")
            did = repo.claim(d)
            if did is None:
                stats["duplicate"] += 1
                continue
            if ch == "in_app":
                stats["sent"] += 1
                continue
            t = Tick(tenant_id=None, now=now, repo=None, facts=None, sink_factory=sink_factory,   # type: ignore[arg-type]
                     _configs={"email": email_config} if email_config else {})
            final, attempts, error = _send(t, ch, d.subject, d.body, r.email)
            repo.finish(did, final, attempts=attempts, error=error)
            stats[final] += 1
    return dict(stats)


__all__ = ["FLOOD_LIMIT", "Facts", "OemRepo", "Repo", "Tick", "alerts", "deliver", "flush_held", "line_daily",
           "my_work", "plant_weekly", "retry_pending", "run_oem_tick", "run_tick", "shift_end"]
