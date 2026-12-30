"""Briefs 363 and 372: the real API under uvicorn with a stopwatch on each part of a signals upload. Measurement only.

    PHASES_OUT=phases.jsonl python tests/rehearsal/catch_up_server.py --port 8100

One JSON line per upload, written as its answer leaves: seconds reading the request (body, JSON, checks), waiting for
the backlog turn, storing, building the rules' input, reading for the rebuild, in the rules, writing, committing and
answering. Nothing is changed in what the functions do. A name that a version of the code does not have is skipped,
so the same stopwatch runs old and new code.
"""
from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import json
import os
import sys
import threading
import time

import uvicorn

#: the parts of an upload that do not overlap; `insert_sql` (inside `insert`) is kept beside them
PHASES = ("request", "wait", "insert", "build", "window", "read", "rules", "write", "commit", "answer")

_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("upload", default=None)


def _add(phase: str, seconds: float) -> None:
    got = _current.get()
    if got is not None:
        got[phase] = got.get(phase, 0.0) + seconds


def _timed(module, name: str, phase: str) -> None:
    fn = getattr(module, name, None)
    if fn is None:                                                   # another version may not have it
        return

    @functools.wraps(fn)
    def wrapper(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            _add(phase, time.perf_counter() - t)

    setattr(module, name, wrapper)


def _peak_mb() -> float | None:
    try:
        import resource
    except ImportError:                                              # Windows: not measured
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


class Stopwatch:
    """Around the app: when a signals upload came in and when its answer was ready."""

    def __init__(self, app, out: str) -> None:
        self.app, self.out, self.lock = app, out, threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].endswith("/collector/signals"):
            return await self.app(scope, receive, send)
        got: dict = {"_in": time.perf_counter()}
        token = _current.set(got)

        async def answer(message):
            if message["type"] == "http.response.body" and not message.get("more_body") and "_done" in got:
                now = time.perf_counter()
                got["answer"] = now - got.pop("_done")
                got["total_server"] = now - got.pop("_in")
                got["peak_mb"] = _peak_mb()
                got["code"] = sys.modules["api.routes.connections"].__file__          # which version answered
                with self.lock, open(self.out, "a", encoding="utf-8") as f:
                    f.write(json.dumps({k: v for k, v in got.items() if not k.startswith("_")}) + "\n")
            await send(message)

        try:
            await self.app(scope, receive, answer)
        finally:
            _current.reset(token)


def install() -> None:
    from api.routes import connections as route
    from rules import signals as rules_signals
    from store import connections as store

    _timed(store, "save_signals", "insert")
    for name in ("last_before", "signals_between"):
        _timed(store, name, "read")
    for name in ("get_map", "newest_stops", "periods_until", "stops_crossing", "next_signal_at", "source_lag",
                 "last_signal_at", "gaps_between", "reading_until", "reading_upto"):
        _timed(store, name, "window")
    _timed(rules_signals, "report", "rules")
    _timed(route, "_events_and_counts", "rules")
    for name in ("replace_derived", "set_live_states"):
        _timed(store, name, "write")

    inner_execute = store.execute

    def execute(s, sql, /, **params):
        t = time.perf_counter()
        try:
            return inner_execute(s, sql, **params)
        finally:
            if sql.startswith(("insert into connection_signal", "insert into connection_value")):
                _add("insert_sql", time.perf_counter() - t)

    store.execute = execute

    inner_signals = route._signals

    @functools.wraps(inner_signals)
    def signals(*a, **k):                       # making the rules' input, without the reads inside it
        got = _current.get()
        before = (got or {}).get("read", 0.0)
        t = time.perf_counter()
        try:
            return inner_signals(*a, **k)
        finally:
            _add("build", time.perf_counter() - t - ((got or {}).get("read", 0.0) - before))

    route._signals = signals

    inner_db = route.tenant_db

    @contextlib.contextmanager
    def tenant_db(principal):
        t = None
        with inner_db(principal) as s:
            yield s
            t = time.perf_counter()
        if t is not None:
            _add("commit", time.perf_counter() - t)

    route.tenant_db = tenant_db

    inner_turn = route.cu.backlog_turn

    @contextlib.asynccontextmanager
    async def backlog_turn(tenant):
        t = time.perf_counter()
        got = _current.get()
        if got is not None:
            got["request"] = t - got["_in"]
        async with inner_turn(tenant):
            _add("wait", time.perf_counter() - t)
            yield

    route.cu.backlog_turn = backlog_turn

    inner = route._signals_sync

    @functools.wraps(inner)
    def signals_sync(principal, connection_id, body):
        got = _current.get()
        t, cpu = time.perf_counter(), time.thread_time()
        if got is not None:
            got.setdefault("request", t - got["_in"])
            got.update(batch_id=body.batch_id, late=body.late, items=len(body.items))
        try:
            out = inner(principal, connection_id, body)
            if got is not None:
                got["rebuilt"] = out.rebuilt is not None
            return out
        finally:
            if got is not None:
                got.update(server=time.perf_counter() - t, cpu=time.thread_time() - cpu, _done=time.perf_counter())

    route._signals_sync = signals_sync


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args()
    from api.main import app

    out = os.environ.get("PHASES_OUT")
    if out:
        install()
        app = Stopwatch(app, out)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
