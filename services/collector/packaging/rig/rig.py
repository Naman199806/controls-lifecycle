#!/usr/bin/env python3
"""Install the built collector on a real Windows machine and put it through a pilot's life (brief 337).

    python packaging/rig/rig.py lifecycle --msi M.msi --v2 v2.exe --v3 broken.exe --out report.json
    python packaging/rig/rig.py soak      --msi M.msi --minutes 60 --out soak.json

It INSTALLS A SERVICE, edits the hosts file and the certificate store, and turns the virus scanner on: it runs only on a
throwaway GitHub runner (GITHUB_ACTIONS=true) and refuses anywhere else. Everything it talks to is on the same machine
(stand.py) and holds sample data. Release and certificate keys are made for the run and thrown away.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

GUIDE_MARK = "<!-- install-test:steps -->"
SERVICE = "ControlsLifecycleCollector"
TASK = "Controls Lifecycle Collector Update"
SAMPLE_L5X = HERE.parents[3] / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"


# ---- pure parts (tested on every platform) --------------------------------------------------------
def guide_steps(text: str) -> str:
    """The PowerShell block the install guide marks as the one this rig runs."""
    found = re.search(re.escape(GUIDE_MARK) + r"\s*\n\s*```powershell\n(.*?)\n\s*```", text, re.S)
    if not found:
        raise ValueError(f"the guide has no {GUIDE_MARK} block")
    return "\n".join(line.strip() for line in found.group(1).splitlines())


def fill(steps: str, values: dict[str, str]) -> str:
    """The guide's examples replaced by this run's values. A value the guide no longer mentions is an error."""
    for example, real in values.items():
        if example not in steps:
            raise ValueError(f"the guide's steps no longer mention {example}")
        steps = steps.replace(example, real)
    return steps


def left_behind(before: set[str], after: set[str]) -> list[str]:
    """What an uninstall left that was not there before and is ours."""
    ours = re.compile(r"controlslifecycle|controls lifecycle|collector|[\\/]_MEI\d+", re.I)
    # Windows' own profile for the service account: its registry hive stays loaded until a restart, so no uninstall
    # can remove it. The guide says so (section 8).
    windows_own = re.compile(r"[\\/]ServiceProfiles[\\/]ControlsLifecycleCollector$", re.I)
    return sorted(p for p in after - before if ours.search(p) and not windows_own.search(p))


def listed_mb(listing: str) -> float:
    """The size of what a ``robocopy /L /BYTES /FP`` listing names: lines of size and full path."""
    sizes = (re.match(r"\s*(\d+)\s+\S", line) for line in listing.splitlines())
    return round(sum(int(m.group(1)) for m in sizes if m) / 1e6, 1)


def summarise(samples: list[dict[str, float]], cores: int) -> dict[str, float]:
    """Memory and CPU from readings of {at_s, memory_mb, cpu_s}; CPU is averaged over the second half."""
    half = samples[len(samples) // 2:]
    wall = half[-1]["at_s"] - half[0]["at_s"]
    cpu = (half[-1]["cpu_s"] - half[0]["cpu_s"]) / wall * 100 if wall else 0.0
    return {"memory_mb_end": round(samples[-1]["memory_mb"]), "memory_mb_peak": round(max(s["memory_mb"] for s in samples)),
            "cpu_percent_of_one_core": round(cpu, 1), "cpu_percent_of_machine": round(cpu / cores, 1)}


# ---- the machine ----------------------------------------------------------------------------------
def ps(script: str, *, check: bool = True, timeout: float = 600.0) -> subprocess.CompletedProcess:
    wrapped = ("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; $global:LASTEXITCODE=0\n"
               + script + "\nexit $LASTEXITCODE")
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as f:
        f.write(wrapped)
    try:
        r = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-File", f.name], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    finally:
        os.unlink(f.name)
    if check and r.returncode:
        raise AssertionError(f"PowerShell failed ({r.returncode}):\n{script}\n{r.stdout}\n{r.stderr}")
    return r


def q(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


class Pc:
    """The plant PC: where the collector installs itself."""

    def __init__(self) -> None:
        pf, pd = Path(os.environ["ProgramFiles"]), Path(os.environ["ProgramData"])
        self.program = pf / "ControlsLifecycle" / "Collector"
        self.data = pd / "ControlsLifecycle" / "Collector"
        self.exe = self.program / "collector.exe"

    def run(self, *args: str, check: bool = True, stdin: Optional[str] = None) -> subprocess.CompletedProcess:
        r = subprocess.run([str(self.exe), *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", input=stdin, timeout=300)
        if check and r.returncode:
            raise AssertionError(f"collector {' '.join(args)} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def version(self) -> str:
        return self.run("--version").stdout.strip()

    def service_state(self) -> str:
        return ps(f"(Get-Service {SERVICE} -ErrorAction SilentlyContinue).Status", check=False).stdout.strip()

    def wait_running(self, why: str) -> None:
        from stand import until

        until(lambda: self.service_state() == "Running", 180, why, every=3)

    def lines(self, name: str) -> str:
        path = self.data / "state" / name
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def msi(self, action: str, msi: Path, *extra: str) -> float:
        log = Path(tempfile.gettempdir()) / f"msi-{action.strip('/')}.log"
        started = time.monotonic()
        p = subprocess.run(["msiexec.exe", action, str(msi), "/qn", "/norestart", "/l*v", str(log), *extra], timeout=600)
        assert p.returncode == 0, f"msiexec {action} exit {p.returncode}:\n{log.read_text('utf-16', 'replace')[-6000:]}"
        return round(time.monotonic() - started, 1)

    def snapshot(self) -> set[str]:
        """Folders, services, tasks, uninstall entries and firewall rules: enough to see what stayed.

        The rules come from where Windows keeps them. Get-NetFirewallApplicationFilter asks for them one by one: 279 s
        of a busy runner, and three of five runs lost their runner."""
        out = ps(r"""
