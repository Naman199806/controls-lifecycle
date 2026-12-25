"""The parts of the install rig (brief 337) that do not need Windows. The rest runs in the "Collector installer" workflow."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging" / "rig"))

import net  # noqa: E402
import rig  # noqa: E402


def test_the_rig_refuses_to_run_outside_a_github_runner(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert rig.main(["soak", "--msi", "x.msi", "--out", str(tmp_path / "o.json")]) == 2
    assert "only on a GitHub runner" in capsys.readouterr().err


def test_the_proxy_re_signs_what_passes_and_the_internet_can_be_cut(tmp_path):
    firewall, server = net.Authority("Sample firewall CA", tmp_path), net.Authority("Sample server CA", tmp_path)
    cloud = net.Cloud()
    try:
        web = cloud.https_hello(server.leaf("localhost"))
        proxy = cloud.inspecting_proxy(firewall.leaf, lambda h, p: ("127.0.0.1", p), server.cert_file)

        def get(ca):
            with httpx.Client(proxy=f"http://127.0.0.1:{proxy}", verify=str(ca.cert_file), timeout=10,
                              trust_env=False) as http:
                return http.get(f"https://localhost:{web}/").text

        assert get(firewall) == "ok" and cloud.tunnels == [f"localhost:{web}"]
        with pytest.raises(httpx.ConnectError):
            get(server)                              # the client sees the firewall's certificate, not the server's
        cloud.cut()
        with pytest.raises(httpx.HTTPError):
            get(firewall)
        cloud.restore()
        assert get(firewall) == "ok"
    finally:
        cloud.close()


def test_the_guide_has_the_steps_the_rig_runs_and_they_name_what_it_replaces():
    steps = rig.guide_steps((ROOT / "docs" / "pilot" / "collector-install.md").read_text(encoding="utf-8"))
    assert steps.index("msiexec") < steps.index("configure") < steps.index("doctor") < steps.index("service start")
    assert "-Wait" in steps.splitlines()[0]          # PowerShell does not wait for msiexec by itself
    for example in ("ControlsLifecycleCollector-<version>.msi", "install.log", "D:\\Exports\\Line1",
                    "https://api.example.com", "http://proxy.plant.local:8080", ".\\key.txt"):
        assert rig.fill(steps, {example: "X"}) != steps
    with pytest.raises(ValueError, match="no longer mention"):
        rig.fill(steps, {"not-in-the-guide": "X"})


def test_leftovers_are_only_ours_and_only_new():
    before = {r"C:\ProgramData\Microsoft", r"C:\Windows\Temp\_MEI111"}
    after = before | {r"C:\Program Files\ControlsLifecycle", r"C:\Windows\Temp\_MEI222", r"C:\Windows\Temp\other.log",
                      "service:ControlsLifecycleCollector", "task:Controls Lifecycle Collector Update"}
    assert rig.left_behind(before, after) == sorted([
        r"C:\Program Files\ControlsLifecycle", r"C:\Windows\Temp\_MEI222", "service:ControlsLifecycleCollector",
        "task:Controls Lifecycle Collector Update"])


def test_the_numbers_for_the_guide():
    samples = [{"at_s": i * 60, "memory_mb": 90 + i, "cpu_s": i * 3.0} for i in range(61)]
    out = rig.summarise(samples, cores=4)
    assert out == {"memory_mb_end": 150, "memory_mb_peak": 150, "cpu_percent_of_one_core": 5.0,
                   "cpu_percent_of_machine": 1.2}


def test_unpacked_files_are_added_up_from_the_listing():
    listing = "\t    1500000\tC:\\Windows\\Temp\\_MEI1\\a.dll\r\n  600000  C:\\Windows\\Temp\\_MEI1\\b c.pyd\nnoise\n"
    assert rig.listed_mb(listing) == 2.1


def test_the_profile_windows_keeps_for_the_service_account_is_not_a_leftover():
    profile = "C:\\Windows\\ServiceProfiles\\ControlsLifecycleCollector"
    assert rig.left_behind(set(), {profile}) == []
    assert rig.left_behind(set(), {profile + "\\AppData\\Local\\Temp\\_MEI12"}) != []


def test_the_rig_leaves_even_when_a_thread_and_a_child_never_end(tmp_path):
    pytest.importorskip("psutil")
    script = tmp_path / "stuck.py"
    script.write_text(
        "import atexit, subprocess, sys, threading, time\n"
        f"sys.path.insert(0, {str(Path(rig.__file__).parent)!r})\n"
        "import rig\n"
        "threading.Thread(target=time.sleep, args=(300,)).start()\n"
        "atexit.register(time.sleep, 300)\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
        "rig.leave(7)\n", encoding="utf-8")
    started = time.monotonic()
    # The child holds our output too, so this returns only when both are gone, as on the runner.
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 7, r.stderr
    assert "still running at the end, stopped" in r.stdout and "leaving with 7" in r.stdout
    assert time.monotonic() - started < 30


def test_the_heartbeat_says_where_the_run_is_and_never_fails_it(monkeypatch):
    pytest.importorskip("psutil")
    monkeypatch.delenv("RIG_HEARTBEAT", raising=False)
    beat = rig.Heartbeat()
    beat.step("a sample step")
    assert "a sample step" in beat.text() and len(beat.text()) <= 140
    beat.post("http://127.0.0.1:1/statuses/x", "pending")        # nobody there: no error
