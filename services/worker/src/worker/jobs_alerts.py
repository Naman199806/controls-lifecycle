"""Alert scan and weekly digest jobs.

scan_alerts        Reads the tenant's installed base, storerooms and confirmed lifecycle records,
                   compares them with what the last scan saw and stores an alert for each change:
                   a device's lifecycle status changed (confirmed catalog records only, with their
                   source), a spare's quantity dropped to zero, or a device's risk score crossed the
                   threshold. Deterministic: same facts and state, same alerts. No LLM anywhere.
send_alert_digest  Emails each member who has not opted out a summary of the week's alerts, once per
                   week (a retried job never sends twice). Email goes through ``EmailProvider``; the
                   console provider is the default and tests use the in-memory outbox.

Risk points come from ``rules.score_device`` (versioned weights). A risk alert is a planning signal;
nothing here says a part is compatible or safe to install, and nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import escape
from typing import Callable, Iterable, Mapping, Optional, Protocol, Sequence

from worker import logs
from worker.app import app
from worker.jobs import PermanentJobError, _store_engine, run_job

LIFECYCLE_LABELS = {"active": "Active", "active_mature": "Active mature", "end_of_life": "End of life",
                    "discontinued": "Discontinued", "unknown": "Unknown"}
LIFECYCLE_RANK = {"active": 0, "unknown": 1, "active_mature": 2, "end_of_life": 3, "discontinued": 4}
DEFAULT_THRESHOLD_BAND = "high"
DIGEST_WINDOW = timedelta(days=7)
DIGEST_SHOWN = 20


# ---- detection (pure) -----------------------------------------------------------------------

@dataclass(frozen=True)
class RiskFact:
    device_id: str
    score: int
    band: str


@dataclass(frozen=True)
class Detection:
    state: dict[str, str]
    alerts: list = field(default_factory=list)       # store.alerts.AlertIn
    removed: list[str] = field(default_factory=list)
    baseline: bool = False


def lifecycle_subject(device_id) -> str:
    return f"lifecycle:{device_id}"


def risk_subject(device_id) -> str:
    return f"risk:{device_id}"


def spare_subject(storeroom_id, catalog_number: str, series: Optional[str]) -> str:
    return f"spare:{storeroom_id}:{catalog_number}/{series}" if series else f"spare:{storeroom_id}:{catalog_number}"


def _display(catalog_number: str, series: Optional[str]) -> str:
    return f"{catalog_number}/{series}" if series else catalog_number


def _label(status: Optional[str]) -> str:
    return LIFECYCLE_LABELS.get(status or "unknown", status or "Unknown")


def risk_threshold(weights=None) -> int:
    from rules import default_risk_weights

    w = weights or default_risk_weights()
    return int(w.bands[DEFAULT_THRESHOLD_BAND])


def compute_risk(facts, weights=None) -> dict[str, RiskFact]:
    """Risk per device from ``rules.score_device``. Spares are matched within the device's plant."""
    from parser import Device, StoreroomItem, match_installed_base
    from rules import score_device

    by_plant: dict[str, list] = {}
    for sp in facts.spares:
        by_plant.setdefault(str(sp.plant_id), []).append(StoreroomItem(
            catalog_number=sp.catalog_number, raw_catalog_number=sp.raw_catalog_number, series=sp.series,
            description=None, manufacturer=sp.manufacturer, qty_on_hand=sp.quantity, bin_location=None,
            min_qty=None, unit_cost=None))
    plant_has_storeroom = set(by_plant)
    devs_by_plant: dict[str, list] = {}
    for d in facts.devices:
        devs_by_plant.setdefault(str(d.plant_id), []).append(d)
    out: dict[str, RiskFact] = {}
    for plant, devs in devs_by_plant.items():
        parsed = [Device(name=f"{d.id}", catalog_number=d.catalog_number, series=d.series,
                         raw_catalog_number=d.raw_catalog_number, vendor=d.vendor, firmware=None, parent=None,
                         slot=None, address=None, keying=None) for d in devs]
        matches = match_installed_base(parsed, by_plant.get(plant, [])) if plant in plant_has_storeroom else None
        for i, d in enumerate(devs):
            crit = d.criticality if d.criticality in (1, 2, 3, 4, 5) else 3
            sc = score_device(parsed[i], d.lifecycle_status or "unknown", matches[i] if matches else None,
                              crit, d.downtime_cost_per_hour, weights=weights)
            out[str(d.id)] = RiskFact(device_id=str(d.id), score=int(sc.score), band=str(sc.band))
    return out


