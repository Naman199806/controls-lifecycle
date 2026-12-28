"""Brief 363: the real API under uvicorn with a stopwatch on each part of a signals upload. Measurement only.

    PHASES_OUT=phases.jsonl python tests/rehearsal/catch_up_server.py --port 8100

One JSON line per upload: seconds spent inserting, reading for the rebuild, in the rules, writing the derived rows and
committing. Nothing is changed in what the functions do.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import json
import os
import threading
import time

import uvicorn

_local = threading.local()


def _timed(module, name: str, phase: str) -> None:
    fn = getattr(module, name, None)
    if fn is None:                                                   # a later version may not have it any more
        return

    @functools.wraps(fn)
    def wrapper(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            got = getattr(_local, "got", None)
            if got is not None:
                got[phase] = got.get(phase, 0.0) + time.perf_counter() - t

    setattr(module, name, wrapper)


def install(out: str) -> None:
    from api.routes import connections as route
    from rules import signals as rules_signals
    from store import connections as store

    _timed(store, "save_signals", "insert")
    for name in ("last_before", "signals_between"):
        _timed(store, name, "read")
    for name in ("newest_stops", "periods_until", "stops_crossing", "next_signal_at", "source_lag"):
        _timed(store, name, "window")
    _timed(rules_signals, "report", "rules")
    for name in ("replace_derived", "set_live_states"):
        _timed(store, name, "write")

    inner_db = route.tenant_db

    @contextlib.contextmanager
    def tenant_db(principal):
        t = None
        with inner_db(principal) as s:
            yield s
            t = time.perf_counter()
        got = getattr(_local, "got", None)
        if got is not None and t is not None:
            got["commit"] = got.get("commit", 0.0) + time.perf_counter() - t

    route.tenant_db = tenant_db
    inner = route._signals_sync
    lock = threading.Lock()

    @functools.wraps(inner)
    def signals_sync(principal, connection_id, body):
        _local.got = got = {}
        t = time.perf_counter()
        try:
            return inner(principal, connection_id, body)
        finally:
            got["server"] = time.perf_counter() - t
            got["batch_id"] = body.batch_id
            _local.got = None
            with lock, open(out, "a", encoding="utf-8") as f:
                f.write(json.dumps(got) + "\n")

    route._signals_sync = signals_sync


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args()
    from api.main import app

    out = os.environ.get("PHASES_OUT")
    if out:
        install(out)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
