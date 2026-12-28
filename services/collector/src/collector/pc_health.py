"""What the collector knows about its own PC (brief 367), sent in the heartbeat's ``pc`` block.

Only these: free disk and how fast it shrinks, the collector's own memory, its starts in the last 7 days and why, how
long Windows has been up, whether Windows waits for a restart, and our own service's start setting. Nothing about the
person, the network or other programs. Outside our own state folder everything is read only: two registry keys'
existence and our own service's configuration.

Why a start happened is only what was measured: a new collector version or a restart Windows Update was waiting for is
``update``; Windows started again and we were never told to stop is ``power`` (the PC went off without shutting down);
the collector died while Windows kept running is ``crash``; a requested stop is ``restart``.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from collector import __version__, space

log = logging.getLogger("collector.pc")

FIELDS = ("disk_free_bytes", "disk_shrink_bytes_per_day", "memory_bytes", "starts", "windows_up_s", "restart_pending",
          "service_start", "utc_offset_min")
STARTS_FILE, DISK_FILE = "pc-starts.json", "pc-disk.json"
KEEP = timedelta(days=7)
MAX_STARTS = 100                     # a crash loop must not grow the file or the heartbeat without end
SAMPLE_EVERY_S = 3600
MIN_SPAN_S = 6 * 3600                # less than this says nothing about a rate
FREED_BYTES = 1024**3                # this much coming back is a clean-up: measure from there
SAME_BOOT_S = 120
SERVICE_NAME = "ControlsLifecycleCollector"


def _uptime_s() -> Optional[int]:
    try:
        if sys.platform == "win32":
            import ctypes

            tick = ctypes.windll.kernel32.GetTickCount64
            tick.restype = ctypes.c_uint64
            return int(tick() // 1000)
        return int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError, AttributeError):
        return None


def _memory() -> Optional[int]:
    """This process only."""
    try:
        if sys.platform != "win32":
            return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak_ws", "ws", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
                                               "pagefile", "peak_pagefile")]

        kernel, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        got = Counters(cb=ctypes.sizeof(Counters))
        if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(got), got.cb):
            return None
        return int(got.ws)
    except (OSError, ValueError, AttributeError, IndexError):
        return None


def _restart_pending() -> tuple[Optional[bool], Optional[bool]]:
    """(Windows waits for a restart, Windows Update is what waits)."""
    if sys.platform != "win32":
        return None, None
    import winreg

    base = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\"
    found = []
    for key in ("Component Based Servicing\\RebootPending", "WindowsUpdate\\Auto Update\\RebootRequired"):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + key, 0,
                                           winreg.KEY_READ | winreg.KEY_WOW64_64KEY))
            found.append(True)
        except FileNotFoundError:
            found.append(False)
        except OSError:
            return None, None
    return any(found), any(found)


def _service_start() -> Optional[str]:
    """Our own service's start setting; None when this is not Windows or it may not be asked."""
    if sys.platform != "win32":
        return None
    try:
        import win32service as ws
    except ImportError:
        return None
    try:
        scm = ws.OpenSCManager(None, None, ws.SC_MANAGER_CONNECT)
        try:
            try:
                h = ws.OpenService(scm, SERVICE_NAME, ws.SERVICE_QUERY_CONFIG)
            except ws.error as e:
                return "not_installed" if e.winerror == 1060 else None
            try:
                start = ws.QueryServiceConfig(h)[1]
                if start == ws.SERVICE_DISABLED:
                    return "disabled"
                if start != ws.SERVICE_AUTO_START:
                    return "manual"
                delayed = ws.QueryServiceConfig2(h, ws.SERVICE_CONFIG_DELAYED_AUTO_START_INFO)
                return "delayed" if delayed else "automatic"
            finally:
                ws.CloseServiceHandle(h)
        finally:
            ws.CloseServiceHandle(scm)
    except ws.error:
        return None


@dataclass(frozen=True)
class Probes:
    wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    free_disk: Callable[[Path], Optional[int]] = space.free_disk
    uptime_s: Callable[[], Optional[int]] = _uptime_s
    restart_pending: Callable[[], tuple[Optional[bool], Optional[bool]]] = _restart_pending
    service_start: Callable[[], Optional[str]] = _service_start
    memory: Callable[[], Optional[int]] = _memory


def _read(path: Path, empty):
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    return got if isinstance(got, type(empty)) else empty


def _write(path: Path, value) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:                      # a full disk is one of the things this reports
        log.warning("could not keep the PC facts", extra={"error": type(e).__name__})


