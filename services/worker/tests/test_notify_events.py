"""Brief 204: events become messages people actually get. Fake SMTP / webhook / SMS servers, a frozen clock, in-memory
repo; no network beyond 127.0.0.1."""
from __future__ import annotations

import smtplib
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from store import notification_rules as R
from store.notification_events import TeamInfo
from worker.schedules import MemorySinks, Tick, channels as ch
from worker.schedules import events as E
from worker.schedules.run import run_tick

from fake_servers import FakeHttp, FakeSmtp
from notify_fakes import MemoryWorld
from schedules_fakes import LINE1, MANAGER, OTHER, OWNER, TECH, TENANT, at, recipient

APP = "https://app.example"
KEY = "unit-test-signing-key"
SAVED = {"email": {"host": "smtp.example.com", "port": 587, "sender": "plant@example.com", "starttls": True},
         "teams": {"webhook_url": "https://acme.webhook.office.com/webhookb2/abc"},
         "slack": {"webhook_url": "https://hooks.slack.com/services/T/B/x"},
         "sms": {"provider": "twilio", "account_sid": "AC12345678", "from_number": "+15550001111",
                 "auth_token_env": "SMS_TOKEN"}}


def people():
    return [recipient(OWNER, "engineer", owned=[LINE1]), recipient(TECH, "maintenance", member=[LINE1]),
            recipient(MANAGER, "manager", role="owner"), recipient(OTHER, "engineer")]


class Run:
    def __init__(self, saved=None, live=None, sinks=None, recipients=None, now=None):
        self.now = now or at(10)
        self.w = MemoryWorld(recipients or people(), SAVED if saved is None else saved, clock=lambda: self.now,
                             live=live)
        self.sinks = sinks or MemorySinks()

    def tick(self, when=None, **kw):
        if when is not None:
            self.now = when
        t = Tick(tenant_id=TENANT, now=self.now, repo=self.w, facts=None, sink_factory=self.sinks, app_url=APP,
                 events=self.w, signing_key=KEY, **kw)
        return E.run_queue(t) or {}

    @property
    def rows(self):
        return self.w.rows


def assigned(run, who=TECH, **kw):
    base = dict(event_type="ticket_assigned", title="Filler 2 jam", link="/tickets/1042", assigned_to=(who,))
    base.update(kw)
    return run.w.add_event(**base)


# ---- decisions reach the right channels ---------------------------------------------------------------------

def test_assigned_ticket_reaches_inbox_and_email_with_link_and_unsubscribe():
    run = Run()
    assigned(run)
    run.tick()
    assert [r.channel for r in run.rows if r.user_id == TECH] == ["in_app", "email"]
    mail = run.sinks.by_channel["email"].sent
    assert len(mail) == 1 and mail[0].subject == "Assigned to you: Filler 2 jam"
    assert "https://app.example/tickets/1042" in mail[0].text and "/unsubscribe?token=" in mail[0].text
    assert dict(mail[0].headers)["List-Unsubscribe"].startswith("<https://app.example/unsubscribe?token=")
    token = mail[0].text.split("token=")[1].split()[0]
    assert R.verify_unsubscribe(KEY, token) == (TENANT, TECH, "email")
    assert all(r.status == "sent" for r in run.rows)


def test_nothing_leaves_until_the_channel_is_on_and_tested():
    run = Run(live=set())                                  # saved, but never tested or turned on
    assigned(run)
    run.tick()
    assert [r.channel for r in run.rows] == ["in_app"]
    assert not run.sinks.by_channel["email"].sent and not run.sinks.by_channel["sms"].sent
    run2 = Run(saved={})                                   # demo: nothing configured at all
    assigned(run2)
    run2.tick()
    assert [r.channel for r in run2.rows] == ["in_app"]


def test_the_same_event_reaches_a_person_once():
    run = Run()
    ev = assigned(run)
    run.tick()
    run.w.processed.discard(ev.id)                          # a crash before mark_processed: the event comes round again
    run.tick()
    assert len(run.sinks.by_channel["email"].sent) == 1 and len(run.rows) == 4      # inbox, email, and one post each to Teams and Slack


