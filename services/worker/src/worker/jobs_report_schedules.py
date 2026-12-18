"""report_schedules: send each person the report pack they subscribed to (brief 244, delivered through 204's channels).

Beat runs ``worker.report_schedules_tick`` every five minutes. For each company one tick:

1. applies the admin's default subscriptions per role to people who have no row yet (never to someone who unsubscribed);
2. for every ACTIVE subscription whose day and local time fell within the last two hours (``timing.due``, in the person's
   own time zone), claims one ``report_send`` row for that period. The row's unique key makes a repeated or overlapping tick
   send once, and a worker that was down for a day does not flood people with old reports;
3. sends every pending row (a due one, or one somebody retried): builds the pack AS THE RECIPIENT (a tenant session as that
   person, so row-level security, the org chart and the access matrix apply), renders PDF and text, and delivers it.

Channels: email (the PDF attached, with pause and unsubscribe links that work without logging in), Microsoft Teams and Slack
(the same figures as text, to the plant's incoming webhook). Nothing leaves until a plant admin has turned the channel on
and its test succeeded (brief 204); a send to a channel that is off fails with that reason and can be retried. A failure is
logged on the row and never stops the tick. No model is called; read-only toward the plant.
"""
from __future__ import annotations

import logging
import smtplib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence
from uuid import UUID

from worker import logs
from worker.app import app
from worker.schedules.channels import OutMessage, SendError, SmtpSink, Sink, TIMEOUT_S, email_message, real_sink
from worker.schedules.timing import due, local_date

KIND = "report_schedules"
MAX_ATTEMPTS = 2
MAX_PENDING = 200
UTC = timezone.utc

log = logging.getLogger("worker.report_schedules")


# ---- a message with an attachment ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ReportMessage(OutMessage):
    attachment: Optional[tuple[str, bytes]] = None          # (file name, PDF bytes)


class PdfSmtpSink(SmtpSink):
    """The 204 SMTP sink, plus the PDF attached."""

    def send(self, msg: OutMessage) -> None:
        att = getattr(msg, "attachment", None)
        if att is None:
            return super().send(msg)
        if not msg.to:
            raise SendError("no email address for this member")
        m = email_message(msg, self.cfg["sender"])
        m.add_attachment(att[1], maintype="application", subtype="pdf", filename=att[0])
        password = self._env.get(self.cfg.get("password_env") or "", "") if self.cfg.get("password_env") else ""
        try:
            with self._smtp(self.cfg["host"], int(self.cfg.get("port", 587)), timeout=TIMEOUT_S) as smtp:
                if self.cfg.get("starttls", True):
                    smtp.starttls()
                if self.cfg.get("username") and password:
                    smtp.login(self.cfg["username"], password)
                smtp.send_message(m)
        except (OSError, smtplib.SMTPException) as e:
            raise SendError(f"SMTP: {type(e).__name__}") from None


def report_sink(channel: str, config: Mapping[str, Any]) -> Sink:
    return PdfSmtpSink(config) if channel == "email" else real_sink(channel, config)


# ---- what the tick reads and writes -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Person:
    user_id: UUID
    email: Optional[str]
    tz: str
    department: Optional[str]


class Repo(Protocol):
    """Tenant-bound view of ``store.report_schedules`` (service role)."""
    def people(self) -> list[Person]: ...
    def channel_configs(self) -> dict[str, dict[str, Any]]: ...
    def apply_defaults(self, people: Sequence[tuple[UUID, Optional[str], str]]) -> int: ...
    def active(self) -> list[Any]: ...
    def claim(self, sub: Any, period_key: str, scheduled_for: datetime) -> Optional[UUID]: ...
    def pending(self) -> list[Any]: ...
    def subscription(self, subscription_id: UUID) -> Optional[Any]: ...
    def finish(self, send_id: UUID, status: str, *, attempts: int, subject: str = "", error: Optional[str] = None,
               size_bytes: Optional[int] = None) -> None: ...


