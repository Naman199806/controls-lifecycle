"""``collector selftest``: is every part a live source needs inside this program? (brief 334)."""
from __future__ import annotations

import importlib
from collections.abc import Callable, Sequence

LIVE_MODULES = (
    "collector.sources", "collector.sources.plc", "collector.sources.opcua", "collector.sources.mqtt",
    "collector.sql.source", "collector.sql.allowlist", "collector.mqtt.client", "collector.mqtt.sparkplug",
    "collector.mapping.runner", "asyncua", "paho.mqtt.client", "google.protobuf", "sqlite3", "psycopg", "pyodbc",
)


def selftest(modules: Sequence[str] = LIVE_MODULES, emit: Callable[[str], None] = print) -> int:
    failed = 0
    for name in modules:
        try:
            importlib.import_module(name)
            emit(f"[ok] {name}")
        except Exception as e:  # noqa: BLE001 - a missing DLL raises more than ImportError
            failed += 1
            emit(f"[MISSING] {name}: {type(e).__name__}: {e}")
    emit(f"{len(modules) - failed}/{len(modules)} live source parts load")
    return 1 if failed else 0