@pytest.mark.parametrize("mode,gets", [("everything", True), ("assigned", True), ("digest", False), ("off", False)])
def test_assigned_person_by_mode(mode, gets):
    run = Run()
    run.w.set_mode(TECH, "email", mode)
    assigned(run)
    run.tick()
    assert bool(run.sinks.by_channel["email"].sent) is gets
    assert any(r.channel == "in_app" for r in run.rows)     # the inbox is always on


def test_followers_get_only_what_their_mode_says():
    run = Run()
    run.w.set_mode(OWNER, "email", "assigned")
    run.w.set_mode(MANAGER, "email", "everything")
    assigned(run, audience=(OWNER, MANAGER))
    run.tick()
    got = {r.user_id for r in run.rows if r.channel == "email"}
    assert got == {TECH, MANAGER}                           # the owner follows it but only wants what is assigned to them
    run2 = Run()
    run2.w.set_mode(OWNER, "email", "assigned")
    assigned(run2, audience=(OWNER,), escalation=True, event_type="ticket_escalated")
    run2.tick()
    assert OWNER in {r.user_id for r in run2.rows if r.channel == "email"}          # escalations always reach "assigned"


# ---- quiet hours ---------------------------------------------------------------------------------------------

def quiet_people():
    return [recipient(TECH, "maintenance", member=[LINE1], quiet=(at(22).time(), at(6).time()))]


def test_quiet_hours_hold_then_release():
    run = Run(recipients=quiet_people(), now=at(23))
    assigned(run)
    run.tick()
    assert [r.status for r in run.rows if r.channel == "email"] == ["held"] and not run.sinks.by_channel["email"].sent
    assert any(r.channel == "in_app" and r.status == "sent" for r in run.rows)
    run.tick(at(5, 30))
    assert not run.sinks.by_channel["email"].sent           # still quiet
    run.tick(at(6, 5))
    assert len(run.sinks.by_channel["email"].sent) == 1


def test_urgent_safety_breaks_quiet_hours_only_when_the_plant_says_so():
    run = Run(recipients=quiet_people(), now=at(23))
    assigned(run, urgent=True, event_type="safety_alert", title="Guard door open")
    run.tick()
    assert not run.sinks.by_channel["email"].sent
    run2 = Run(recipients=quiet_people(), now=at(23))
    run2.w.set_safety_ignores_quiet(True)
    assigned(run2, urgent=True, event_type="safety_alert", title="Guard door open")
    run2.tick()
    assert len(run2.sinks.by_channel["email"].sent) == 1


# ---- restricted, SMS, team channels -------------------------------------------------------------------------

def test_restricted_ticket_says_only_that_and_never_goes_to_a_chat():
    run = Run()
    run.w.set_mode(TECH, "sms", "everything", phone="+15551230000")
    assigned(run, restricted=True, title="Operator injured at press 4", event_type="ticket_assigned", team_id=uuid4())
    run.tick()
    sent = [m for c in ("email", "sms", "teams", "slack") for m in run.sinks.by_channel[c].sent]
    assert {m.channel for m in sent} == {"email", "sms"}
    assert all("injured" not in (m.subject + m.text) and R.RESTRICTED_TEXT in m.subject for m in sent)
    assert all("injured" not in r.subject + r.body for r in run.rows)


def test_sms_is_title_and_link_to_the_persons_own_number():
    run = Run()
    run.w.set_mode(TECH, "sms", "assigned", phone="+15551230000")
    assigned(run, title="Filler 2 jam")
    run.tick()
    (m,) = run.sinks.by_channel["sms"].sent
    assert m.to == "+15551230000" and m.text == "Filler 2 jam https://app.example/tickets/1042" and len(m.text) <= 160