Builder = Callable[[UUID, str, datetime, dict], dict]       # (user, pack key, now, period) -> the pack, built as that user


@dataclass
class ReportTick:
    tenant_id: UUID
    now: datetime
    repo: Repo
    build: Builder
    sink_factory: Callable[[str, Mapping[str, Any]], Sink] = report_sink
    app_url: str = "http://localhost:3000"
    signing_key: str = ""
    stats: Counter = field(default_factory=Counter)
    _configs: Optional[dict] = None

    def configs(self) -> dict[str, dict[str, Any]]:
        if self._configs is None:
            self._configs = self.repo.channel_configs()
        return self._configs


# ---- links ----------------------------------------------------------------------------------------------------------------

def links(t: ReportTick, sub: Optional[Any]) -> dict[str, str]:
    """The pause and unsubscribe links (no login) and the page to change a schedule. No signing key, no one-click links."""
    out = {"manage": f"{t.app_url.rstrip('/')}/reports/schedules"}
    if sub is not None and t.signing_key:
        from store import report_schedules as rs

        for action in rs.ACTIONS:
            out[action] = f"{t.app_url.rstrip('/')}/unsubscribe/reports?token={rs.sign_link(t.signing_key, t.tenant_id, sub.id, action)}"
    return out


def message(t: ReportTick, pack: dict[str, Any], channel: str, to: Optional[str], sub: Optional[Any]) -> OutMessage:
    from reports import packs

    subject, text, ln = packs.pack_subject(pack), packs.render_text(pack, t.app_url), links(t, sub)
    foot = ["", "Change when this arrives, or stop it:", f"  {ln['manage']}"]
    if "pause" in ln:
        foot += [f"Pause these reports: {ln['pause']}", f"Unsubscribe: {ln['unsubscribe']}"]
    body = text + "\n" + "\n".join(foot)
    if channel == "email":
        headers = (("List-Unsubscribe", f"<{ln['unsubscribe']}>"),) if "unsubscribe" in ln else ()
        pdf = packs.render_pdf(pack)
        return ReportMessage(channel="email", subject=subject, text=body, to=to, headers=headers,
                             attachment=(f"{packs.pack_stem(pack)}.pdf", pdf))
    return OutMessage(channel=channel, subject=subject, text=body, to=to)


# ---- the tick ---------------------------------------------------------------------------------------------------------------

def claim_due(t: ReportTick, people: Mapping[UUID, Person]) -> int:
    """One ``report_send`` row for each active subscription that fell due since the last tick."""
    n = 0
    for sub in t.repo.active():
        person = people.get(sub.user_id)
        got = due(sub.schedule, sub.tz or (person.tz if person else "UTC"), t.now)
        if got is None:
            continue
        moment, key = got
        if t.repo.claim(sub, key, moment) is not None:
            n += 1
            t.stats["claimed"] += 1
        else:
            t.stats["duplicate"] += 1
    return n


def _period(pack_key: str, scheduled_for: datetime, tz: str) -> dict[str, str]:
    from reports import packs

    return packs.period_for(pack_key, local_date(scheduled_for, tz))