$roots = @($env:ProgramFiles, $env:ProgramData, $env:TEMP, "$env:windir\Temp", "$env:windir\SystemTemp",
  "$env:windir\ServiceProfiles", "$env:SystemDrive\Users")
foreach ($r in $roots) { Get-ChildItem $r -Force -ErrorAction SilentlyContinue | ForEach-Object FullName }
Get-ChildItem "$env:ProgramFiles\ControlsLifecycle", "$env:ProgramData\ControlsLifecycle" -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object FullName
Get-ChildItem "$env:windir\ServiceProfiles\*\AppData\Local\Temp", "$env:SystemDrive\Users\*\AppData\Local\Temp" -Force -Filter '_MEI*' -ErrorAction SilentlyContinue | ForEach-Object FullName
Get-Service | Where-Object Name -like '*Collector*' | ForEach-Object { "service:$($_.Name)" }
Get-ScheduledTask -ErrorAction SilentlyContinue | ForEach-Object { "task:$($_.TaskName)" }
Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' | ForEach-Object { "uninstall:$($_.DisplayName)" }
$rules = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules'
foreach ($rule in $rules.PSObject.Properties) { if ("$($rule.Value)" -match '\|App=([^|]+)') { "firewall:$($Matches[1])" } }
""").stdout
        return {line.strip() for line in out.splitlines() if line.strip()}

    def processes(self) -> list[Any]:
        import psutil

        return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "collector.exe"]

    def usage(self) -> tuple[float, float]:
        """(memory MB, CPU seconds so far) of the running collector: its launcher and the program in it."""
        memory = cpu = 0.0
        for p in self.processes():
            memory += p.memory_info().rss / 1e6
            t = p.cpu_times()
            cpu += t.user + t.system
        return memory, cpu

    def disk_mb(self) -> dict[str, float]:
        def size(root: Path) -> float:
            return round(sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) / 1e6, 1)

        # The one-file programs unpack themselves into folders only their own account may open: an administrator has to
        # list them in backup mode (robocopy /L /B lists, copies nothing).
        listed = ps(r"""
$roots = @("$env:windir\Temp", "$env:windir\SystemTemp") +
  @(Get-ChildItem "$env:windir\ServiceProfiles\*\AppData\Local\Temp", "$env:SystemDrive\Users\*\AppData\Local\Temp" -Directory -Force -ErrorAction SilentlyContinue | ForEach-Object FullName)