def test_sms_with_no_number_is_a_visible_failure():
    run = Run()
    run.w.set_mode(TECH, "sms", "assigned")                  # a mode without a number (set directly)
    assigned(run)
    run.tick()
    (row,) = [r for r in run.rows if r.channel == "sms"]
    assert row.status == "failed" and "mobile number" in row.error


def test_escalation_posts_to_the_teams_own_webhook_once():
    run = Run()
    team_id = uuid4()
    run.w.saved["teams"] = {**SAVED["teams"], "team_webhooks": [{"team_id": str(team_id),
                                                                   "webhook_url": "https://acme.webhook.office.com/team/own"}]}
    posted = []
    run.sinks = lambda channel, cfg: type("S", (), {"send": lambda self, m: posted.append((channel, m.webhook_url, m.subject))})()
    assigned(run, event_type="ticket_escalated", escalation=True, team_id=team_id, title="Line 1 down")
    run.tick()
    assert [(c, u) for c, u, _ in posted if c == "teams"] == [("teams", "https://acme.webhook.office.com/team/own")]
    assert len([p for p in posted if p[0] == "slack"]) == 1


def test_team_post_uses_plant_default_when_team_has_no_webhook():
    run = Run()
    posted = []
    run.sinks = lambda channel, cfg: type("S", (), {"send": lambda self, m: posted.append((channel, m.webhook_url))})()
    assigned(run, event_type="ticket_escalated", escalation=True, team_id=uuid4())
    run.tick()
    assert ("teams", None) in posted


# ---- retry, backoff, rate limit ------------------------------------------------------------------------------

def test_failed_send_retries_with_backoff_then_succeeds():
    run = Run(sinks=MemorySinks(fail={"email": "SMTP: OSError"}))
    assigned(run)
    run.tick()
    (row,) = [r for r in run.rows if r.channel == "email"]
    assert row.status == "pending" and row.attempts == 1 and row.next_attempt_at == at(10, 1) and row.error == "SMTP: OSError"
    run.tick(at(10, 0, ) + timedelta(seconds=30))
    assert run.sinks.by_channel["email"].attempts == 1       # not yet
    run.sinks.by_channel["email"].fail = None
    run.tick(at(10, 1))
    (row,) = [r for r in run.rows if r.channel == "email"]
    assert row.status == "sent" and row.attempts == 2 and len(run.sinks.by_channel["email"].sent) == 1


def test_gives_up_after_five_attempts_and_stays_in_the_log_as_failed():
    run = Run(sinks=MemorySinks(fail={"email": "SMTP: OSError"}))
    assigned(run)
    when = at(10)
    for _ in range(8):
        run.tick(when)
        when += timedelta(hours=3)
    (row,) = [r for r in run.rows if r.channel == "email"]
    assert row.status == "failed" and row.attempts == R.MAX_ATTEMPTS and row.error == "SMTP: OSError"
    assert run.sinks.by_channel["email"].attempts == R.MAX_ATTEMPTS


def test_rate_limit_spreads_a_burst_and_drops_nothing():
    run = Run()
    for i in range(14):
        run.w.add_event(event_type="ticket_assigned", title=f"Job {i}", link=f"/tickets/{i}", assigned_to=(TECH,))
    run.w.set_mode(TECH, "sms", "everything", phone="+15551230000")
    run.tick()
    limit = R.RATE_LIMITS["sms"][0]
    assert len(run.sinks.by_channel["sms"].sent) == limit
    waiting = [r for r in run.rows if r.channel == "sms" and r.status == "pending"]
    assert len(waiting) == 14 - limit and all(r.next_attempt_at == at(10, 1) for r in waiting)
    run.tick(at(10, 1) + timedelta(seconds=1))
    assert len(run.sinks.by_channel["sms"].sent) == 14


# ---- test messages -------------------------------------------------------------------------------------------

def test_test_message_success_marks_the_channel_tested_so_it_can_be_turned_on():
    run = Run(live=set())
    run.w.request_test("slack", OWNER)
    run.tick()
    assert run.w.test_log == [("slack", True, None)] and "slack" in run.w.tested
    assert len(run.sinks.by_channel["slack"].sent) == 1
    run.w.turn_on("slack")
    assert "slack" in run.w.channel_configs()


