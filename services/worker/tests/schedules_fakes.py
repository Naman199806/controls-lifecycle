"""In-memory stand-ins for the notification schedules (brief 109): a tenant-bound delivery log (``run.Repo``) and
fixed plant facts (``run.Facts``). Shared by the worker tests and tests/e2e/test_notifications.py. The real store
readers and the delivery log with RLS are covered in packages/store/tests/test_notifications_db.py."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Optional
from uuid import UUID, uuid4

from rules.kpi import Period, Stop
from store import notifications as n

UTC = timezone.utc
TENANT = UUID("00000000-0000-0000-0000-0000000000a1")
PLANT = UUID("00000000-0000-0000-0000-00000000a001")
LINE1 = UUID("00000000-0000-0000-0000-000000000101")
LINE2 = UUID("00000000-0000-0000-0000-000000000102")
OWNER = UUID("00000000-0000-0000-0000-00000000aaaa")      # engineer, owns line 1
TECH = UUID("00000000-0000-0000-0000-00000000cccc")       # maintenance, works on line 1
MANAGER = UUID("00000000-0000-0000-0000-00000000dddd")    # manager, no lines
OTHER = UUID("00000000-0000-0000-0000-00000000eeee")      # engineer, owns line 2
DAY = date(2026, 12, 8)                                    # a Tuesday


def at(h: int, m: int = 0, d: date = DAY) -> datetime:
    return datetime.combine(d, time(h, m), UTC)


class MemoryRepo:
    """``run.Repo`` in memory, with the store's dedupe and status rules."""

    def __init__(self, recipients: list[n.Recipient], configs: Optional[dict] = None,
                 clock: Callable[[], datetime] = lambda: at(0)):
        self._recipients = recipients
        self.configs = dict(configs or {})
        self.rows: list[n.Delivery] = []
        self.clock = clock

    def recipients(self):
        return list(self._recipients)

    def channel_configs(self):
        return dict(self.configs)

    def claim(self, d):
        d = n.check_delivery(d)
        if any(r.dedupe_key == d.dedupe_key for r in self.rows):
            return None
        now = self.clock()
        row = n.Delivery(id=uuid4(), tenant_id=d.tenant_id, oem_org_id=d.oem_org_id, user_id=d.user_id, kind=d.kind,
                         channel=d.channel, dedupe_key=d.dedupe_key, subject=d.subject, body=d.body, data=dict(d.data),
                         status=d.status, attempts=0, error=None, created_at=now,
                         sent_at=now if d.status == "sent" else None, read_at=None)
        self.rows.append(row)
        return row.id

    def finish(self, delivery_id, status, *, attempts, error=None, next_attempt_at=None):
        assert status in n.STATUSES
        for i, r in enumerate(self.rows):
            if r.id == delivery_id:
                self.rows[i] = replace(r, status=status, attempts=attempts, error=error,
                                       next_attempt_at=next_attempt_at if status == "pending" else None,
                                       sent_at=r.sent_at or (self.clock() if status == "sent" else None))
                return
        raise AssertionError("unknown delivery")

    def with_status(self, status, *, kind=None, user_id=None):
        return [r for r in self.rows if r.status == status and (kind is None or r.kind == kind)
                and (user_id is None or r.user_id == user_id)]

    def alerts_since(self, user_id, since):
        return len({r.data.get("group") for r in self.rows if r.user_id == user_id and r.kind == "alert"
                    and r.created_at >= since})

    # helpers for assertions
    def find(self, **kw) -> list[n.Delivery]:
        return [r for r in self.rows if all(getattr(r, k) == v for k, v in kw.items())]

    def request_retry(self, delivery_id):
        self.finish(delivery_id, "pending", attempts=next(r.attempts for r in self.rows if r.id == delivery_id))


@dataclass(frozen=True)
class Cal:
    line_id: UUID
    line_name: str
    tz: str
    shifts: list
    planned_output: Optional[int]