def _installed(facts) -> set[tuple[str, Optional[str]]]:
    return {(d.catalog_number, d.series) for d in facts.devices}


def detect(previous: Mapping[str, str], facts, risk: Mapping[str, RiskFact], *, threshold: int,
           weights_version: str) -> Detection:
    """Compare the last scan's state with today's facts. Pure and deterministic.

    * Subjects seen for the first time are recorded silently (the first scan is a baseline).
    * Lifecycle: only confirmed catalog records count; a device with no record is not watched, and a
      change to Unknown is not news. Each alert cites the record's source URL.
    * Spares: only catalog numbers that are in the installed base; alert when the quantity goes from
      above zero to zero. A row that disappears from a storeroom import is dropped from the state.
    * Risk: alert when the score moves from below ``threshold`` to at or above it.
    """
    from store.alerts import AlertIn

    state: dict[str, str] = {}
    alerts: list[AlertIn] = []
    for d in sorted(facts.devices, key=lambda x: str(x.id)):
        cat = _display(d.catalog_number, d.series) if d.catalog_number else d.raw_catalog_number
        if d.lifecycle_status is not None and d.lifecycle_source_url:
            key = lifecycle_subject(d.id)
            state[key] = d.lifecycle_status
            old = previous.get(key)
            if old is not None and old != d.lifecycle_status and d.lifecycle_status != "unknown":
                checked = f", checked {d.lifecycle_checked_on.isoformat()}" if d.lifecycle_checked_on else ""
                alerts.append(AlertIn(
                    kind="lifecycle_change", subject=key, old_value=old, new_value=d.lifecycle_status,
                    title=f"{cat} is now {_label(d.lifecycle_status)}",
                    body=(f"{d.name} on {d.machine_name}: lifecycle status changed from {_label(old)} to "
                          f"{_label(d.lifecycle_status)} ({d.vendor or 'vendor not given'}{checked})."),
                    catalog_number=cat, device_id=d.id, machine_id=d.machine_id,
                    source_url=d.lifecycle_source_url, source_note="Confirmed lifecycle record"))
        rf = risk.get(str(d.id))
        if rf is not None:
            key = risk_subject(d.id)
            state[key] = str(rf.score)
            old = previous.get(key)
            if old is not None and old.isdigit() and int(old) < threshold <= rf.score:
                alerts.append(AlertIn(
                    kind="risk_threshold", subject=key, old_value=old, new_value=str(rf.score),
                    title=f"{cat} risk is now {rf.score} ({rf.band})",
                    body=(f"{d.name} on {d.machine_name}: risk score rose from {old} to {rf.score}, at or above "
                          f"the alert threshold of {threshold}. A planning signal for spares and lifecycle "
                          "exposure; it does not say whether a part is compatible or safe to install."),
                    catalog_number=cat, device_id=d.id, machine_id=d.machine_id,
                    source_note=f"Rule verdict: risk weights {weights_version}"))
    installed = _installed(facts)
    for sp in sorted(facts.spares, key=lambda x: (str(x.storeroom_id), x.catalog_number, x.series or "")):
        if (sp.catalog_number, sp.series) not in installed:
            continue
        key = spare_subject(sp.storeroom_id, sp.catalog_number, sp.series)
        state[key] = str(sp.quantity)
        old = previous.get(key)
        if old is not None and old.isdigit() and int(old) > 0 and sp.quantity == 0:
            cat = _display(sp.catalog_number, sp.series)
            n = sum(1 for d in facts.devices if (d.catalog_number, d.series) == (sp.catalog_number, sp.series))
            alerts.append(AlertIn(
                kind="spare_zero", subject=key, old_value=old, new_value="0",
                title=f"No spare {cat} left in {sp.storeroom_name}",
                body=(f"{sp.storeroom_name} went from {old} to 0 of {cat}. {n} installed "
                      f"device{'' if n == 1 else 's'} use this part."),
                catalog_number=cat, storeroom_id=sp.storeroom_id, source_note="Storeroom import"))
    removed = sorted(k for k in previous if k not in state)
    return Detection(state=state, alerts=alerts, removed=removed, baseline=not previous)


# ---- digest rendering (pure) ----------------------------------------------------------------

@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str


KIND_LABELS = {"lifecycle_change": "Lifecycle change", "spare_zero": "Spare at zero",
               "risk_threshold": "Risk threshold"}


