"""Keep full garbage collections short (brief 327).

A process holds about half a million long-lived objects (modules, models, routes) that never become garbage. Every full
collection walked all of them, and on a large request (a week of a line is thousands of rows) that pause was hundreds of
milliseconds: most of the p95. Freezing them after start-up leaves full collections only what requests made.
"""
from __future__ import annotations

import gc

_done = False


def freeze_startup_objects() -> None:
    """Once per process: tests build many apps, and each freeze would keep the earlier ones for good."""
    global _done
    if _done:
        return
    _done = True
    gc.collect()      # first, so that no garbage is frozen with the rest
    gc.freeze()
