"""Signature checks, install to a side folder, rollback and blocked windows (brief 302). Sample data, no network."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fleet_host import API, OLD, T0, SampleHost, signed  # noqa: E402

from collector import signing  # noqa: E402
from collector.updater import allow_downgrade  # noqa: E402
from collector.updates import ReleaseError, blocked_now, run_apply, verify_release  # noqa: E402
from collector.updates import manifest  # noqa: E402
from collector.updates.__main__ import main  # noqa: E402
from collector.updates.remote_config import apply_config, write_json  # noqa: E402

PEM, PUB = manifest.generate_key()


@pytest.fixture
def pc(tmp_path):
    program, data = tmp_path / "program", tmp_path / "data"
    (data / "state").mkdir(parents=True)
    host = SampleHost(program, data / "state")
    (program / manifest.KEY_FILE).write_text(PUB)

    def offer(release):
        write_json(data / "state" / "release-offer.json", release)

    def apply(**kw):
        return run_apply(program, data, host, api_url=API, current=OLD, **kw)

    return host, program, data, offer, apply


def test_a_signed_release_is_accepted():
    r = verify_release(signed(PEM, "1.1.0"), PUB, API)
    assert r.version == "1.1.0" and r.url.startswith(API)


@pytest.mark.parametrize("change", [
    lambda o: {**o, "manifest": o["manifest"].replace("1.1.0", "9.9.9")},       # edited after signing
    lambda o: {**o, "signature": "AAAA"},
    lambda o: {**o, "signature": "not base64!"},
    lambda o: {"manifest": o["manifest"]},
    lambda o: signed(manifest.generate_key()[0], "1.1.0"),                        # somebody else's key
])
def test_a_release_that_is_not_signed_by_our_key_is_refused(change):
    with pytest.raises(ReleaseError):
        verify_release(change(signed(PEM, "1.1.0")), PUB, API)


def test_even_a_signed_release_must_download_from_the_api_host_over_https():
    for url in ("https://elsewhere.example/x.exe", "http://api.example.test/x.exe"):
        with pytest.raises(ReleaseError):
            verify_release(signed(PEM, "1.1.0", url=url), PUB, API)


def test_no_public_key_means_no_updates(pc):
    host, program, _, offer, apply = pc
    (program / manifest.KEY_FILE).unlink()
    offer(signed(PEM, "1.1.0"))
    assert apply().status == "failed" and "download" not in host.calls


def test_a_good_release_goes_to_a_side_folder_and_the_old_exe_stays(pc):
    host, program, data, offer, apply = pc
    offer(signed(PEM, "1.1.0"))
    res = apply()
    assert (res.status, res.version) == ("updated", "1.1.0"), res.detail
    assert host.current == program / "versions" / "1.1.0" / "collector.exe" and host.running
    assert (program / "collector.exe").is_file()
    assert not (program / "update-state" / "pending.json").exists()
    assert json.loads((data / "state" / "update-result.json").read_text())["status"] == "updated"


@pytest.mark.parametrize("behaviour", ["silent", "crashes"])
def test_a_bad_release_is_rolled_back_after_five_minutes_and_never_tried_again(pc, behaviour):
    host, program, data, offer, apply = pc
    host.behaviour["1.1.0"] = behaviour
    offer(signed(PEM, "1.1.0"))
    res = apply()
    assert res.status == "rolled_back", res.detail
    assert host.current == host.exe and host.running
    assert (host.clock - T0).total_seconds() == 300
    assert json.loads((data / "state" / "update-result.json").read_text())["status"] == "rolled_back"
    before = len(host.calls)
    again = apply()
    assert again.status == "idle" and "failed here before" in again.detail and len(host.calls) == before


def test_wrong_bytes_are_never_installed(pc):
    host, program, _, offer, apply = pc
    release = signed(PEM, "1.1.0")
    host.downloads[json.loads(release["manifest"])["url"]] = b"SAMPLE-EXE 6.6.6"
    offer(release)
    res = apply()
    assert res.status == "failed" and "sha256" in res.detail
    assert host.current == host.exe and "stop" not in host.calls


def test_an_update_interrupted_by_a_reboot_is_finished_or_undone(pc):
    host, program, _, offer, apply = pc
    host.behaviour["1.1.0"] = "silent"
    offer(signed(PEM, "1.1.0"))
    real_sleep = host.sleep

    def power_cut(seconds):
        real_sleep(seconds)
        raise KeyboardInterrupt

    host.sleep = power_cut
    with pytest.raises(KeyboardInterrupt):
        apply()
    assert (program / "update-state" / "pending.json").exists()
    host.sleep = real_sleep
    res = apply()
    assert res.status == "rolled_back" and host.current == host.exe


def test_nothing_is_installed_in_or_just_before_a_blocked_window(pc):
    host, program, data, offer, apply = pc
    apply_config(data / "state", 1, {"blocked_windows": [{"start": "10:05", "end": "10:30"}]})
    offer(signed(PEM, "1.1.0"))
    res = apply()                                  # 10:00, and the health check could run into 10:05
    assert res.status == "waiting" and "10:05-10:30" in res.detail and "download" not in host.calls
    host.local = datetime(2026, 1, 5, 10, 31)
    assert apply().status == "updated"


def test_blocked_windows_across_midnight_and_by_weekday():
    night = {"start": "22:00", "end": "02:00", "days": [4]}           # Friday night
    assert blocked_now([night], datetime(2026, 1, 9, 23, 0))         # Friday
    assert blocked_now([night], datetime(2026, 1, 10, 1, 0))         # Saturday morning belongs to Friday's window
    assert not blocked_now([night], datetime(2026, 1, 8, 23, 0))     # Thursday
    assert not blocked_now([night], datetime(2026, 1, 9, 21, 50), span_s=300)
    assert blocked_now([night], datetime(2026, 1, 9, 21, 56), span_s=300)


def test_release_tooling_signs_what_the_collector_verifies(tmp_path, capsys):
    assert main(["keygen", "--out", str(tmp_path)]) == 0
    capsys.readouterr()
    m = tmp_path / "manifest.json"
    m.write_text(signed(PEM, "1.2.0")["manifest"])
    assert main(["sign", "--key", str(tmp_path / "release.pem"), str(m)]) == 0
    offer = json.loads(capsys.readouterr().out)
    assert verify_release(offer, (tmp_path / manifest.KEY_FILE).read_text().strip(), API).version == "1.2.0"
    with pytest.raises(FileExistsError):
        main(["keygen", "--out", str(tmp_path)])


# ---- brief 326: downgrades and two keys in the side-folder installer ------------------------------------------------
def test_an_older_signed_release_is_refused_unless_an_admin_allows_it(pc):
    host, program, data, offer, _ = pc
    offer(signed(PEM, "0.9.0"))
    res = run_apply(program, data, host, api_url=API, current=OLD)
    assert res.status == "failed" and "older" in res.detail and "download" not in host.calls
    allow_downgrade(program, "0.9.0")
    res = run_apply(program, data, host, api_url=API, current=OLD)
    assert res.status == "updated", res.detail


def test_the_running_service_exe_decides_the_current_version(pc):
    host, program, data, offer, _ = pc
    offer(signed(PEM, OLD))
    assert run_apply(program, data, host, api_url=API).status == "idle"


def test_the_next_key_works_and_replaces_the_keys_after_a_healthy_install(pc):
    host, program, _, offer, apply = pc
    next_pem, next_pub = manifest.generate_key()
    third = manifest.generate_key()[1]
    (program / manifest.KEY_FILE).write_text(f"{PUB}\n{next_pub}\n")
    offer(signed(next_pem, "1.1.0", keys=[next_pub, third]))
    assert apply().status == "updated"
    assert signing.load_trusted_keys(program) == (next_pub, third)
