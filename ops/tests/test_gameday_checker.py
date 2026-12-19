"""Brief 279 game day, checker side: the incidents the synthetic checker must see and say out loud."""
from __future__ import annotations

from datetime import timedelta

import checker
from alert_hook import StubEmailHook
from test_checker import LINE, NOW, Fake, cfg, healthy_at, iso


def test_drill_stale_page_data(tmp_path):
    http = Fake({("GET", f"/lines/{LINE}/live"): (200, {"machines": [{"last_seen": iso(minutes=50)}]})})
    hook = StubEmailHook(out=open(tmp_path / "o", "w"))
    checker.run_cycle(cfg(tmp_path), http, hook, NOW)
    assert len(hook.sent) == 1 and "Line live view: data is fresh" in hook.sent[0][1] and "50 min old" in hook.sent[0][1]


def test_drill_sign_in_fails(tmp_path):
    http = Fake({("POST", "/token?grant_type=password"): (401, {"error": "bad credentials for robot@example.test"})})
    hook = StubEmailHook(out=open(tmp_path / "o", "w"))
    checker.run_cycle(cfg(tmp_path), http, hook, NOW)
    assert len(hook.sent) == 1 and "Sign in failed (HTTP 401)" in hook.sent[0][1]
    assert "robot@example.test" not in hook.sent[0][1] and "bad credentials" not in hook.sent[0][1]


def test_drill_checker_silent_alert_path_survives_a_dead_relay(tmp_path):
    class Dead:
        def send(self, s, b):
            raise OSError("relay down")

    http = Fake({("GET", "/alerts"): (500, None)})
    results = checker.run_cycle(cfg(tmp_path), http, Dead(), NOW)
    assert any(not r.ok for r in results)  # the run still completes and still reports to /admin/health
    assert any(c[1].endswith("/admin/health/synthetic") for c in http.calls)
    checker.run_cycle(cfg(tmp_path), healthy_at(10), StubEmailHook(out=open(tmp_path / "o", "w")), NOW + timedelta(minutes=10))
