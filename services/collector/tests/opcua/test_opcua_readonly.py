"""Read-only by design: the OPC UA wrapper can read, browse and subscribe, and nothing else.

* No write / call / add / delete method is reachable on the session or on anything it hands out.
* The package source never calls an asyncua write or method-call API.
* The session is anonymous or a configured user, and the collector refuses to run when that session can
  write any mapped node (the user must be read-only; see docs/integrations/opcua.md).
"""
from __future__ import annotations

import asyncio
import re
from datetime import timezone
from pathlib import Path

import pytest

pytest.importorskip("asyncua")

from collector.errors import CollectorConfigError  # noqa: E402
from collector.opcua import readonly  # noqa: E402
from collector.opcua.readonly import ReadOnlySession, Reading  # noqa: E402
from opcua_testserver import run, running_server  # noqa: E402

FORBIDDEN = re.compile(r"write|call|set_|add_|delete|remove|register|history_update|transfer|modify", re.I)
PKG = Path(readonly.__file__).resolve().parent


def public(obj) -> set[str]:
    return {n for n in dir(obj) if not n.startswith("_")}


def test_no_write_or_call_method_is_reachable():
    for cls in (ReadOnlySession, Reading):
        bad = {n for n in public(cls) if FORBIDDEN.search(n)}
        assert not bad, f"{cls.__name__} exposes {bad}"
    assert public(ReadOnlySession) == {
        "connect", "disconnect", "read", "browse", "subscribe", "unsubscribe_all", "check_read_only",
        "endpoint", "user", "connected",
        # brief 336, reads only: keeping and taking back our own subscription after a dropped link, and HistoryRead
        "suspend", "resume", "queue_was_complete", "caught_up", "delivered_up_to", "server_time", "history",
        "identity"}       # brief 377: reads BuildInfo, namespaces and the certificate


def test_session_hides_the_asyncua_client():
    s = ReadOnlySession("opc.tcp://127.0.0.1:1/")
    assert not any("client" in n.lower() for n in public(s))
    with pytest.raises(AttributeError):
        s.client                                      # noqa: B018
    with pytest.raises(AttributeError):
        s.write_value                                 # noqa: B018
    with pytest.raises(AttributeError):
        s.foo = 1                                     # no new attributes on the wrapper (slots)


def test_package_source_never_writes_or_calls():
    calls = re.compile(r"\.(write_value|write_attribute|write_params|set_value|set_attribute|call_method|"
                       r"call\(|add_nodes|add_references|delete_nodes|delete_references|history_update|"
                       r"set_writable|register_nodes)")
    for f in PKG.rglob("*.py"):
        hits = calls.findall(f.read_text(encoding="utf-8"))
        assert not hits, f"{f.name} calls {hits}"


def test_reads_browses_and_checks_access():
    async def scenario():
        async with running_server() as plc:
            s = ReadOnlySession(plc.endpoint)
            await s.connect()
            try:
                assert s.connected and s.user == "anonymous"
                got = await s.read([plc.node_id("FillWeight"), plc.node_id("State"), plc.node_id("Recipe")])
                assert [r.value for r in got] == [500.0, 1, "SKU-500"]
                assert all(r.ts.tzinfo is not None and r.ts.utcoffset() == timezone.utc.utcoffset(None)
                           for r in got)
                assert all(r.good for r in got)
                children = await s.browse("i=85")                  # the Objects folder
                assert any(name.endswith("Filler3") for _, name in children)
                assert await s.check_read_only([plc.node_id("FillWeight"), plc.node_id("State")]) == []
                await plc.make_writable("State")
                assert await s.check_read_only([plc.node_id("FillWeight"), plc.node_id("State")]) == [
                    plc.node_id("State")]
            finally:
                await s.disconnect()
            assert not s.connected
    run(scenario())


def test_subscribe_delivers_changes_without_writing():
    async def scenario():
        async with running_server() as plc:
            s = ReadOnlySession(plc.endpoint)
            await s.connect()
            seen: list[tuple[str, object]] = []
            try:
                await s.subscribe([plc.node_id("FillWeight")], 50, lambda nid, r: seen.append((nid, r.value)))
                await asyncio.sleep(0.3)
                await plc.set("FillWeight", 502.5)
                for _ in range(40):
                    if (plc.node_id("FillWeight"), 502.5) in seen:
                        break
                    await asyncio.sleep(0.05)
                await s.unsubscribe_all()
            finally:
                await s.disconnect()
            assert (plc.node_id("FillWeight"), 500.0) in seen and (plc.node_id("FillWeight"), 502.5) in seen
    run(scenario())


def test_unknown_node_reads_as_bad_not_crash():
    async def scenario():
        async with running_server() as plc:
            s = ReadOnlySession(plc.endpoint)
            await s.connect()
            try:
                got = await s.read([f"ns={plc.ns};s=Nope"])
                assert not got[0].good and got[0].value is None
            finally:
                await s.disconnect()
    run(scenario())


def test_username_requires_password_and_is_reported():
    s = ReadOnlySession("opc.tcp://127.0.0.1:1/", username="reader", password="pw")
    assert s.user == "reader"
    with pytest.raises(CollectorConfigError):
        ReadOnlySession("opc.tcp://127.0.0.1:1/", username="reader", password=None)
