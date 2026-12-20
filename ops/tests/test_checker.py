"""Brief 279: the synthetic checker with an injected HTTP function. No network, synthetic data."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import checker
from alert_hook import StubEmailHook, from_env, SmtpEmailHook

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
LINE = "00000000-0000-0000-0000-0000000000l1"


def iso(**kw):
    return (NOW - timedelta(**kw)).isoformat()


class Fake:
    """Routes by (method, path suffix). Records every call so read-only can be asserted."""

    def __init__(self, over=None):
        self.calls = []
        self.routes = {
            ("POST", "/token?grant_type=password"): (200, {"access_token": "tok-synthetic"}),
            ("GET", "/me"): (200, {"user_id": "u"}),
            ("GET", f"/lines/{LINE}/live"): (200, {"machines": [{"last_seen": iso(minutes=2)}, {"last_seen": iso(minutes=40)}]}),
            ("GET", "/connections"): (200, {"items": [{"status": "on", "last_seen": iso(minutes=3)}, {"status": "off", "last_seen": None}]}),
            ("GET", "/alerts"): (200, {"items": []}),
            ("GET", "/plants"): (200, {"items": []}),
            ("POST", "/admin/health/synthetic"): (201, {}),
        }
        self.routes.update(over or {})

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if url.startswith("https://web.test"):
            return 200, None  # the web app answers every page
        for (m, suffix), resp in self.routes.items():
            if m == method and url.endswith(suffix):
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return 404, None


def healthy_at(minutes: int) -> Fake:
    """Data that is fresh as of NOW + minutes."""
    at = NOW + timedelta(minutes=minutes)
    stamp = (at - timedelta(minutes=1)).isoformat()
    return Fake({("GET", f"/lines/{LINE}/live"): (200, {"machines": [{"last_seen": stamp}]}),
                 ("GET", "/connections"): (200, {"items": [{"status": "on", "last_seen": stamp}]})})


def cfg(tmp_path, **kw):
    base = dict(api_url="https://api.test", web_url="https://web.test", auth_url="https://auth.test",
                anon_key="anon", email="robot@example.test", password="pw-synthetic", line_id=LINE,
                report_token="op-key", state_path=str(tmp_path / "state.json"))
    base.update(kw)
    return checker.Config(**base)


def test_all_pass_when_fresh(tmp_path):
    http = Fake()
    res = checker.run_once(cfg(tmp_path), http, NOW)
    assert all(r.ok for r in res), [(r.name, r.detail) for r in res if not r.ok]
    assert len(res) == 1 + 2 * len(checker.PAGES) and len(checker.PAGES) == 5


def test_only_reads_the_plant_side(tmp_path):
    http = Fake()
    checker.run_cycle(cfg(tmp_path), http, StubEmailHook(out=open(tmp_path / "o", "w")), NOW)
    posts = [(m, u) for m, u, *_ in http.calls if m != "GET"]
    assert posts == [("POST", "https://auth.test/token?grant_type=password"), ("POST", "https://api.test/admin/health/synthetic")]


def test_stale_line_data_fails_and_says_why(tmp_path):
    http = Fake({("GET", f"/lines/{LINE}/live"): (200, {"machines": [{"last_seen": iso(minutes=45)}]})})
    res = {r.name: r for r in checker.run_once(cfg(tmp_path), http, NOW)}
    r = res["Line live view: data is fresh"]
    assert not r.ok and "45 min old" in r.detail


def test_never_reported_machine_fails(tmp_path):
    http = Fake({("GET", f"/lines/{LINE}/live"): (200, {"machines": [{"last_seen": None}]})})
    assert not {r.name: r for r in checker.run_once(cfg(tmp_path), http, NOW)}["Line live view: data is fresh"].ok


def test_stale_connection_fails(tmp_path):
    http = Fake({("GET", "/connections"): (200, {"items": [{"status": "on", "last_seen": iso(hours=2)}]})})
    r = {r.name: r for r in checker.run_once(cfg(tmp_path), http, NOW)}["Connections: data is fresh"]
    assert not r.ok and "1 of 1" in r.detail


def test_http_error_and_exception_are_failed_checks_not_crashes(tmp_path):
    http = Fake({("GET", "/alerts"): (500, None), ("GET", "/plants"): ConnectionError("secret-host.internal refused")})
    res = {r.name: r for r in checker.run_once(cfg(tmp_path), http, NOW)}
    assert res["Alerts: data is fresh"].detail == "HTTP 500"
    assert res["Plants and lines: data is fresh"].detail == "ConnectionError while calling the service"  # no host, no message


def test_web_page_down(tmp_path):
    http = Fake()
    res = checker.run_once(cfg(tmp_path), lambda m, u, h, b: (502, None) if u.startswith("https://web.test") else http(m, u, h, b), NOW)
    assert [r.detail for r in res if r.name.endswith("page opens")] == ["HTTP 502"] * 5


def test_sign_in_failure_stops_everything_and_hides_the_response(tmp_path):
    http = Fake({("POST", "/token?grant_type=password"): (400, {"msg": "no user robot@example.test"})})
    res = checker.run_once(cfg(tmp_path), http, NOW)
    assert len(res) == 1 and not res[0].ok and res[0].detail == "Sign in failed (HTTP 400)"
    assert "robot@example.test" not in res[0].detail


def test_web_check_skipped_without_url(tmp_path):
    res = checker.run_once(cfg(tmp_path, web_url=""), Fake(), NOW)
    assert all(r.ok for r in res) and any("skipped" in r.detail for r in res)


def test_alert_on_first_failure_not_again_then_realert_then_recovery(tmp_path):
    c = cfg(tmp_path)
    hook = StubEmailHook(out=open(tmp_path / "out", "w"))
    bad = Fake({("GET", "/alerts"): (500, None)})
    checker.run_cycle(c, bad, hook, NOW)
    checker.run_cycle(c, bad, hook, NOW + timedelta(minutes=5))
    assert len(hook.sent) == 1 and "failing" in hook.sent[0][0] and "Alerts" in hook.sent[0][1]
    checker.run_cycle(c, bad, hook, NOW + timedelta(minutes=31))
    assert len(hook.sent) == 2
    checker.run_cycle(c, healthy_at(40), hook, NOW + timedelta(minutes=40))
    assert len(hook.sent) == 3 and "recovered" in hook.sent[2][0]
    checker.run_cycle(c, healthy_at(45), hook, NOW + timedelta(minutes=45))
    assert len(hook.sent) == 3


def test_report_body_has_checks_and_alert_flag(tmp_path):
    http = Fake({("GET", "/alerts"): (500, None)})
    checker.run_cycle(cfg(tmp_path), http, StubEmailHook(out=open(tmp_path / "o", "w")), NOW)
    m, u, h, body = next(c for c in http.calls if c[1].endswith("/admin/health/synthetic"))
    assert h["Authorization"] == "Bearer op-key" and body["alerted"] is True
    assert {c["name"] for c in body["checks"]} >= {"Sign in", "Alerts: data is fresh"}
    assert not any("tok-synthetic" in json.dumps(c) for c in body["checks"])


def test_broken_hook_and_unreachable_report_do_not_stop_the_run(tmp_path):
    class Broken:
        def send(self, s, b):
            raise OSError("relay down")

    http = Fake({("GET", "/alerts"): (500, None), ("POST", "/admin/health/synthetic"): OSError("down")})
    res = checker.run_cycle(cfg(tmp_path), http, Broken(), NOW)
    assert res and not all(r.ok for r in res)
    assert checker.report(cfg(tmp_path, report_token=""), http, res, False) is False


def test_stub_hook_writes_a_log_and_env_chooses_the_hook(tmp_path):
    log = tmp_path / "alerts.jsonl"
    h = from_env({"SYNTHETIC_ALERT_LOG": str(log)})
    assert isinstance(h, StubEmailHook)
    h.out = open(tmp_path / "o", "w")
    h.send("subject", "body")
    assert json.loads(log.read_text().splitlines()[0])["subject"] == "subject"
    assert isinstance(from_env({"SYNTHETIC_SMTP_HOST": "smtp.test", "SYNTHETIC_ALERT_TO": "team@example.test"}), SmtpEmailHook)


def test_config_from_env_and_missing_settings(monkeypatch, capsys):
    c = checker.Config.from_env({"SYNTHETIC_API_URL": "https://api.test/", "SYNTHETIC_LINE_ID": "x"})
    assert c.api_url == "https://api.test" and c.line_id == "x"
    for k in ("SYNTHETIC_API_URL", "SYNTHETIC_AUTH_URL", "SYNTHETIC_EMAIL", "SYNTHETIC_PASSWORD", "SYNTHETIC_LINE_ID"):
        monkeypatch.delenv(k, raising=False)
    assert checker.main([]) == 2 and "Missing settings" in capsys.readouterr().err
