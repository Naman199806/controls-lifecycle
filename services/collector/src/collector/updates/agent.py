"""The collector's side of the fleet: one outbound check-in a minute.

    POST /collector/fleet/checkin                 version, applied config, last update result
                                                  <- newer config, signed release offer, diagnostics request
    POST /collector/fleet/diagnostics/{id}        the redacted bundle someone asked for

A check-in that succeeds writes the health marker the installer waits for. A config the collector refuses is reported
and the previous one stays. Nothing here raises out of ``run_once``: a bad answer can never stop an upload.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from collector import __version__
from collector.errors import CollectorError
from collector.updates.installer import write_health
from collector.updates.remote_config import apply_config, load_settings, read_json, write_json

log = logging.getLogger("collector.fleet")

CHECKIN_PATH = "/collector/fleet/checkin"
INTERVAL_S = 60.0


class RemoteAgent:
    def __init__(self, http: httpx.Client, *, site: str, state_dir: Path, version: str = __version__,
                 diagnostics: Optional[Callable[[], dict[str, Any]]] = None,
                 on_config: Optional[Callable[[dict[str, Any]], None]] = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 interval_s: float = INTERVAL_S) -> None:
        self.http, self.site, self.version, self.state_dir = http, site, version, Path(state_dir)
        self.diagnostics, self.on_config, self.now, self.interval_s = diagnostics, on_config, now, interval_s
        self.config_error: Optional[str] = None
        self.last_error: Optional[str] = None

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"site": self.site, "version": self.version,
                                "config_version": int(load_settings(self.state_dir).get("version") or 0)}
        if self.config_error:
            body["config_error"] = self.config_error[:300]
        result = read_json(self.state_dir / "update-result.json")
        if result:
            body["update"] = {k: str(result.get(k) or "")[:300] for k in ("status", "version", "detail")}
        return body

    def run_once(self) -> bool:
        try:
            r = self.http.post(CHECKIN_PATH, json=self.payload())
            r.raise_for_status()
            answer = r.json()
            write_health(self.state_dir, self.version, self.now())
            self._apply(answer.get("config"))
            self._offer(answer.get("release"))
            self._diagnose(answer.get("diagnostics_id"))
        except Exception as e:  # noqa: BLE001 - logged, retried on the next beat
            self.last_error = type(e).__name__
            log.warning("fleet check-in failed; will retry", extra={"error": self.last_error})
            return False
        self.last_error = None
        return True

    def _apply(self, config: Any) -> None:
        if not config:
            return
        try:
            settings = apply_config(self.state_dir, int(config["version"]), config["document"])
        except CollectorError as e:
            self.config_error = f"v{config.get('version')}: {e.message}"
            log.warning("cloud config refused; keeping the current one", extra={"code": e.code})
            return
        self.config_error = None
        log.info("cloud config applied", extra={"config_version": settings["version"]})
        if self.on_config:
            self.on_config(settings)

    def _offer(self, release: Any) -> None:
        """Left for the installer, which verifies it. No longer offered (halted) means removed."""
        path = self.state_dir / "release-offer.json"
        if release:
            write_json(path, {"manifest": release.get("manifest"), "signature": release.get("signature")})
        else:
            path.unlink(missing_ok=True)

    def _diagnose(self, request_id: Any) -> None:
        if not request_id or self.diagnostics is None:
            return
        self.http.post(f"/collector/fleet/diagnostics/{request_id}",
                       json={"bundle": self.diagnostics()}).raise_for_status()

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.run_once()
            stop.wait(self.interval_s)
