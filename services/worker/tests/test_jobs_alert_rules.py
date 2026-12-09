"""Line-owner alert evaluation (brief 129), pure part: saved rules over role defaults, one plan per line. No database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from store import alerts as repo

from worker import jobs_alert_rules as job

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
LINE, OWNER, BACKUP = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
OTHER_LINE, OTHER_OWNER = uuid.uuid4(), uuid.uuid4()


def inputs(rules=(), facts=(), existing=()):
    return repo.EvalInputs(
        tenant_id=uuid.uuid4(),
        stewards=(repo.StewardFact(LINE, OWNER, "owner", "Olga", None, None),
                  repo.StewardFact(LINE, BACKUP, "backup", "Ben", None, None),
                  repo.StewardFact(OTHER_LINE, OTHER_OWNER, "owner", "Otto", None, None)),
        rules=tuple(rules), facts=tuple(facts), existing=tuple(existing))


def down(line=LINE, minutes=40.0, key="downtime:1"):
    return repo.FactRow("line_down", line, key, minutes, None, NOW - timedelta(minutes=5), "Line down", "jam", "/incidents/1")


def test_defaults_apply_when_nothing_is_saved():
    p = job.plan_tenant(inputs(facts=[down()]), NOW)
    assert [(s.recipient, s.kind) for s in p.sends] == [(str(OWNER), "line_down")]


def test_a_saved_rule_overrides_the_default():
    rule = repo.AlertRule(uuid.uuid4(), LINE, OWNER, "line_down", 60.0, True, "push", None, None, 0, 15, 10)
    assert job.plan_tenant(inputs(rules=[rule], facts=[down()]), NOW).sends == []
    off = repo.AlertRule(uuid.uuid4(), LINE, OWNER, "line_down", 10.0, False, "push", None, None, 0, 15, 10)
    assert job.plan_tenant(inputs(rules=[off], facts=[down()]), NOW).sends == []


def test_lines_are_planned_separately():
    p = job.plan_tenant(inputs(facts=[down(OTHER_LINE, key="downtime:2")]), NOW)
    assert [s.recipient for s in p.sends] == [str(OTHER_OWNER)]
    assert job.plan_tenant(inputs(facts=[down(uuid.uuid4())]), NOW).sends == []      # a line nobody stewards


def test_escalation_flows_through_the_job_inputs():
    old = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=16), False, False, False)
    p = job.plan_tenant(inputs(existing=[old]), NOW)
    assert [(s.recipient, s.escalated_from) for s in p.sends] == [(str(BACKUP), "downtime:1")]


def test_push_provider_default_is_inbox_only(monkeypatch):
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    assert isinstance(job.push_provider(), job.NullPush)