def week_start_for(now: datetime) -> date:
    """Monday of the week ``now`` falls in (UTC)."""
    d = now.astimezone(timezone.utc).date()
    return d - timedelta(days=d.weekday())


def render_digest(*, to: str, tenant_name: str, week_start: date, alerts: Sequence, app_url: str) -> EmailMessage:
    """Plain words, newest first, capped at DIGEST_SHOWN. Every lifecycle line keeps its source."""
    n = len(alerts)
    unread = sum(1 for a in alerts if not a.read)
    counts = {k: sum(1 for a in alerts if a.kind == k) for k in KIND_LABELS}
    subject = (f"{tenant_name}: {n} alert{'' if n == 1 else 's'} this week" if n
               else f"{tenant_name}: no new alerts this week")
    base = app_url.rstrip("/")
    lines = [f"Week of {week_start.isoformat()} for {tenant_name}.", ""]
    if not n:
        lines.append("Nothing changed in your installed base this week.")
    else:
        lines.append(f"{n} alert{'' if n == 1 else 's'}, {unread} unread: "
                     + ", ".join(f"{KIND_LABELS[k].lower()} {c}" for k, c in counts.items() if c) + ".")
        lines.append("")
        for a in alerts[:DIGEST_SHOWN]:
            lines.append(f"- {KIND_LABELS.get(a.kind, a.kind)}: {a.title}")
            lines.append(f"  {a.body}")
            if a.source_url:
                lines.append(f"  Source: {a.source_url}")
        if n > DIGEST_SHOWN:
            lines.append(f"- and {n - DIGEST_SHOWN} more.")
    lines += ["", f"See every alert: {base}/alerts",
              f"Stop these emails: {base}/alerts#digest (Email digest, turn off).",
              "", "Risk scores are planning signals. They do not say whether a part is compatible or safe to install."]
    text = "\n".join(lines)
    items = "".join(
        f"<li><strong>{escape(KIND_LABELS.get(a.kind, a.kind))}:</strong> {escape(a.title)}<br>"
        f"{escape(a.body)}"
        + (f'<br>Source: <a href="{escape(a.source_url)}">{escape(a.source_url)}</a>' if a.source_url else "")
        + "</li>" for a in alerts[:DIGEST_SHOWN])
    more = f"<p>And {n - DIGEST_SHOWN} more.</p>" if n > DIGEST_SHOWN else ""
    body = (f"<ul>{items}</ul>{more}" if n else "<p>Nothing changed in your installed base this week.</p>")
    html = (f"<p>Week of {escape(week_start.isoformat())} for {escape(tenant_name)}.</p>{body}"
            f'<p><a href="{escape(base)}/alerts">See every alert</a> · '
            f'<a href="{escape(base)}/alerts#digest">Stop these emails</a></p>'
            "<p>Risk scores are planning signals. They do not say whether a part is compatible or safe to install.</p>")
    return EmailMessage(to=to, subject=subject, text=text, html=html)


# ---- email providers ------------------------------------------------------------------------

