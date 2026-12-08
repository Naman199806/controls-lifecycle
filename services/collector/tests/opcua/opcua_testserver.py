"""An in-process asyncua server with synthetic nodes, on 127.0.0.1 only (no other network).

Namespace "urn:test:line1", object Filler3 with:
  FillWeight (Double, g)   LineSpeed (Double)   State (Int32: 0 stopped, 1 running, 2 idle, 3 faulted)
  FaultCode (String)       Recipe (String, not numeric)
Nothing is writable by clients unless a test calls `make_writable`.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from asyncua import Server, ua

logging.getLogger("asyncua").setLevel(logging.ERROR)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class PlcSim:
    server: Server
    endpoint: str
    ns: int
    nodes: dict = field(default_factory=dict)

    def node_id(self, name: str) -> str:
        return self.nodes[name].nodeid.to_string()

    async def set(self, name: str, value, variant_type=None) -> None:
        node = self.nodes[name]
        vt = variant_type or (await node.read_data_type_as_variant_type())
        await node.write_value(ua.DataValue(ua.Variant(value, vt)))     # server-side, the test plays the PLC

    async def make_writable(self, name: str) -> None:
        await self.nodes[name].set_writable(True)


async def start_server() -> PlcSim:
    port = free_port()
    endpoint = f"opc.tcp://127.0.0.1:{port}/test/"
    srv = Server()
    await srv.init()
    srv.set_endpoint(endpoint)
    srv.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    ns = await srv.register_namespace("urn:test:line1")
    obj = await srv.nodes.objects.add_object(ns, "Filler3")
    t = PlcSim(server=srv, endpoint=endpoint, ns=ns)
    t.nodes["FillWeight"] = await obj.add_variable(ua.NodeId("Filler3.FillWeight", ns), "FillWeight", 500.0)
    t.nodes["LineSpeed"] = await obj.add_variable(ua.NodeId("Filler3.LineSpeed", ns), "LineSpeed", 120.0)
    t.nodes["State"] = await obj.add_variable(ua.NodeId("Filler3.State", ns), "State", 1, ua.VariantType.Int32)
    t.nodes["FaultCode"] = await obj.add_variable(ua.NodeId("Filler3.FaultCode", ns), "FaultCode", "")
    t.nodes["Recipe"] = await obj.add_variable(ua.NodeId("Filler3.Recipe", ns), "Recipe", "SKU-500")
    await srv.start()
    return t


@asynccontextmanager
async def running_server():
    """`async with running_server() as plc:` inside `asyncio.run(...)` (no async pytest plugin needed)."""
    t = await start_server()
    try:
        yield t
    finally:
        await t.server.stop()
        await asyncio.sleep(0)


def run(coro, timeout: float = 30.0):
    """Run a coroutine to completion with a hard timeout, so a hung OPC UA call fails the test."""
    return asyncio.run(asyncio.wait_for(coro, timeout))
