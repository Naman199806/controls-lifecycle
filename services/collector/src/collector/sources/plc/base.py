"""Shared PLC source: a read-only protocol client behind the common `Source` interface.

Subclasses implement `_open`, `_close`, `_read_batch(addresses) -> {address: value | PlcError}` only. There is no
write method anywhere: the public surface is the read-only API and tests/sources/plc/test_no_writes.py proves it.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional, Sequence

from collector.sources.base import Node, Source, Value, now
from collector.sources.identity import offered
from collector.sources.plc.budget import PollBudget, Throttle
from collector.sources.plc.errors import PlcBadAddress, PlcError, PlcUnreachable

log = logging.getLogger("collector.sources.plc")


class PlcSource(Source):
    default_port = 0
    own_time = False                      # a PLC read has no time: this PC stamps it (brief 366)

    def __init__(self, host: str, *, port: Optional[int] = None, budget: Optional[PollBudget] = None,
                 timeout_s: float = 3.0, poll_seconds: float = 1.0, throttle: Optional[Throttle] = None) -> None:
        super().__init__()
        self.host, self.port = host, port or self.default_port
        self.budget = budget or PollBudget()
        self.timeout_s = timeout_s
        self.poll_seconds = poll_seconds
        self._throttle = throttle or Throttle(self.budget)
        self._up = False
        self.requests_sent = 0
        self.tags: tuple[str, ...] = ()       # the addresses typed on this PC: what the web can map
        self._skip_identity = False           # the last identity request cost us the session: not this time

    @property
    def connected(self) -> bool:
        return self._up

    # -- protocol hooks ------------------------------------------------------------------------
    async def _open(self) -> None: ...
    async def _close(self) -> None: ...

    async def _read_batch(self, addresses: list[str]) -> dict[str, Any]:
        """Return {address: value}; an address that failed maps to a PlcError instance."""
        raise NotImplementedError

    async def _identity(self) -> dict[str, Any]:
        """The protocol's own identity request (a read). {} when the protocol has none."""
        return {}

    # -- Source --------------------------------------------------------------------------------
    async def connect(self) -> None:
        async with self._throttle.connection:
            await self._throttle.slot()
            try:
                await asyncio.wait_for(self._open(), self.timeout_s)
            except (OSError, asyncio.TimeoutError) as e:
                self._throttle.failed()
                raise PlcUnreachable(f"cannot reach {self.kind} PLC at {self.host}:{self.port} ({type(e).__name__})") from e
            except PlcError:
                self._throttle.failed()
                raise
        self._up = True
        self._throttle.ok()

    async def identify(self) -> dict[str, Any]:
        """On the same session, before polling starts: a PLC allows few connections. Whatever goes wrong, the session is
        opened afresh, so nothing left over is ever read as a value."""
        if not self._up:
            return {}
        if self._skip_identity:
            self._skip_identity = False
            return {}
        try:
            await self._throttle.slot()
            return offered(**await asyncio.wait_for(self._identity(), self.timeout_s))
        except Exception as e:                # refused, late, or not what the protocol says
            log.debug("no identity from the %s PLC (%s)", self.kind, type(e).__name__)
        self._up = False
        try:
            await self._close()
        except Exception:
            log.debug("plc close failed", exc_info=True)
        try:
            await self.connect()
        except Exception:
            self._skip_identity = True
            raise
        return {}

    async def check(self) -> None:
        if not self._up:
            raise PlcUnreachable("not connected")

    async def close(self) -> None:
        await self.unsubscribe()
        self._up = False
        try:
            await self._close()
        except Exception:
            log.debug("plc close failed", exc_info=True)

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        # these protocols have no (safe, cheap) tag listing: offer the addresses set up on this PC
        return [Node(t, t, data_type=self._data_type(t)) for t in self.tags]

    def _data_type(self, address: str) -> Optional[str]:
        """The integer type of a tag, when the address itself or a reply says it."""
        return None

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        if not self._up:
            raise PlcUnreachable("not connected")
        out: list[Value] = []
        for chunk in self.budget.chunks(list(dict.fromkeys(addresses))):
            await self._throttle.slot()
            try:
                got = await asyncio.wait_for(self._read_batch(chunk), self.timeout_s)
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
                self._up = False
                self._throttle.failed()
                raise PlcUnreachable(f"{self.kind} PLC at {self.host} stopped answering ({type(e).__name__})") from e
            self.requests_sent += 1
            self._throttle.ok()
            ts = now()
            for a in chunk:
                v = got.get(a)
                out.append(Value(a, None, ts, good=False) if isinstance(v, PlcError) or a not in got
                           else Value(a, v, ts, live=False))
        return out


def parse_error(e: Exception) -> str:
    return e.message if isinstance(e, PlcError) else type(e).__name__


__all__ = ["PlcSource", "PlcBadAddress"]
