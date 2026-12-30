"""Move the values written before brief 381 from ``connection_signal`` to ``connection_value``, in small steps.

Each step is its own short transaction on one signal, so uploads and pages go on beside it, it can be stopped at any
moment, and the next run goes on where this one stopped. Old and new rows are read together the whole time.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Optional

from sqlalchemy import Engine

from . import connections
from .session import service_session


def move_values(engine: Engine, *, batch: int = connections.MOVE_BATCH, max_seconds: Optional[float] = None,
                pause: float = 0.0, clock: Callable[[], float] = time.monotonic) -> dict[str, int]:
    """Returns ``moved_values`` and ``connections_left`` (0: the old table holds nothing). ``pause`` seconds are
    waited between steps, to leave the database room."""
    stop_at = None if max_seconds is None else clock() + max_seconds
    with service_session(engine) as s:
        connections.start_new_writes(s)
    moved = 0

    def out_of_time() -> bool:
        return stop_at is not None and clock() >= stop_at

    with service_session(engine) as s:
        todo = connections.old_connections(s)
    for tenant_id, connection_id in todo:
        with service_session(engine) as s:
            addresses = connections.old_addresses(s, connection_id)
        for address in addresses:
            gone = batch
            while gone >= batch and not out_of_time():
                with service_session(engine) as s:
                    gone = connections.move_batch(s, tenant_id, connection_id, address, batch)
                moved += gone
                time.sleep(pause)
        if out_of_time():
            break
    with service_session(engine) as s:
        left = len(connections.old_connections(s))
    return {"moved_values": moved, "connections_left": left}


__all__ = ["move_values"]