foreach ($r in $roots) { if (Test-Path $r) { robocopy $r "$env:TEMP\no-such-folder" /L /S /B /BYTES /FP /NDL /NJH /NJS /NC /R:0 /W:0 | Where-Object { $_ -like '*\_MEI*' } } }
$global:LASTEXITCODE = 0
""", timeout=900).stdout
        return {"program": size(self.program), "data": size(self.data), "unpacked_at_run_time": listed_mb(listed)}


# ---- the run --------------------------------------------------------------------------------------
class Heartbeat:
    """Where the run is, told to GitHub as a commit status every 20 s. A runner that is lost takes its log with it: this is
    what is left. Not on pull requests (RIG_HEARTBEAT is empty there), and it never fails the run."""

    def __init__(self) -> None:
        self.token, self.at, self.since = os.environ.get("RIG_HEARTBEAT", ""), "starting", time.monotonic()
        self.stop, self.thread = threading.Event(), threading.Thread(target=self._beat, name="rig-heartbeat", daemon=True)
        if self.token:
            self.thread.start()

    def step(self, name: str) -> None:
        self.at, self.since = name, time.monotonic()

    def text(self) -> str:
        import psutil

        memory, busiest = psutil.virtual_memory(), max(
            psutil.process_iter(["name", "memory_info"]), key=lambda p: p.info["memory_info"].rss if p.info["memory_info"] else 0)
        return (f"{time.monotonic() - self.since:.0f}s in: {self.at[:60]} | free {memory.available / 1e9:.1f} GB, "
                f"cpu {psutil.cpu_percent():.0f}%, disk {shutil.disk_usage(tempfile.gettempdir()).free / 1e9:.0f} GB, "
                f"{busiest.info['name']}")[:140]

    def _beat(self) -> None:
        url = f"{os.environ.get('GITHUB_API_URL')}/repos/{os.environ.get('GITHUB_REPOSITORY')}/statuses/{os.environ.get('GITHUB_SHA')}"
        while not self.stop.wait(20):
            self.post(url, "pending")
        self.post(url, "success")

    def post(self, url: str, state: str) -> None:
        with contextlib.suppress(Exception):
            body = {"state": state, "context": f"rig-heartbeat-{os.environ.get('RIG_COPY', '1')}", "description": self.text()}
            urllib.request.urlopen(urllib.request.Request(
                url, json.dumps(body).encode(), {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}),
                timeout=15).close()


class Run:
    def __init__(self, out: Path) -> None:
        self.beat = Heartbeat()
        self.out, self.report = out, {"when": datetime.now(timezone.utc).isoformat(), "steps": [], "numbers": {}}

    def step(self, name: str, body: Callable[[], Any]) -> Any:
        print(f"::group::{name}", flush=True)
        self.beat.step(name)
        started, ok = time.monotonic(), False
        try:
            note = body()
            ok = True
            return note
        finally:
            seconds = round(time.monotonic() - started, 1)
            self.report["steps"].append({"step": name, "seconds": seconds, "ok": ok})
            print(f"::endgroup::\n{'ok' if ok else 'FAILED'}  {seconds:7.1f} s  {name}", flush=True)

    def write(self, title: str) -> None:
        self.beat.step("report")
        self.beat.stop.set()
        if self.beat.token:
            self.beat.thread.join(20)        # its last word: the run ended by itself
        self.out.write_text(json.dumps(self.report, indent=2), encoding="utf-8")
        lines = [f"### {title}", "", "| Step | Seconds | Result |", "|---|---:|---|"]
        lines += [f"| {s['step']} | {s['seconds']} | {'ok' if s['ok'] else 'FAILED'} |" for s in self.report["steps"]]
        lines += ["", "```json", json.dumps(self.report["numbers"], indent=2), "```"]
        if self.report.get("error"):
            lines += ["", "```", self.report["error"][-4000:], "```"]
        text = "\n".join(lines) + "\n"
        self.out.with_suffix(".md").write_text(text, encoding="utf-8")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(text)


def prepare_network(stand: Any) -> None:
    """What the plant's IT does before the install: the name resolves and the firewall's root is trusted."""
    hosts = Path(os.environ["windir"]) / "System32" / "drivers" / "etc" / "hosts"
    if stand.host not in hosts.read_text(encoding="utf-8", errors="replace"):
        with hosts.open("a", encoding="ascii") as f:
            f.write(f"\r\n127.0.0.1 {stand.host}\r\n")
    trust(stand, True)


def trust(stand: Any, yes: bool) -> None:
    if yes:
        ps(f"Import-Certificate -FilePath {q(stand.firewall_ca.cert_file)} -CertStoreLocation Cert:\\LocalMachine\\Root | Out-Null")
    else:
        ps(f"Get-ChildItem Cert:\\LocalMachine\\Root | Where-Object Subject -eq 'CN={stand.firewall_ca.name}' | Remove-Item")


def virus_scanner_on(run: Run) -> None:
    """Real-time protection on, with none of the runner image's exclusions."""
    out = ps(r"""
Set-MpPreference -DisableRealtimeMonitoring $false -DisableBehaviorMonitoring $false -DisableIOAVProtection $false
foreach ($p in @((Get-MpPreference).ExclusionPath)) { if ($p) { Remove-MpPreference -ExclusionPath $p } }
foreach ($p in @((Get-MpPreference).ExclusionProcess)) { if ($p) { Remove-MpPreference -ExclusionProcess $p } }
Start-Sleep -Seconds 10
$s = Get-MpComputerStatus
"$($s.RealTimeProtectionEnabled) $($s.AntivirusSignatureVersion)"
""").stdout.strip()
    assert out.startswith("True"), f"the virus scanner could not be turned on: {out}"
    run.report["numbers"]["defender_signatures"] = out.split()[-1]


