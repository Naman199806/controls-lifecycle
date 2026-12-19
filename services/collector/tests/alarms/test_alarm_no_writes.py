"""Proof that no alarm source can write to a plant system, acknowledge an alarm or change a mode (brief 282)."""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import collector.sources.alarms as alarms_pkg
from collector.sources.alarms import READ_ONLY_API, CsvAlarmSource, OpcuaAlarmSource, SqlAlarmSource

SRC = Path(alarms_pkg.__file__).parent
WRITE_CALLS = {"write_value", "write_values", "write_attribute", "set_value", "set_attribute", "call_method", "call",
               "publish", "post", "put", "patch", "delete", "request", "send", "execute", "executemany",
               "executescript", "commit", "write", "write_text", "write_bytes", "unlink", "acknowledge", "acknowledge_alarm",
               "confirm", "shelve", "enable", "disable", "add_comment", "set_mode"}
SQL_WRITE = re.compile(r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+table|alter\s+table|merge\s+into|"
                       r"truncate\s+table|create\s+table)\b", re.I)


def test_no_write_calls_in_alarm_sources():
    bad = []
    for f in sorted(SRC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_CALLS:
                bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL_WRITE.search(node.value):
                bad.append(f"{f.name}:{node.lineno} SQL")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "r"
                if set(str(mode)) & set("wax+"):
                    bad.append(f"{f.name}:{node.lineno} open({mode!r})")
    assert bad == []


def test_every_reader_exposes_only_the_read_only_interface():
    for cls in (SqlAlarmSource, CsvAlarmSource, OpcuaAlarmSource):
        public = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_") and callable(getattr(cls, n))}
        assert public <= READ_ONLY_API, (cls.__name__, public - READ_ONLY_API)
        for verb in ("write", "ack", "acknowledge", "confirm", "shelve", "publish", "insert", "update", "execute", "call"):
            assert not any(n == verb or n.startswith(verb + "_") for n in dir(cls)), (cls.__name__, verb)
