"""Signed updates for the installed updater (brief 326). Keys are made at run time; nothing here is a real key. SAMPLE data."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collector import signing
from collector import updater as up

API = "https://api.example.test"
NOW = lambda: datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc)  # noqa: E731
CURRENT_PEM, CURRENT = signing.generate_key()
NEXT_PEM, NEXT = signing.generate_key()


def body(version: str) -> bytes:
    return f"SAMPLE-EXE {version}".encode()


def offer(version="0.2.0", pem=CURRENT_PEM, **extra):
    doc = {"version": version, "url": f"{API}/dl/collector.exe", "sha256": hashlib.sha256(body(version)).hexdigest(),
           "size": len(body(version)), **extra}
    text = json.dumps(doc)
    return {"manifest": text, "signature": signing.sign_manifest(pem, text)}


class Host:
    def __init__(self, release=None, payload=None):
        self.release, self.state, self.calls = release, "running", []
        version = json.loads(release["manifest"] if "manifest" in (release or {}) else "{}").get("version", "0.2.0")
        self.payload = payload if payload is not None else body(version)
        self.cut: str | None = None          # the step at which the power goes

    def _step(self, name):
        self.calls.append(name)
        if self.cut == name:
            raise KeyboardInterrupt

    def get_json(self, url):
        self._step("get")
        return self.release

    def download(self, url, dest, max_bytes):
        dest.write_bytes(self.payload[: len(self.payload) // 2])
        self._step("download")
        dest.write_bytes(self.payload)

    def signature_valid(self, exe):
        return False                          # CI builds have no Authenticode signature

    def exe_version(self, exe):
        return exe.read_bytes().decode().split()[1]

    def service_state(self):
        return self.state

    def stop_service(self):
        self.state = "stopped"
        self._step("stop")

    def start_service(self):
        self._step("start")
        self.state = "running"

    def sleep(self, seconds):
        self._step("sleep")

    def local_hour(self):
        return 3


@pytest.fixture
def pc(tmp_path: Path):
    prog, data = tmp_path / "Program", tmp_path / "Data"
    prog.mkdir()
    (data / "state").mkdir(parents=True)
    (prog / "collector.exe").write_bytes(body("0.1.0"))
    (prog / signing.KEY_FILE).write_text(f"# SAMPLE keys made by the test\n{CURRENT}\n{NEXT}\n")
    (data / "collector.toml").write_text(f'api_url = "{API}"\nfolders = []\n')
    return prog, data


def run(pc, host, **kw):
    return up.run_update(pc[0], pc[1], host, now=NOW, **kw)


def installed(pc) -> bytes:
    return (pc[0] / "collector.exe").read_bytes()


def reported(pc) -> dict:
    f = pc[1] / "state" / "update-result.json"
    return json.loads(f.read_text()) if f.exists() else {}


def test_good_release_is_installed_by_default_without_any_settings_file(pc):
    assert up.load_policy(pc[1], pc[0]).require_signature is True
    r = run(pc, Host(offer()))
    assert (r.status, r.to_version) == ("updated", "0.2.0"), r.detail
    assert installed(pc) == body("0.2.0") and reported(pc)["status"] == "updated"


def _edited(o):
    return {**o, "manifest": o["manifest"].replace("0.2.0", "9.9.9")}


@pytest.mark.parametrize("release,why", [
    (_edited(offer()), "signature does not match"),                             # tampered manifest
    (offer(pem=signing.generate_key()[0]), "signature does not match"),         # wrong key
    ({"manifest": offer()["manifest"]}, "signature"),                           # no signature
    (json.loads(offer()["manifest"]), "signature"),                             # the old unsigned shape
], ids=["edited", "wrong-key", "no-signature", "unsigned"])
def test_a_release_not_signed_by_our_key_is_refused_and_the_reason_reported(pc, release, why):
    host = Host(release, payload=body("0.2.0"))
    r = run(pc, host)
    assert r.status == "failed" and r.detail.startswith("refused:") and why in r.detail
    assert installed(pc) == body("0.1.0") and host.state == "running"
    assert "download" not in host.calls and "stop" not in host.calls
    assert reported(pc)["status"] == "failed" and why in reported(pc)["detail"]


def test_a_tampered_file_is_refused(pc):
    host = Host(offer(), payload=b"SAMPLE-EXE 6.6.6")
    r = run(pc, host)
    assert r.status == "failed" and "sha256" in r.detail and installed(pc) == body("0.1.0") and "stop" not in host.calls


def test_no_public_key_means_no_update(pc):
    (pc[0] / signing.KEY_FILE).write_text("# no key yet\n")
    r = run(pc, Host(offer()))
    assert r.status == "failed" and "public key" in r.detail and installed(pc) == body("0.1.0")


def test_the_data_folder_cannot_switch_signature_checks_off(pc):
    """The service account can write the data folder; only an administrator can write the program folder."""
    (pc[1] / "updater.toml").write_text("require_signature = false\n")
    unsigned = json.loads(offer()["manifest"])
    assert run(pc, Host(unsigned, payload=body("0.2.0"))).status == "failed"
    (pc[0] / "updater.toml").write_text("require_signature = false\n")
    assert run(pc, Host(unsigned, payload=body("0.2.0"))).status == "updated"


def test_authenticode_is_its_own_opt_in(pc):
    (pc[1] / "updater.toml").write_text("require_authenticode = true\n")
    r = run(pc, Host(offer()))
    assert r.status == "failed" and "Authenticode" in r.detail


# --- downgrades ------------------------------------------------------------------------------------
def test_an_older_signed_release_is_refused(pc):
    (pc[0] / "collector.exe").write_bytes(body("0.3.0"))
    host = Host(offer("0.2.0"))
    r = run(pc, host)
    assert r.status == "failed" and "older than the installed 0.3.0" in r.detail and "download" not in host.calls


def test_the_installed_exe_decides_the_version_not_the_updater(pc):
    """The updater exe is not replaced by an update, so its own version says nothing about the collector."""
    (pc[0] / "collector.exe").write_bytes(body("0.2.0"))
    assert run(pc, Host(offer("0.2.0"))).status == "up_to_date"


def test_a_broken_installed_exe_does_not_open_the_way_to_an_older_release(pc):
    assert run(pc, Host(offer("0.3.0"))).status == "updated"
    (pc[0] / "collector.exe").write_bytes(b"garbage")
    r = run(pc, Host(offer("0.2.0")))
    assert r.status == "failed" and "older" in r.detail


def test_an_admin_allows_exactly_one_older_version(pc):
    (pc[0] / "collector.exe").write_bytes(body("0.3.0"))
    up.allow_downgrade(pc[0], "0.2.0")
    assert run(pc, Host(offer("0.1.5"))).status == "failed"                    # not the allowed one
    r = run(pc, Host(offer("0.2.0")))
    assert r.status == "updated", r.detail
    assert installed(pc) == body("0.2.0") and up.allowed_downgrade(pc[0]) is None      # used once
    again = run(pc, Host(offer("0.3.0")))                                      # it does not bounce straight back
    assert again.status == "skipped" and installed(pc) == body("0.2.0")
    assert run(pc, Host(offer("0.4.0"))).status == "updated"


def test_a_downgrade_is_allowed_from_the_command_line_and_from_a_release_file(pc, tmp_path):
    assert up.main(["--program-dir", str(pc[0]), "--data-dir", str(pc[1]), "--allow-version", "0.2.0"]) == 0
    assert up.allowed_downgrade(pc[0]) == "0.2.0"
    assert up.main(["--program-dir", str(pc[0]), "--data-dir", str(pc[1]), "--allow-version", "latest"]) == 2
    f = tmp_path / "offer.json"
    f.write_text(json.dumps(offer("0.2.0")))
    (pc[0] / "collector.exe").write_bytes(body("0.3.0"))
    host = Host(None, payload=body("0.2.0"))
    assert run(pc, host, release_file=f).status == "updated" and "get" not in host.calls


def test_the_offer_left_by_the_fleet_agent_is_used_and_still_verified(pc):
    (pc[1] / "state" / "release-offer.json").write_text(json.dumps(offer()))
    host = Host(None, payload=body("0.2.0"))
    assert run(pc, host).status == "updated" and "get" not in host.calls


# --- key replacement -------------------------------------------------------------------------------
def test_the_next_key_is_trusted_and_a_signed_release_replaces_the_keys(pc):
    new_pem, new = signing.generate_key()
    assert run(pc, Host(offer("0.2.0", pem=NEXT_PEM, keys=[NEXT, new]))).status == "updated"
    assert signing.load_trusted_keys(pc[0]) == (NEXT, new)
    old = run(pc, Host(offer("0.3.0", pem=CURRENT_PEM)))                        # the leaked key is out
    assert old.status == "failed" and "signature" in old.detail
    assert run(pc, Host(offer("0.3.0", pem=new_pem))).status == "updated"


@pytest.mark.parametrize("keys", [[], ["not a key"], [NEXT, CURRENT, NEXT], "x"], ids=["none", "junk", "three", "text"])
def test_a_bad_replacement_key_list_is_refused(pc, keys):
    r = run(pc, Host(offer("0.2.0", keys=keys)))
    assert r.status == "failed" and signing.load_trusted_keys(pc[0]) == (CURRENT, NEXT)


def test_a_release_cannot_drop_the_key_that_signed_it(pc):
    r = run(pc, Host(offer("0.2.0", keys=[signing.generate_key()[1]])))
    assert r.status == "failed" and signing.load_trusted_keys(pc[0]) == (CURRENT, NEXT)


def test_keys_are_not_replaced_by_a_release_that_was_rolled_back(pc):
    host = Host(offer("0.2.0", keys=[CURRENT, signing.generate_key()[1]]))

    def crash(seconds):
        host.state = "stopped"

    host.sleep = crash
    assert run(pc, host).status == "rolled_back"
    assert signing.load_trusted_keys(pc[0]) == (CURRENT, NEXT)


# --- power loss ------------------------------------------------------------------------------------
@pytest.mark.parametrize("step", ["download", "stop", "start", "sleep"])
def test_power_loss_half_way_leaves_a_working_collector_and_the_next_run_finishes(pc, step):
    host = Host(offer())
    host.cut = step
    with pytest.raises(KeyboardInterrupt):
        run(pc, host)
    after = Host(offer())
    after.state = "stopped"                                                    # the PC has just booted
    first = run(pc, after)
    if first.status != "updated":
        assert installed(pc) == body("0.1.0")
        assert run(pc, Host(offer())).status == "updated"
    assert installed(pc) == body("0.2.0")


def test_power_loss_between_the_two_renames_restores_the_old_exe(pc, monkeypatch):
    real, seen = up.os.replace, []

    def cut(src, dst):
        if Path(dst) == pc[0] / "collector.exe" and not seen:
            seen.append(1)
            raise KeyboardInterrupt
        real(src, dst)

    monkeypatch.setattr(up.os, "replace", cut)
    with pytest.raises(KeyboardInterrupt):
        run(pc, Host(offer()))
    assert not (pc[0] / "collector.exe").exists()
    monkeypatch.setattr(up.os, "replace", real)
    host = Host(offer())
    host.state = "stopped"
    r = up.recover_update(pc[0], pc[1], host, now=NOW)
    assert r is not None and "interrupted" in r.detail
    assert installed(pc) == body("0.1.0") and host.state == "running"
    assert up.recover_update(pc[0], pc[1], host, now=NOW) is None               # once is enough