def nothing_detected(paths: list[Path]) -> None:
    for p in paths:
        ps(f"Start-MpScan -ScanType CustomScan -ScanPath {q(p)}", timeout=900)
    found = ps("Get-MpThreatDetection | Format-List Resources, ThreatID, ActionSuccess").stdout.strip()
    assert not found, f"the virus scanner flagged something:\n{found}"


def least_privilege(pc: Pc) -> str:
    """Nothing needs an administrator after the install: the service's account is not one, cannot change the program,
    and only it, SYSTEM and Administrators can read the key."""
    info = ps(f"(Get-CimInstance Win32_Service -Filter \"Name='{SERVICE}'\").StartName").stdout.strip()
    assert info.lower() == f"nt service\\{SERVICE}".lower(), f"the service runs as {info}"
    members = ps("Get-LocalGroupMember -SID S-1-5-32-544 | ForEach-Object Name").stdout
    assert SERVICE not in members, "the service account is an administrator"
    program = ps(f"icacls {q(pc.program)}; icacls {q(pc.exe)}").stdout
    assert SERVICE not in program, f"the service account has rights on the program folder:\n{program}"
    for path in (pc.data, pc.data / "api_key.dpapi"):
        acl = ps(f"(Get-Acl {q(path)}).Access | ForEach-Object {{ $_.IdentityReference.Value }} | Sort-Object -Unique").stdout
        who = {w.strip().lower() for w in acl.splitlines() if w.strip()}
        assert who == {"nt authority\\system", "builtin\\administrators", f"nt service\\{SERVICE}".lower()}, \
            f"{path} can be read by {sorted(who)}"
    return "virtual account, no rights on the program, key readable by SYSTEM, Administrators and the service only"


def configure(pc: Pc, stand: Any, folder: Path, key: str) -> None:
    ps(f"icacls {q(folder)} /grant 'NT SERVICE\\{SERVICE}:(OI)(CI)RX' | Out-Null")
    pc.run("configure", "--api-url", stand.api_url, "--folder", str(folder), "--proxy", stand.proxy_url,
           "--api-key-stdin", stdin=key + "\n")