def deliver_one(t: ReportTick, send: Any, people: Mapping[UUID, Person]) -> str:
    """Build and send one pending row. Returns its final status; never raises."""
    from reports import packs

    person = people.get(send.user_id)
    sub = t.repo.subscription(send.subscription_id) if send.subscription_id else None
    if sub is not None and sub.status != "active" and send.attempts == 0:
        t.repo.finish(send.id, "failed", attempts=0, error=f"The subscription is {sub.status}.")
        t.stats["skipped"] += 1
        return "failed"
    tz = (sub.tz if sub else None) or (person.tz if person else "UTC")
    cfg = t.configs().get(send.channel)
    if cfg is None:
        t.repo.finish(send.id, "failed", attempts=send.attempts, error=f"{send.channel} is not turned on for this company. "
                                                                     "A plant admin can turn it on, then retry.")
        t.stats["failed"] += 1
        return "failed"
    if send.channel == "email" and not (person and person.email):
        t.repo.finish(send.id, "failed", attempts=send.attempts, error="There is no email address for this person.")
        t.stats["failed"] += 1
        return "failed"
    try:
        pack = t.build(send.user_id, send.pack_key, t.now, _period(send.pack_key, send.scheduled_for, tz))
    except packs.PackNotAllowed as e:
        t.repo.finish(send.id, "failed", attempts=send.attempts, error=str(e)[:500])
        t.stats["failed"] += 1
        return "failed"
    except packs.ScopeLeak:
        t.repo.finish(send.id, "failed", attempts=send.attempts, error="Blocked: the report named something its recipient cannot open.")
        t.stats["blocked"] += 1
        log.error("report_scope_leak", extra={"fields": {"pack": send.pack_key}})
        return "failed"
    except Exception as e:  # noqa: BLE001 - one person's pack never stops the tick
        t.repo.finish(send.id, "failed", attempts=send.attempts + 1, error=f"Could not build the report ({type(e).__name__}).")
        t.stats["failed"] += 1
        log.warning("report_build_failed", extra={"fields": {"error_class": type(e).__name__, "pack": send.pack_key}})
        return "failed"
    msg = message(t, pack, send.channel, person.email if person else None, sub)
    error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            t.sink_factory(send.channel, cfg).send(msg)
            size = len(msg.attachment[1]) if isinstance(msg, ReportMessage) and msg.attachment else len(msg.text.encode())
            t.repo.finish(send.id, "sent", attempts=send.attempts + attempt, subject=msg.subject, size_bytes=size)
            t.stats["sent"] += 1
            return "sent"
        except SendError as e:
            error = str(e)[:500]
        except Exception as e:  # noqa: BLE001 - a broken channel never stops the tick
            error = f"{send.channel}: {type(e).__name__}"
    t.repo.finish(send.id, "failed", attempts=send.attempts + MAX_ATTEMPTS, subject=msg.subject, error=error)
    t.stats["failed"] += 1
    return "failed"


def run_tick(t: ReportTick) -> dict[str, int]:
    people = {p.user_id: p for p in t.repo.people()}
    t.stats["defaults"] += t.repo.apply_defaults([(p.user_id, p.department, p.tz) for p in people.values()])
    claim_due(t, people)
    for send in t.repo.pending()[:MAX_PENDING]:
        deliver_one(t, send, people)
    return dict(t.stats)


# ---- the real repo ------------------------------------------------------------------------------------------------------------

class StoreRepo:
    def __init__(self, engine: Any, tenant_id: UUID, owner_id: UUID):
        self.engine, self.tenant_id, self.owner_id = engine, tenant_id, owner_id

    def _svc(self):
        import store

        return store.service_session(self.engine)

    def people(self) -> list[Person]:
        import store
        from store import notifications, org

        with store.tenant_session(self.engine, self.tenant_id, self.owner_id) as s:
            chart = org.load(s)
        with self._svc() as ss:
            members = notifications.recipients(ss, self.tenant_id)
        out = []
        for m in members:
            dept = chart.department_of(str(m.user_id))
            out.append(Person(m.user_id, m.email, m.prefs.tz or "UTC", getattr(dept, "key", None)))
        return out

    def channel_configs(self) -> dict[str, dict[str, Any]]:
        from store import notifications

        with self._svc() as ss:
            return notifications.channel_configs(ss, self.tenant_id)

    def apply_defaults(self, people):
        from store import report_schedules as rs

        with self._svc() as ss:
            return rs.apply_defaults(ss, self.tenant_id, people)

    def active(self):
        from store import report_schedules as rs

        with self._svc() as ss:
            return rs.active(ss, self.tenant_id)

    def claim(self, sub, period_key, scheduled_for):
        from store import report_schedules as rs

        with self._svc() as ss:
            return rs.claim_send(ss, self.tenant_id, sub, period_key, scheduled_for)

    def pending(self):
        from store import report_schedules as rs

        with self._svc() as ss:
            return rs.pending(ss, self.tenant_id, limit=MAX_PENDING)

    def subscription(self, subscription_id):
        from store import report_schedules as rs

        with self._svc() as ss:
            return rs.subscription_by_id(ss, self.tenant_id, subscription_id)

    def finish(self, send_id, status, *, attempts, subject="", error=None, size_bytes=None):
        from store import report_schedules as rs

        with self._svc() as ss:
            rs.finish_send(ss, send_id, status, attempts=attempts, subject=subject, error=error, size_bytes=size_bytes)