def shrink_per_day(samples: list) -> Optional[float]:
    """Bytes of free disk lost per day since the last clean-up. The single largest drop is left out, so one copied
    file is not read as a disk that keeps filling."""
    first = 0
    for i in range(1, len(samples)):
        if samples[i][1] - samples[i - 1][1] >= FREED_BYTES:
            first = i
    run = samples[first:]
    if len(run) < 3 or run[-1][0] - run[0][0] < MIN_SPAN_S:
        return None
    steps = [(a[1] - b[1], b[0] - a[0]) for a, b in zip(run, run[1:])]
    drop, seconds = max(steps)
    span = run[-1][0] - run[0][0] - seconds
    if span <= 0:
        return None
    return round(max(0.0, (run[0][1] - run[-1][1] - drop) / span * 86400))


class PcHealth:
    def __init__(self, state_dir: Path | str, *, version: str = __version__, probes: Probes = Probes()) -> None:
        self.dir, self.version, self.probes = Path(state_dir), version, probes
        self._lock = threading.Lock()
        self._running = False                  # only the process that recorded its start may record its end
        self._abandoned = False

    # ---- starts -----------------------------------------------------------------------------------------------------

    def _boot(self) -> tuple[Optional[float], Optional[int]]:
        up = self.probes.uptime_s()
        return (None if up is None else self.probes.wall().timestamp() - up), up

    def _why(self, last: dict) -> str:
        if not last:
            return "first"
        boot, up = self._boot()
        before_boot, before_up = last.get("boot"), last.get("up")
        rebooted = (boot is not None and before_boot is not None
                    and (abs(boot - before_boot) > SAME_BOOT_S or up < (before_up or 0)))
        clean = bool(last.get("clean"))
        if rebooted:
            if not clean:
                return "power"
            if last.get("update_waiting"):
                return "update"
        if last.get("version") != self.version:
            return "update"
        return "restart" if clean else "crash"

    def _mark(self, data: dict, *, clean: bool) -> None:
        boot, up = self._boot()
        data["last"] = {"version": self.version, "boot": boot, "up": up, "clean": clean,
                        "update_waiting": bool(self.probes.restart_pending()[1])}
        _write(self.dir / STARTS_FILE, data)

    def started(self) -> str:
        with self._lock:
            data = _read(self.dir / STARTS_FILE, {})
            why = self._why(data.get("last") or {})
            now = self.probes.wall()
            starts = [s for s in data.get("starts") or [] if now - datetime.fromisoformat(s["at"]) < KEEP]
            data["starts"] = [*starts, {"at": now.astimezone().isoformat(timespec="seconds"), "why": why}][-MAX_STARTS:]
            self._mark(data, clean=False)
            self._running = True
            return why

    def alive(self) -> None:
        with self._lock:
            if self._running:
                self._mark(_read(self.dir / STARTS_FILE, {}), clean=False)

    def stopped(self) -> None:
        with self._lock:
            if self._running and not self._abandoned:
                self._mark(_read(self.dir / STARTS_FILE, {}), clean=True)
                self._running = False

    def abandon(self) -> None:
        """The reading died by itself: whatever stops the threads now, this was not a clean stop."""
        self._abandoned = True

    def watch(self, stop: threading.Event) -> threading.Thread:
        """Record the start, and the clean stop as soon as one is asked for (Windows gives a shutdown seconds)."""
        self.started()

        def wait() -> None:
            stop.wait()
            self.stopped()

        t = threading.Thread(target=wait, name="pc-stop", daemon=True)
        t.start()
        return t

    # ---- the report -------------------------------------------------------------------------------------------------

    def _sample(self, now: datetime, free: int) -> list:
        path = self.dir / DISK_FILE
        samples = [s for s in _read(path, []) if now.timestamp() - s[0] < KEEP.total_seconds()]
        if not samples or now.timestamp() - samples[-1][0] >= SAMPLE_EVERY_S:
            samples.append([now.timestamp(), free])
            _write(path, samples)
        return samples

    def report(self) -> dict:
        """The heartbeat's ``pc`` block. A fact that cannot be measured is left out, never guessed."""
        self.alive()
        p, now = self.probes, self.probes.wall()
        out: dict = {"utc_offset_min": int((now.astimezone().utcoffset() or timedelta()).total_seconds() // 60)}
        free = p.free_disk(self.dir)
        if free is not None:
            out["disk_free_bytes"] = int(free)
            with self._lock:
                rate = shrink_per_day(self._sample(now, int(free)))
            if rate is not None:
                out["disk_shrink_bytes_per_day"] = rate
        starts = _read(self.dir / STARTS_FILE, {}).get("starts")
        if starts is not None:
            out["starts"] = [s for s in starts if now - datetime.fromisoformat(s["at"]) < KEEP]
        for name, value in (("memory_bytes", p.memory()), ("windows_up_s", p.uptime_s()),
                            ("restart_pending", p.restart_pending()[0]), ("service_start", p.service_start())):
            if value is not None:
                out[name] = value
        return out


__all__ = ["FIELDS", "PcHealth", "Probes", "shrink_per_day"]
