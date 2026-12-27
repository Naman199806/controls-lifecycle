"""Runs every live connection set up on this PC, beside the folders (brief 334).

Each connection is one thread with its own event loop, HTTP client and disk buffer, so one that breaks or hangs never
stops another. The approved signal map comes from the cloud inside ``run_connection``; this file decides what runs:

  start     set up on this PC (and its password typed) and the web still has it
  restart   its local settings, password or certificates changed, or the fleet page pushed a new config
  stop      removed on this PC or deleted on the web, or the service stops
  waiting   on the web but not set up here, or without its password: reported, so the web can say so

With no internet the last list from the cloud is used, so a restarted PC keeps reading.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from collector.diagnostics.redact import redact_text
from collector.live.cloud import list_connections
from collector.live.settings import ConnectionStore, LocalConnection, build_source
from collector.mapping.config import ConnectionConfig
from collector.mapping.runner import run_connection
from collector.updates.remote_config import apply_settings, load_settings, map_path

log = logging.getLogger("collector.live")

LIST_EVERY_S = 30.0
CHECK_EVERY_S = 2.0
HEALTH_EVERY_S = 60.0
STOP_WAIT_S = 10.0
MAX_RETRY_S = 300.0
SETTLED_S = 120.0             # a run this long was not a failed start: the next retry is soon again


@dataclass
class _Run:
    signature: str
    started: float
    stop: threading.Event = field(default_factory=threading.Event)
    thread: Optional[threading.Thread] = None
    error: Optional[str] = None


class Supervisor:
    def __init__(self, store: ConnectionStore, *, api_url: str, state_dir: Path,
                 http: Callable[[], httpx.Client], secrets_seen: Optional[list[str]] = None,
                 list_every_s: float = LIST_EVERY_S, check_every_s: float = CHECK_EVERY_S,
                 health_every_s: float = HEALTH_EVERY_S, run: Callable[..., Any] = run_connection,
                 clock: Callable[[], float] = time.monotonic,
                 buffer_max_mb: int = 2048, buffer_free_floor_mb: int = 1024) -> None:
        self.disk = {"buffer_max_mb": buffer_max_mb, "buffer_free_floor_mb": buffer_free_floor_mb}
        self.store, self.api_url, self.state_dir = store, api_url, Path(state_dir)
        self.http_factory = http
        self.run_connection = run
        self.secrets = secrets_seen if secrets_seen is not None else []
        self.list_every_s, self.check_every_s, self.health_every_s = list_every_s, check_every_s, health_every_s
        self.clock = clock
        self._http: Optional[httpx.Client] = None
        self._runs: dict[str, _Run] = {}
        self._stopping: dict[str, threading.Thread] = {}
        self._failures: dict[str, int] = {}
        self._retry_at: dict[str, tuple[str, float]] = {}       # connection -> (signature that failed, not before)
        self._reported: dict[str, tuple[float, str]] = {}
        self._next_list = 0.0
        self._known: Optional[set[str]] = self._cached()

    # --- what the web has ------------------------------------------------------------------------------
    @property
    def _cache(self) -> Path:
        return self.state_dir / "connections.json"

    def _cached(self) -> Optional[set[str]]:
        try:
            return {str(i) for i in json.loads(self._cache.read_text(encoding="utf-8"))["ids"]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = self.http_factory()
        return self._http

    def _refresh(self) -> None:
        if self.clock() < self._next_list:
            return
        self._next_list = self.clock() + self.list_every_s
        try:
            ids = {str(i["id"]) for i in list_connections(self._client())}
        except (httpx.HTTPError, ValueError) as e:
            log.warning("could not list the connections; keeping what was known", extra={"error": type(e).__name__})
            return
        if ids != self._known or not self._cache.is_file():
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self._cache.write_text(json.dumps({"ids": sorted(ids)}), encoding="utf-8")
        self._known = ids

    # --- reporting -------------------------------------------------------------------------------------
    def _report(self, cid: str, status: str, **body: Any) -> None:
        what = json.dumps([status, body], sort_keys=True)
        last = self._reported.get(cid)
        if last and last[1] == what and self.clock() - last[0] < self.health_every_s:
            return
        self._reported[cid] = (self.clock(), what)
        doc = {"status": status, "buffered": 0, "sent_at": datetime.now(timezone.utc).isoformat(), **body}
        try:
            self._client().post(f"/connections/{cid}/collector/health", json=doc).raise_for_status()
        except httpx.HTTPError:
            self._reported.pop(cid, None)                        # try again next time
            log.warning("could not report a connection's status", extra={"connection_id": cid})

    # --- one connection --------------------------------------------------------------------------------
    def _scrub(self, secret: Optional[str]) -> Callable[[str], str]:
        return lambda text: redact_text(text, [secret] if secret else [])[:500]

    def _signature(self, cid: str) -> str:
        pushed = load_settings(self.state_dir)
        return (f"{self.store.signature(cid)}:{json.dumps(pushed.get('read'), sort_keys=True)}:"
                f"{map_path(self.state_dir, cid).is_file()}")

    def _thread(self, run: _Run, cfg: ConnectionConfig, secret: Optional[str]) -> None:
        async def main() -> None:
            stop = asyncio.Event()
            http = self.http_factory()
            try:
                task = asyncio.create_task(self.run_connection(
                    cfg, source=build_source(cfg, secret), http=http, stop=stop, stats_out={},
                    scrub=self._scrub(secret)))
                while not task.done():
                    if run.stop.is_set():
                        stop.set()
                    await asyncio.wait({task}, timeout=0.1)
                task.result()
            finally:
                http.close()

        try:
            asyncio.run(main())
        except Exception as e:  # noqa: BLE001 - whatever breaks, it breaks this connection only
            run.error = self._scrub(secret)(f"{type(e).__name__}: {getattr(e, 'message', e)}")
            log.warning("a connection stopped: %s", run.error, extra={"connection_id": cfg.connection_id})

    def _start(self, local: LocalConnection, signature: str) -> None:
        secret = self.store.secret(local.id) if local.secret_name != "none" else None
        if secret and secret not in self.secrets:
            self.secrets.append(secret)                          # kept out of the diagnostics bundle
        cfg = apply_settings(replace(local.config(api_url=self.api_url, state_dir=self.state_dir), **self.disk),
                             self.state_dir)
        run = _Run(signature, self.clock())
        run.thread = threading.Thread(target=self._thread, args=(run, cfg, secret),
                                      name=f"connection-{local.id[-8:]}", daemon=True)
        self._runs[local.id] = run
        run.thread.start()
        log.info("connection started", extra={"connection_id": local.id})

    def _stop(self, cid: str, wait: float = STOP_WAIT_S) -> None:
        run = self._runs.pop(cid, None)
        if run is None or run.thread is None:
            return
        run.stop.set()
        run.thread.join(wait)
        if run.thread.is_alive():                                # never start a second reader on the same buffer
            self._stopping[cid] = run.thread

    def alive(self, cid: str) -> bool:
        run = self._runs.get(cid)
        return bool(run and run.thread and run.thread.is_alive())

    def _keep(self, cid: str) -> None:
        """Make this connection, set up on this PC, be in the state it should be in."""
        local = self.store.load(cid)
        if local is None:
            return
        missing = local.missing_secret(self.store)
        if missing:
            self._stop(cid)
            self._report(cid, "waiting", waiting_for="password")
            return
        signature = self._signature(cid)
        run = self._runs.get(cid)
        if run and run.signature != signature:
            self._stop(cid)
            self._failures.pop(cid, None)
            run = None
        if run and self.alive(cid):
            return
        if run:                                                  # it ended by itself
            self._runs.pop(cid)
            if self.clock() - run.started >= SETTLED_S:
                self._failures.pop(cid, None)
            n = self._failures[cid] = self._failures.get(cid, 0) + 1
            self._retry_at[cid] = (signature, self.clock() + min(MAX_RETRY_S, 5.0 * 2 ** (n - 1)))
            self._reported.pop(cid, None)
            self._report(cid, "down", error=run.error or "the connection stopped")
        failed = self._retry_at.get(cid)
        if failed and failed[0] == signature and self.clock() < failed[1]:
            return
        self._retry_at.pop(cid, None)
        stopping = self._stopping.get(cid)
        if stopping and stopping.is_alive():
            return
        self._stopping.pop(cid, None)
        self._start(local, signature)

    def tick(self) -> None:
        self._refresh()
        local = set(self.store.ids())
        wanted = local if self._known is None else local & self._known
        for cid in set(self._runs) - wanted:
            self._stop(cid)
        for cid in sorted(wanted):
            try:
                self._keep(cid)
            except Exception as e:  # noqa: BLE001 - one broken settings file must not stop the others
                self._stop(cid)
                log.warning("a connection cannot start", extra={"connection_id": cid, "error": type(e).__name__})
                self._report(cid, "down", error=redact_text(str(getattr(e, "message", e)))[:500])
        for cid in sorted((self._known or set()) - local):
            self._report(cid, "waiting", waiting_for="setup")

    def run(self, stop: threading.Event) -> None:
        try:
            while not stop.is_set():
                try:
                    self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("could not check the live connections")
                stop.wait(self.check_every_s)
        finally:
            self.close()

    def close(self) -> None:
        for run in self._runs.values():
            run.stop.set()
        for cid in list(self._runs):
            self._stop(cid)
        if self._http is not None:
            self._http.close()
            self._http = None


__all__ = ["Supervisor"]