@dataclass
class FakeFacts:
    """Line 1 ran the Early shift 06:00-14:00 UTC on 2026-12-08: 3600 good of 4000 planned, two unplanned stops of
    30 and 10 minutes (40 min) and one planned stop; 2 incidents opened, 1 resolved, 1 open; 3 voice entries."""
    critical: list = field(default_factory=list)
    spares: list = field(default_factory=list)
    bulletins_: list = field(default_factory=list)
    fail: set = field(default_factory=set)
    calls: list = field(default_factory=list)

    def _maybe_fail(self, name):
        self.calls.append(name)
        if name in self.fail:
            raise RuntimeError(f"{name} is down")

    def calendars(self):
        self._maybe_fail("calendars")
        shifts = [{"name": "Early", "start": "06:00", "end": "14:00"}, {"name": "Late", "start": "14:00", "end": "22:00"}]
        return [Cal(LINE1, "Filler line 1", "UTC", shifts, 4000)]

    def lines(self):
        return [n.LineInfo(id=LINE1, name="Filler line 1", plant_id=PLANT, plant_name="Plant North"),
                n.LineInfo(id=LINE2, name="Packaging line 2", plant_id=PLANT, plant_name="Plant North")]

    def production(self, line_ids, start, end):
        self._maybe_fail("production")
        periods, stops = [], []
        if LINE1 in line_ids:
            periods.append(Period(line_id=str(LINE1), machine_id=None, shift="Early", start=at(6), end=at(14),
                                  good=3600, scrap=40, ideal_cycle_seconds=6.0, ref="mes.csv row 2"))
            stops += [Stop(line_id=str(LINE1), machine_id=None, start=at(7), end=at(7, 30), planned=False,
                           reason_code="JAM", reason_text="Bottle jam", ref="mes.csv row 3"),
                      Stop(line_id=str(LINE1), machine_id=None, start=at(10), end=at(10, 10), planned=False,
                           reason_code="JAM", reason_text="Bottle jam", ref="mes.csv row 4"),
                      Stop(line_id=str(LINE1), machine_id=None, start=at(12), end=at(12, 15), planned=True,
                           reason_code="BRK", reason_text="Break", ref="mes.csv row 5")]
        return periods, stops

    def downtime(self, line_ids, start, end):
        from types import SimpleNamespace as NS

        from rules import downtime as dt

        out = []
        for line in line_ids:
            events = [NS(id=x.ref, line_id=x.line_id, machine_id=x.machine_id, started_at=x.start, ended_at=x.end,
                         planned=x.planned, reason_code=x.reason_code, reason_text=x.reason_text)
                      for x in self.production([line], start, end)[1]]
            records = dt.LineRecords(events=events, log_first=min((e.started_at for e in events), default=None),
                                     log_until=max((e.ended_at for e in events), default=None))
            out.append(dt.choose(records, start, end))
        return out

    def incident_counts(self, line_ids, start, end):
        if LINE1 in line_ids:
            return n.IncidentCounts(opened=2, resolved=1, open_now=1, critical_opened=0)
        return n.IncidentCounts(0, 0, 0, 0)

    def voice_entries(self, line_ids, start, end):
        return 3 if LINE1 in line_ids else 0

    def work_today(self, line_ids, day):
        return n.WorkToday(open_incidents=1, actions_due_today=2, actions_overdue=1, pm_due=4)

    def critical_faults(self, since, until):
        self._maybe_fail("critical_faults")
        return [f for f in self.critical if since <= f.started_at < until]

    def spares_below_min(self):
        return list(self.spares)

    def bulletins(self, since):
        return [b for b in self.bulletins_ if b.published_at >= since]


def recipient(user_id, persona, *, owned=(), member=(), email=None, prefs=None, quiet=None, tz="UTC", role="member"):
    """A recipient with persona defaults, overridden per kind by ``prefs`` {kind: (enabled, channels, schedule)}."""
    rows = []
    for p in n.default_prefs(persona):
        e, ch, sc = (prefs or {}).get(p.kind, (p.enabled, p.channels, p.schedule))
        rows.append(type("Row", (), dict(kind=p.kind, enabled=e, channels=list(ch), schedule=sc,
                                         quiet_start=quiet[0] if quiet else None, quiet_end=quiet[1] if quiet else None,
                                         tz=tz)))
    return n.Recipient(user_id=user_id, email=email if email is not None else f"{str(user_id)[-4:]}@example.com",
                       role=role, prefs=n.effective_prefs(user_id, persona, rows), owned_lines=tuple(owned),
                       member_lines=tuple(member))


def team(**extra):
    base = {"email": {"host": "smtp.example.com", "port": 587, "sender": "plant@example.com", "starttls": True},
            "teams": {"webhook_url": "https://acme.webhook.office.com/webhookb2/abc"},
            "slack": {"webhook_url": "https://hooks.slack.com/services/T/B/x"}}
    base.update(extra)
    return base


def critical(title="Filler down", line=LINE1, started=None):
    return n.CriticalFault(id=uuid4(), title=title, line_id=line, line_name="Filler line 1", machine_name="Filler 1",
                           fault_code="F-231", started_at=started or at(9))


def spare(part="1756-L73/B", qty=1, min_qty=2):
    return n.SpareLow(id=uuid4(), part=part, quantity=qty, min_qty=min_qty)
