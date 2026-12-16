"""onboarding_people (brief 228): schedule, message and that the nudge limit is left to the store."""
from __future__ import annotations

from worker.app import app
from worker.jobs_onboarding import nudge_text


def test_scheduled_and_included():
    assert app.conf.beat_schedule["onboarding-people"]["task"] == "worker.onboarding_people"
    assert "worker.jobs_onboarding" in app.conf.include


def test_the_nudge_names_the_action_and_says_when_it_is_the_last():
    subject, body = nudge_text("https://app.example", "Close a work order from the phone", 1)
    assert subject == "Your first step is waiting: Close a work order from the phone"
    assert body.endswith("https://app.example/welcome") and "last reminder" not in body
    assert "last reminder" in nudge_text("", "x", 2)[1]