def store_builder(engine: Any, tenant_id: UUID) -> Builder:
    """Build a pack as the recipient: a tenant session as that person, the same reads the pages make."""
    import store
    from reports import packs
    from rules import access as access_rules
    from rules import goals as goal_rules
    from rules import my_lines, my_team, pilot_ready
    from store import access as store_access
    from store import org as org_store
    from store import report_pack_data as data

    def trust(s: Any, line_id: UUID, now: datetime) -> tuple[int, int]:
        from rules import data_quality as dq

        return data.pilot_trust(s, line_id, now, dq.assess_inputs)

    rules = data.Rules(card=my_lines.card, result_facts=my_team.result_facts, pilot_check=pilot_ready.check,
                       pilot_input=pilot_ready.PilotReadyInput, pilot_status=pilot_ready.line_status, trust=trust,
                       goal_rules=goal_rules)

    def build(user_id: UUID, pack_key: str, now: datetime, period: dict) -> dict:
        uid = str(user_id)
        with store.tenant_session(engine, tenant_id, user_id) as s:
            org = org_store.Org(s).snapshot
            lines, people = data.scope_inputs(s, org)
            scope = packs.scope_for(org, uid, lines=lines, people=people)
            f = store_access.facts(s, org)
            viewer = access_rules.viewer_for(department=f.department, level=f.level, persona=f.persona, org_configured=f.org_configured,
                                             admin=f.admin, has_reports=f.has_reports, contribution_off=f.contribution_off)
            grants = [access_rules.Grant(g.page_key, g.department, g.level, g.access) for g in store_access.grants(s)]
            if access_rules.access_for(packs.PACKS[pack_key].page_key, viewer, grants) == access_rules.NONE:
                raise packs.PackNotAllowed("You no longer have access to this report. Ask a plant admin.")
            payload = data.payload(s, org, uid, pack_key, now, period, rules, line_ok=scope.line_ok)
            return packs.build_pack(pack_key, payload, scope=scope, recipient=data.recipient(org, uid), period=period, now=now)

    return build


def tick_all(engine, *, at: Optional[datetime] = None, sink_factory: Any = None, builder: Any = None) -> dict[str, int]:
    """One pass over every tenant. Returns counts only."""
    import store
    import store.alerts as alerts
    from worker.schedules.jobs import app_url, now, signing_key

    at = at or now()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals: Counter = Counter()
    for tgt in targets:
        try:
            t = ReportTick(tenant_id=tgt.tenant_id, now=at, repo=StoreRepo(engine, tgt.tenant_id, tgt.user_id),
                           build=builder or store_builder(engine, tgt.tenant_id), sink_factory=sink_factory or report_sink,
                           app_url=app_url(), signing_key=signing_key())
            totals.update(run_tick(t))
        except Exception as e:  # noqa: BLE001 - one company never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("report_schedules_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("report_schedules_tick", logging.INFO, **dict(totals))
    return dict(totals)


@app.task(name=f"worker.{KIND}_tick", acks_late=True)
def report_schedules_tick(**_ignored: Any) -> dict[str, int]:
    from worker.jobs import _store_engine

    return tick_all(_store_engine())


__all__ = ["KIND", "Person", "PdfSmtpSink", "ReportMessage", "ReportTick", "StoreRepo", "claim_due", "deliver_one", "links",
           "message", "report_schedules_tick", "report_sink", "run_tick", "store_builder", "tick_all"]
