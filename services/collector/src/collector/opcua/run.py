"""The OPC UA collector loop: connect (read-only), subscribe or poll, buffer to disk, upload in batches.

Two tasks share one stop event:
  reader    connect -> read-only check -> subscribe / poll; a lost server is retried with backoff
            (1 s, 2 s, 4 s ... 60 s) while buffered data keeps uploading.
  uploader  every flush_interval_s, `LiveUploader.flush` in a worker thread (HTTP is blocking).
A config problem (for example a session that can write) stops both and is raised to the caller.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

import httpx

from collector.errors import CollectorConfigError
from collector.opcua.collector import OpcuaCollector
from collector.opcua.config import LiveConfig
from collector.opcua.readonly import OpcuaUnavailable, ReadOnlySession
from collector.outbox import backoff_seconds
from collector.upload import LiveBuffer, LiveUploader

log = logging.getLogger("collector.opcua")

SERVER_STATE_NODE = "i=2259"            # Server.ServerStatus.State: read as a cheap liveness check
MAX_RECONNECT_S = 60.0


def _session_factory(cfg: LiveConfig, password: Optional[str]) -> Callable[[], ReadOnlySession]:
    o = cfg.opcua
    return lambda: ReadOnlySession(o.endpoint, username=o.username, password=password, security=o.security,
                                   certificate=str(o.certificate) if o.certificate else None,
                                   private_key=str(o.private_key) if o.private_key else None,
                                   timeout=o.timeout_s)


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


async def run_collector(cfg: LiveConfig, *, http: httpx.Client, stop: asyncio.Event,
                        session_factory: Optional[Callable[[], ReadOnlySession]] = None,
                        password: Optional[str] = None, reconnect_base_s: float = 1.0,
                        backoff: Callable[[int], float] = backoff_seconds,
                        stats_out: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Run until `stop` is set. Returns (and keeps updating `stats_out` with) counters for the doctor."""
    stats: dict[str, Any] = stats_out if stats_out is not None else {}
    stats.update(connected=False, reconnects=0, last_error=None)
    factory = session_factory or _session_factory(cfg, password)
    buffer = LiveBuffer(cfg.buffer_path, max_rows=cfg.max_buffer_rows)
    uploader = LiveUploader(http, buffer, backoff=backoff)
    collector = OpcuaCollector(cfg.opcua, buffer)
    fatal: list[BaseException] = []

    async def reader() -> None:
        attempts = 0
        interval = cfg.opcua.interval_ms / 1000
        while not stop.is_set():
            session = factory()
            try:
                await session.connect()
                collector.forget_states()
                await collector.start(session)
                stats.update(connected=True, last_error=None)
                attempts = 0
                while not stop.is_set():
                    if cfg.opcua.mode == "poll":
                        await collector.poll_once(session)
                    else:
                        alive = (await session.read([SERVER_STATE_NODE]))[0]
                        if not alive.good:
                            raise OpcuaUnavailable("OPC UA server stopped answering")
                    await _wait(stop, interval if cfg.opcua.mode == "poll" else max(interval, 1.0))
            except CollectorConfigError as e:
                fatal.append(e)
                stop.set()
            except Exception as e:                       # server gone, session closed, timeout ...
                attempts += 1
                stats.update(connected=False, reconnects=stats["reconnects"] + 1, last_error=type(e).__name__)
                log.warning("opcua connection lost", extra={"error": type(e).__name__, "attempts": attempts})
                await _wait(stop, min(MAX_RECONNECT_S, reconnect_base_s * 2 ** (attempts - 1)))
            finally:
                await session.unsubscribe_all()
                await session.disconnect()
                stats["connected"] = False

    async def flusher() -> None:
        while not stop.is_set():
            res = await asyncio.to_thread(uploader.flush)
            stats.update(sent_samples=stats.get("sent_samples", 0) + res.sent_samples,
                         sent_events=stats.get("sent_events", 0) + res.sent_events,
                         upload_error=res.error, pending=buffer.pending())
            await _wait(stop, cfg.flush_interval_s)

    try:
        await asyncio.gather(reader(), flusher())
    finally:
        if not fatal and uploader.next_attempt_at == 0:
            await asyncio.to_thread(uploader.flush)          # last send on a clean stop; the rest stays buffered
        stats.update(collector.stats, pending=buffer.pending(), **{f"buffer_{k}": v for k, v in buffer.stats().items()})
        buffer.close()
    if fatal:
        raise fatal[0]
    return stats


__all__ = ["run_collector"]
