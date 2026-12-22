"""Collector auto-update with rollback (brief 277).

    collector-updater.exe [--data-dir DIR] [--program-dir DIR] [--check-only] [--release offer.json]
    collector-updater.exe --recover                  at boot: put back the old exe if an update was cut off
    collector-updater.exe --allow-version 1.2.0      an administrator lets exactly this older release in, once

Runs from a daily scheduled task (set up by the MSI), never inside the collector service, so the service keeps its
least-privilege account and the swap of `collector.exe` is done by a separate, short-lived process.

One run: ask the API (same host as the collector's own `api_url`, HTTPS, outbound only) for the newest release; if it
is signed with our release key (`collector.signing`, brief 326) and newer than the installed `collector.exe`, download
it to a staging folder in the program folder, check its SHA-256 (and its Authenticode signature when
`require_authenticode = true`), smoke-test it (`--version` must print the release version), stop the service, keep
the old exe as `collector.exe.bak`, swap, start, and watch the service for `settle_s`. If anything after the swap goes
wrong the old exe is put back and the service started again; `update-state/pending.json` lets the next run do the same after
a power cut. The service account can write the data folder but not the program folder, so the public keys, the
downgrade allowance and the switch that turns signature checks off are only read from the program folder. A version that failed is never retried (`update-blocked.json`)
until a newer one is published. Every step is a line in `state\\update.jsonl`. The queue, config and key are never touched.

Nothing here connects to a PLC or listens on a port. Windows specifics sit behind `Host`, so the logic is tested with a fake.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from collector import __version__
from collector.errors import CollectorError

SERVICE_NAME = "ControlsLifecycleCollector"
MANIFEST_PATH = "/collector/releases/latest"
MAX_EXE_BYTES = 200 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(CollectorError):
    code = "COLLECTOR_UPDATE_FAILED"


@dataclass(frozen=True)
class Manifest:
    version: str
    url: str
    sha256: str
    size: int


@dataclass(frozen=True)
class UpdatePolicy:
    """Read from `updater.toml` next to collector.toml. Missing file means the defaults below."""
    enabled: bool = True
    require_signature: bool = True    # release signature; only the program folder's updater.toml can switch it off
    require_authenticode: bool = False
    window_start_hour: int = 0      # local hours, inclusive start / exclusive end; 0..24 means any time
    window_end_hour: int = 24
    settle_s: int = 30              # how long the new service must stay running before the update counts as good
    manifest_url: str = ""          # default: api_url + MANIFEST_PATH


@dataclass
class Result:
    status: str                     # skipped | up_to_date | updated | rolled_back | failed
    detail: str = ""
    from_version: str = ""
    to_version: str = ""
    steps: list[str] = field(default_factory=list)


class Host(Protocol):
    """Everything the updater does to the machine and the network."""
    def get_json(self, url: str) -> dict[str, Any]: ...
    def download(self, url: str, dest: Path, max_bytes: int) -> None: ...
    def signature_valid(self, exe: Path) -> bool: ...
    def exe_version(self, exe: Path) -> str: ...
    def service_state(self) -> str: ...        # "running" | "stopped" | "missing" | other
    def stop_service(self) -> None: ...
    def start_service(self) -> None: ...
    def sleep(self, seconds: float) -> None: ...
    def local_hour(self) -> int: ...


# --- pure rules ---------------------------------------------------------------------------------
def version_tuple(v: str) -> tuple[int, int, int]:
    if not _SEMVER.match(v):
        raise UpdateError(f"not a version: {v!r}")
    a, b, c = v.split(".")
    return int(a), int(b), int(c)


def is_newer(candidate: str, current: str) -> bool:
    return version_tuple(candidate) > version_tuple(current)


def parse_manifest(raw: dict[str, Any], api_url: str) -> Manifest:
    """A release is only believed when it is well formed and its download is HTTPS on the same host as the API."""
    try:
        version, url, sha, size = str(raw["version"]), str(raw["url"]), str(raw["sha256"]).lower(), int(raw["size"])
    except (KeyError, TypeError, ValueError) as e:
        raise UpdateError(f"release manifest is incomplete: {e}") from e
    version_tuple(version)
    if not _SHA256.match(sha):
        raise UpdateError("release manifest has no valid sha256")
    if not 0 < size <= MAX_EXE_BYTES:
        raise UpdateError(f"release size {size} is outside 1..{MAX_EXE_BYTES}")
    u, a = urlsplit(url), urlsplit(api_url)
    if u.scheme != "https" or (u.hostname or "").lower() != (a.hostname or "").lower():
        raise UpdateError("release download must be https on the API host")
    return Manifest(version, url, sha, size)


def in_window(hour: int, start: int, end: int) -> bool:
    if start == end:
        return True
    return start <= hour < end if start < end else hour >= start or hour < end


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _toml(f: Path) -> dict[str, Any]:
    return tomllib.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def load_policy(data_dir: Path, program_dir: Path | None = None) -> UpdatePolicy:
    raw = _toml(data_dir / "updater.toml")
    admin = _toml(program_dir / "updater.toml") if program_dir else {}
    known = {k: raw[k] for k in UpdatePolicy.__dataclass_fields__ if k in raw}
    known["require_signature"] = admin.get("require_signature") is not False
    known["require_authenticode"] = bool(raw.get("require_authenticode") or admin.get("require_authenticode"))
    p = UpdatePolicy(**known)
    if not (0 <= p.window_start_hour <= 24 and 0 <= p.window_end_hour <= 24):
        raise UpdateError("updater.toml: window hours must be 0..24")
    return p


def read_api_url(data_dir: Path) -> str:
    cfg = data_dir / "collector.toml"
    if not cfg.exists():
        raise UpdateError(f"no collector config at {cfg}; the collector is not set up yet")
    return str(tomllib.loads(cfg.read_text(encoding="utf-8")).get("api_url", ""))


class Log:
    def __init__(self, path: Path, now: Callable[[], datetime]) -> None:
        self.path, self.now = path, now

    def __call__(self, event: str, **kw: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": self.now().isoformat(), "event": event, **kw}) + "\n")


# --- state only an administrator can write -----------------------------------------------------------
def _state_file(program_dir: Path, name: str) -> Path:
    return Path(program_dir) / "update-state" / name


def _read_state(program_dir: Path, name: str) -> dict[str, Any]:
    try:
        doc = json.loads(_state_file(program_dir, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _write_state(program_dir: Path, name: str, doc: dict[str, Any]) -> None:
    f = _state_file(program_dir, name)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(doc, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, f)


def allow_downgrade(program_dir: Path, version: str) -> None:
    version_tuple(version)
    _write_state(program_dir, "allowed-downgrade.json", {"version": version})


def allowed_downgrade(program_dir: Path) -> str | None:
    return _read_state(program_dir, "allowed-downgrade.json").get("version")


def clear_downgrade(program_dir: Path) -> None:
    _state_file(program_dir, "allowed-downgrade.json").unlink(missing_ok=True)


def installed_version(program_dir: Path, exe: Path, host: Any) -> str:
    """What the collector on this PC is, asked of its exe. If it will not say, the newest we know was installed."""
    try:
        got = host.exe_version(exe)
        version_tuple(got)
        return got
    except Exception:  # noqa: BLE001 - a broken exe must not lower the bar for the next release
        known = [__version__, str(_read_state(program_dir, "installed.json").get("version") or "")]
        return max((v for v in known if _SEMVER.match(v)), key=version_tuple)


def older_refusal(version: str, current: str) -> str:
    return (f"refused: {version} is older than the installed {current}; an administrator can allow it with "
            f"collector-updater --allow-version {version}")


# --- the update ---------------------------------------------------------------------------------
def _report(data_dir: Path, status: str, version: str, detail: str, at: datetime) -> None:
    """What the next fleet check-in sends, so the fleet page can say why."""
    f = data_dir / "state" / "update-result.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps({"status": status, "version": version, "detail": detail[:300], "at": at.isoformat()}),
                   encoding="utf-8")
    os.replace(tmp, f)


def recover_update(program_dir: Path, data_dir: Path, host: Host, *, current: str = __version__,
                   now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Result | None:
    """Undo an update that was cut off (power loss, killed process). None when there was nothing to undo."""
    pending = _read_state(program_dir, "pending.json")
    if not pending:
        return None
    exe, bak = program_dir / "collector.exe", program_dir / "collector.exe.bak"
    host.stop_service()
    if bak.exists():                      # the old .bak was removed before pending was written, so this is the previous exe
        os.replace(bak, exe)
    if pending.get("was_running", True):
        host.start_service()
    v = str(pending.get("version", ""))
    detail = f"the update to {v} was interrupted; the previous version is back and it will be tried again"
    _report(data_dir, "failed", v, detail, now())
    Log(data_dir / "state" / "update.jsonl", now)("update_recovered", to_version=v, detail=detail)
    _state_file(program_dir, "pending.json").unlink(missing_ok=True)     # last: a failure above is retried
    return Result("failed", detail, str(pending.get("from") or current), v)


def run_update(program_dir: Path, data_dir: Path, host: Host, *, current: str | None = None,
               now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), check_only: bool = False,
               release_file: Path | None = None) -> Result:
    from collector import signing

    log = Log(data_dir / "state" / "update.jsonl", now)
    res = Result("skipped", from_version=current or "")

    def done(status: str, detail: str = "", **kw: Any) -> Result:
        res.status, res.detail = status, detail
        if status in ("updated", "rolled_back", "failed") and not check_only:
            _report(data_dir, status, res.to_version, detail, now())
        log(f"update_{status}", detail=detail, from_version=res.from_version, to_version=res.to_version, **kw)
        return res

    if not check_only:
        recovered = recover_update(program_dir, data_dir, host, now=now)
        if recovered:
            return recovered
    policy = load_policy(data_dir, program_dir)
    if not policy.enabled:
        return done("skipped", "auto-update is switched off in updater.toml")
    if not release_file and not in_window(host.local_hour(), policy.window_start_hour, policy.window_end_hour):
        return done("skipped", "outside the update window")
    api_url = read_api_url(data_dir)
    stage_root = program_dir / "updates"
    exe, bak = program_dir / "collector.exe", program_dir / "collector.exe.bak"
    waiting = release_file or data_dir / "state" / "release-offer.json"        # the fleet agent leaves it here
    try:
        if release_file or waiting.exists():
            offer = json.loads(Path(waiting).read_text(encoding="utf-8"))
        else:
            offer = host.get_json(policy.manifest_url or api_url.rstrip("/") + MANIFEST_PATH)
    except (UpdateError, httpx.HTTPError, OSError, ValueError) as e:
        return done("failed", f"could not read the release manifest: {e}")
    try:
        if not isinstance(offer, dict):
            raise signing.ReleaseError("release offer is not an object")
        if policy.require_signature or "signature" in offer:
            verified = signing.verify_offer(offer, signing.load_trusted_keys(program_dir), api_url)
        else:
            log("update_signature_checks_off")
            verified = signing.read_unsigned(offer, api_url)
    except CollectorError as e:
        return done("failed", f"refused: {e.message}")
    m = verified.release
    res.to_version = m.version
    current = current or installed_version(program_dir, exe, host)
    res.from_version = current
    if m.version == current:
        last = data_dir / "state" / "update-result.json"
        if not check_only and last.exists() and '"failed"' in last.read_text(encoding="utf-8"):
            last.unlink()                                   # what was refused before no longer applies
        return done("up_to_date", f"{current} is the newest")
    allowed = allowed_downgrade(program_dir) == m.version
    downgrade = not is_newer(m.version, current)
    if downgrade and not allowed:
        return done("failed", older_refusal(m.version, current))
    blocked = data_dir / "state" / "update-blocked.json"
    if not allowed and blocked.exists() and not is_newer(m.version, json.loads(blocked.read_text())["version"]):
        return done("skipped", f"{m.version} failed here before; waiting for a newer release")
    if check_only:
        return done("skipped", f"{m.version} is available (check only)")

    stage = stage_root / m.version                          # in the program folder: nobody can swap the file after checks
    new = stage / "collector.exe"
    stage.mkdir(parents=True, exist_ok=True)

    def block(version: str, why: str) -> None:
        blocked.parent.mkdir(parents=True, exist_ok=True)
        blocked.write_text(json.dumps({"version": version, "why": why}))

    def fail_before_swap(why: str) -> Result:
        block(m.version, why)
        new.unlink(missing_ok=True)
        return done("failed", why)

    try:
        host.download(m.url, new, min(m.size, MAX_EXE_BYTES))
    except (httpx.HTTPError, OSError, UpdateError) as e:
        new.unlink(missing_ok=True)
        return done("failed", f"download failed: {e}")      # a network problem is retried tomorrow, not blocked
    log("downloaded", version=m.version, bytes=new.stat().st_size)
    if new.stat().st_size != m.size:
        return fail_before_swap(f"size {new.stat().st_size} does not match the manifest {m.size}")
    if sha256_file(new) != m.sha256:
        return fail_before_swap("sha256 does not match the manifest")
    if policy.require_authenticode and not host.signature_valid(new):
        return fail_before_swap("the Authenticode signature is missing or invalid")
    try:
        got = host.exe_version(new)
    except Exception as e:  # noqa: BLE001 - any failure to run the new exe means do not install it
        return fail_before_swap(f"the new exe does not start: {e}")
    if got != m.version:
        return fail_before_swap(f"the new exe says it is {got!r}, the manifest says {m.version!r}")

    # The swap. From here every failure puts the old exe back, now or (pending.json) after a power cut.
    was_running = host.service_state() == "running"
    bak.unlink(missing_ok=True)
    _write_state(program_dir, "pending.json", {"version": m.version, "from": current, "was_running": was_running})

    def roll_back(why: str) -> Result:
        try:
            host.stop_service()
        finally:
            if bak.exists():
                os.replace(bak, exe)
            if was_running:
                host.start_service()
        block(m.version, why)
        _state_file(program_dir, "pending.json").unlink(missing_ok=True)
        return done("rolled_back", why, running_again=(host.service_state() == "running") if was_running else None)

    try:
        host.stop_service()
        os.replace(exe, bak)
        log("swapped_out", kept=str(bak))
        os.replace(new, exe)
        host.start_service()
        waited = 0
        while waited < policy.settle_s:
            host.sleep(min(5, policy.settle_s - waited))
            waited += 5
            if host.service_state() != "running":
                return roll_back(f"the service stopped within {waited}s of starting {m.version}")
        if host.service_state() != "running":
            return roll_back(f"the service is not running after starting {m.version}")
    except Exception as e:  # noqa: BLE001
        return roll_back(f"swap failed: {e}")
    log("settled", version=m.version, previous_kept=str(bak))   # kept until the next update: the way back for an admin too
    finish_install(program_dir, m.version, verified.next_keys)
    if downgrade:
        block(current, f"an administrator went back to {m.version}")    # or tonight's run would put it straight back
    else:
        blocked.unlink(missing_ok=True)
    _state_file(program_dir, "pending.json").unlink(missing_ok=True)
    return done("updated", f"{current} -> {m.version}")


def finish_install(program_dir: Path, version: str, next_keys: tuple[str, ...]) -> None:
    """After a healthy install: new release keys if the signed manifest carried them, and the allowance is used up."""
    from collector import signing

    if next_keys:
        signing.store_keys(program_dir, next_keys)
    _write_state(program_dir, "installed.json", {"version": version})
    clear_downgrade(program_dir)


# --- Windows / network host -----------------------------------------------------------------------
class WindowsHost:
    def __init__(self, timeout: float = 30.0) -> None:
        self.client = httpx.Client(timeout=timeout, follow_redirects=False)

    def get_json(self, url: str) -> dict[str, Any]:
        r = self.client.get(url, headers={"Accept": "application/json", "User-Agent": f"ControlsLifecycleCollectorUpdater/{__version__}"})
        r.raise_for_status()
        if len(r.content) > MAX_MANIFEST_BYTES:
            raise UpdateError("release manifest is too large")
        return r.json()

    def download(self, url: str, dest: Path, max_bytes: int) -> None:
        got = 0
        with self.client.stream("GET", url) as r, dest.open("wb") as f:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 20):
                got += len(chunk)
                if got > max_bytes:
                    raise UpdateError("download is larger than the manifest says")
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())        # on disk before it is swapped in

    def signature_valid(self, exe: Path) -> bool:
        ps = f"(Get-AuthenticodeSignature -LiteralPath '{exe}').Status -eq 'Valid'"
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, timeout=60)
        return r.stdout.strip() == "True"

    def exe_version(self, exe: Path) -> str:
        r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=60, check=True)
        m = re.search(r"\d+\.\d+\.\d+", r.stdout)
        return m.group(0) if m else r.stdout.strip()

    def service_state(self) -> str:
        r = subprocess.run(["sc.exe", "query", SERVICE_NAME], capture_output=True, text=True, timeout=30)
        if r.returncode == 1060:
            return "missing"
        m = re.search(r"STATE\s*:\s*\d+\s+(\w+)", r.stdout)
        return m.group(1).lower() if m else "unknown"

    def stop_service(self) -> None:
        subprocess.run(["net.exe", "stop", SERVICE_NAME], capture_output=True, timeout=120)    # waits; fails harmlessly if stopped

    def start_service(self) -> None:
        subprocess.run(["net.exe", "start", SERVICE_NAME], capture_output=True, timeout=120)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def local_hour(self) -> int:
        return datetime.now().hour


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="collector-updater", description="Check for a newer collector and update it, with rollback.")
    pf, pd = os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramData", r"C:\ProgramData")
    ap.add_argument("--program-dir", type=Path, default=Path(pf) / "ControlsLifecycle" / "Collector")
    ap.add_argument("--data-dir", type=Path, default=Path(pd) / "ControlsLifecycle" / "Collector")
    ap.add_argument("--check-only", action="store_true", help="say whether a newer release exists; change nothing")
    ap.add_argument("--recover", action="store_true", help="only undo an update that was cut off")
    ap.add_argument("--release", type=Path, help="install from this signed offer file instead of asking the API")
    ap.add_argument("--allow-version", help="let this one older release be installed, once (run as administrator)")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    try:
        if a.allow_version:
            allow_downgrade(a.program_dir, a.allow_version)
            print(f"{a.allow_version} may now be installed once, even though it is older")
            return 0
        if a.recover:
            res = recover_update(a.program_dir, a.data_dir, WindowsHost()) or Result("skipped", "nothing to recover")
        else:
            res = run_update(a.program_dir, a.data_dir, WindowsHost(), check_only=a.check_only, release_file=a.release)
    except CollectorError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        return 2
    print(f"{res.status}: {res.detail}")
    return 1 if res.status in ("failed", "rolled_back") else 0


if __name__ == "__main__":
    from collector.updater import main as _main   # one copy of the module, also when this file is the entry script

    raise SystemExit(_main())
