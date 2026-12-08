"""OPC UA source: the existing read-only session (collector.opcua.readonly) behind the common interface.

Browse walks the address space from a start node (default Objects, i=85) a few levels deep and returns every
leaf with a readable path ("Filler3/State"), so the wizard can suggest roles from names. Subscribe is a real
OPC UA data-change subscription. Before values are subscribed, the session's user is checked: a user that can
write any mapped node is refused (connect as a read-only user; see docs/connect/opcua.md).
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from collector.errors import CollectorConfigError
from collector.opcua.readonly import ReadOnlySession, Reading
from collector.sources.base import MAX_BROWSE, Callback, Node, Source, Value

OBJECTS = "i=85"


def _name(browse_name: str) -> str:
    return browse_name.split(":", 1)[1] if ":" in browse_name and browse_name.split(":", 1)[0].isdigit() else browse_name


def _value(r: Reading) -> Value:
    return Value(address=r.node_id, value=r.value, ts=r.ts, good=r.good)


class OpcuaSource(Source):
    kind = "opcua"

    def __init__(self, endpoint: str, *, username: Optional[str] = None, password: Optional[str] = None,
                 security: str = "None", certificate: Optional[str] = None, private_key: Optional[str] = None,
                 browse_depth: int = 4, allow_writable: bool = False, session: Any = None) -> None:
        super().__init__()
        self._session = session or ReadOnlySession(endpoint, username=username, password=password,
                                                   security=security, certificate=certificate,
                                                   private_key=private_key)
        self._depth = max(1, min(browse_depth, 8))
        self._allow_writable = allow_writable

    @property
    def connected(self) -> bool:
        return self._session.connected

    async def connect(self) -> None:
        await self._session.connect()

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
                    out.append(Node(address=child_id, name=name))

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
        await self._session.subscribe(list(addresses), period_ms, lambda nid, r: callback(_value(r)))

    async def unsubscribe(self) -> None:
        await super().unsubscribe()
        if self._session.connected:
            await self._session.unsubscribe_all()


__all__ = ["OpcuaSource"]
