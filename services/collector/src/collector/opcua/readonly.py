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
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from collector.errors import CollectorConfigError, CollectorError

log = logging.getLogger("collector.opcua")

# UserAccessLevel bits that mean "this user can change something on the node".
_WRITE_BITS = (1, 3, 5, 6)      # CurrentWrite, HistoryWrite, StatusWrite, TimestampWrite
READ_CHUNK = 500
QUEUE_SIZE = 1000               # changes the server is asked to hold per tag while our link is down
HISTORY_PAGE = 1000
HISTORY_MAX = 100_000           # per tag and reconnect: more than this is left as a gap
_OVERFLOW = 0x480               # StatusCode info bits: the server's queue overflowed and dropped values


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


class _Held:
    """What the server's queue gave back, counted to tell whether it held everything."""

    __slots__ = ("until", "counts", "latest", "overflow", "revised", "batch", "more", "full")

    def __init__(self) -> None:
        self.until: Optional[datetime] = None      # count values stamped up to here (the moment of the resume)
        self.counts: dict[str, int] = {}
        self.latest: dict[str, datetime] = {}      # newest source time the subscription has delivered
        self.overflow = False
        self.revised = QUEUE_SIZE                  # the smallest queue the server granted
        self.batch: dict[str, int] = {}            # values per node in one emptying of the queue, whatever their stamps
        self.more = False                          # the server had to split it: the next message belongs to it too
        self.full = False                          # one emptying held a full queue

    def counting(self, publish_callback: Callable[[Any], Any]) -> Callable[[Any], Any]:
        """The subscription's own callback, with each emptying of the server's queue counted on its own. Counting only
        the values stamped before the resume is not enough: values made between that moment and the emptying push older
        ones out, so a queue that overflowed looks as if it had room."""
        async def counted(result: Any) -> None:
            if not self.more:
                self.batch = {}
            self.more = bool(getattr(result, "MoreNotifications", False))
            await publish_callback(result)

        return counted


class _Handler:
    """asyncua subscription handler: turns data-change notifications into Readings for one callback."""

    __slots__ = ("_cb", "_ids", "_held")

    def __init__(self, cb: Callable[[str, Reading], None], ids: dict[Any, str], held: _Held):
        self._held = held
        self._cb = cb
        self._ids = ids

    def datachange_notification(self, node: Any, val: Any, data: Any) -> None:
        nid = self._ids.get(getattr(node, "nodeid", None)) or node.nodeid.to_string()
        dv = getattr(getattr(data, "monitored_item", None), "Value", None)
        try:
            r = _reading(nid, dv) if dv is not None else Reading(nid, val, _utc(None), True, "Good")
            held = self._held
            if nid not in held.latest or r.ts > held.latest[nid]:
                held.latest[nid] = r.ts
            if held.until is not None:
                code = getattr(getattr(dv, "StatusCode", None), "value", 0)
                held.overflow = held.overflow or code & _OVERFLOW == _OVERFLOW
                held.batch[nid] = held.batch.get(nid, 0) + 1
                held.full = held.full or held.batch[nid] >= held.revised
                if r.ts <= held.until:
                    held.counts[nid] = held.counts.get(nid, 0) + 1
            self._cb(nid, r)
        except Exception:                                     # never let a bad value kill the subscription
            log.exception("opcua value handler failed", extra={"node_id": nid})

    def status_change_notification(self, status: Any) -> None:
        log.warning("opcua subscription status changed: %s", status, extra={"status": str(status)})