def test_test_message_failure_is_reported_and_not_retried():
    run = Run(live={"slack"}, sinks=MemorySinks(fail={"slack": "slack: HTTP 404"}))
    run.w.request_test("slack", OWNER)
    run.tick()
    run.tick(at(11))
    assert run.w.test_log == [("slack", False, "slack: HTTP 404")] and run.sinks.by_channel["slack"].attempts == 1
    assert "slack" not in run.w.channel_configs()                # a broken channel is switched off
    (row,) = [r for r in run.rows if r.kind == "test"]
    assert row.status == "failed" and row.error == "slack: HTTP 404"


def test_sms_test_needs_the_admins_own_number():
    run = Run(live=set())
    run.w.request_test("sms", OWNER)
    run.tick()
    assert run.w.test_log[0][0:2] == ("sms", False) and "mobile number" in run.w.test_log[0][2]


# ---- the real SMTP / HTTP client code against local fake servers --------------------------------------------

def test_email_through_a_real_smtp_conversation():
    smtp = FakeSmtp()
    try:
        saved = {"email": {"host": "127.0.0.1", "port": smtp.port, "sender": "plant@example.com", "starttls": False}}
        factory = lambda ch_, cfg: ch.SmtpSink(cfg, smtp_factory=lambda host, port, timeout: smtplib.SMTP(host, port, timeout=timeout))
        run = Run(saved=saved, sinks=factory)
        assigned(run)
        run.tick()
        (msg,) = smtp.messages
        assert msg["To"] == run.w.recipients()[1].email and msg["Subject"] == "Assigned to you: Filler 2 jam"
        assert "/tickets/1042" in msg.get_payload() and msg["List-Unsubscribe"].startswith("<https://app.example/unsubscribe")
        smtp.reject = True
        assigned(run, title="Second")
        run.tick()
        assert [r.status for r in run.rows if r.channel == "email"][-1] == "pending"    # refused: retry booked
    finally:
        smtp.close()


def test_webhook_and_sms_through_real_http_posts():
    hook, sms = FakeHttp(), FakeHttp()
    try:
        def factory(channel, cfg):
            if channel == "sms":
                return ch.SmsSink(cfg, base_url=sms.url, env={"SMS_TOKEN": "tok"})
            return ch.WebhookSink(channel, cfg, post=lambda url, payload: ch._post_json(hook.url + "/hook", payload))
        run = Run(sinks=factory)
        run.w.set_mode(TECH, "sms", "assigned", phone="+15551230000")
        assigned(run, event_type="ticket_escalated", escalation=True)
        run.tick()
        assert {r["path"] for r in hook.requests} == {"/hook"} and len(hook.requests) == 2          # teams + slack
        assert any("Escalated" in str(r["body"]) for r in hook.requests)
        (req,) = sms.requests
        assert req["path"] == "/2010-04-01/Accounts/AC12345678/Messages.json"
        assert req["body"]["To"] == "+15551230000" and req["body"]["From"] == "+15550001111"
        assert req["headers"]["Authorization"].startswith("Basic ")
        sms.status = 500
        assigned(run, title="Another")
        run.tick()
        assert [r for r in run.rows if r.channel == "sms"][-1].error == "sms: HTTP 500"
    finally:
        hook.close()
        sms.close()


def test_sms_without_its_token_variable_fails_with_a_clear_reason_and_no_secret():
    sink = ch.SmsSink(SAVED["sms"], env={})
    with pytest.raises(ch.SendError) as e:
        sink.send(ch.OutMessage("sms", "s", "t", to="+15551230000"))
    assert "auth token variable is not set" in str(e.value) and "AC12345678" not in str(e.value)


