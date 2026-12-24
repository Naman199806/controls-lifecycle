"""One interface for every live plant source (brief 113): connect, browse, read, subscribe. Nothing else.

Every adapter is read-only and outbound from the plant network:

    connect()                     open a session with the site's read-only login (secrets from local config)
    browse(path=None) -> [Node]   what can be mapped: tags, topics, points or columns
    read(addresses) -> [Value]    the current value of each address
    subscribe(addresses, cb)      call cb(Value) for each new value (server subscription, or polling for
                                  sources that only answer requests: SQL, historian REST, MES REST)
    close()

There is no write, publish, call, insert or update anywhere in `collector.sources`; tests/sources/test_no_writes.py
scans the source code and every adapter's public surface to prove it.
"""
from __future__ import annotations

import asyncio
import logging
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, ClassVar, Optional, Sequence

log = logging.getLogger("collector.sources")

READ_ONLY_API = frozenset({"connect", "check", "close", "browse", "read", "subscribe", "unsubscribe", "kind", "connected"})
MAX_BROWSE = 5_000


@dataclass(frozen=True, slots=True)
class Node:
    address: str          # what the signal map stores (node id, topic / metric path, point path, column)
    name: str             # a readable path for people and for name-based role suggestions
    kind: str = "value"   # value | folder


@dataclass(frozen=True, slots=True)
class Value:
    address: str
    value: Any
    ts: datetime          # UTC, aware: the source's own timestamp when it has one
    good: bool = True


Callback = Callable[[Value], None]


def utc(ts: Any) -> Optional[datetime]:
    """A source timestamp (datetime, ISO text, epoch seconds or ms) as an aware UTC datetime, else None."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, datetime):
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        if not math.isfinite(ts):
            return None
        secs = ts / 1000.0 if ts > 1e11 else float(ts)        # epoch ms vs seconds
        return datetime.fromtimestamp(secs, tz=timezone.utc)
    text = str(ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def now() -> datetime:
    return datetime.now(timezone.utc)


class Source(ABC):
    """A read-only live source. Subclasses implement connect / close / browse / read and either `subscribe`
    or `_changes` (polled)."""

    kind: ClassVar[str] = ""
    poll_seconds: float = 5.0
    #: ``read`` asks the source itself. False when it only repeats what was delivered (the quiet rule is used instead).
    _direct_read: ClassVar[bool] = True

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []
        self._since: dict[str, datetime] = {}

    @property
    def connected(self) -> bool:
        return True

    @abstractmethod
    async def connect(self) -> None: ...

    async def check(self) -> None:
        """Raise if the source is no longer answering (a cable pulled, a server restarted), so the caller reconnects.
        Sources that fail loudly on their own (polling sources raise from `read`) need not override this."""

    @abstractmethod
    async def close(self) -> None: ...

    @abstractmethod
    async def browse(self, path: Optional[str] = None) -> list[Node]: ...

    @abstractmethod
    async def read(self, addresses: Sequence[str]) -> list[Value]: ...

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        """Values newer than `since[address]` (polling sources). Default: the current value when it changed."""
        out = []
        for v in await self.read(addresses):
            if v.good and (v.address not in since or v.ts > since[v.address]):
                out.append(v)
        return out

    async def subscribe(self, addresses: Sequence[str], callback: Callback, *, period_ms: int = 1000) -> None:
        """Poll `_changes` every max(period, poll_seconds) and call back each new value once, oldest first."""
        addrs = list(dict.fromkeys(addresses))
        period = max(period_ms / 1000.0, self.poll_seconds)

        async def loop() -> None:
            while True:
                try:
                    got = await self._changes(addrs, self._since)
                except asyncio.CancelledError:
                    raise
                except Exception:                                    # source hiccup: keep polling
                    log.warning("source poll failed", extra={"kind": self.kind}, exc_info=True)
                    got = []
                for v in sorted(got, key=lambda v: (v.ts, v.address)):
                    if v.address in self._since and v.ts <= self._since[v.address]:
                        continue
                    self._since[v.address] = v.ts
                    try:
                        callback(v)
                    except Exception:
                        log.exception("source value handler failed", extra={"address": v.address})
                await asyncio.sleep(period)

        self._tasks.append(asyncio.create_task(loop()))

    def _rewind(self, to: dict[str, datetime]) -> None:
        """Move the poll cursor to these times, so a cursor left ahead (a source clock that jumped) cannot block."""
        self._since.update(to)

    async def unsubscribe(self) -> None:
        tasks, self._tasks = self._tasks, []
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass


__all__ = ["Callback", "MAX_BROWSE", "Node", "READ_ONLY_API", "Source", "Value", "now", "utc"]
