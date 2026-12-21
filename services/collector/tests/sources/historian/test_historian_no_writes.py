"""Proof that no historian code can write to a historian (brief 300).

1. Source scan of every module under collector.sources.historian: no call to a verb that writes, and no SQL that changes data.
   The two places that legitimately use an HTTP verb are named below: the Influx query POST (checked by the Flux allow list) and
   the backfill state file (its own JSON on the collector's disk).
2. Public surface: every history reader exposes `tags`, `read_page`, `close` and nothing else.
3. Transport: ReadOnlyHttp is GET only, the Influx client sends only GET and the query POST, and both refuse the rest.
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import httpx
import pytest

import collector.sources.historian as pkg
from collector.sources.historian import (CanaryHistory, CanarySource, IgnitionGatewayHistory, IgnitionSqlHistory, InfluxHistory,
                                         InfluxReadOnlyHttp, InfluxSource, PiHistory, PiWebApiSource)
from collector.sources.base import READ_ONLY_API
from collector.sources.http import ReadOnlyHttp, ReadOnlyViolation

SRC = Path(pkg.__file__).parent
WRITE_CALLS = {"write_value", "write_attribute", "write_values", "set_value", "call_method", "call", "publish", "will_set", "post",
               "put", "patch", "delete", "request", "send", "execute", "executemany", "executescript", "commit", "unlink"}
# (file, call): the reviewed exceptions. `send` is the Influx client's own GET/query-POST sender; `unlink`/state is the backfill
# progress file on the collector's own disk.
ALLOWED = {("influx.py", "send"), ("backfill.py", "unlink")}
SQL_WRITE = re.compile(r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+table|alter\s+table|merge\s+into|"
                       r"truncate\s+table|create\s+table)\b", re.I)


def test_no_write_calls_anywhere_in_the_historian_package():
    bad = []
    for f in sorted(SRC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_CALLS:
                if (f.name, node.func.attr) not in ALLOWED:
                    bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
    assert bad == []


def test_no_data_changing_sql_in_the_historian_package():
    bad = []
    for f in sorted(SRC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL_WRITE.search(node.value):
                bad.append(f"{f.name}:{node.lineno}")
    assert bad == []


def test_the_only_post_to_a_plant_is_the_influx_query():
    posts = [f"{f.name}:{n.lineno}" for f in sorted(SRC.glob("*.py")) for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
             if isinstance(n, ast.Constant) and n.value == "POST"]
    assert posts and all(p.startswith("influx.py:") for p in posts)


@pytest.mark.parametrize("cls", [PiHistory, CanaryHistory, InfluxHistory, IgnitionGatewayHistory, IgnitionSqlHistory])
def test_history_readers_expose_only_read_methods(cls):
    public = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_") and callable(getattr(cls, n))}
    assert public == {"tags", "read_page", "close"}, public


@pytest.mark.parametrize("cls", [PiWebApiSource, CanarySource, InfluxSource])
def test_live_sources_expose_only_the_read_only_interface(cls):
    public = {n for n, _ in inspect.getmembers(cls) if not n.startswith("_") and callable(getattr(cls, n))}
    assert public <= READ_ONLY_API


def test_get_only_client_refuses_every_other_verb():
    http = ReadOnlyHttp("https://h.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    for verb in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ReadOnlyViolation):
            http._c.send(http._c.build_request(verb, "/x"))


def test_influx_client_refuses_writes_and_deletes():
    seen = []
    http = InfluxReadOnlyHttp("https://i.test", org="o", token="t",
                              transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200, text="")))
    for verb, path in (("POST", "/api/v2/write"), ("POST", "/api/v2/delete"), ("DELETE", "/api/v2/buckets/1"), ("PATCH", "/x")):
        with pytest.raises(ReadOnlyViolation):
            http._c.send(http._c.build_request(verb, path))
    assert seen == []


def test_ignition_sql_text_is_select_only_even_if_the_allow_list_is_edited():
    from collector.sql.allowlist import AllowList
    from collector.sql.errors import SqlNotSelectError
    with pytest.raises(SqlNotSelectError):
        AllowList.from_mapping({"ignition_data": {"sql": "DELETE FROM sqlt_data_1_2026_03", "params": []}})
