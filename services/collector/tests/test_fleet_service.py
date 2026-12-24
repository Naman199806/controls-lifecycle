"""Brief 331: the service itself starts the fleet agent (check-ins, health, the offered release), and a broken agent
never stops the reading. SAMPLE data; a mock transport stands in for the API."""
from __future__ import annotations

import json
import secrets
import threading
import time

import httpx
import pytest

from collector import __version__, fleet_start
from collector import service as svc
from collector.config import load_config, parse_config, site_name
from collector.errors import CollectorConfigError

API = "https://api.example.test"
KEY = "sample-" + secrets.token_hex(12)


class Api:
    def __init__(self, broken: bool = False) -> None:
        self.broken, self.seen = broken, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.broken and request.url.path.startswith("/collector/"):
            raise RuntimeError("boom")
        if request.url.path == "/collector/fleet/checkin":
            return httpx.Response(200, json={"release": {"manifest": "{}", "signature": "sample"}})
        if request.url.path == "/jobs/ingest":
            return httpx.Response(202, json={"job_id": "sample-job"})
        return httpx.Response(200, json={"state": "succeeded"})

    def paths(self):
        return [r.url.path for r in self.seen]


@pytest.fixture
def configured(tmp_path, monkeypatch):
    exports = tmp_path / "exports"
    exports.mkdir()
    cfg = tmp_path / "collector.toml"
    cfg.write_text(f'api_url = "{API}"\napi_key_env = "SAMPLE_KEY_VAR"\nfolders = [{json.dumps(str(exports))}]\n'
                   'site = "Sample line 3"\nstable_seconds = 0\nscan_interval_s = 1\n')
    monkeypatch.setenv("SAMPLE_KEY_VAR", KEY)
    return cfg, exports


def wait(predicate, what, seconds=10.0):
    end = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.02)


def serve(cfg, stop):
    t = threading.Thread(target=svc.run_service, args=(cfg, cfg.parent / "api_key.dpapi", None, stop), daemon=True)
    t.start()
    return t


def test_the_service_checks_in_sends_health_and_keeps_the_offer_for_the_updater(configured, monkeypatch):
    cfg, _ = configured
    api = Api()
    monkeypatch.setattr(svc, "_transport", lambda: httpx.MockTransport(api))
    stop = threading.Event()
    t = serve(cfg, stop)
    state = cfg.parent / "collector-state"
    try:
        wait(lambda: (state / "release-offer.json").exists() and (state / "health.json").exists(), "the check-in")
        wait(lambda: "/collector/heartbeat" in api.paths(), "the heartbeat")
    finally:
        stop.set()
        t.join(10)
    assert not t.is_alive()
    checkin = next(r for r in api.seen if r.url.path == "/collector/fleet/checkin")
    assert checkin.headers["x-api-key"] == KEY
    assert json.loads(checkin.content)["site"] == "Sample line 3"
    assert json.loads(checkin.content)["version"] == __version__
    assert json.loads((state / "health.json").read_text())["version"] == __version__


@pytest.mark.parametrize("how", ["the API breaks every agent call", "the agent cannot even start"])
def test_a_broken_agent_never_stops_the_reading(configured, monkeypatch, how):
    cfg, exports = configured
    api = Api(broken=True)
    monkeypatch.setattr(svc, "_transport", lambda: httpx.MockTransport(api))
    if how.endswith("start"):
        monkeypatch.setattr(fleet_start, "api_client", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    (exports / "sample.csv").write_text("catalog_number,quantity\nSAMPLE-1,1\n")
    stop = threading.Event()
    t = serve(cfg, stop)
    try:
        wait(lambda: "/jobs/ingest" in api.paths(), "the upload")
        assert t.is_alive()
    finally:
        stop.set()
        t.join(10)


def test_an_agent_loop_that_dies_is_started_again(monkeypatch):
    stop, calls = threading.Event(), []

    def run(ev):
        calls.append(1)
        if len(calls) < 3:
            raise ValueError("boom")
        ev.set()

    monkeypatch.setattr(fleet_start, "RESTART_S", 0.01)
    fleet_start.keep_running("sample", run, stop)
    assert len(calls) == 3


def test_the_site_is_the_config_name_or_the_computers(configured):
    cfg, _ = configured
    assert load_config(cfg).site == "Sample line 3"
    assert site_name("", node="PLANT-PC_7") == "PLANT-PC_7"
    assert site_name("", node="odd'name!" + "x" * 100) == ("odd-name-" + "x" * 100)[:80]
    assert site_name("", node="") == "collector"
    with pytest.raises(CollectorConfigError, match="site"):
        parse_config({"api_url": API, "api_key_env": "K", "folders": ["."], "site": "bad;site"}, check_folders=False)