def test_webhook_only_posts_to_a_saved_url():
    seen = []
    sink = ch.WebhookSink("teams", {"webhook_url": "https://acme.webhook.office.com/a"}, post=lambda u, p: seen.append(u) or 200)
    sink.send(ch.OutMessage("teams", "s", "t", webhook_url="https://evil.example/x"))
    assert seen == ["https://acme.webhook.office.com/a"]       # an unknown URL on the message is ignored


# ---- digests --------------------------------------------------------------------------------------------------

def tk(n, status="in_progress", who=(TECH,), due=None, restricted=False, team=None, title="Job"):
    return R.DigestTicket(number=n, title=title, status=status, due_on=due, restricted=restricted, team_id=team,
                          assignees=tuple(who))


def digest_tick(run, when):
    from worker.schedules import digests
    run.now = when
    t = Tick(tenant_id=TENANT, now=when, repo=run.w, facts=None, sink_factory=run.sinks, app_url=APP, events=run.w,
             signing_key=KEY)
    digests.person_digests(t, run.w.recipients())
    digests.team_digests(t, run.w.recipients())
    return t


def test_person_digest_daily_with_counts_and_line_book_and_only_once():
    run = Run()
    run.w.tickets = [tk(1001, due=date(2026, 12, 7)), tk(1002, "todo"), tk(1003, who=(OWNER,))]
    run.w.line_book[TECH] = ["Filler 2 fill setpoint changed"]
    run.w.set_mode(TECH, "email", "digest")
    digest_tick(run, at(7, 5))
    digest_tick(run, at(7, 10))                                # the next tick: same morning, nothing new
    mine = [r for r in run.rows if r.user_id == TECH and r.kind == "digest"]
    assert sorted(r.channel for r in mine) == ["email", "in_app"]
    body = next(r.body for r in mine if r.channel == "email")
    assert "Open 2, overdue 1, waiting for you 1" in body and "Filler 2 fill setpoint changed" in body
    assert [m.to for m in run.sinks.by_channel["email"].sent if "Your day" in m.subject].count(
        next(x.email for x in run.w.recipients() if x.user_id == TECH)) == 1
    assert not [r for r in run.rows if r.user_id == MANAGER]    # nothing assigned: no empty digest


def test_digest_does_not_email_people_who_chose_everything():
    run = Run()
    run.w.tickets = [tk(1001)]
    run.w.set_mode(TECH, "email", "everything")
    digest_tick(run, at(7, 5))
    assert [r.channel for r in run.rows if r.user_id == TECH] == ["in_app"]


def test_team_digest_at_shift_start_to_team_channel_without_restricted_tickets():
    run = Run()
    team = uuid4()
    run.w.teams = [TeamInfo(id=team, plant_id=uuid4(), name="Maintenance", members=(TECH,),
                            shifts=({"id": "day", "label": "day shift", "start": "06:00", "end": "14:00"},), tz="UTC")]
    run.w.tickets = [tk(1, "new", team=team, title="Visible job"), tk(2, "new", team=team, restricted=True, title="Secret job"),
                     tk(3, "new", team=uuid4())]
    run.w.set_mode(TECH, "email", "digest")
    digest_tick(run, at(6, 5))
    digest_tick(run, at(6, 8))
    team_rows = [r for r in run.rows if r.kind == "digest" and r.data.get("scope") == "team"]
    assert sorted(r.channel for r in team_rows) == ["email", "slack", "teams"]
    assert all("Secret" not in r.body and "Open 1," in r.body for r in team_rows)
    assert len(run.sinks.by_channel["teams"].sent) == 1


def test_full_tick_runs_the_new_steps_and_old_reports_still_work():
    run = Run()
    assigned(run)
    from schedules_fakes import FakeFacts
    t = Tick(tenant_id=TENANT, now=at(10), repo=run.w, facts=FakeFacts(), sink_factory=run.sinks, app_url=APP,
             events=run.w, signing_key=KEY)
    stats = run_tick(t)
    assert stats.get("events") == 1 and len(run.sinks.by_channel["email"].sent) == 1
    assert not any(k.startswith("error_") for k in stats)
