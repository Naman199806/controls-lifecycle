"""A read-only OPC UA session: read, browse and subscribe. Nothing else exists on it.

The asyncua client is kept in a private slot and never handed out; reads come back as plain `Reading`
values and browse results as (node id, browse name) strings, so no asyncua `Node` (which has
`write_value`, `call_method` ...) ever leaves this module. tests/opcua/test_readonly.py asserts that no
write / call method is reachable and that this package never calls one.

`check_read_only` reads each mapped node's UserAccessLevel: if the session's user could write any of
them, the collector refuses to run (see docs/integrations/opcua.md, "Create a read-only user").
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from collector.errors import CollectorConfigError, CollectorError

log = logging.getLogger("collector.opcua")

# UserAccessLevel bits that mean "this user can change something on the node".
_WRITE_BITS = (1, 3, 5, 6)      # CurrentWrite, HistoryWrite, StatusWrite, TimestampWrite
READ_CHUNK = 500


class OpcuaUnavailable(CollectorError):
    """The OPC UA server could not be reached or dropped the session (retried with backoff)."""

    code = "COLLECTOR_OPCUA_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class Reading:
    node_id: str
    value: Any
    ts: datetime                     # UTC, aware: source timestamp, else server timestamp, else now
    good: bool
    status: str


def _utc(ts: Optional[datetime]) -> datetime:
    if ts is None:
        return datetime.now(timezone.utc)
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def _reading(node_id: str, dv: Any) -> Reading:
    status = getattr(dv, "StatusCode", None)
    good = bool(status.is_good()) if status is not None else True
    variant = getattr(dv, "Value", None)
    value = getattr(variant, "Value", None) if good else None
    ts = getattr(dv, "SourceTimestamp", None) or getattr(dv, "ServerTimestamp", None)
    return Reading(node_id=node_id, value=value, ts=_utc(ts), good=good,
                   status=getattr(status, "name", "Good") if status is not None else "Good")


class _Handler:
    """asyncua subscription handler: turns data-change notifications into Readings for one callback."""

    __slots__ = ("_cb", "_ids")

    def __init__(self, cb: Callable[[str, Reading], None], ids: dict[Any, str]):
        self._cb = cb
        self._ids = ids

    def datachange_notification(self, node: Any, val: Any, data: Any) -> None:
        nid = self._ids.get(getattr(node, "nodeid", None)) or node.nodeid.to_string()
        dv = getattr(getattr(data, "monitored_item", None), "Value", None)
        try:
            self._cb(nid, _reading(nid, dv) if dv is not None else Reading(nid, val, _utc(None), True, "Good"))
        except Exception:                                     # never let a bad value kill the subscription
            log.exception("opcua value handler failed", extra={"node_id": nid})

    def status_change_notification(self, status: Any) -> None:
        log.warning("opcua subscription status changed: %s", status, extra={"status": str(status)})


class ReadOnlySession:
    """Read / browse / subscribe on one OPC UA endpoint, as an anonymous or a configured read-only user."""

    __slots__ = ("_endpoint", "_username", "_password", "_security", "_certificate", "_private_key",
                 "_timeout", "_c", "_subs")

    def __init__(self, endpoint: str, *, username: Optional[str] = None, password: Optional[str] = None,
                 security: str = "None", certificate: Optional[str] = None, private_key: Optional[str] = None,
                 timeout: float = 10.0) -> None:
        if username and password is None:
            raise CollectorConfigError("an OPC UA username needs a password (from password_env)",
                                       details={"username": username})
        self._endpoint = endpoint
        self._username = username or None
        self._password = password
        self._security = security or "None"
        self._certificate = certificate
        self._private_key = private_key
        self._timeout = timeout
        self._c: Any = None
        self._subs: list[Any] = []

    @property
    def endpoint(self) -> str:
        return self._endpoint

    @property
    def user(self) -> str:
        return self._username or "anonymous"

    @property
    def connected(self) -> bool:
        return self._c is not None

    async def connect(self) -> None:
        from asyncua import Client

        # asyncua probes the server itself and, by default, gives up after 1 s: the session is torn down and what the
        # plant publishes until we are back is lost. One slow answer gets the same patience as any other request.
        c = Client(self._endpoint, timeout=self._timeout, watchdog_intervall=self._timeout)
        if self._username:
            c.set_user(self._username)
            c.set_password(self._password or "")
        try:
            if self._security != "None":
                await c.set_security_string(f"{self._security},{self._certificate},{self._private_key}")
            await c.connect()
        except Exception as e:
            raise OpcuaUnavailable(f"OPC UA server unreachable: {type(e).__name__}",
                                   details={"endpoint": self._endpoint}) from e
        self._c = c
        log.info("opcua connected", extra={"endpoint": self._endpoint, "user": self.user})

    async def disconnect(self) -> None:
        c, self._c = self._c, None
        self._subs = []
        if c is not None:
            try:
                await c.disconnect()
            except Exception:                                 # already gone: nothing to clean up
                pass

    def _need(self) -> Any:
        if self._c is None:
            raise OpcuaUnavailable("OPC UA session is not connected", details={"endpoint": self._endpoint})
        return self._c

    async def _read_one(self, node_id: str) -> Reading:
        try:
            dv = await self._need().get_node(node_id).read_data_value(raise_on_bad_status=False)
        except OpcuaUnavailable:
            raise
        except (ConnectionError, asyncio.TimeoutError, OSError) as e:
            raise OpcuaUnavailable(f"OPC UA read failed: {type(e).__name__}",
                                   details={"endpoint": self._endpoint}) from e
        except Exception as e:                                # bad node id, access denied ...
            return Reading(node_id=node_id, value=None, ts=_utc(None), good=False, status=type(e).__name__)
        return _reading(node_id, dv)

    async def read(self, node_ids: Sequence[str]) -> list[Reading]:
        """Current value of each node, in order, READ_CHUNK per request. A node that cannot be read comes back
        `good=False`."""
        out: list[Reading] = []
        for i in range(0, len(node_ids), READ_CHUNK):
            out += await self._read_chunk(list(node_ids[i:i + READ_CHUNK]))
        return out

    async def _read_chunk(self, node_ids: list[str]) -> list[Reading]:
        from asyncua import ua

        c = self._need()
        try:
            got = await c.read_attributes([c.get_node(n) for n in node_ids], ua.AttributeIds.Value)
            if len(got) == len(node_ids):
                return [_reading(n, dv) for n, dv in zip(node_ids, got)]
        except (ConnectionError, asyncio.TimeoutError, OSError) as e:
            raise OpcuaUnavailable(f"OPC UA read failed: {type(e).__name__}",
                                   details={"endpoint": self._endpoint}) from e
        except Exception:                                     # one bad node id, or a server limit: one at a time
            log.debug("opcua batch read refused", exc_info=True)
        return list(await asyncio.gather(*(self._read_one(n) for n in node_ids)))

    async def browse(self, node_id: str) -> list[tuple[str, str]]:
        """Children of a node as (node id, browse name), to help write a tag map."""
        out = []
        for ch in await self._need().get_node(node_id).get_children():
            name = await ch.read_browse_name()
            out.append((ch.nodeid.to_string(), name.to_string()))
        return out

    async def subscribe(self, node_ids: Sequence[str], period_ms: int,
                        callback: Callable[[str, Reading], None]) -> None:
        """Data-change subscription (a read on the server's schedule). `callback(node_id, reading)`."""
        c = self._need()
        nodes = [c.get_node(n) for n in node_ids]
        ids = {node.nodeid: n for node, n in zip(nodes, node_ids)}
        sub = await c.create_subscription(period_ms, _Handler(callback, ids))
        self._subs.append(sub)
        await sub.subscribe_data_change(nodes)

    async def unsubscribe_all(self) -> None:
        subs, self._subs = self._subs, []
        for sub in subs:
            try:
                await sub.delete()
            except Exception:
                pass

    async def check_read_only(self, node_ids: Sequence[str]) -> list[str]:
        """Node ids this session's user could write (empty = read-only, as required)."""
        from asyncua import ua

        c = self._need()
        writable = []
        for n in node_ids:
            try:
                dv = await c.get_node(n).read_attribute(ua.AttributeIds.UserAccessLevel, raise_on_bad_status=False)
                level = int(dv.Value.Value or 0) if dv.Value is not None else 0
            except Exception:
                continue                                      # unknown node: reported by the first read
            if any(level & (1 << bit) for bit in _WRITE_BITS):
                writable.append(n)
        return writable


__all__ = ["OpcuaUnavailable", "ReadOnlySession", "Reading"]
