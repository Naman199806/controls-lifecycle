"""Reports that send themselves (brief 244): when a schedule fires in each time zone, one send per period, the pack is built
as the recipient, pause and unsubscribe links, the send log and a retry. No database, no network: an in-memory repo and
memory sinks. Synthetic people from the sample company."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

import pytest
from reports import packs
from store import report_schedules as rs
from store.org_fake import FakeOrg
from worker import jobs_report_schedules as J
from worker.schedules.channels import MemorySinks, SendError

TENANT = UUID("00000000-0000-0000-0000-0000000000aa")
SECRET = "test-signing-key"
ORG = FakeOrg()
LINES = [("line-a1", ["u-sup.filler"]), ("line-a2", ["u-sup.pack"]), ("line-d1", ["u-sup.extr"])]
PEOPLE = [f"u-{s}" for s in ("sup.filler", "sup.pack", "sup.extr", "op.one", "op.three")]
USER_A, USER_B = uuid4(), uuid4()
MONDAY_7_UTC = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)


def sub(user: UUID, tz: str = "UTC", *, pack="line_owner_weekly", channel="email", weekday=0, at=time(7, 0), status="active",
        month_day=None) -> rs.Subscription:
    return rs.Subscription(uuid4(), user, pack, channel, None if pack == "plant_monthly" else weekday,
                           month_day if pack == "plant_monthly" else None, at, tz, status, "self")


class Send:
    def __init__(self, sub_: rs.Subscription, key: str, scheduled_for: datetime):
        self.id, self.subscription_id, self.user_id = uuid4(), sub_.id, sub_.user_id
        self.pack_key, self.channel, self.period_key, self.attempts = sub_.pack_key, sub_.channel, key, 0
        self.scheduled_for, self.status, self.error, self.subject, self.size = scheduled_for, "pending", None, "", None


class FakeRepo:
    def __init__(self, subs: list[rs.Subscription], people: list[J.Person], configs: Optional[dict] = None,
                 defaults: Optional[list[tuple[str, rs.Subscription]]] = None):
        self.subs = {s.id: s for s in subs}
        self._people, self._configs = people, {"email": {"host": "smtp.example", "sender": "r@x"},
                                                "teams": {"webhook_url": "https://example.webhook.office.com/x"},
                                                "slack": {"webhook_url": "https://hooks.slack.com/services/x"}} if configs is None else configs
        self.sends: dict[tuple, Send] = {}

    def people(self): return self._people
    def channel_configs(self): return self._configs
    def apply_defaults(self, people): return 0
    def active(self): return [s for s in self.subs.values() if s.status == "active"]
    def subscription(self, sid): return self.subs.get(sid)

    def claim(self, s, key, at):
        k = (s.user_id, s.pack_key, s.channel, key)
        if k in self.sends:
            return None
        self.sends[k] = Send(s, key, at)
        return self.sends[k].id

    def pending(self): return [x for x in self.sends.values() if x.status == "pending"]

    def finish(self, send_id, status, *, attempts, subject="", error=None, size_bytes=None):
        x = next(v for v in self.sends.values() if v.id == send_id)
        x.status, x.attempts, x.error = status, attempts, error
        x.subject = subject or x.subject
        x.size = size_bytes if size_bytes is not None else x.size


def builder(user: UUID, pack_key: str, now: datetime, period: dict) -> dict:
    """A pack built as the user: scope from the org chart, data = three cards of which only some are theirs."""
    uid = {USER_A: "u-sup.filler", USER_B: "u-sup.pack"}[user]
    cards = [dict(line_id=lid, name=f"Name {lid}", plant_id="p", plant_name="Akron", has_data=True, connect=None, owner=None,
                  oee={"value": 70.0, "goal": 85.0, "below": True},
                  downtime={"today": 1, "week": 100.0, "normal_day": 1, "week_normal": 90.0, "today_over": False, "week_over": True},
                  biggest_loss=None, stops_waiting=2, overdue_tickets={"count": 0, "items": []},
                  projects_at_risk={"count": 0, "items": []}, changes_waiting={"count": 0, "items": []}, score=1, why=[])
             for lid, _ in LINES]
    scope = packs.scope_for(ORG, uid, lines=LINES, people=PEOPLE)
    return packs.build_pack(pack_key, cards, scope=scope, recipient={"user_id": uid, "name": "Recipient"}, period=period, now=now)


def tick(repo: FakeRepo, now: datetime, sinks: Optional[MemorySinks] = None, build=builder, key: str = SECRET) -> tuple[J.ReportTick, MemorySinks]:
    sinks = sinks or MemorySinks()
    t = J.ReportTick(tenant_id=TENANT, now=now, repo=repo, build=build, sink_factory=lambda c, cfg: sinks(c, cfg),
                     app_url="https://app.example", signing_key=key)
    J.run_tick(t)
    return t, sinks


PERSON_A = J.Person(USER_A, "a@sample.example", "UTC", "production")
PERSON_B = J.Person(USER_B, "b@sample.example", "UTC", "production")


# ---- timing across time zones ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("tz,local_hour,fires_at_utc", [
    ("UTC", 7, datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)),
    ("America/New_York", 7, datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)),
    ("Asia/Tokyo", 7, datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)),         # Monday 07:00 in Tokyo is Sunday in UTC
    ("Europe/Berlin", 7, datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc)),
])
def test_monday_morning_arrives_at_the_persons_own_monday_morning(tz, local_hour, fires_at_utc):
    s = sub(USER_A, tz)
    from worker.schedules.timing import due

    assert due(s.schedule, tz, fires_at_utc.replace(minute=30)) is not None                    # inside the window
    assert due(s.schedule, tz, fires_at_utc.replace(hour=fires_at_utc.hour - 1 if fires_at_utc.hour else 23)) is None or fires_at_utc.hour == 0
    moment, key = due(s.schedule, tz, fires_at_utc)
    assert moment == fires_at_utc and key == "2026-W52"


def test_the_same_instant_sends_for_one_zone_and_not_another():
    repo = FakeRepo([sub(USER_A, "UTC"), sub(USER_B, "America/New_York")], [PERSON_A, PERSON_B])
    t, sinks = tick(repo, MONDAY_7_UTC)
    assert [m.to for m in sinks.by_channel["email"].sent] == ["a@sample.example"]          # New York is still on Monday 02:00
    t2, sinks2 = tick(repo, datetime(2026, 12, 21, 12, 5, tzinfo=timezone.utc), sinks)
    assert sorted(m.to for m in sinks2.by_channel["email"].sent) == ["a@sample.example", "b@sample.example"]


def test_a_repeated_or_overlapping_tick_sends_once_and_a_tick_two_hours_late_sends_nothing():
    repo = FakeRepo([sub(USER_A)], [PERSON_A])
    _, sinks = tick(repo, MONDAY_7_UTC)
    tick(repo, MONDAY_7_UTC.replace(minute=5), sinks)
    tick(repo, MONDAY_7_UTC.replace(hour=8), sinks)
    assert len(sinks.by_channel["email"].sent) == 1
    late = FakeRepo([sub(USER_A)], [PERSON_A])
    _, none = tick(late, MONDAY_7_UTC.replace(hour=9, minute=30))
    assert none.by_channel["email"].sent == []


def test_a_monthly_pack_goes_out_on_its_day_in_the_persons_zone():
    s = sub(USER_A, "Pacific/Auckland", pack="plant_monthly", month_day=1, at=time(8, 0))
    from worker.schedules.timing import due

    assert due(s.schedule, "Pacific/Auckland", datetime(2026, 12, 31, 19, 30, tzinfo=timezone.utc))[1] == "2027-01"   # 08:30 on Jan 1 in Auckland
    assert due(s.schedule, "Pacific/Auckland", datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc)) is None


# ---- what is sent ---------------------------------------------------------------------------------------------------------

def test_email_carries_the_pdf_the_figures_and_both_one_click_links():
    repo = FakeRepo([sub(USER_A)], [PERSON_A])
    _, sinks = tick(repo, MONDAY_7_UTC)
    (m,) = sinks.by_channel["email"].sent
    assert m.subject == "Line owner weekly: Dec 14 to Dec 20" and m.to == "a@sample.example"
    name, pdf = m.attachment
    assert name == "line-owner-weekly-2026-W51.pdf" and pdf.startswith(b"%PDF")
    assert "OEE: 70% (goal 85%)" in m.text and "Name line-a1" in m.text
    assert "Name line-a2" not in m.text and "Name line-d1" not in m.text                  # scope: only the line they open
    s = repo.active()[0]
    unsub = next(v for k, v in m.headers if k == "List-Unsubscribe").strip("<>")
    token = unsub.split("token=")[1]
    assert unsub.startswith("https://app.example/unsubscribe/reports?token=")
    assert rs.verify_link(SECRET, token) == (TENANT, s.id, "unsubscribe")
    assert f"Pause these reports: https://app.example/unsubscribe/reports?token=" in m.text


def test_each_recipient_gets_only_their_own_lines():
    repo = FakeRepo([sub(USER_A), sub(USER_B)], [PERSON_A, PERSON_B])
    _, sinks = tick(repo, MONDAY_7_UTC)
    by = {m.to: m.text for m in sinks.by_channel["email"].sent}
    assert "line-a1" in by["a@sample.example"] and "line-a2" not in by["a@sample.example"]
    assert "line-a2" in by["b@sample.example"] and "line-a1" not in by["b@sample.example"]


def test_teams_and_slack_get_the_same_figures_as_text():
    repo = FakeRepo([sub(USER_A, channel="teams"), sub(USER_A, channel="slack")], [PERSON_A])
    _, sinks = tick(repo, MONDAY_7_UTC)
    for ch in ("teams", "slack"):
        (m,) = sinks.by_channel[ch].sent
        assert "OEE: 70% (goal 85%)" in m.text and m.subject.startswith("Line owner weekly")


def test_paused_and_unsubscribed_people_get_nothing():
    repo = FakeRepo([sub(USER_A, status="paused"), sub(USER_B, status="unsubscribed")], [PERSON_A, PERSON_B])
    _, sinks = tick(repo, MONDAY_7_UTC)
    assert sinks.by_channel["email"].sent == [] and repo.sends == {}


def test_without_a_signing_key_there_are_no_one_click_links_but_the_page_to_change_it():
    repo = FakeRepo([sub(USER_A)], [PERSON_A])
    _, sinks = tick(repo, MONDAY_7_UTC, key="")
    (m,) = sinks.by_channel["email"].sent
    assert m.headers == () and "Unsubscribe:" not in m.text and "https://app.example/reports/schedules" in m.text


# ---- the send log and retry ---------------------------------------------------------------------------------------------------

def test_a_channel_that_is_off_fails_with_the_reason_and_a_retry_sends_it():
    repo = FakeRepo([sub(USER_A)], [PERSON_A], configs={})
    t, sinks = tick(repo, MONDAY_7_UTC)
    (row,) = repo.sends.values()
    assert row.status == "failed" and "not turned on" in row.error and sinks.by_channel["email"].sent == []
    repo._configs = {"email": {"host": "smtp.example", "sender": "r@x"}}
    row.status = "pending"                                                                  # what request_retry does
    tick(repo, MONDAY_7_UTC.replace(minute=10), sinks)
    assert row.status == "sent" and len(sinks.by_channel["email"].sent) == 1


def test_a_dead_webhook_is_logged_on_the_row_and_never_stops_the_other_sends():
    repo = FakeRepo([sub(USER_A, channel="teams"), sub(USER_B)], [PERSON_A, PERSON_B])
    t, sinks = tick(repo, MONDAY_7_UTC, MemorySinks(fail={"teams": "teams: HTTP 500"}))
    rows = {r.channel: r for r in repo.sends.values()}
    assert rows["teams"].status == "failed" and rows["teams"].error == "teams: HTTP 500" and rows["teams"].attempts == J.MAX_ATTEMPTS
    assert rows["email"].status == "sent" and rows["email"].subject.startswith("Line owner weekly") and rows["email"].size > 100
    assert t.stats["failed"] == 1 and t.stats["sent"] == 1


def test_no_email_address_is_a_failed_send_not_a_crash():
    repo = FakeRepo([sub(USER_A)], [J.Person(USER_A, None, "UTC", "production")])
    tick(repo, MONDAY_7_UTC)
    (row,) = repo.sends.values()
    assert row.status == "failed" and "no email address" in row.error


def test_a_subscription_paused_after_it_was_claimed_is_not_sent():
    s = sub(USER_A)
    repo = FakeRepo([s], [PERSON_A])
    t = J.ReportTick(tenant_id=TENANT, now=MONDAY_7_UTC, repo=repo, build=builder, app_url="https://app.example")
    J.claim_due(t, {USER_A: PERSON_A})
    repo.subs[s.id] = rs.Subscription(**{**s.__dict__, "status": "paused"})
    _, sinks = tick(repo, MONDAY_7_UTC.replace(minute=2))
    assert sinks.by_channel["email"].sent == [] and next(iter(repo.sends.values())).status == "failed"


def test_a_pack_that_would_leak_is_blocked_not_sent():
    def leaky(user, key, now, period):
        scope = packs.scope_for(ORG, "u-sup.filler", lines=LINES, people=PEOPLE)
        pack = builder(user, key, now, period)
        pack["sections"][0]["rows"].append({"label": "x", "line_id": "line-d1", "cells": []})
        packs.assert_in_scope(pack, scope)
        return pack

    repo = FakeRepo([sub(USER_A)], [PERSON_A])
    t, sinks = tick(repo, MONDAY_7_UTC, build=leaky)
    (row,) = repo.sends.values()
    assert row.status == "failed" and "Blocked" in row.error and sinks.by_channel["email"].sent == [] and t.stats["blocked"] == 1


def test_a_pack_the_person_may_no_longer_open_fails_with_a_clear_message():
    def denied(*_a):
        raise packs.PackNotAllowed("You no longer have access to this report. Ask a plant admin.")

    repo = FakeRepo([sub(USER_A)], [PERSON_A])
    tick(repo, MONDAY_7_UTC, build=denied)
    assert "no longer have access" in next(iter(repo.sends.values())).error


# ---- the real SMTP sink attaches the PDF -----------------------------------------------------------------------------------

def test_smtp_sink_sends_one_message_with_the_pdf_attached():
    sent: list[Any] = []

    class Smtp:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, m): sent.append(m)

    sink = J.PdfSmtpSink({"host": "h", "sender": "r@x", "starttls": False}, smtp_factory=Smtp)
    msg = J.ReportMessage(channel="email", subject="S", text="body", to="a@b.c", attachment=("r.pdf", b"%PDF-1.4 x"))
    sink.send(msg)
    (m,) = sent
    parts = list(m.iter_attachments())
    assert len(parts) == 1 and parts[0].get_filename() == "r.pdf" and parts[0].get_content_type() == "application/pdf"
    assert m.get_body().get_content().strip() == "body"
    with pytest.raises(SendError):
        sink.send(J.ReportMessage(channel="email", subject="S", text="b", to=None, attachment=("r.pdf", b"x")))


# ---- links ---------------------------------------------------------------------------------------------------------------------

def test_links_cannot_be_forged_cut_or_confused_with_notification_tokens():
    sid = uuid4()
    token = rs.sign_link(SECRET, TENANT, sid, "pause")
    assert rs.verify_link(SECRET, token) == (TENANT, sid, "pause")
    assert rs.verify_link("other-key", token) is None and rs.verify_link(SECRET, token[:-3]) is None
    assert rs.verify_link(SECRET, "garbage") is None and rs.verify_link("", token) is None
    from store.notification_rules import sign_unsubscribe, verify_unsubscribe

    assert rs.verify_link(SECRET, sign_unsubscribe(SECRET, TENANT, uuid4(), "email")) is None
    assert verify_unsubscribe(SECRET, token) is None
