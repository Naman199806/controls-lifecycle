"""Brief 151: the keep-warm workflow pings only during plant hours and stays inside Render's free hours.

Runs the workflow's own window script (extracted from .github/workflows/keep-warm.yml) with a fixed clock,
so the YAML is what is tested. No network.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "keep-warm.yml"


def _zoneinfo_ok() -> bool:
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("America/Chicago")
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _zoneinfo_ok(), reason="no IANA time zone data (pip install tzdata)")


@pytest.fixture(scope="module")
def wf() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _steps(wf):
    return wf["jobs"]["ping"]["steps"]


def _window(wf, now: str, tmp_path, **env) -> dict[str, str]:
    script = next(s for s in _steps(wf) if s.get("id") == "window")["run"]
    out = tmp_path / "out.txt"
    out.write_text("")
    full = {**{k: v for k, v in os.environ.items() if not k.startswith("KEEP_WARM")},
            "GITHUB_OUTPUT": str(out), "KEEP_WARM_NOW": now, **env}
    proc = subprocess.run([sys.executable, "-c", script], env=full, capture_output=True, text=True, check=True)
    vals = dict(line.split("=", 1) for line in out.read_text().splitlines() if line)
    vals["_stdout"] = proc.stdout
    return vals


def test_schedule_runs_every_10_minutes_under_render_15_minute_sleep(wf):
    on = wf.get("on") or wf.get(True)  # PyYAML reads the bare key `on` as True
    crons = [c["cron"] for c in on["schedule"]]
    assert crons == ["*/10 * * * *"]
    assert "workflow_dispatch" in on
    every = int(crons[0].split()[0].split("/")[1])
    assert every < 15  # Render sleeps after 15 idle minutes


def test_defaults_are_5_to_23_in_the_plant_time_zone(wf):
    env = wf["jobs"]["ping"]["env"]
    assert "'5'" in env["KEEP_WARM_START_HOUR"] and "'23'" in env["KEEP_WARM_END_HOUR"]
    assert "America/Chicago" in env["KEEP_WARM_TZ"]


@pytest.mark.parametrize("utc, ping", [
    ("2026-12-10T10:59:00+00:00", "false"),  # 04:59 CST: before the window
    ("2026-12-10T11:00:00+00:00", "true"),   # 05:00 CST: first ping wakes it
    ("2026-12-10T20:00:00+00:00", "true"),   # 14:00 CST
    ("2026-12-11T04:50:00+00:00", "true"),   # 22:50 CST
    ("2026-12-11T05:00:00+00:00", "false"),  # 23:00 CST: let it sleep
    ("2026-07-10T10:00:00+00:00", "true"),   # 05:00 CDT: daylight saving needs no cron edit
    ("2026-07-10T09:59:00+00:00", "false"),  # 04:59 CDT
])
def test_window_follows_plant_local_time(wf, tmp_path, utc, ping):
    assert _window(wf, utc, tmp_path)["ping"] == ping


def test_overnight_window_wraps_midnight(wf, tmp_path):
    env = {"KEEP_WARM_TZ": "Europe/Berlin", "KEEP_WARM_START_HOUR": "22", "KEEP_WARM_END_HOUR": "6"}
    assert _window(wf, "2026-12-10T23:30:00+00:00", tmp_path, **env)["ping"] == "true"   # 00:30 Berlin
    assert _window(wf, "2026-12-10T12:00:00+00:00", tmp_path, **env)["ping"] == "false"  # 13:00 Berlin


def test_monthly_hours_fit_render_free_tier(wf, tmp_path):
    out = _window(wf, "2026-12-10T12:00:00+00:00", tmp_path)
    # (23 - 5) h + 0.25 h idle tail = 18.25 h a day; x 31 days = 565.75 h of 750
    assert float(out["monthly_hours"]) == 565.75
    assert float(out["monthly_hours"]) <= 750
    assert "::warning::" not in out["_stdout"]


def test_all_day_fits_one_service_without_a_warning(wf, tmp_path):
    allday = _window(wf, "2026-12-10T12:00:00+00:00", tmp_path, KEEP_WARM_START_HOUR="0", KEEP_WARM_END_HOUR="24")
    assert allday["ping"] == "true" and float(allday["monthly_hours"]) == 744.0  # 24 x 31
    assert "::warning::" not in allday["_stdout"]


def test_bad_hours_fail_loudly(wf, tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        _window(wf, "2026-12-10T12:00:00+00:00", tmp_path, KEEP_WARM_START_HOUR="25")


def test_ping_step_is_read_only_and_needs_no_secrets(wf):
    ping = next(s for s in _steps(wf) if s.get("name") == "Ping /health")
    assert "curl" in ping["run"] and "/health" in ping["run"]
    assert "-X" not in ping["run"] and "--data" not in ping["run"]
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
    assert wf.get("permissions") == {}