def set_up_connection(pc: Pc, stand: Any, plant: Any, machines: int) -> str:
    """As the guide says: made on the web, its address typed on the PC, the map confirmed on the web."""
    from stand import until

    cid, machine_ids = stand.new_connection(machines)
    pc.run("connection", "set", cid, "--set", f"endpoint={plant.endpoint}", "--set", "flush_interval_s=2",
           "--set", "health_interval_s=5", "--set", "map_refresh_s=5")
    until(lambda: stand.call("GET", f"/connections/{cid}")["status"] == "tested", 420, "the source was never tested")
    stand.map_and_turn_on(cid, machine_ids, plant.addresses)
    return cid


def export(folder: Path, name: str) -> None:
    text = SAMPLE_L5X.read_text(encoding="utf-8-sig")
    (folder / name).write_text(text + f"\n<!-- sample export {name} -->\n", encoding="utf-8")


def uploaded(pc: Pc, count: int) -> bool:
    return pc.lines("audit.jsonl").count('"job_succeeded"') >= count


def flowing(stand: Any, cid: str, seconds: float = 240) -> None:
    """Values stamped from now on reach Postgres."""
    from stand import until

    since = datetime.now(timezone.utc)
    until(lambda: stand.values(cid, since=since) > 0, seconds, "no new values reached Postgres", every=3)


def release_publisher(stand: Any, pc: Pc, work: Path) -> Callable[[Path, str], None]:
    """The founder's own tool (packaging/release.py) with a key made for this run; the installed program is told to
    trust it, which only an administrator can do."""
    import httpx

    sys.path.insert(0, str(HERE.parent))
    import release
    from collector import signing

    pem, public = signing.generate_key()
    (work / "release.pem").write_bytes(pem)
    (work / signing.KEY_FILE).write_text(public + "\n", encoding="utf-8")
    shutil.copyfile(work / signing.KEY_FILE, pc.program / signing.KEY_FILE)

    def publish(exe: Path, version: str) -> None:
        offer = release.make_release(
            key=work / "release.pem", exe=exe, url=release.api_url_for(stand.api_url, version), api=stand.api_url,
            trusted=work / signing.KEY_FILE, out=work, passphrase=lambda: b"", version=version)
        with httpx.Client(timeout=300, verify=str(stand.server_ca.cert_file), trust_env=False,
                          headers={"Authorization": stand.admin.headers["Authorization"]}) as http:
            release.publish(offer, stand.api_url, "not-used", http, exe)

    return publish


def offered_and_installed(stand: Any, pc: Pc, version: str, outcome: str) -> None:
    """The service takes the offer at its next check-in; the daily task, started now, installs it."""
    from stand import until

    until(lambda: version in pc.lines("release-offer.json"), 240, f"{version} was never offered", every=3)
    ps(f"Start-ScheduledTask -TaskName {q(TASK)}")
    until(lambda: f'"update_{outcome}"' in pc.lines("update.jsonl"), 900,
          f"the update task never reported {outcome}:\n{pc.lines('update.jsonl')[-3000:]}", every=5)


def fleet_says(stand: Any, what: Callable[[dict[str, Any]], bool], why: str) -> None:
    from stand import until

    until(lambda: any(what(c) for c in stand.fleet()), 240, f"the fleet page never said {why}: {stand.fleet()}", every=5)