class EmailProvider(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class ConsoleEmailProvider:
    """Dev default: prints the message to stdout. Never sends anything."""

    def __init__(self, stream=None):
        self.stream = stream

    def send(self, message: EmailMessage) -> None:
        out = self.stream or sys.stdout
        out.write(f"--- email to {message.to}\nSubject: {message.subject}\n\n{message.text}\n---\n")
        out.flush()


class MemoryEmailProvider:
    """Tests: keeps every message in ``outbox``."""

    def __init__(self):
        self.outbox: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.outbox.append(message)


PROVIDERS: dict[str, Callable[[], EmailProvider]] = {"console": ConsoleEmailProvider}
_provider: Optional[EmailProvider] = None
_clock: Optional[Callable[[], datetime]] = None


def configure(*, provider: Optional[EmailProvider] = None, clock: Optional[Callable[[], datetime]] = None) -> None:
    """Swap the email provider and clock (tests/dev). ``configure()`` restores the defaults."""
    global _provider, _clock
    _provider, _clock = provider, clock


def email_provider() -> EmailProvider:
    """The configured provider, else ``ALERTS_EMAIL_PROVIDER`` (default ``console``)."""
    if _provider is not None:
        return _provider
    name = os.environ.get("ALERTS_EMAIL_PROVIDER", "console").strip().lower()
    if name not in PROVIDERS:
        raise PermanentJobError(f"email provider {name!r} is not available", "ALERTS_EMAIL_NOT_CONFIGURED")
    return PROVIDERS[name]()


def now() -> datetime:
    return (_clock or (lambda: datetime.now(timezone.utc)))()


def app_url() -> str:
    return os.environ.get("APP_URL", "http://localhost:3000")


# ---- jobs -----------------------------------------------------------------------------------

def scan(s, *, threshold: Optional[int] = None) -> dict:
    """One scan inside an open tenant session. Returns counts (no customer data in the result)."""
    import store.alerts as alerts
    from rules import default_risk_weights

    w = default_risk_weights()
    limit = risk_threshold(w) if threshold is None else int(threshold)
    if not 1 <= limit <= 100:
        raise PermanentJobError("risk_threshold must be 1-100", "ALERTS_INVALID_THRESHOLD")
    facts = alerts.scan_facts(s)
    previous = alerts.load_state(s)
    found = detect(previous, facts, compute_risk(facts, w), threshold=limit, weights_version=w.version)
    created = alerts.commit_scan(s, found.state, found.alerts, removed=found.removed)
    by_kind: dict[str, int] = {}
    for a in created:
        by_kind[a.kind] = by_kind.get(a.kind, 0) + 1
    return {"alerts_created": len(created), "by_kind": by_kind, "baseline": found.baseline,
            "devices": len(facts.devices), "spares": len(facts.spares), "risk_threshold": limit,
            "weights_version": w.version}


@app.task(bind=True, name="worker.scan_alerts", acks_late=True)
def scan_alerts(self, user_id: str, request_id: str, tenant_id: str, job_id: Optional[str] = None,
                risk_threshold: Optional[int] = None) -> dict:
    def work() -> dict:
        import store

        with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
            return scan(s, threshold=risk_threshold)
    return run_job(self, "scan_alerts", job_id, request_id, tenant_id, work)


def send_digests(engine, tenant_id: str, tenant_name: str, *, provider: Optional[EmailProvider] = None,
                 at: Optional[datetime] = None) -> dict:
    """Send this week's digest to every member who has not opted out. Safe to retry."""
    import store
    import store.alerts as alerts

    at = at or now()
    week = week_start_for(at)
    since = at - DIGEST_WINDOW
    send = provider or email_provider()
    with store.service_session(engine) as svc:
        recipients = alerts.digest_recipients(svc, tenant_id)
    sent = skipped = no_email = 0
    for r in recipients:
        if not r.email:
            no_email += 1
            continue
        with store.tenant_session(engine, tenant_id, r.user_id) as s:
            items = alerts.digest_alerts(s, since)
            if not alerts.claim_digest(s, week, len(items)):
                skipped += 1
                continue
            # Sent inside the claim's transaction: if sending fails the claim rolls back and a retry sends.
            send.send(render_digest(to=r.email, tenant_name=tenant_name, week_start=week, alerts=items,
                                    app_url=app_url()))
            sent += 1
    logs.log_event("alert_digest_sent", logging.INFO, sent=sent, already_sent=skipped, no_email=no_email)
    return {"week_start": week.isoformat(), "recipients": len(recipients), "sent": sent,
            "already_sent": skipped, "no_email": no_email}


@app.task(bind=True, name="worker.send_alert_digest", acks_late=True)
def send_alert_digest(self, request_id: str, tenant_id: str, tenant_name: str = "Your company",
                      job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        return send_digests(_store_engine(), tenant_id, tenant_name)
    return run_job(self, "send_alert_digest", job_id, request_id, tenant_id, work)


def weekly_run(engine, *, provider: Optional[EmailProvider] = None, at: Optional[datetime] = None,
               targets: Optional[Iterable] = None) -> dict:
    """What a weekly beat entry runs: scan every tenant as an owner, then send its digest.

    One tenant failing is logged and skipped; the others still get their digest.
    """
    import store
    import store.alerts as alerts

    if targets is None:
        with store.service_session(engine) as svc:
            targets = alerts.schedule_targets(svc)
    done = failed = 0
    for t in targets:
        try:
            with store.tenant_session(engine, t.tenant_id, t.user_id) as s:
                scan(s)
            send_digests(engine, str(t.tenant_id), t.tenant_name, provider=provider, at=at)
            done += 1
        except Exception as exc:  # noqa: BLE001 - one tenant never blocks the rest
            failed += 1
            logs.log_event("alert_weekly_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(t.tenant_id))
    return {"tenants": done, "failed": failed}


@app.task(name="worker.weekly_alerts", acks_late=True)
def weekly_alerts() -> dict:
    """Beat entry point: scan every tenant and send its weekly digest."""
    return weekly_run(_store_engine())
