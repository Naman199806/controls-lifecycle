"""Install a signed release next to the running one, and go back by itself if it is not healthy.

    <program dir>/versions/<version>/collector.exe     the side folder; the old exe is never overwritten
    <program dir>/update-state/pending.json            written before the switch, removed once decided
    <program dir>/update-state/blocked.json            versions that failed here: never tried again
    <data dir>/state/release-offer.json                left by the agent; believed only after its signature checks out
    <data dir>/state/health.json                       written by the running collector after it reaches our API
    <data dir>/state/update-result.json                what happened, for the next check-in

The switch is re-pointing the Windows service at the side folder's exe and restarting it. The new version must keep
the service running and write a health marker with its own version within HEALTH_TIMEOUT_S, or the service is pointed
back and restarted. Everything this process trusts (key, pending, blocked, exes) is in the program folder, which the
service account cannot write. Nothing is installed during a blocked window.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import httpx

from collector import __version__
from collector.errors import CollectorError
from collector.signing import load_trusted_keys, verify_offer
from collector.updater import (Log, UpdateError, allowed_downgrade, finish_install, installed_version, is_newer,
                               older_refusal, sha256_file)
from collector.updates.remote_config import load_settings, read_json, write_json
from collector.updates.windows import blocked_now

HEALTH_TIMEOUT_S = 300
POLL_S = 5


class FleetHost(Protocol):
    """Everything the installer does to the machine and the network."""
    def download(self, url: str, dest: Path, max_bytes: int) -> None: ...
    def exe_version(self, exe: Path) -> str: ...
    def signature_valid(self, exe: Path) -> bool: ...
    def service_exe(self) -> Path: ...
    def set_service_exe(self, exe: Path) -> None: ...
    def service_state(self) -> str: ...
    def stop_service(self) -> None: ...
    def start_service(self) -> None: ...
    def sleep(self, seconds: float) -> None: ...
    def now(self) -> datetime: ...              # aware UTC
    def local_now(self) -> datetime: ...        # the plant PC's wall clock, for blocked windows


@dataclass
class ApplyResult:
    status: str                                 # idle | waiting | updated | rolled_back | failed
    detail: str = ""
    version: str = ""


def write_health(state_dir: Path, version: str, at: datetime) -> None:
    write_json(Path(state_dir) / "health.json", {"version": version, "at": at.isoformat()})


def _healthy(state_dir: Path, version: str, since: datetime) -> bool:
    h = read_json(Path(state_dir) / "health.json")
    try:
        return h.get("version") == version and datetime.fromisoformat(str(h.get("at"))) >= since
    except (ValueError, TypeError):
        return False


def _pending_file(program_dir: Path) -> Path:
    return Path(program_dir) / "update-state" / "pending.json"


def _blocked_file(program_dir: Path) -> Path:
    return Path(program_dir) / "update-state" / "blocked.json"


def run_apply(program_dir: Path, data_dir: Path, host: FleetHost, *, api_url: str, current: str | None = None,
              require_authenticode: bool = False, health_timeout_s: int = HEALTH_TIMEOUT_S) -> ApplyResult:
    """One pass: finish an interrupted update, or install the offered release if it is signed with our key, newer (or
    the one older version an administrator allowed) and not inside a blocked window."""
    program_dir, data_dir = Path(program_dir), Path(data_dir)
    state = data_dir / "state"
    log = Log(program_dir / "update-state" / "update.jsonl", host.now)

    def done(status: str, detail: str = "", version: str = "") -> ApplyResult:
        if status in ("updated", "rolled_back", "failed"):
            write_json(state / "update-result.json", {"status": status, "version": version, "detail": detail[:300],
                                                      "at": host.now().isoformat()})
        if status != "idle":
            log(f"update_{status}", version=version, detail=detail)
        return ApplyResult(status, detail, version)

    pending = read_json(_pending_file(program_dir))
    if pending:                                             # the PC restarted or this process died mid-update
        return done(*_watch(program_dir, state, host, pending, health_timeout_s))

    offer = read_json(state / "release-offer.json")
    if not offer:
        return done("idle", "no release offered")
    try:
        verified = verify_offer(offer, load_trusted_keys(program_dir), api_url)
    except UpdateError as e:
        return done("failed", f"refused: {e.message}")
    release = verified.release
    v = release.version
    current = current or installed_version(program_dir, host.service_exe(), host)
    allowed = allowed_downgrade(program_dir) == v
    downgrade = v != current and not is_newer(v, current)
    if v == current:
        if read_json(state / "update-result.json").get("status") == "failed":
            (state / "update-result.json").unlink()         # what was refused before no longer applies
        return done("idle", f"{current} is already installed", v)
    if downgrade and not allowed:
        return done("failed", older_refusal(v, current), v)
    blocked = read_json(_blocked_file(program_dir))
    if v in blocked and not allowed:
        return done("idle", f"{v} failed here before; waiting for a newer release", v)
    window = blocked_now(load_settings(state).get("blocked_windows") or [], host.local_now(),
                         span_s=health_timeout_s + 60)
    if window:
        return done("waiting", f"blocked window {window['start']}-{window['end']}", v)

    exe = program_dir / "versions" / v / "collector.exe"
    part = exe.parent / f"collector-{release.sha256[:12]}.part"     # kept when the line drops, and continued

    def refuse(why: str) -> ApplyResult:
        part.unlink(missing_ok=True)
        exe.unlink(missing_ok=True)
        write_json(_blocked_file(program_dir), {**blocked, v: why})
        return done("failed", why, v)

    exe.parent.mkdir(parents=True, exist_ok=True)
    try:
        host.download(release.url, part, release.size)
    except (httpx.HTTPError, OSError) as e:
        return done("failed", f"download failed: {e}", v)   # network: tried again next time, not blocked
    except CollectorError as e:
        part.unlink(missing_ok=True)
        return done("failed", f"download failed: {e.message}", v)
    if part.stat().st_size != release.size:
        return refuse("size does not match the signed manifest")
    if sha256_file(part) != release.sha256:
        return refuse("sha256 does not match the signed manifest")
    part.replace(exe)
    if require_authenticode and not host.signature_valid(exe):
        return refuse("the Authenticode signature is missing or invalid")
    try:
        got = host.exe_version(exe)
    except Exception as e:  # noqa: BLE001 - an exe that will not run is not installed
        return refuse(f"the new exe does not start: {e}")
    if got != v:
        return refuse(f"the new exe says it is {got!r}, the manifest says {v!r}")

    pending = {"version": v, "new": str(exe), "previous": str(host.service_exe()), "from": current,
               "switched_at": host.now().isoformat(), "keys": list(verified.next_keys), "downgrade": downgrade}
    write_json(_pending_file(program_dir), pending)         # before the switch, so a crash can be undone
    try:
        host.stop_service()
        host.set_service_exe(exe)
        host.start_service()
    except Exception as e:  # noqa: BLE001
        return done(*_roll_back(program_dir, host, pending, f"could not switch: {e}"))
    return done(*_watch(program_dir, state, host, pending, health_timeout_s))


def _watch(program_dir: Path, state: Path, host: FleetHost, pending: dict, timeout_s: int) -> tuple[str, str, str]:
    """(status, detail, version) once the switched version is healthy or has had its time."""
    v = str(pending["version"])
    since = datetime.fromisoformat(str(pending["switched_at"]))
    since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
    while True:
        if Path(host.service_exe()) != Path(str(pending["new"])):
            return _roll_back(program_dir, host, pending, "the switch to the new version never finished")
        running = host.service_state() == "running"
        if running and _healthy(state, v, since):
            finish_install(program_dir, v, tuple(pending.get("keys") or ()))
            if pending.get("downgrade"):                    # or the next pass would put the newer one straight back
                write_json(_blocked_file(program_dir), {**read_json(_blocked_file(program_dir)),
                                                        str(pending.get("from")): f"an administrator went back to {v}"})
            _pending_file(program_dir).unlink(missing_ok=True)
            return "updated", f"{pending.get('from')} -> {v}", v
        waited = (host.now() - since).total_seconds()
        if waited >= timeout_s:
            why = "it never reported healthy" if running else "the service is not running"
            return _roll_back(program_dir, host, pending, f"{why} within {timeout_s} s of starting {v}")
        if not running:
            host.start_service()                            # one crash is not yet a failed release
        host.sleep(min(POLL_S, timeout_s - waited))


def _roll_back(program_dir: Path, host: FleetHost, pending: dict, why: str) -> tuple[str, str, str]:
    v = str(pending["version"])
    host.stop_service()
    host.set_service_exe(Path(str(pending["previous"])))
    host.start_service()
    write_json(_blocked_file(program_dir), {**read_json(_blocked_file(program_dir)), v: why})
    _pending_file(program_dir).unlink(missing_ok=True)      # last: a failure above is retried next run
    return "rolled_back", why, v