def lifecycle(a: argparse.Namespace, run: Run, work: Path) -> None:
    from stand import Plant, Stand, until

    pc, folder = Pc(), work / "exports"
    folder.mkdir()
    stand, plant = Stand(work), Plant(5, 48400)
    try:
        run.step("virus scanner on, no exclusions", lambda: virus_scanner_on(run))
        run.step("the installer and programs pass a scan", lambda: nothing_detected([a.msi.parent]))
        run.step("cloud: API, Postgres, TLS, inspecting proxy, simulated line", lambda: (stand.start(), plant.start()))
        prepare_network(stand)
        before = run.step("what the PC holds before the install", pc.snapshot)

        def written_steps() -> None:
            (work / "key.txt").write_text(stand.new_collector_key() + "\n", encoding="ascii")
            guide = (HERE.parents[3] / "docs" / "pilot" / "collector-install.md").read_text(encoding="utf-8")
            script = fill(guide_steps(guide), {
                "ControlsLifecycleCollector-<version>.msi": str(a.msi), "install.log": str(work / "install.log"),
                "D:\\Exports\\Line1": str(folder), "https://api.example.com": stand.api_url,
                "http://proxy.plant.local:8080": stand.proxy_url, ".\\key.txt": str(work / "key.txt")})
            out = ps(f"Set-Location {q(work)}\n" + script).stdout
            print(out)
            assert not (work / "key.txt").exists(), "the guide's steps left the key on disk"
            pc.wait_running("the service did not start")

        run.step("install by the written steps (silent MSI, configure with the one-time key, doctor, start)",
                 written_steps)
        assert stand.cloud.tunnels, "nothing went through the proxy"
        run.step("no administrator rights beyond the install", lambda: least_privilege(pc))

        def refused_certificate() -> None:
            trust(stand, False)
            try:
                r = pc.run("doctor", check=False)
                print(r.stdout)
                assert r.returncode == 1 and "Trusted Root" in r.stdout, r.stdout
            finally:
                trust(stand, True)
            pc.run("doctor")

        run.step("an untrusted proxy certificate is refused and doctor says what to install", refused_certificate)

        def reads_a_folder() -> None:
            export(folder, "line1.L5X")
            until(lambda: uploaded(pc, 1), 240, f"no upload:\n{pc.lines('audit.jsonl')}", every=3)

        run.step("a dropped export is uploaded and parsed", reads_a_folder)
        cid: list[str] = []

        def reads_live() -> None:
            cid.append(set_up_connection(pc, stand, plant, 1))
            flowing(stand, cid[0])

        run.step("a live OPC UA source set up as the guide says reaches Postgres", reads_live)
        run.step("the fleet page shows it",
                 lambda: fleet_says(stand, lambda c: c["version"] == "0.1.0", "version 0.1.0"))

        def no_internet() -> None:
            stand.cloud.cut()
            cut_at = datetime.now(timezone.utc)
            try:
                doctor = pc.run("doctor", check=False).stdout
                print(doctor)
                assert "proxy" in doctor and "fix:" in doctor, doctor
                other = work / "direct.toml"
                other.write_text('api_url = "https://api.unreachable.invalid"\napi_key_env = "X"\nfolders = []\n'
                                 f"state_dir = {json.dumps(str(work / 'direct-state'))}\n", encoding="utf-8")
                direct = pc.run("doctor", "--config", str(other), check=False).stdout
                print(direct)
                assert "DNS" in direct and "fix:" in direct, direct
                listing = pc.run("connection", "list").stdout
                print(listing)
                assert "collector doctor" in listing, listing
                check = subprocess.run([str(pc.program / "collector-updater.exe"), "--check-only"], capture_output=True,
                                       text=True, timeout=300).stdout
                print(check)
                assert "collector doctor" in check, check
                export(folder, "offline.L5X")
                until(lambda: "collector doctor" in pc.lines("audit.jsonl"), 180,
                      "the audit log does not say what to do", every=3)
                time.sleep(30)
                assert pc.service_state() == "Running", "the service stopped without internet"
                back_at = datetime.now(timezone.utc)
            finally:
                stand.cloud.restore()
            until(lambda: uploaded(pc, 2), 420, "the export made offline never arrived", every=5)
            until(lambda: stand.values(cid[0], since=cut_at + timedelta(seconds=10),
                                       until_=back_at - timedelta(seconds=5)) > 0, 420,
                  "values read while offline never arrived", every=5)

        run.step("no internet at all: messages say what to do, and nothing read is lost", no_internet)

        def service_restart() -> None:
            ps(f"Restart-Service {SERVICE}")
            pc.wait_running("not running after Restart-Service")
            flowing(stand, cid[0])

        run.step("survives a service restart", service_restart)

        def power_off() -> None:
            ps("taskkill.exe /F /IM collector.exe | Out-Null")
            export(folder, "after-kill.L5X")
            # Nobody starts it: the service's recovery actions do, about a minute later.
            pc.wait_running("Windows did not start the killed service again")
            ps(f"Start-ScheduledTask -TaskName {q(TASK + ' Recovery')}")
            until(lambda: uploaded(pc, 3), 420, "the export never arrived", every=5)
            flowing(stand, cid[0])
            start = ps(f"(Get-CimInstance Win32_Service -Filter \"Name='{SERVICE}'\") | ForEach-Object "
                       "{ \"$($_.StartMode) $($_.DelayedAutoStart)\" }").stdout.strip()
            assert start == "Auto True", f"would not start with the PC: {start}"

        run.step("survives a reboot-like stop (killed, then started by Windows)", power_off)
        publish = release_publisher(stand, pc, work)
        collector_id = stand.fleet()[0]["id"]
        stand.call("PUT", f"/collector-fleet/{collector_id}/ring", json={"ring": "canary"})

        def updates() -> None:
            publish(a.v2, "0.1.1")
            offered_and_installed(stand, pc, "0.1.1", "updated")
            assert pc.version() == "0.1.1", pc.version()
            pc.wait_running("not running after the update")
            fleet_says(stand, lambda c: c["version"] == "0.1.1" and c["update_status"] == "updated", "updated to 0.1.1")
            flowing(stand, cid[0])

        run.step("updates itself to a second signed build", updates)

        def rolls_back() -> None:
            publish(a.v3, "0.1.2")
            offered_and_installed(stand, pc, "0.1.2", "rolled_back")
            assert pc.version() == "0.1.1", pc.version()
            pc.wait_running("not running after the rollback")
            fleet_says(stand, lambda c: c["update_status"] == "rolled_back" and c["version"] == "0.1.1", "rolled back")
            flowing(stand, cid[0])

        run.step("rolls a broken build back", rolls_back)
        run.step("the scanner is still content with what was installed and downloaded",
                 lambda: nothing_detected([pc.program]))

        def uninstall_keeps_data() -> None:
            pc.msi("/x", a.msi)
            left = left_behind(before, pc.snapshot())
            print("\n".join(left))
            stray = [p for p in left if not p.lower().startswith(str(pc.data.parent).lower())]
            assert not stray, f"left behind: {stray}"
            assert (pc.data / "collector.toml").is_file(), "the config was deleted"

        run.step("uninstall leaves only the data folder (config, key, queue, logs)", uninstall_keeps_data)

        def install_again() -> None:
            run.report["numbers"]["msi_install_seconds"] = pc.msi("/i", a.msi)
            pc.wait_running("a reinstall did not start the configured service")
            flowing(stand, cid[0])

        run.step("install again: silent, starts by itself with the kept config", install_again)

        def purge() -> None:
            pc.msi("/x", a.msi, "PURGE=1")
            time.sleep(5)
            left = left_behind(before, pc.snapshot())
            print("\n".join(left))
            assert not left, f"left behind: {left}"

        run.step("uninstall with PURGE=1 leaves nothing", purge)
    finally:
        shutil.copyfile(work / "api.log", run.out.parent / "rig-api.log") if (work / "api.log").is_file() else None
        for name in ("audit.jsonl", "update.jsonl"):
            (run.out.parent / f"rig-{name}").write_text(pc.lines(name), encoding="utf-8")
        plant.stop()
        stand.stop()


