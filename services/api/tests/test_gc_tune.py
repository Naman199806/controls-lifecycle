"""Brief 327: what the app built at start-up is taken out of the garbage collector's full passes."""
from __future__ import annotations

from api.core import gc_tune


def test_startup_objects_are_frozen_once_per_process(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(gc_tune.gc, "collect", lambda: calls.append("collect"))
    monkeypatch.setattr(gc_tune.gc, "freeze", lambda: calls.append("freeze"))
    monkeypatch.setattr(gc_tune, "_done", False)
    gc_tune.freeze_startup_objects()
    gc_tune.freeze_startup_objects()
    assert calls == ["collect", "freeze"]
