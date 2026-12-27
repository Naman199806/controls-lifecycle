"""weekly_review_snapshot: freeze each line's weekly review on Monday 06:00 plant time (brief 212).

Every few minutes (celery beat; see the PR's integration notes for the entry) the job looks at every line. The week
that is due a snapshot is the week that ended at the latest Monday 06:00 in the line's plant time zone
(``rules.weekly_review.snapshot_week``); a line that already has that week's snapshot is left alone, so overlapping
or repeated runs freeze once, and a worker that was down catches up on its next run. The frozen report is the one the
weekly review page shows in the meeting; later corrections show there as "changed since snapshot".

When a snapshot is made the line's owners also get the review as a short email digest through brief 204's delivery log,
only if the tenant has the email channel on and the owner has the weekly digest on; quiet hours hold it, and every send
is claimed in the delivery log first so it goes once.

Numbers come from fixed rules over the store (``rules.weekly_review``); no model is called. Read-only toward the plant:
nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Callable, Optional, Protocol, Sequence
from uuid import UUID

from worker import logs
from worker.app import app
from worker.schedules.run import Tick, _record
from worker.schedules.timing import in_quiet

KIND = "weekly_review_snapshot"
VARIANT = "weekly_review"
DELIVERY_KIND = "plant_weekly"          # brief 109's delivery kinds only; ``data.variant`` says it is the line review
PREF_KIND = "plant_weekly"
CHANNEL = "email"

log = logging.getLogger("worker.weekly_review")


class ReviewSource(Protocol):
    """What the job needs. ``StoreReviewSource`` is the real one; tests pass an in-memory one."""

    def lines(self) -> list[Any]: ...                                   # objects with id, name, tz
    def has_snapshot(self, line: Any, week: Any) -> bool: ...
    def freeze(self, line: Any, week: Any, now: datetime) -> Optional[dict[str, Any]]: ...   # the report, or None if it already existed


# ---- the email digest (pure text) ----------------------------------------------------------------------------

def _pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def digest_text(report: dict[str, Any], app_url: str) -> tuple[str, str]:
    """Subject and plain-text body of the weekly review, from the frozen figures. Says so when the week is not yet trusted."""
    week, line = report["week"], report["line_name"]
    link = f"{app_url.rstrip('/')}/lines/{report['line_id']}/review?week={week['monday']}"
    sample = " (sample data)" if report.get("sample") else ""
    kp = {k["key"]: k for k in report["kpis"]}
    oee = kp["oee"]
    subject = f"Weekly line review {week['label']}: {line}{sample}, OEE {_pct(oee['value'])}"
    out = [f"{line} {week['label']} ({week['monday']} to {week['sunday']}, plant time){sample}", ""]
    tr = report["trust"]
    if tr["state"] != "trusted":
        out += ["NOT YET TRUSTED: " + "; ".join(tr["reasons"]), ""]
    for key in ("availability", "performance", "quality", "oee"):
        k = kp[key]
        change = "" if k["vs_last_points"] is None else f" ({k['vs_last_points']:+.1f} points vs last week)"
        out.append(f"{k['label']}: {_pct(k['value'])}{change}")
    if "downtime_minutes" in report:
        out += ["", f"Downtime: {report['downtime_minutes']:g} min in {report['stops']} stops, "
                    f"{report['downtime_words']}"]
    else:       # published before brief 357: the number it was published with, under the name it then had
        out += ["", f"Unplanned downtime: {report['unplanned_minutes']:g} min in {report['stops']} stops"]
    for it in report["losses"]["items"][:3]:
        out.append(f"  {it['rank']}. {it['label']}: {it['minutes']:g} min")
    fx = report["fixes"]
    out += ["", f"Minutes recovered by verified fixes: {fx['week_minutes']:g} this week, {fx['month_minutes']:g} this month"]
    over = sum(t["overdue"] for t in report["tickets"]["teams"])
    out += [f"Tickets overdue: {over}", f"Projects at risk: {len(report['projects']['at_risk'])}",
            f"Line book changes published: {len(report['book']['changes'])}", "", f"Open the review: {link}"]
    return subject, "\n".join(out)


def _delivery(t: Tick, report: dict[str, Any], subject: str, body: str, *, user_id: UUID, status: str, held: bool):
    from store.notifications import DeliveryIn

    week = report["week"]["monday"]
    data = {"variant": VARIANT, "line_id": report["line_id"], "line": report["line_name"], "period": report["week"]["label"],
            "link": f"/lines/{report['line_id']}/review?week={week}", "title": subject}
    if held:
        data["held_reason"] = "quiet"
    return DeliveryIn(kind=DELIVERY_KIND, channel=CHANNEL, dedupe_key=f"{VARIANT}:{report['line_id']}:{week}:{user_id}:{CHANNEL}"[:300],
                      subject=subject[:300], body=body, data=data, user_id=user_id, tenant_id=t.tenant_id, status=status)


def send_digests(t: Tick, report: dict[str, Any], line_id: UUID) -> int:
    """Email the review to the line's owners who have the weekly digest on, when the tenant's email channel is on."""
    if CHANNEL not in t.configs():
        return 0
    subject, body = digest_text(report, t.app_url)
    sent = 0
    for r in t.repo.recipients():
        if line_id not in r.owned_lines:
            continue
        pref = r.prefs.get(PREF_KIND)
        if not pref.enabled or CHANNEL not in pref.channels:
            continue
        held = in_quiet(t.now, r.prefs.quiet_start, r.prefs.quiet_end, r.prefs.tz)
        _record(t, _delivery(t, report, subject, body, user_id=r.user_id, status="held" if held else "pending", held=held), to=r.email)
        sent += 1
    return sent


# ---- the pass ------------------------------------------------------------------------------------------------

def run_snapshots(t: Tick, source: ReviewSource) -> dict[str, int]:
    """Freeze every line's due week for one tenant at ``t.now``. One failing line is counted and skipped."""
    from rules import weekly_review as wr

    stats: Counter = Counter()
    for line in source.lines():
        try:
            week = wr.snapshot_week(t.now, line.tz)
            if source.has_snapshot(line, week):
                continue
            report = source.freeze(line, week, t.now)
            if report is None:
                continue
            stats["snapshots"] += 1
            stats["digests"] += send_digests(t, report, line.id)
        except Exception as e:  # noqa: BLE001 - one line never blocks the others
            stats["snapshot_errors"] += 1
            log.warning("weekly_review_line_failed", extra={"fields": {"error_class": type(e).__name__}})
    for k, v in t.stats.items():
        stats[k] += v
    return dict(stats)