def soak(a: argparse.Namespace, run: Run, work: Path) -> None:
    from stand import Plant, ROLES, Stand, TAG_PERIOD_S

    pc, folder, machines = Pc(), work / "exports", a.tags // len(ROLES)
    folder.mkdir()
    stand, plant = Stand(work), Plant(a.tags, 48400)
    try:
        run.step("virus scanner on", lambda: virus_scanner_on(run))
        run.step("cloud and a simulated line", lambda: (stand.start(), plant.start()))
        prepare_network(stand)
        run.report["numbers"]["msi_install_seconds"] = run.step("silent install", lambda: pc.msi("/i", a.msi))
        run.step("configure and start", lambda: (configure(pc, stand, folder, stand.new_collector_key()),
                                                 pc.run("service", "start"), pc.wait_running("not running")))
        cid = run.step(f"{a.tags} tags set up and flowing", lambda: set_up_connection(pc, stand, plant, machines))
        flowing(stand, cid, 420)

        def measure() -> None:
            samples, started, since = [], time.monotonic(), datetime.now(timezone.utc)
            while True:
                memory, cpu = pc.usage()
                at = time.monotonic() - started
                samples.append({"at_s": round(at), "memory_mb": memory, "cpu_s": cpu})
                print(f"{at / 60:5.1f} min  {memory:6.0f} MB  {cpu:7.1f} CPU s  {stand.values(cid)} values", flush=True)
                if at >= a.minutes * 60:
                    break
                time.sleep(min(60, a.minutes * 60 - at + 1))
            minutes = (samples[-1]["at_s"] - samples[0]["at_s"]) / 60
            time.sleep(30)                                  # the last batch
            until_ = since + timedelta(minutes=minutes)
            got = stand.values(cid, since=since, until_=until_)
            expected = a.tags * 3 // 5 * minutes * 60 / TAG_PERIOD_S
            cores = os.cpu_count() or 1
            run.report["numbers"].update(summarise(samples, cores), minutes=round(minutes), tags=a.tags, cores=cores,
                                         values_stored=got, values_made=round(expected), disk_mb=pc.disk_mb())
            run.report["samples"] = samples
            assert pc.service_state() == "Running", "the service is not running"
            assert got >= 0.9 * expected, f"only {got} of about {expected:.0f} values arrived"
            assert run.report["numbers"]["memory_mb_peak"] < 600, run.report["numbers"]

        run.step(f"{a.minutes} minutes of reading: memory, CPU, disk", measure)
        run.step("uninstall", lambda: pc.msi("/x", a.msi, "PURGE=1"))
    finally:
        shutil.copyfile(work / "api.log", run.out.parent / "rig-api.log") if (work / "api.log").is_file() else None
        plant.stop()
        stand.stop()


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("lifecycle", "soak"):
        p = sub.add_parser(name)
        p.add_argument("--msi", type=lambda s: Path(s).resolve(), required=True)
        p.add_argument("--out", type=lambda s: Path(s).resolve(), required=True)
    sub.choices["lifecycle"].add_argument("--v2", type=lambda s: Path(s).resolve(), required=True)
    sub.choices["lifecycle"].add_argument("--v3", type=lambda s: Path(s).resolve(), required=True)
    sub.choices["soak"].add_argument("--minutes", type=int, default=60)
    sub.choices["soak"].add_argument("--tags", type=int, default=1000)
    a = ap.parse_args(argv)
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("This installs a Windows service and changes the machine. It runs only on a GitHub runner.",
              file=sys.stderr)
        return 2
    run = Run(a.out)
    # Not mkdtemp: on the admin runner its folder is closed to the reduced-rights process initdb starts itself as.
    work = Path(tempfile.gettempdir()) / f"install-rig-{os.getpid()}-{int(time.time())}"
    work.mkdir()
    try:
        (lifecycle if a.cmd == "lifecycle" else soak)(a, run, work)
        return 0
    except BaseException:
        run.report["error"] = traceback.format_exc()
        print(run.report["error"], flush=True)
        return 1
    finally:
        run.write(f"Collector install: {a.cmd}")


def leave(code: int) -> None:
    """End this process now, whatever is still running in it.

    A run on the GitHub runner passed every step and wrote its report, then sat for 57 minutes until the job's time limit:
    a normal exit waits for threads and exit handlers, and the runner waits for any program that still holds our output.
    So stop what we started, say what it was, and go."""
    try:
        import psutil

        mine = psutil.Process().children(recursive=True)
        # pg_ctl starts the database and ends, so the database is nobody's child: ours is the one pip installed.
        mine += [p for p in psutil.process_iter(["exe"]) if "pginstall" in (p.info["exe"] or "") and p not in mine]
        for p in mine:
            with contextlib.suppress(psutil.Error):
                print(f"still running at the end, stopped: {p.name()} ({p.pid})", flush=True)
                p.kill()
    except Exception:                                       # noqa: BLE001  nothing here may keep us from leaving
        traceback.print_exc()
    print(f"leaving with {code}", flush=True)
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    leave(main())