class ReadOnlySession:
    """Read / browse / subscribe on one OPC UA endpoint, as an anonymous or a configured read-only user."""

    __slots__ = ("_endpoint", "_username", "_password", "_security", "_certificate", "_private_key",
                 "_timeout", "_c", "_subs", "_session_timeout", "_kept", "_held", "_incomplete")

    def __init__(self, endpoint: str, *, username: Optional[str] = None, password: Optional[str] = None,
                 security: str = "None", certificate: Optional[str] = None, private_key: Optional[str] = None,
                 timeout: float = 10.0, session_timeout_s: float = 300.0) -> None:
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
        self._session_timeout = session_timeout_s
        self._kept: list[Any] = []            # subscriptions left on the server after the link dropped
        self._held = _Held()
        self._incomplete = False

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
        c.session_timeout = int(self._session_timeout * 1000)    # how long the server holds us through a drop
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
        self._subs, self._kept = [], []
        if c is not None:
            try:
                await c.disconnect()
            except Exception:                                 # already gone: nothing to clean up
                pass

    # ---- a dropped link (brief 336) ---------------------------------------------------------------

    async def suspend(self) -> bool:
        """Let go of a dead link without closing the session, so the server keeps queuing for the subscription.
        True when there is a subscription to come back for."""
        c, self._c = self._c, None
        self._kept, self._subs = self._kept + self._subs, []
        if c is not None:
            uaclient = getattr(c, "uaclient", None)
            for holder in (c, uaclient, getattr(uaclient, "session", None)):
                for task in list(getattr(holder, "__dict__", {}).values()):
                    if isinstance(task, asyncio.Task):
                        task.cancel()
            try:
                uaclient.disconnect_socket()
            except Exception:                              # the socket is already gone
                log.debug("opcua socket already closed", exc_info=True)
        return bool(self._kept)

    async def resume(self) -> bool:
        """A new session that takes the kept subscription over (TransferSubscriptions, OPC UA Part 4 5.14.7: it moves
        who receives the notifications and changes nothing on the server's nodes). False when the server has
        forgotten it, or cannot do this."""
        from asyncua import ua

        if not self._kept:
            return False
        await self.connect()                                # raises while unreachable: the queue is kept
        session = getattr(self._c.uaclient, "session", None)
        kept, self._kept = self._kept, []
        if session is None or not all(hasattr(s, "publish_callback") for s in kept):
            return False
        # A link lost again before `caught_up` leaves what we know standing: the queue that overflowed is drained by now,
        # so this time it would look complete and the lost values would never be named.
        self._incomplete = self._incomplete or self._full()
        self._held.counts, self._held.batch, self._held.more = {}, {}, False
        # the newest stamp the plant has now (the server's own CurrentTime may be a second old)
        times = [r.ts for r in await self.read(list(self._held.latest)) if r.good]
        times.append(await self.server_time() or datetime.now(timezone.utc))
        self._held.until = max(times)
        try:
            for sub in kept:
                params = ua.TransferSubscriptionsParameters()
                params.SubscriptionIds = [sub.subscription_id]
                params.SendInitialValues = False
                (result,) = await session.transfer_subscriptions(params)
                result.StatusCode.check()
                sub.server = session
                deliver = self._held.counting(sub.publish_callback)
                session._subscription_callbacks[sub.subscription_id] = deliver
                # send again what was sent into the dead link and never acknowledged
                for seq in sorted(result.AvailableSequenceNumbers or []):
                    try:
                        msg = await session.republish(sub.subscription_id, seq)
                        await deliver(ua.PublishResult(sub.subscription_id, NotificationMessage=msg))
                    except ua.UaStatusCodeError:
                        self._incomplete = True
                self._subs.append(sub)
        except ua.UaStatusCodeError as e:                   # forgotten (session timed out) or not supported
            log.warning("opcua subscription not kept: %s", type(e).__name__)
            self._subs = []
            return False
        session.ensure_publish_loop()
        return True

    def queue_was_complete(self) -> bool:
        """After `resume` and a moment to drain: did the server's queue hold everything? A queue of one cannot
        say, so it never counts as complete."""
        held = self._held
        held.until = None
        return not self._incomplete and not held.overflow and held.revised > 1 and not self._full()

    def _full(self) -> bool:
        return self._held.full or max(self._held.counts.values(), default=0) >= self._held.revised

    def caught_up(self) -> None:
        """What a drop cost has been filled or named: the next drop is judged on its own."""
        self._held.counts, self._held.overflow, self._held.full, self._incomplete = {}, False, False, False

    def delivered_up_to(self, node_id: str) -> Optional[datetime]:
        return self._held.latest.get(node_id)

    async def server_time(self) -> Optional[datetime]:
        got = (await self.read(["i=2258"]))[0]             # Server.ServerStatus.CurrentTime
        return _utc(got.value) if got.good and isinstance(got.value, datetime) else None

    async def identity(self) -> dict[str, Any]:
        """Server.ServerStatus.BuildInfo, the namespace array and the server's own certificate (OPC UA Part 5, 6.3.1),
        all read. A node the server does not give is left out."""
        ids = ["i=2263", "i=2261", "i=2262", "i=2264", "i=2265", "i=2255"]
        maker, product, uri, version, build, namespaces = [r.value if r.good else None for r in await self.read(ids)]
        cert = getattr(getattr(self._need(), "security_policy", None), "peer_certificate", None)
        if build and version and str(build) != str(version):
            version = f"{version} build {build}"
        return {"manufacturer": maker, "product": product, "product_uri": uri, "version": version or build,
                "certificate": hashlib.sha256(cert).hexdigest() if cert else None,
                # the first is always the OPC UA standard's own
                "namespaces": list(namespaces[1:]) if isinstance(namespaces, (list, tuple)) else []}

    async def history(self, node_id: str, start: datetime, end: datetime) -> Optional[tuple[list[Reading], bool]]:
        """Raw values the server kept in [start, end], oldest first (HistoryRead, a read), and whether that is all of
        them. None when the server keeps no history for this node."""
        from asyncua import ua

        node = self._need().get_node(node_id)
        details = ua.ReadRawModifiedDetails()
        details.IsReadModified = False
        details.StartTime, details.EndTime = start, end
        details.NumValuesPerNode = HISTORY_PAGE
        details.ReturnBounds = False
        out: list[Reading] = []
        point = None
        try:
            while True:
                result = await node.history_read(details, point)
                result.StatusCode.check()
                out += [_reading(node_id, dv) for dv in getattr(result.HistoryData, "DataValues", None) or []]
                point = result.ContinuationPoint
                if not point or len(out) >= HISTORY_MAX:
                    break
        except (ConnectionError, asyncio.TimeoutError, OSError) as e:
            raise OpcuaUnavailable(f"OPC UA history read failed: {type(e).__name__}",
                                   details={"endpoint": self._endpoint}) from e
        except Exception as e:                             # BadHistoryOperationUnsupported, access denied ...
            log.debug("no history for %s: %s", node_id, type(e).__name__)
            return None
        return sorted(out, key=lambda r: r.ts), not point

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

    async def _data_type(self, node_id: str) -> Optional[str]:
        """The variant type the node says it holds (Int16, UInt32 ...), a read. None when it does not say."""
        try:
            return (await self._need().get_node(node_id).read_data_type_as_variant_type()).name
        except Exception:                                     # a folder, a custom type, or a server that refuses
            log.debug("opcua data type not read", exc_info=True)
            return None

    async def subscribe(self, node_ids: Sequence[str], period_ms: int,
                        callback: Callable[[str, Reading], None], *, queue_size: int = QUEUE_SIZE) -> None:
        """Data-change subscription (a read on the server's schedule). `callback(node_id, reading)`."""
        c = self._need()
        nodes = [c.get_node(n) for n in node_ids]
        ids = {node.nodeid: n for node, n in zip(nodes, node_ids)}
        self._held.revised = queue_size
        self._watch_queue_sizes(c)
        sub = await c.create_subscription(period_ms, _Handler(callback, ids, self._held))
        self._subs.append(sub)
        await sub.subscribe_data_change(nodes, queuesize=queue_size)

    def _watch_queue_sizes(self, c: Any) -> None:
        """Note the queue the server actually grants (it may give less than asked); asyncua drops the answer."""
        session = getattr(getattr(c, "uaclient", None), "session", None)
        if session is None or "create_monitored_items" in getattr(session, "__dict__", {}):
            return
        original, held = session.create_monitored_items, self._held

        async def create(params: Any) -> Any:
            results = await original(params)
            sizes = [r.RevisedQueueSize for r in results if r.StatusCode.is_good()]
            held.revised = min([held.revised, *sizes])
            return results

        session.create_monitored_items = create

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
