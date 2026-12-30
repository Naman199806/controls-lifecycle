"""The live connection loop (brief 113): test, browse, subscribe the confirmed map, store and forward.

Three tasks share one stop event:
  reader    connect (backoff 1 s, 2 s ... reconnect_max_s) -> browse -> report the test result -> fetch the signal
            map -> subscribe its addresses. Every map_refresh_s the map is fetched again; when its addresses
            change the reader resubscribes. A lost source is reported (health "down") and retried.
            A link that is up but has stopped delivering (watchdog.py, brief 333) is subscribed again.
            After a lost link or a restart (brief 336) the reader takes up the kept subscription where the source
            can, asks it for what was missed, and records as a gap what cannot be got back.
  uploader  every flush_interval_s, send buffered values (oldest first) to the API in a worker thread.
  health    every health_interval_s, report up / quiet / down, the buffered count and this host's clock.

Values go to the disk buffer first, so an internet outage loses nothing (store-and-forward). Read-only toward the
plant always: the source adapter only reads; the only writes are HTTPS calls to our own API.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from typing import Any, Optional

import httpx

from collector.errors import CollectorConfigError
from collector.mapping.buffer import SignalBuffer
from collector.mapping.clock import ClockMeter
from collector.mapping.config import ConnectionConfig
from collector.mapping.signal_map import load_signal_map
from collector.mapping.uplink import SignalMap, Uplink
from collector.mapping.watchdog import DeliveryWatch
from collector.sources.base import Source, SourceGap, Value

log = logging.getLogger("collector.connection")

CHECK_EVERY_S = 5.0                      # how often a quiet source is asked "are you still there?"
READ_TIMEOUT_S = 30.0
IDENTIFY_TIMEOUT_S = 15.0                 # brief 377: a source that answers this late offers nothing this time


def _watch_times(cfg: ConnectionConfig, source: Source) -> tuple[float, float]:
    """(how often to check delivery, how long a newer value may stay undelivered). A polled source answers a whole
    query per check, so it is asked less often and given several polls."""
    period = cfg.period_ms / 1000.0
    polled = type(source).subscribe is Source.subscribe
    if polled:
        period = max(period, source.poll_seconds)
    every = cfg.watch_every_s or (max(60.0, 3 * period) if polled else 10.0)
    return every, cfg.watch_grace_s or max(10.0, 3 * period)


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


async def run_connection(cfg: ConnectionConfig, *, source: Source, http: httpx.Client, stop: asyncio.Event,
                         stats_out: Optional[dict[str, Any]] = None,
                         clock: Callable[[], float] = time.monotonic,
                         scrub: Callable[[str], str] = str, keeps_reading: bool = True) -> None:
    """`clock` is the one source of time for the map refresh and the upload back-off. Production uses the monotonic clock; the
    plant rig passes a simulated clock so a slow machine and a fast one take the same decisions.

    `keeps_reading` False: no reading stretches are recorded (brief 368). They are times of day, which a time-compressed
    simulation does not have: there they would say how fast the machine ran."""
    stats: dict[str, Any] = stats_out if stats_out is not None else {}
    stats.update(connected=False, values=0, sent=0, dropped=0, buffered=0, last_error=None, subscribed=0, evicted=0,
                 resubscribes=0)
    buffer = SignalBuffer(cfg.state_dir / f"connection-{cfg.connection_id}.sqlite", max_rows=cfg.buffer_max_rows,
                          max_bytes=cfg.buffer_max_mb * 1024**2, floor_bytes=cfg.buffer_free_floor_mb * 1024**2)
    buffer.reading_recover()                             # brief 368: what was open when the PC went off ends there
    evicted_before = buffer.dropped                      # the disk file keeps its count across restarts; stats count this run
    uplink = Uplink(http, cfg.connection_id, backoff_base=min(5.0, cfg.flush_interval_s), clock=clock)
    fatal: list[BaseException] = []
    watch_every, watch_grace = _watch_times(cfg, source)
    watch = DeliveryWatch(clock=clock, grace_s=watch_grace, quiet_after_s=cfg.quiet_after_s)
    recovered: dict[str, Any] = {}                       # the last resubscribe: at (monotonic), reason
    said: dict[str, Any] = {"status": "up"}              # the last heartbeat's words
    who: Optional[dict[str, Any]] = None                 # what the source says it is (brief 377); None: not asked yet

    def on_value(v: Value) -> None:
        watch.delivered(v)
        if not v.good:
            return
        if isinstance(v.value, float) and not math.isfinite(v.value):     # NaN / inf cannot be sent as JSON
            stats["not_finite"] = stats.get("not_finite", 0) + 1
            return
        buffer.add([v])
        stats["values"] += 1

    # brief 366: how far the source's clock is from the server's, from live changes only
    meter = ClockMeter("none" if not source.own_time else
                       "query" if type(source).subscribe is Source.subscribe else "subscription")

    def on_live(v: Value) -> None:
        arrived = uplink.server_time()
        if arrived is not None:
            meter.note(v, arrived, clock())
        on_value(v)

    def keep_gaps(gaps: list[SourceGap]) -> None:
        for g in gaps:
            buffer.add_gap(g.start, g.end, g.reason, g.addresses)
            stats["gaps"] = stats.get("gaps", 0) + 1
            log.warning("a stretch could not be read: %s to %s, %s", g.start.isoformat(), g.end.isoformat(), g.reason,
                        extra={"kind": cfg.kind})

    async def ask_identity() -> None:
        """Never in the way of the values: whatever the source does with the question, reading goes on. What it says is
        not logged (a serial number is plant data)."""
        nonlocal who
        try:
            who = await asyncio.wait_for(source.identify(), IDENTIFY_TIMEOUT_S)
        except Exception as e:
            who = {}
            log.warning("the source did not say what it is (%s)", type(e).__name__, extra={"kind": cfg.kind})

    async def report() -> None:
        if not stats["connected"] and stats["last_error"] is None:
            return                          # just started, still connecting: neither up nor down is known yet
        quiet = watch.quiet_for() if stats["connected"] else None
        status = "down" if not stats["connected"] else "quiet" if quiet is not None else "up"
        said.update(status=status, quiet_for_s=quiet, error=None if stats["connected"] else stats["last_error"])
        if stats["connected"] and source.identifies_by_listening:
            await ask_identity()
        again = None if not recovered else {"ago_s": round(max(0.0, clock() - recovered["at"]), 1),
                                             "reason": recovered["reason"][:500], "count": stats["resubscribes"]}
        await asyncio.to_thread(uplink.send_health, status, buffered=buffer.count(),
                                error=None if stats["connected"] else stats["last_error"], quiet_for_s=quiet,
                                resubscribed=again, source_clock=meter.report(clock()),
                                waiting_nodes=source._waiting_nodes() if stats["connected"] else (),
                                identity=who if stats["connected"] else None)

    async def current_values(addresses: list[str]) -> Optional[list[Value]]:
        try:
            return await asyncio.wait_for(source.read(addresses), READ_TIMEOUT_S)
        except Exception:                                    # check() decides whether the link itself is gone
            log.warning("could not read the current values", extra={"kind": cfg.kind}, exc_info=True)
            return None

    async def last_heard(added: list[str]) -> None:
        """For tags just added to the map: the value heard before, with its own time. Without it a tag that rarely
        changes shows nothing until it does."""
        await asyncio.sleep(0)                                # what subscribe() itself handed over comes first
        have = buffer.anchors()
        for v in await current_values(added) or [] if added else []:
            if v.address not in have or have[v.address] < v.ts:
                on_value(v)

    async def check_delivery(addresses: list[str]) -> None:
        """Connected, but is anything arriving? If not: subscribe again, take the current values, say why."""
        if source._direct_read:
            got = await current_values(addresses)
            why = watch.compare(got) if got is not None else None
        else:
            why = watch.silent()
        if why is None:
            return
        log.warning("delivery stopped; subscribing again: %s", why, extra={"kind": cfg.kind})
        stats["resubscribes"] += 1
        recovered.update(at=clock(), reason=why)
        if source._direct_read:                              # a change was missed: not read since the last good look
            buffer.reading_end("source_down")
        await source.unsubscribe()
        if not source._direct_read:                          # a broker sends nothing again on the same session
            await source.close()
            await source.connect()
        meter.hold(clock())
        await source.subscribe(addresses, on_live, period_ms=cfg.period_ms)
        watch.subscribed(addresses)
        got = [v for v in await current_values(addresses) or [] if v.good]
        source._rewind({v.address: v.ts for v in got})
        for v in got:                                        # the API keeps each (address, time) once
            on_value(v)
        await report()

    async def reader() -> None:
        attempt = 0
        kept = False                                    # a subscription survives on the server through this drop
        current: list[str] = []
        lost = (buffer.anchors(), buffer.heard())       # what a restart of this collector may have missed
        restarted = True
        carry: Optional[datetime] = None                # where a stretch may carry on from: what was missed came back
        while not stop.is_set():
            resumed = False
            try:
                if kept:
                    meter.hold(clock())                              # what was queued arrives first: it is old
                    resumed = await source.resume()
                    if not resumed:
                        await source.close()
                        kept = False
                if not resumed:
                    await source.connect()
            except CollectorConfigError as e:
                fatal.append(e)
                stop.set()
                return
            except Exception as e:                                   # unreachable, refused, bad login
                attempt += 1
                stats["last_error"] = scrub(f"{type(e).__name__}: {e}")
                await asyncio.to_thread(_quiet, uplink.send_browse, [], ok=False, error=stats["last_error"][:500])
                await _sleep(stop, min(cfg.reconnect_max_s, 2 ** (attempt - 1)))
                continue
            attempt = 0
            stats["connected"] = True
            kept = False
            listed: Optional[set[str]] = None          # what the last listing sent to the API held
            try:
                await ask_identity()                   # before polling: a PLC is asked on the same session
                if who:
                    await report()
                if resumed:
                    stats["resumed"] = stats.get("resumed", 0) + 1
                    watch.subscribed(current)
                else:
                    current = []
                    nodes = await source.browse()
                    listed = {n.address for n in nodes}
                    await asyncio.to_thread(_quiet, uplink.send_browse, nodes, ok=True)
                next_map = clock() + cfg.map_refresh_s if resumed else 0.0
                next_watch = clock() + watch_every
                while not stop.is_set():
                    heard = await source.check()                 # a dead link raises here, and we reconnect below
                    if heard is not None and lost is None:
                        buffer.set_heard(heard)
                    keep_gaps(source.take_gaps())
                    if clock() >= next_map:
                        next_map = clock() + cfg.map_refresh_s
                        m = await asyncio.to_thread(_map_or_none, uplink, cfg)
                        if m is not None:                     # the only values a full disk may thin
                            buffer.set_thinnable(str(i["address"]) for i in m.items if i.get("role") == "speed")
                        if m is not None and m.addresses != current:
                            await source.unsubscribe()
                            if m.addresses:
                                watch.subscribed(m.addresses)
                                meter.hold(clock())
                                await source.subscribe(m.addresses, on_live, period_ms=cfg.period_ms)
                                if not source._direct_read:           # it sends on change only: a quiet tag says nothing
                                    await last_heard(sorted(set(m.addresses) - set(current)))
                            current = m.addresses
                            stats["subscribed"] = len(current)
                        if not current and listed is not None and source.lists_by_listening:
                            nodes = await source.browse()
                            if {n.address for n in nodes} != listed:
                                listed = {n.address for n in nodes}
                                await asyncio.to_thread(_quiet, uplink.send_browse, nodes, ok=True)
                    if current and lost is not None:
                        anchors = {a: t for a, t in lost[0].items() if a in current}
                        values, gaps = await source.catch_up(current, anchors, lost[1], resumed=resumed)
                        for v in values:                          # their own times; the API keeps each once
                            if v.good and not (isinstance(v.value, float) and not math.isfinite(v.value)):
                                buffer.add([v])
                                stats["values"] += 1
                        keep_gaps(gaps)
                        # over a restart only history that actually answered counts: nobody was looking meanwhile
                        came_back = source._covers(resumed) and (bool(values) or not restarted)
                        carry = buffer.reading_last_end() if came_back else None
                        lost, restarted = None, False
                        meter.hold(clock())
                    if current and clock() >= next_watch:
                        next_watch = clock() + watch_every
                        await check_delivery(current)
                    if not current:
                        buffer.reading_end("stopped")             # nothing is mapped: nothing is read
                    elif source._poll_failed:
                        buffer.reading_end("source_down")
                    elif lost is None and keeps_reading:
                        buffer.reading_good(datetime.now(timezone.utc), since=carry)
                        carry, restarted = None, False
                    await _sleep(stop, min(cfg.map_refresh_s, CHECK_EVERY_S, watch_every))
            except CollectorConfigError as e:                        # e.g. an OPC UA user that can write
                fatal.append(e)
                stop.set()
            except Exception as e:
                buffer.reading_end("source_down")
                stats["last_error"] = scrub(f"{type(e).__name__}: {e}")
                stats["reconnects"] = stats.get("reconnects", 0) + 1
                meter.hold(clock())
                log.warning("connection source lost; reconnecting", extra={"kind": cfg.kind})
                if lost is None:
                    lost = (buffer.anchors(), buffer.heard())
                if not stop.is_set():
                    try:
                        kept = await source.suspend()
                    except Exception:
                        log.debug("could not keep the subscription", exc_info=True)
                await asyncio.to_thread(uplink.send_health, "down", buffered=buffer.count(), error=stats["last_error"])
            finally:
                stats["connected"] = False
                if not kept:
                    try:
                        await source.close()
                    except Exception:
                        pass
        if kept:                                        # stopped while the link was down
            await source.close()

    async def uploader() -> None:
        while True:
            r = await asyncio.to_thread(uplink.flush, buffer)
            stats["sent"] += r.sent
            stats["dropped"] += r.dropped
            stats["buffered"] = buffer.count()
            stats["evicted"] = buffer.dropped - evicted_before                 # oldest values pushed out by a full disk buffer
            if stop.is_set():
                return
            await _sleep(stop, 0 if r.more else cfg.flush_interval_s)      # catching up: straight on

    async def health() -> None:
        while not stop.is_set():
            await report()
            await _sleep(stop, cfg.health_interval_s)

    try:
        await asyncio.gather(reader(), uploader(), health())
        # last flush after the reader closed, so values from the final moments are sent too
        buffer.reading_end("stopped")
        r = await asyncio.to_thread(uplink.flush, buffer)
        if buffer.reading_unsent():          # no values left to carry it: a last heartbeat does, saying what was last said
            await asyncio.to_thread(uplink.send_health, buffered=buffer.count(), buffer=buffer, **said)
        stats["sent"] += r.sent
        stats["buffered"] = buffer.count()
    finally:
        buffer.close()
    if fatal:
        raise fatal[0]


def _quiet(fn, *a, **kw) -> None:
    try:
        fn(*a, **kw)
    except httpx.HTTPError:
        log.warning("connection report to the API failed", exc_info=True)


def _map_or_none(uplink: Uplink, cfg: Optional[ConnectionConfig] = None) -> Optional[SignalMap]:
    if cfg is not None and cfg.signal_map_file is not None:        # the map saved on this host (brief 281)
        try:
            return load_signal_map(cfg.signal_map_file)
        except CollectorConfigError:
            log.warning("could not read the local signal map; keeping the current one")
            return None
    kept = None if cfg is None else cfg.state_dir / f"connection-{cfg.connection_id}.map.json"
    try:
        m = uplink.fetch_map()
    except httpx.HTTPError:
        log.warning("could not fetch the signal map; keeping the current one")
        return None if kept is None else _kept_map(kept)         # after a restart there is no current one
    if kept is not None:
        try:
            tmp = kept.with_name(kept.name + ".tmp")
            tmp.write_text(json.dumps({"status": m.status, "items": m.items}), encoding="utf-8")
            os.replace(tmp, kept)
        except OSError:
            log.warning("could not keep a copy of the signal map")
    return m


def _kept_map(path: Path) -> Optional[SignalMap]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return SignalMap(status=str(doc["status"]), items=list(doc["items"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


__all__ = ["run_connection"]
