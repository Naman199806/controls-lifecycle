"""A plant PC that exists only in memory (SAMPLE): the service, its exe path, a download and a clock that sleep moves."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collector.updates import manifest
from collector.updates.installer import write_health

API = "https://api.example.test"
OLD = "1.0.0"
T0 = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)          # a Monday, mid-shift


class SampleHost:
    """``releases`` maps a version to how its exe behaves: "healthy", "crashes" or "silent" (runs, never reports)."""

    def __init__(self, program_dir: Path, state_dir: Path, releases: dict[str, str] | None = None) -> None:
        self.state_dir = state_dir
        self.behaviour = releases or {}
        self.exe = program_dir / "collector.exe"
        self.exe.parent.mkdir(parents=True, exist_ok=True)
        self.exe.write_bytes(payload(OLD))
        self.current = self.exe
        self.running = True
        self.clock = T0
        self.local = T0.replace(tzinfo=None)
        self.calls: list[str] = []
        self.downloads: dict[str, bytes] = {}

    def download(self, url: str, dest: Path, max_bytes: int) -> None:
        self.calls.append("download")
        data = self.downloads.get(url)
        if data is None:
            data = payload(url.rsplit("/", 2)[-2])
        dest.write_bytes(data[:max_bytes])

    def exe_version(self, exe: Path) -> str:
        return exe.read_bytes().decode().split()[1]

    def signature_valid(self, exe: Path) -> bool:
        return True

    def service_exe(self) -> Path:
        return self.current

    def set_service_exe(self, exe: Path) -> None:
        self.calls.append(f"point {exe.parent.name}")
        self.current = exe

    def _version(self) -> str:
        return OLD if self.current == self.exe else self.current.parent.name

    def service_state(self) -> str:
        return "running" if self.running else "stopped"

    def stop_service(self) -> None:
        self.calls.append("stop")
        self.running = False

    def start_service(self) -> None:
        self.calls.append("start")
        self.running = self.behaviour.get(self._version()) != "crashes"

    def sleep(self, seconds: float) -> None:
        self.clock += timedelta(seconds=seconds)
        if self.running and self.behaviour.get(self._version(), "healthy") == "healthy":
            write_health(self.state_dir, self._version(), self.clock)

    def now(self) -> datetime:
        return self.clock

    def local_now(self) -> datetime:
        return self.local


def payload(version: str) -> bytes:
    return f"SAMPLE-EXE {version}".encode()


def signed(private_pem: bytes, version: str, **over) -> dict[str, str]:
    body = payload(version)
    doc = {"version": version, "url": f"{API}/releases/{version}/collector.exe",
           "sha256": hashlib.sha256(body).hexdigest(), "size": len(body), **over}
    text = json.dumps(doc)
    return {"manifest": text, "signature": manifest.sign_manifest(private_pem, text)}
