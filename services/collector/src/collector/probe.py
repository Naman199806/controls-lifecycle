"""Commissioning probes for a live source (brief 199): `test`, `browse` and `watch`. Read-only, like the sources.

    probe_test(source)                  connect, browse, read a few values: ok + a plain-words summary
    probe_browse(source, search=None)   the tags the source can offer, optionally filtered by name
    probe_watch(source, addresses, s)   read the chosen tags for `s` seconds and report what was seen

Everything goes through the `collector.sources.Source` interface (connect / browse / read), so a probe cannot
write to the plant. Failures never raise: they come back as `ok=False` with a sentence a line owner can act on
(no stack trace, no secret). Nothing here stores or logs credentials.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from collector.errors import CollectorError
from collector.sources.base import Node, Source

MAX_WATCH_SECONDS = 60
MAX_WATCH_ADDRESSES = 50
SAMPLE_READS = 5


@dataclass(frozen=True, slots=True)
class TestResult:
    __test__ = False                  # not a pytest class

    ok: bool
    message: str                      # plain words, safe to show
    tags: int = 0
    sample: list[dict[str, Any]] = field(default_factory=list)
    read_only: bool = True


@dataclass(frozen=True, slots=True)
class WatchSample:
    address: str
    value: Any
    seen_at: float                    # seconds since the watch began
    good: bool


@dataclass(frozen=True, slots=True)
class WatchResult:
    ok: bool
    message: str
    seconds: float
    samples: list[WatchSample]
    last: dict[str, Any]              # address -> last good value
    silent: list[str]                 # addresses that never gave a good value


def _explain(e: BaseException) -> str:
    if isinstance(e, CollectorError):
        return e.message
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return "The source did not answer in time. Check the address, the firewall and that the server is running."
    if isinstance(e, (ConnectionError, OSError)):
        return "Could not reach the source. Check the address and that the collector's network can see it."
    return "The source refused or failed the request. Check the address and the read-only login."


async def probe_test(source: Source, *, timeout: float = 15.0) -> TestResult:
    try:
        await asyncio.wait_for(source.connect(), timeout)
    except Exception as e:                                # noqa: BLE001 - reported in words, never raised
        return TestResult(False, _explain(e))
    try:
        nodes = [n for n in await asyncio.wait_for(source.browse(), timeout) if n.kind != "folder"]
        if not nodes:
            return TestResult(True, "Connected, but the source lists no tags. Check the login's browse rights.")
        values = await asyncio.wait_for(source.read([n.address for n in nodes[:SAMPLE_READS]]), timeout)
        sample = [{"address": v.address, "good": v.good} for v in values]
        return TestResult(True, f"Connected read-only. Found {len(nodes)} tag{'s' if len(nodes) != 1 else ''}.",
                          tags=len(nodes), sample=sample)
    except Exception as e:                                # noqa: BLE001
        return TestResult(False, _explain(e))
    finally:
        await source.close()


async def probe_browse(source: Source, search: Optional[str] = None, *, limit: int = 500,
                       timeout: float = 15.0) -> list[Node]:
    await asyncio.wait_for(source.connect(), timeout)
    try:
        nodes = [n for n in await asyncio.wait_for(source.browse(), timeout) if n.kind != "folder"]
    finally:
        await source.close()
    if search:
        q = search.strip().lower()
        nodes = [n for n in nodes if q in n.name.lower() or q in n.address.lower()]
    return nodes[:max(1, min(limit, 5_000))]


async def probe_watch(source: Source, addresses: Sequence[str], seconds: float = 30.0, *,
                      every: float = 1.0, timeout: float = 15.0) -> WatchResult:
    addrs = list(dict.fromkeys(addresses))[:MAX_WATCH_ADDRESSES]
    if not addrs:
        return WatchResult(False, "Pick at least one tag to watch.", 0.0, [], {}, [])
    seconds = max(0.0, min(seconds, MAX_WATCH_SECONDS))
    try:
        await asyncio.wait_for(source.connect(), timeout)
    except Exception as e:                                # noqa: BLE001
        return WatchResult(False, _explain(e), 0.0, [], {}, addrs)
    started = time.monotonic()
    samples: list[WatchSample] = []
    last: dict[str, Any] = {}
    try:
        while True:
            t = time.monotonic() - started
            for v in await asyncio.wait_for(source.read(addrs), timeout):
                samples.append(WatchSample(v.address, v.value if v.good else None, round(t, 3), v.good))
                if v.good:
                    last[v.address] = v.value
            if t + every > seconds:
                break
            await asyncio.sleep(every)
    except Exception as e:                                # noqa: BLE001
        return WatchResult(False, _explain(e), round(time.monotonic() - started, 3), samples, last,
                           [a for a in addrs if a not in last])
    finally:
        await source.close()
    silent = [a for a in addrs if a not in last]
    msg = (f"Read {len(last)} of {len(addrs)} tags for {seconds:g} s." if not silent
           else f"Read {len(last)} of {len(addrs)} tags; {len(silent)} gave no good value.")
    if not silent:
        msg = f"Read all {len(addrs)} tag{'s' if len(addrs) != 1 else ''} for {seconds:g} s."
    return WatchResult(True, msg, round(time.monotonic() - started, 3), samples, last, silent)


__all__ = ["TestResult", "WatchResult", "WatchSample", "probe_browse", "probe_test", "probe_watch"]
