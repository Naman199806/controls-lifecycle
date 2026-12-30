"""Brief 322: /admin/health says when raw-reading retention is behind. Synthetic sample tenants, no database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api.core import tenant_health as th

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
QUIET = {"requests": 0, "errors": 0, "error_rate": 0.0, "slowest": []}


def health(retention):
    return th.tenant_health({"id": "t1", "name": "Sample Co"}, [], None, False, QUIET, 0, NOW, retention=retention)


def held(age: timedelta, raw_days=30, default_rows=0):
    return {"raw_days": raw_days, "oldest": NOW - age, "default_rows": default_rows}


def test_within_the_setting_is_ok_and_says_both_numbers():
    h = health(held(timedelta(days=12, hours=5)))
    assert h["status"] == "ok" and h["parts"]["retention"]["status"] == "ok"
    assert h["parts"]["retention"]["line"] == "Oldest raw reading is 12 days old; the setting is 30 days."
    assert h["retention"] == {"raw_days": 30, "oldest_reading": NOW - timedelta(days=12, hours=5), "default_rows": 0}


def test_one_daily_run_of_slack_then_red():
    assert health(held(timedelta(days=31, hours=1)))["parts"]["retention"]["status"] == "ok"
    h = health(held(timedelta(days=33), default_rows=4))
    assert h["status"] == "bad" and h["parts"]["retention"]["status"] == "bad"
    assert h["parts"]["retention"]["line"] == (
        "Retention is behind: oldest raw reading is 33 days old; the setting is 30 days. 4 rows in the default partition.")


def test_no_readings_and_unreadable():
    h = health({"raw_days": 30, "oldest": None, "default_rows": 0})
    assert h["status"] == "ok" and h["parts"]["retention"]["line"] == "No raw readings held."
    h = health(None)
    assert h["parts"]["retention"]["status"] == "unknown" and h["retention"]["raw_days"] is None


def test_live_values_past_the_setting_turn_it_red_and_are_the_oldest_shown():
    """Brief 376: ``live_oldest`` is only there when a live value is past the setting by more than the slack."""
    late = NOW - timedelta(days=33)
    h = health({**held(timedelta(days=2)), "live_oldest": late})
    assert h["parts"]["retention"] == {
        "status": "bad", "line": "Retention is behind: oldest live value is 33 days old; the setting is 30 days."}
    assert h["retention"]["oldest_reading"] == late
    assert health({**held(timedelta(days=2)), "live_oldest": None})["status"] == "ok"
    one = health({"raw_days": 1, "oldest": None, "default_rows": 0, "live_oldest": NOW - timedelta(days=3)})
    assert one["parts"]["retention"]["line"].endswith("the setting is 1 day.")
