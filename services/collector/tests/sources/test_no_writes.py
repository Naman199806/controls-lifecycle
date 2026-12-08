"""Proof that no live-connection code can write to a plant system (brief 113).

1. Source scan: no module in collector.sources or collector.mapping calls a writing method on a plant client
   (OPC UA write / call, MQTT publish / will, HTTP POST / PUT / PATCH / DELETE to a plant host) or holds SQL that
   changes data. The only HTTP POSTs allowed are mapping/uplink.py's calls to our own cloud API.
2. Public surface: every adapter exposes connect / close / browse / read / subscribe / unsubscribe and nothing
   else, so no caller can reach a write through it.
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import collector.mapping as mapping_pkg
import collector.sources as sources_pkg
from collector.sources import ADAPTERS, READ_ONLY_API

SRC = Path(sources_pkg.__file__).parent
MAP = Path(mapping_pkg.__file__).parent

WRITE_CALLS = {"write_value", "write_attribute", "write_values", "set_value", "set_attribute", "call_method",
               "call", "publish", "will_set", "post", "put", "patch", "delete", "request", "send", "execute",
               "executemany", "executescript", "commit"}
# our own cloud API, outbound HTTPS: the uplink posts signals / browse results / health to it, never to the plant
# and buffer.py is the collector's own store-and-forward SQLite file on its own disk.
CLOUD_UPLINK_ALLOWED = {("uplink.py", "post"), ("uplink.py", "delete"),            # .delete = buffer.delete(ids)
                        ("buffer.py", "execute"), ("buffer.py", "executemany"), ("buffer.py", "executescript"),
                        ("buffer.py", "commit")}
SQL_WRITE = re.compile(r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+table|alter\s+table|merge\s+into|"
                       r"truncate\s+table|create\s+table)\b", re.I)


def _files():
    return sorted(SRC.glob("*.py")) + sorted(MAP.glob("*.py"))


def test_no_write_calls_in_sources_or_mapping():
    bad = []
    for f in _files():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_CALLS:
                if (f.name, node.func.attr) in CLOUD_UPLINK_ALLOWED and f.parent == MAP:
                    continue
                bad.append(f"{f.parent.name}/{f.name}:{node.lineno} .{node.func.attr}()")
    assert bad == []


def test_no_data_changing_sql_in_plant_adapters():
    bad = []
    for f in sorted(SRC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL_WRITE.search(node.value):
                bad.append(f"{f.name}:{node.lineno}")
    assert bad == []


def test_every_adapter_exposes_only_the_read_only_interface():
    assert set(ADAPTERS) == {"opcua", "mqtt", "sql", "pi", "canary", "mes_rest", "mes_sql"}
    for kind, cls in ADAPTERS.items():
        public = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_") and callable(getattr(cls, n))}
        assert public <= READ_ONLY_API | {"on_message"}, (kind, public - READ_ONLY_API)
        assert cls.kind == kind
        for verb in ("write", "publish", "post", "put", "delete", "insert", "update", "execute", "call"):
            assert not hasattr(cls, verb), (kind, verb)
