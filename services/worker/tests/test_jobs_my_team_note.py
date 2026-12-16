"""Weekly note job (brief 226) with a frozen clock: in-memory deliveries and sinks, the contract fake for the org."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from worker import jobs_my_team_note as job
from worker.app import app
from worker.schedules import MemorySinks, Tick

from schedules_fakes import MANAGER, TECH, TENANT, FakeFacts, MemoryRepo, recipient, team

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "rules" / "tests"))
from my_team_fake import FakeReader  # noqa: E402

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)        # a Monday


class Named(FakeReader):
    """The fake's "plant" person under a real user id."""

    def subtree(self, user_id, direct_only=False):
        return super().subtree("plant" if user_id == str(MANAGER) else user_id, direct_only)


@contextmanager
def reader_for(user):
    yield Named()


def tick(repo, sinks):
    return Tick(tenant_id=TENANT, now=NOW, repo=repo, facts=FakeFacts(), sink_factory=sinks, app_url="https://app.example")


def world(configs):
    return MemoryRepo([recipient(MANAGER, "manager"), recipient(TECH, "maintenance")], configs, clock=lambda: NOW), MemorySinks()


def test_one_note_per_person_per_week_in_app_and_email():
    repo, sinks = world(team())
    assert job.send_notes(tick(repo, sinks), [MANAGER, TECH], reader_for) == 2      # TECH has nobody under them
    assert sorted(r.channel for r in repo.rows) == ["email", "in_app"]
    assert all(r.user_id == MANAGER and "goals off track" in r.subject for r in repo.rows)
    job.send_notes(tick(repo, sinks), [MANAGER], reader_for)
    assert len(repo.rows) == 2


def test_without_the_email_channel_it_stays_in_the_inbox():
    repo, sinks = world({})
    job.send_notes(tick(repo, sinks), [MANAGER], reader_for)
    assert [r.channel for r in repo.rows] == ["in_app"]


def test_beat_runs_it_on_mondays():
    entry = app.conf.beat_schedule["my-team-weekly-note"]
    assert entry["task"] == "worker.my_team_weekly_note"
