"""Auto-update with rollback (brief 277). A fake host stands in for the network, the service manager and the new exe."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from collector import signing
from collector import updater as up

API = "https://api.example.test"
NOW = lambda: datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)  # noqa: E731
NEW_BYTES = b"MZ new collector 0.2.0"
PEM, PUB = signing.generate_key()          # throwaway, made at run time


def manifest(**over):
    """A signed offer, as the release script makes it."""
    text = json.dumps(fields(**over))
    return {"manifest": text, "signature": signing.sign_manifest(PEM, text)}


def fields(**over):
    m = {"version": "0.2.0", "url": f"{API}/dl/collector-0.2.0.exe", "sha256": hashlib.sha256(NEW_BYTES).hexdigest(), "size": len(NEW_BYTES)}
    return {**m, **over}


class FakeHost:
    def __init__(self, man=None, payload=NEW_BYTES, reported="0.2.0", sig=True, hour=3, start_ok=True, net_error=False):
        self.man, self.payload, self.reported, self.sig, self.hour, self.start_ok, self.net_error = man, payload, reported, sig, hour, start_ok, net_error
        self.state, self.calls = "running", []

    def get_json(self, url):
        self.calls.append(("get", url))
        if self.net_error:
            raise httpx.ConnectError("no route")
        return self.man

    def download(self, url, dest, max_bytes):
        self.calls.append(("download", url))
        if self.net_error:
            raise httpx.ConnectError("no route")
        dest.write_bytes(self.payload)

    def signature_valid(self, exe):
        return self.sig

    def exe_version(self, exe):
        if self.reported is None:
            raise RuntimeError("exit 3")
        return self.reported

    def service_state(self):
        return self.state

    def stop_service(self):
        self.calls.append(("stop",)); self.state = "stopped"

    def start_service(self):
        self.calls.append(("start",))
        self.state = "running"
        # A crashing new build: the service starts, then is found stopped when watched.
        self._crash_after = None if self.start_ok else 1

    def sleep(self, s):
        if getattr(self, "_crash_after", None) is not None:
            self.state = "stopped"

    def local_hour(self):
        return self.hour


@pytest.fixture
def dirs(tmp_path: Path):
    prog, data = tmp_path / "Program", tmp_path / "Data"
    prog.mkdir(); data.mkdir()
    (prog / "collector.exe").write_bytes(b"MZ old collector 0.1.0")
    (prog / signing.KEY_FILE).write_text(PUB)
    (data / "collector.toml").write_text(f'api_url = "{API}"\nfolders = []\n')
    return prog, data


def run(dirs, host, **kw):
    return up.run_update(dirs[0], dirs[1], host, current="0.1.0", now=NOW, **kw)


def events(data: Path):
    return [json.loads(l)["event"] for l in (data / "state" / "update.jsonl").read_text().splitlines()]


def test_newer_release_is_installed_and_the_old_exe_kept(dirs):
    prog, data = dirs
    r = run(dirs, FakeHost(manifest()))
    assert (r.status, r.to_version) == ("updated", "0.2.0")
    assert (prog / "collector.exe").read_bytes() == NEW_BYTES
    assert (prog / "collector.exe.bak").read_bytes() == b"MZ old collector 0.1.0"
    assert events(data)[-1] == "update_updated" and "settled" in events(data)
    assert (data / "collector.toml").exists()                       # config, key and queue are never touched


def test_up_to_date_changes_nothing(dirs):
    h = FakeHost(manifest(version="0.1.0"))
    assert run(dirs, h).status == "up_to_date"
    assert not [c for c in h.calls if c[0] in ("download", "stop")]


def test_wrong_hash_is_refused_before_anything_is_stopped_and_not_retried(dirs):
    prog, data = dirs
    bad = b"MZ tampered 0.2.0!!!!!!"
    h = FakeHost(manifest(size=len(bad)), payload=bad)
    r = run(dirs, h)
    assert r.status == "failed" and "sha256" in r.detail
    assert ("stop",) not in h.calls and (prog / "collector.exe").read_bytes() == b"MZ old collector 0.1.0"
    assert json.loads((data / "state" / "update-blocked.json").read_text())["version"] == "0.2.0"
    h2 = FakeHost(manifest())
    assert run(dirs, h2).status == "skipped" and ("download", f"{API}/dl/collector-0.2.0.exe") not in h2.calls
    h3 = FakeHost(manifest(version="0.2.1"), reported="0.2.1")
    assert run(dirs, h3).status == "updated"                        # a newer release is tried again
    assert not (data / "state" / "update-blocked.json").exists()


def test_the_new_exe_must_start_and_say_the_version_in_the_manifest(dirs):
    assert run(dirs, FakeHost(manifest(), reported=None)).status == "failed"
    r = run(dirs, FakeHost(manifest(version="0.2.2"), reported="0.2.0"))
    assert r.status == "failed" and "says it is" in r.detail


def test_authenticode_is_required_only_when_the_policy_says_so(dirs):
    prog, data = dirs
    assert run(dirs, FakeHost(manifest(), sig=False)).status == "updated"
    (prog / "collector.exe").write_bytes(b"MZ old collector 0.1.0")
    (data / "updater.toml").write_text("require_authenticode = true\n")
    r = run(dirs, FakeHost(manifest(version="0.2.0"), sig=False))
    assert r.status == "failed" and "Authenticode" in r.detail


def test_a_new_version_that_stops_is_rolled_back_and_the_service_restarted(dirs):
    prog, data = dirs
    h = FakeHost(manifest(), start_ok=False)
    r = run(dirs, h)
    assert r.status == "rolled_back"
    assert (prog / "collector.exe").read_bytes() == b"MZ old collector 0.1.0"
    assert h.state == "running"
    assert events(data)[-1] == "update_rolled_back"
    assert json.loads((data / "state" / "update-blocked.json").read_text())["version"] == "0.2.0"


def test_network_trouble_is_retried_later_not_blocked(dirs):
    _, data = dirs
    r = run(dirs, FakeHost(net_error=True))
    assert r.status == "failed" and "manifest" in r.detail
    h = FakeHost(manifest())
    h.download = lambda url, dest, mx: (_ for _ in ()).throw(httpx.ReadTimeout("slow"))
    assert run(dirs, h).status == "failed"
    assert not (data / "state" / "update-blocked.json").exists()


@pytest.mark.parametrize("over,why", [
    ({"url": "http://api.example.test/x.exe"}, "https"),
    ({"url": "https://evil.example.net/x.exe"}, "API host"),
    ({"sha256": "abc"}, "sha256"),
    ({"version": "latest"}, "not a version"),
    ({"size": 0}, "size"),
    ({"size": 10**10}, "size"),
])
def test_manifest_must_be_https_on_the_api_host_and_well_formed(over, why):
    with pytest.raises(up.UpdateError, match=why):
        up.parse_manifest(fields(**over), API)


def test_manifest_missing_fields():
    with pytest.raises(up.UpdateError, match="incomplete"):
        up.parse_manifest({"version": "0.2.0"}, API)


def test_policy_off_and_window(dirs):
    _, data = dirs
    (data / "updater.toml").write_text("enabled = false\n")
    assert run(dirs, FakeHost(manifest())).detail.startswith("auto-update is switched off")
    (data / "updater.toml").write_text("window_start_hour = 1\nwindow_end_hour = 5\n")
    assert run(dirs, FakeHost(manifest(), hour=12)).detail == "outside the update window"
    assert run(dirs, FakeHost(manifest(), hour=3)).status == "updated"


def test_window_wraps_midnight():
    assert up.in_window(23, 22, 4) and up.in_window(2, 22, 4) and not up.in_window(12, 22, 4)
    assert up.in_window(9, 0, 24) and up.in_window(9, 5, 5)


def test_check_only_changes_nothing(dirs):
    prog, _ = dirs
    h = FakeHost(manifest())
    r = run(dirs, h, check_only=True)
    assert "available" in r.detail and (prog / "collector.exe").read_bytes() == b"MZ old collector 0.1.0"
    assert not [c for c in h.calls if c[0] in ("download", "stop")]


def test_unconfigured_collector_is_a_clear_error(tmp_path):
    with pytest.raises(up.UpdateError, match="not set up"):
        up.run_update(tmp_path, tmp_path, FakeHost(manifest()), current="0.1.0", now=NOW)
    assert up.main(["--program-dir", str(tmp_path), "--data-dir", str(tmp_path)]) == 2


def test_versions_compare_numerically():
    assert up.is_newer("0.10.0", "0.9.9") and not up.is_newer("0.1.0", "0.1.0")