# ---- the store-backed source ---------------------------------------------------------------------------------

class StoreReviewSource:
    """``ReviewSource`` over the store; every call in its own tenant session (RLS as a tenant owner)."""

    def __init__(self, tenant_session: Callable[[], Any], quality: Any = None):
        from store import weekly_review as sw

        self._ts = tenant_session
        self._quality = quality or sw.NOT_YET

    def lines(self):
        from store import weekly_review as sw

        with self._ts() as s:
            return sw.lines_with_tz(s)

    def has_snapshot(self, line, week):
        from store import weekly_review as sw

        with self._ts() as s:
            return sw.has_snapshot(s, line.id, week.monday)

    def freeze(self, line, week, now):
        from rules import weekly_review as wr
        from store import weekly_review as sw

        with self._ts() as s:
            inputs = sw.read_inputs(s, line, start=week.start, end=week.end, due_before=week.monday + timedelta(days=7),
                                    quality=self._quality)
            report = wr.from_store(inputs, week, generated_at=now)
            made = sw.save_snapshot(s, line.id, week_start=week.monday, tz=week.tz, window_from=week.start,
                                    window_to=week.end, report=report, sample=bool(report["sample"]))
        return report if made else None


def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None, quality: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only (no customer data)."""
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
            ts = (lambda tgt=tgt: store.tenant_session(engine, tgt.tenant_id, tgt.user_id))
            t = Tick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(lambda: store.service_session(engine), tgt.tenant_id),
                     facts=StoreFacts(ts), sink_factory=sink_factory or real_sink, app_url=app_url())
            for k, v in run_snapshots(t, StoreReviewSource(ts, quality)).items():
                totals[k] += v
            totals["tenants"] += 1
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("weekly_review_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("weekly_review_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}", acks_late=True)
def weekly_review_snapshot(**_ignored: Any) -> dict[str, int]:
    """Beat entry (every 15 minutes). Extra kwargs (request_id, tenant_id, job_id from ``jobqueue.submit``) are accepted
    so the job can also be run by hand through the queue."""
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["DELIVERY_KIND", "KIND", "VARIANT", "ReviewSource", "StoreReviewSource", "digest_text", "run_snapshots",
           "send_digests", "tick_all", "weekly_review_snapshot"]
