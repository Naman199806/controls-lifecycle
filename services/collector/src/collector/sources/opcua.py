"""OPC UA source: the existing read-only session (collector.opcua.readonly) behind the common interface.

Browse walks the address space from a start node (default Objects, i=85) a few levels deep and returns every
leaf with a readable path ("Filler3/State"), so the wizard can suggest roles from names. Subscribe is a real
OPC UA data-change subscription. Before values are subscribed, the session's user is checked: a user that can
write any mapped node is refused (connect as a read-only user; see docs/connect/opcua.md).

After a dropped link (brief 336), in this order: take the kept subscription over, so the server's queue arrives;
where that is gone or overflowed, ask for the missed stretch with HistoryRead; what neither gives back is a gap.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

from collector.errors import CollectorConfigError
from collector.opcua.readonly import QUEUE_SIZE, OpcuaUnavailable, ReadOnlySession, Reading
from collector.sources.base import MAX_BROWSE, Callback, Node, Source, SourceGap, Value
from collector.sources.identity import offered

OBJECTS = "i=85"
SERVER_STATE_NODE = "i=2259"            # Server.ServerStatus.State
SERVER_TIME_NODE = "i=2258"             # Server.ServerStatus.CurrentTime
CHECK_SLACK = timedelta(seconds=5)      # delivery was fine at the last check, give or take what was still on its way
KNOWN = timedelta(milliseconds=1)
CLOCKS_AGREE = timedelta(minutes=5)     # source and server clocks closer than this can be compared
NO_HISTORY = "the link dropped and the server no longer holds what was published meanwhile"


def _name(browse_name: str) -> str:
    return browse_name.split(":", 1)[1] if ":" in browse_name and browse_name.split(":", 1)[0].isdigit() else browse_name


def _value(r: Reading) -> Value:
    return Value(address=r.node_id, value=r.value, ts=r.ts, good=r.good)


class OpcuaSource(Source):
    kind = "opcua"

    def __init__(self, endpoint: str, *, username: Optional[str] = None, password: Optional[str] = None,
                 security: str = "None", certificate: Optional[str] = None, private_key: Optional[str] = None,
                 browse_depth: int = 4, allow_writable: bool = False, session: Any = None,
                 session_timeout_s: float = 300.0, queue_size: int = QUEUE_SIZE,
                 request_timeout_s: float = 10.0) -> None:
        super().__init__()
        self._session = session or ReadOnlySession(endpoint, username=username, password=password,
                                                   security=security, certificate=certificate,
                                                   private_key=private_key, timeout=request_timeout_s,
                                                   session_timeout_s=session_timeout_s)
        self._queue_size = max(1, queue_size)
        self._timeout = request_timeout_s
        self._period_s = 1.0
        self._depth = max(1, min(browse_depth, 8))
        self._allow_writable = allow_writable

    @property
    def connected(self) -> bool:
        return self._session.connected

    async def connect(self) -> None:
        await self._session.connect()

    async def check(self) -> Optional[datetime]:
        """A cheap liveness read of the server's own state node. A data-change subscription goes silent when the link
        drops, so without this the connection would look healthy while receiving nothing."""
        try:
            got = await asyncio.wait_for(self._session.read([SERVER_STATE_NODE, SERVER_TIME_NODE]), self._timeout)
        except asyncio.TimeoutError as e:
            raise OpcuaUnavailable("OPC UA server stopped answering") from e
        if not got[0].good:
            raise OpcuaUnavailable("OPC UA server stopped answering")
        now = got[1].value if len(got) > 1 else None
        if not isinstance(now, datetime):
            return None
        return now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now

    async def identify(self) -> dict[str, Any]:
        return offered(**await self._session.identity())

    async def suspend(self) -> bool:
        await Source.unsubscribe(self)
        return await self._session.suspend()

    async def resume(self) -> bool:
        return await self._session.resume()

    async def catch_up(self, addresses: Sequence[str], anchors: dict[str, datetime], heard: Optional[datetime], *,
                       resumed: bool) -> tuple[list[Value], list[SourceGap]]:
        found = await self._missed(addresses, anchors, heard, resumed)
        self._session.caught_up()                               # not when it raised: the link is gone again
        return found

    def _covers(self, resumed: bool) -> bool:
        return True                      # the queue or the server's history, and a gap for what neither had

    async def _missed(self, addresses: Sequence[str], anchors: dict[str, datetime], heard: Optional[datetime],
                      resumed: bool) -> tuple[list[Value], list[SourceGap]]:
        if resumed:
            before = [r for r in await self._session.read(list(addresses)) if r.good]
            await asyncio.sleep(max(1.0, 3 * self._period_s))       # the queued values arrive on the subscription
            # a server can accept the transfer and still send nothing: everything it held a moment ago must be here
            arrived = all((t := self._session.delivered_up_to(r.node_id)) is not None and t >= r.ts for r in before)
            if self._session.queue_was_complete() and arrived:
                return [], []
        if not anchors:
            return [], []
        current = {r.node_id: r for r in await self._session.read(list(anchors))}
        server_now = await self._session.server_time() or datetime.now(timezone.utc)
        # The gap is placed by the values' own clock, which may be the PLC's and need not agree with the server's: it
        # starts at the newest thing we heard. Where the two clocks do agree, how long the server says we were away
        # narrows it (every tag may have been quiet for a while before the drop).
        since = max(anchors.values())
        latest = max([r.ts for r in current.values() if r.good] + [since])
        away = None
        if heard is not None and abs(server_now - latest) <= CLOCKS_AGREE:
            away = max(server_now - heard, timedelta(0)) + CHECK_SLACK
        values: list[Value] = []
        unfilled: list[tuple[str, datetime, datetime]] = []
        for address, anchor in anchors.items():
            cur = current.get(address)
            if cur is not None and cur.good and cur.ts == anchor:    # it has not changed since we delivered it
                continue
            end = cur.ts if cur is not None and cur.good and cur.ts > anchor else latest
            got = await self._session.history(address, anchor - CHECK_SLACK, max(latest, end) + CHECK_SLACK)
            if got is not None and got[0]:
                readings, complete = got
                newer = [r for r in readings if r.ts > anchor]
                values += [_value(r) for r in newer if r.good]
                if readings[0].ts <= anchor:                          # the history reaches back to what we have
                    if complete:
                        continue
                    anchor = readings[-1].ts
                elif newer:
                    end = newer[0].ts
            # the newest thing heard is itself known: the gap begins just after it, so the state it reported is kept
            start = max(anchor, since + KNOWN) if away is None else max(anchor, since + KNOWN, end - away)
            unfilled.append((address, start, max(end, start + timedelta(milliseconds=1))))
        if not unfilled:
            return values, []
        gap = SourceGap(min(s for _a, s, _e in unfilled), max(e for _a, _s, e in unfilled), NO_HISTORY,
                        tuple(sorted(a for a, _s, _e in unfilled)))
        return values, [gap]

    async def close(self) -> None:
        await self.unsubscribe()
        await self._session.disconnect()

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        out: list[Node] = []

        async def walk(node_id: str, prefix: str, depth: int) -> None:
            for child_id, bname in await self._session.browse(node_id):
                if len(out) >= MAX_BROWSE:
                    return
                name = f"{prefix}/{_name(bname)}" if prefix else _name(bname)
                kids = await self._session.browse(child_id) if depth > 1 else []
                if kids and not child_id.startswith("i="):
                    out.append(Node(address=child_id, name=name, kind="folder"))
                    await walk(child_id, name, depth - 1)
                elif not child_id.startswith("i="):            # skip the standard Server object tree
                    reads = getattr(self._session, "_data_type", None)
                    out.append(Node(address=child_id, name=name, data_type=await reads(child_id) if reads else None))

        await walk(path or OBJECTS, "", self._depth)
        return out

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        return [_value(r) for r in await self._session.read(list(addresses))]

    async def subscribe(self, addresses: Sequence[str], callback: Callback, *, period_ms: int = 1000) -> None:
        writable = await self._session.check_read_only(list(addresses))
        if writable and not self._allow_writable:
            raise CollectorConfigError(
                f"the OPC UA user {self._session.user!r} can write {len(writable)} mapped node(s) "
                f"(first: {writable[0]}); connect as a read-only user (docs/connect/opcua.md)",
                details={"writable": writable[:20]})
        self._period_s = period_ms / 1000.0
        await self._session.subscribe(list(addresses), period_ms, lambda nid, r: callback(_value(r)),
                                      queue_size=self._queue_size)

    async def unsubscribe(self) -> None:
        await super().unsubscribe()
        if self._session.connected:
            await self._session.unsubscribe_all()


__all__ = ["OpcuaSource"]
