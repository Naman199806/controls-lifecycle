"""The line's PLC as an OPC UA server (asyncua, 127.0.0.1 only), after services/collector/tests/opcua/opcua_testserver.py.

Object Filler3 with State (Int32), FaultCode (String), GoodCount, RejectCount, AlarmCount (Int32) and Speed (Double).
Values are written server-side with the SIMULATED source timestamp, the way a PLC stamps its own data. Clients get
read-only variables; any write that reaches the server's attribute service is recorded in `write_attempts`.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from datetime import datetime, timedelta
from typing import Callable, Any, Optional

from asyncua import Server, ua

logging.getLogger("asyncua").setLevel(logging.CRITICAL)

OBJECT = "Filler3"
NODES: dict[str, tuple[Any, ua.VariantType]] = {
    "State": (1, ua.VariantType.Int32), "FaultCode": ("", ua.VariantType.String),
    "GoodCount": (0, ua.VariantType.Int32), "RejectCount": (0, ua.VariantType.Int32),
    "AlarmCount": (0, ua.VariantType.Int32), "Speed": (120.0, ua.VariantType.Double),
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OpcuaPlc:
    def __init__(self, port: Optional[int] = None, *, history: bool = False,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        self.clock = clock                     # the server's own time, where values carry simulated time: one clock
        self.history = history                 # keep history and answer HistoryRead, as some servers do
        self.port = port or free_port()
        self.endpoint = f"opc.tcp://127.0.0.1:{self.port}/plantsim/"
        self.values: dict[str, tuple[Any, Optional[datetime], bool]] = {}   # name -> (value, source ts, good)
        self.types: dict[str, ua.VariantType] = {n: t for n, (_, t) in NODES.items()}
        self.write_attempts: list[str] = []
        self.up = False
        self._server: Optional[Server] = None
        self._nodes: dict[str, Any] = {}
        self._ns = 2

    # ---- naming -------------------------------------------------------------------------------

    def node_id(self, name: str) -> str:
        return f"ns={self._ns};s={OBJECT}.{name}"

    # ---- lifecycle ----------------------------------------------------------------------------

    async def start(self) -> None:
        srv = Server()
        await srv.init()
        srv.set_endpoint(self.endpoint)
        srv.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        self._ns = await srv.register_namespace("urn:plantsim:line1")
        obj = await srv.nodes.objects.add_object(self._ns, OBJECT)
        self._nodes = {}
        for name, (default, vt) in NODES.items():
            value, ts, good = self.values.get(name, (default, None, True))
            self._nodes[name] = await obj.add_variable(ua.NodeId(f"{OBJECT}.{name}", self._ns), name, value, self.types.get(name, vt))
        self._watch_writes(srv)
        await srv.start()
        self._move_publishing_on_transfer(srv)
        if self.clock is not None:
            self._serve_clock(srv, self.clock)
        self._server, self.up = srv, True
        if self.history:
            for node in self._nodes.values():
                await srv.historize_node_data_change(node, period=timedelta(hours=1))
        for name, (value, ts, good) in list(self.values.items()):
            if name in self._nodes:
                await self._write(name, value, ts, good)

    def _serve_clock(self, srv: Server, clock: Callable[[], datetime]) -> None:
        """Server.ServerStatus.CurrentTime reads `clock`: a real server's time and its source times agree."""
        aspace = srv.iserver.aspace
        read, node = aspace.read_attribute_value, ua.NodeId(ua.ObjectIds.Server_ServerStatus_CurrentTime)

        def current(nodeid, attr):
            if nodeid == node and attr == ua.AttributeIds.Value:
                return ua.DataValue(ua.Variant(clock(), ua.VariantType.DateTime))
            return read(nodeid, attr)

        aspace.read_attribute_value = current

    def _move_publishing_on_transfer(self, srv: Server) -> None:
        """TransferSubscriptions moves a subscription's publishing to the calling session (OPC UA Part 4 5.14.7).
        asyncua's server moves the results callback but keeps asking the dead connection for publish requests, so
        the queued values would never leave. Real servers do both; so does this one."""
        svc = srv.iserver.subscription_service
        transfer = svc.transfer_subscriptions

        async def moved(params, session_id, callback):
            results = await transfer(params, session_id, callback)
            processor = getattr(callback, "__self__", None)
            for sub_id, result in zip(params.SubscriptionIds, results):
                sub = svc.subscriptions.get(int(sub_id))
                if sub is not None and processor is not None and result.StatusCode.is_good():
                    sub.pub_request_callback = processor.get_publish_request
            return results

        svc.transfer_subscriptions = moved

    def _watch_writes(self, srv: Server) -> None:
        svc = srv.iserver.attribute_service
        original = svc.write

        def recording(params, user=None):
            if getattr(getattr(user, "role", None), "name", "") != "Admin":      # the simulator itself is Admin
                self.write_attempts.extend(str(w.NodeId) for w in params.NodesToWrite)
            return original(params, user=user)

        svc.write = recording

    async def stop(self) -> None:
        if self._server is not None:
            self.up = False
            srv, self._server = self._server, None
            await srv.stop()
            await asyncio.sleep(0.05)

    # ---- the PLC writing its own values ---------------------------------------------------------

    async def _write(self, name: str, value: Any, ts: Optional[datetime], good: bool) -> None:
        node = self._nodes.get(name)
        if node is None:
            return
        vt = self.types[name]
        dv = ua.DataValue(ua.Variant(value, vt), StatusCode=ua.StatusCode(ua.StatusCodes.Good if good else ua.StatusCodes.Bad),
                          SourceTimestamp=ts)
        await node.write_value(dv)

    async def put(self, name: str, value: Any, ts: Optional[datetime] = None, *, good: bool = True) -> None:
        self.values[name] = (value, ts, good)
        if self.up:
            await self._write(name, value, ts, good)

    async def remove(self, name: str) -> None:
        """The tag is removed from the PLC program: the node disappears."""
        node = self._nodes.pop(name, None)
        self.values.pop(name, None)
        if node is not None and self._server is not None:
            await self._server.delete_nodes([node])

    async def rename(self, old: str, new: str, ts: Optional[datetime] = None) -> None:
        """The tag keeps its value under a new name (the old node id stops existing)."""
        value, _, good = self.values.get(old, (NODES[old][0], None, True))
        self.types[new] = self.types.get(old, ua.VariantType.Int32)
        await self.remove(old)
        if self._server is not None:
            obj = await self._server.nodes.objects.get_child([f"{self._ns}:{OBJECT}"])
            self._nodes[new] = await obj.add_variable(ua.NodeId(f"{OBJECT}.{new}", self._ns), new, value, self.types[new])
            self.values[new] = (value, ts, good)
            await self._write(new, value, ts, good)


__all__ = ["NODES", "OBJECT", "OpcuaPlc", "free_port"]
