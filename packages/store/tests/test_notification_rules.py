"""Brief 204: preference resolution, quiet hours, digests, messages, unsubscribe tokens. No database."""
from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest

from store import notification_rules as r

ME, YOU, BOSS = uuid4(), uuid4(), uuid4()
APP = "https://app.example"


def ev(**kw):
    base = dict(event_type="ticket_assigned", title="Filler 2 jam", link="/tickets/1042", assigned_to=(ME,),
                audience=(YOU,))
    base.update(kw)
    return r.Event(**base)


def test_in_app_is_always_sent_even_when_quiet_or_digest():
    assert r.decide(ev(), ME, "in_app", "digest", quiet=True).action == "send"


def test_not_concerned_is_skipped():
    assert r.decide(ev(), BOSS, "email", "everything").action == "skip"


@pytest.mark.parametrize("mode,who,want", [
    ("everything", ME, "send"), ("everything", YOU, "send"),
    ("assigned", ME, "send"), ("assigned", YOU, "digest"),
    ("digest", ME, "digest"), ("off", ME, "skip"),
])
def test_modes(mode, who, want):
    assert r.decide(ev(), who, "email", mode).action == want


def test_assigned_mode_still_gets_escalations():
    assert r.decide(ev(escalation=True, event_type="ticket_escalated"), YOU, "email", "assigned").action == "send"


def test_quiet_hours_hold_outside_channels_only():
    assert r.decide(ev(), ME, "email", "everything", quiet=True).action == "hold"
    assert r.decide(ev(), ME, "sms", "everything", quiet=True).action == "hold"
    assert r.decide(ev(), ME, "in_app", "everything", quiet=True).action == "send"


def test_urgent_safety_ignores_quiet_only_when_the_plant_says_so():
    e = ev(urgent=True, event_type="safety_alert")
    assert r.decide(e, ME, "sms", "everything", quiet=True).action == "hold"
    assert r.decide(e, ME, "sms", "everything", quiet=True, safety_ignores_quiet=True).action == "send"
    # a plant setting never makes a non-urgent item break quiet hours
    assert r.decide(ev(), ME, "sms", "everything", quiet=True, safety_ignores_quiet=True).action == "hold"


def test_default_modes_ping_only_email_assigned():
    assert r.mode_for({}, "email") == "assigned"
    assert r.mode_for({}, "sms") == "off"
    assert r.mode_for({"sms": "everything"}, "sms") == "everything"


def test_restricted_says_only_that_everywhere():
    e = ev(restricted=True, title="Operator injured at press 4")
    for ch in ("email", "teams", "slack", "sms", "in_app"):
        subject, body = r.render(e, ch, ME, APP)
        assert "injured" not in subject + body and r.RESTRICTED_TEXT in subject
        assert "/tickets/1042" in body


def test_sms_is_title_and_link_within_160():
    e = ev(title="x" * 400)
    _, body = r.render(e, "sms", ME, APP)
    assert len(body) <= r.SMS_MAX and body.endswith("https://app.example/tickets/1042")


def test_sms_short_title_keeps_title_and_link():
    _, body = r.render(ev(), "sms", ME, APP)
    assert body == "Filler 2 jam https://app.example/tickets/1042"


def test_email_has_unsubscribe_line_and_reason():
    subject, body = r.render(ev(), "email", ME, APP, "https://app.example/u?t=abc")
    assert subject == "Assigned to you: Filler 2 jam"
    assert "https://app.example/u?t=abc" in body and "https://app.example/tickets/1042" in body


def test_backoff_grows_and_caps():
    assert [r.backoff(i) for i in (1, 2, 3, 4, 9)] == [timedelta(minutes=1), timedelta(minutes=5),
                                                       timedelta(minutes=30), timedelta(hours=2), timedelta(hours=2)]


def t(n, status="in_progress", due=None, who=(ME,), restricted=False, title="Job"):
    return r.DigestTicket(number=n, title=title, status=status, due_on=due, assignees=who, restricted=restricted)


def test_person_digest_counts_open_overdue_waiting():
    today = date(2026, 12, 14)
    tickets = [t(1001, due=today - timedelta(days=1)), t(1002, "todo"), t(1003, "done"), t(1004, who=(YOU,)),
               t(1005, "new", due=today)]
    d = r.build_person_digest(ME, tickets, today, signoffs_waiting=2, line_book=["Filler 2 setpoint"])
    assert d.data["counts"] == {"open": 3, "overdue": 1, "waiting_for_you": 4, "line_book_to_acknowledge": 1}
    assert "Filler 2 setpoint" in d.body and "#1001" in d.body and not d.empty


def test_digest_hides_restricted_titles_and_empty_is_detected():
    d = r.build_person_digest(ME, [t(1001, due=date(2026, 1, 1), restricted=True, title="secret")], date(2026, 12, 14))
    assert "secret" not in d.body and "restricted" in d.body
    assert r.build_person_digest(ME, [], date(2026, 12, 14)).empty


def test_team_digest():
    today = date(2026, 12, 14)
    d = r.build_team_digest("Maintenance", "night shift", [t(1, "new"), t(2, due=today - timedelta(days=2)), t(3, "done")],
                            today)
    assert d.data["counts"] == {"open": 2, "overdue": 1, "not_started": 1}
    assert d.subject.startswith("Maintenance, night shift")


def test_unsubscribe_token_round_trip_and_tamper():
    tenant = uuid4()
    tok = r.sign_unsubscribe("s3cret", tenant, ME)
    assert r.verify_unsubscribe("s3cret", tok) == (tenant, ME, "email")
    assert r.verify_unsubscribe("s3cret", r.sign_unsubscribe("s3cret", tenant, ME, "sms")) == (tenant, ME, "sms")
    assert r.verify_unsubscribe("other", tok) is None
    assert len(tok) < 80
    assert r.verify_unsubscribe("s3cret", tok[:-3] + ("AAA" if not tok.endswith("AAA") else "BBB")) is None
    other = r.sign_unsubscribe("s3cret", tenant, uuid4())
    assert r.verify_unsubscribe("s3cret", other)[1] != ME
    for junk in ("", "abc", "a.b", tok[:-4], tok + "xy"):
        assert r.verify_unsubscribe("s3cret", junk) is None
    with pytest.raises(ValueError):
        r.sign_unsubscribe("", tenant, ME)
