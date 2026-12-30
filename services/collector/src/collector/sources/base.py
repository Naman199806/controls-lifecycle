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

READ_ONLY_API = frozenset({"connect", "check", "close", "browse", "read", "subscribe", "unsubscribe", "kind", "connected",
                           "suspend", "resume", "catch_up", "take_gaps", "identify"})
MAX_BROWSE = 5_000


@dataclass(frozen=True, slots=True)
class Node:
    address: str          # what the signal map stores (node id, topic / metric path, point path, column)
    name: str             # a readable path for people and for name-based role suggestions
    kind: str = "value"   # value | folder
    data_type: Optional[str] = None   # the integer type the source reports (Int16, DINT ...): where a counter rolls over


@dataclass(frozen=True, slots=True)
class Value:
    address: str
    value: Any
    ts: datetime          # UTC, aware: the source's own timestamp when it has one
    good: bool = True
    live: bool = True     # False: old on purpose (historical) or stamped by this PC, so it says nothing about a clock


Callback = Callable[[Value], None]


@dataclass(frozen=True, slots=True)
class SourceGap:
    """A stretch nothing could be read for, so nothing is claimed about it (brief 336)."""
    start: datetime
    end: datetime
    reason: str
    addresses: tuple[str, ...] = ()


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
    #: its values carry a time of the source's own (brief 366). False: this PC stamps them.
    own_time: ClassVar[bool] = True
    #: ``read`` asks the source itself. False when it only repeats what was delivered (the quiet rule is used instead).
    _direct_read: ClassVar[bool] = True
    #: ``browse`` only knows what has been heard so far, so it is asked again until something is mapped.
    lists_by_listening: ClassVar[bool] = False
    #: ``identify`` only knows what has been heard, so it is asked again with each heartbeat (brief 377)
    identifies_by_listening: ClassVar[bool] = False
    #: the last poll failed (brief 368): a polled source that cannot be asked is not being read
    _poll_failed: bool = False

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []
        self._since: dict[str, datetime] = {}

    @property
    def connected(self) -> bool:
        return True

    @abstractmethod
    async def connect(self) -> None: ...

    async def check(self) -> Optional[datetime]:
        """Raise if the source is no longer answering (a cable pulled, a server restarted), so the caller reconnects.
        Sources that fail loudly on their own (polling sources raise from `read`) need not override this.
        May return the source's time as of which everything was well: the earliest a later gap can start."""
        return None

    async def identify(self) -> dict[str, Any]:
        """Who the source says it is (brief 377), read and never written, in the words of `collector.sources.identity`.
        {} is a normal answer: the source offers nothing."""
        return {}

    # ---- getting back what was missed (brief 336) ---------------------------------------------

    async def suspend(self) -> bool:
        """The link is lost. True when a subscription was kept that `resume` may pick up again."""
        return False

    async def resume(self) -> bool:
        """Reconnect and carry on with the kept subscription: what the source queued arrives at the callback.
        False when it was forgotten (connect and subscribe afresh). Raises while still unreachable."""
        return False

    async def catch_up(self, addresses: Sequence[str], anchors: dict[str, datetime], heard: Optional[datetime], *,
                       resumed: bool) -> tuple[list[Value], list[SourceGap]]:
        """After a reconnect: the values missed since `anchors` (the newest time delivered per address) that the
        source still holds, and the stretches it cannot give back. `heard` is the last time `check` passed.
        Polled sources keep their own cursor, so they have nothing to add here."""
        return [], []

    def _covers(self, resumed: bool) -> bool:
        """After a dropped link: is everything that happened meanwhile accounted for, each thing either got back or named
        as a `SourceGap` (brief 368)? Then the time counts as read but for those gaps. Otherwise it was not read."""
        return resumed

    def take_gaps(self) -> list[SourceGap]:
        """Gaps the source noticed by itself since the last call."""
        return []

    @abstractmethod
    async def close(self) -> None: ...

    def _waiting_nodes(self) -> list[str]:
        """Publishers heard whose values cannot be read until they announce themselves again (MQTT Sparkplug)."""
        return []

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
                    self._poll_failed = False
                except asyncio.CancelledError:
                    raise
                except Exception:                                    # source hiccup: keep polling
                    log.warning("source poll failed", extra={"kind": self.kind}, exc_info=True)
                    self._poll_failed = True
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


__all__ = ["Callback", "MAX_BROWSE", "Node", "READ_ONLY_API", "Source", "SourceGap", "Value", "now", "utc"]
