"""Apply each tenant's retention (brief 293, every row since brief 322). Run daily by the worker as the service role.

Whole day partitions are dropped (cheap, no vacuum) once they are older than the longest raw setting of any tenant.
Everything else that is older than its own tenant's setting (late rows in the default partition, the part of a day past
the line, shorter settings, the old ``process_sample`` table) is deleted tag by tag in small batches, each in its own
transaction, so a large plant never holds a long lock. The minute and hour roll-ups are built before any raw row goes.
Readings that came from an imported history file are not removed by this schedule.

Values read over a live connection (``connection_signal``) go by the same raw setting (brief 376), one address at a time
in small batches; see ``apply_live_retention``.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from .. import connections
from .._sql import one_or_none, rows
from ..session import ServiceSession, service_session

BATCH = 5000
#: health turns red when a value is this much older than its setting: one missed daily run plus two hours
SLACK = timedelta(hours=26)

log = logging.getLogger("store.retention")


def apply_live_retention(engine: Engine, *, now: Optional[datetime] = None, batch: int = BATCH,
                         settle: Optional[Callable[[UUID, UUID, datetime], None]] = None) -> dict[str, int]:
    """Remove live values older than each company's raw setting. Every batch is its own short transaction, so uploads
    and pages are not held up and a run can stop anywhere and be finished by the next. ``settle(tenant, connection,
    line)`` keeps whatever still needs those values first; when it fails, that connection keeps them.

    A connection that fails is counted and left for the next run; the others still go."""
    t_now = now or datetime.now(timezone.utc)
    done = {"deleted_live_values": 0, "live_failures": 0}
    with service_session(engine) as s:
        targets = connections.removal_targets(s)
    for t in targets:
        try:
            line = connections.removal_line(t, t_now)
            with service_session(engine) as s:
                todo = connections.removable(s, t.connection_id, line)
            if not todo:
                continue
            if settle is not None:
                settle(t.tenant_id, t.connection_id, line)
            with service_session(engine) as s:      # asked again under a lock: an upload may have begun a catch-up
                still = connections.removal_targets(s, t.connection_id)
                if not still or connections.removal_line(still[0], t_now) < line:
                    continue                        # the next run takes it
                connections.mark_removed(s, t.connection_id, line, t_now)
            for address, keep in todo:
                gone = batch
                while gone >= batch:
                    with service_session(engine) as s:
                        gone = connections.remove_batch(s, t.connection_id, address, keep, batch)
                    done["deleted_live_values"] += gone
        except Exception as exc:  # noqa: BLE001 - one company must not stop the others
            done["live_failures"] += 1
            log.warning("live value retention failed: connection %s: %s", t.connection_id, type(exc).__name__)
    return done


def apply_retention(engine: Engine, *, now: Optional[datetime] = None, batch: int = BATCH) -> dict[str, Any]:
    """Remove what is past retention. Safe to run again at any time; a run that stops half way is finished by the next.

    A tag or partition that fails is counted in ``failures`` and left for the next run; the others still go."""
    t_now = now or datetime.now(timezone.utc)
    done: dict[str, Any] = {"dropped_raw_partitions": 0, "deleted_raw_rows": 0, "failures": 0}

    while True:
        try:
            with service_session(engine) as s:
                name = one_or_none(s, "select ts_drop_expired_partition(:n) as name", n=t_now).name
        except DBAPIError:
            done["failures"] += 1      # its rows are still removed below, batch by batch
            break
        if name is None:
            break
        done["dropped_raw_partitions"] += 1

    with service_session(engine) as s:
        tags = [r.p for r in rows(s, "select ts_expired_parameters(:n) as p", n=t_now)]
    for tag in tags:
        try:
            while True:
                with service_session(engine) as s:
                    gone = one_or_none(s, "select ts_expire_raw(:p, :n, :b) as g", p=tag, n=t_now, b=batch).g
                if not gone:
                    break
                done["deleted_raw_rows"] += gone
        except DBAPIError:
            done["failures"] += 1

    with service_session(engine) as s:
        r = one_or_none(s, "select ts_trim_rollups(:n) as r", n=t_now).r
    done.update(r if isinstance(r, dict) else json.loads(r))
    return done


def retention_health(s: ServiceSession, *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Per tenant: the raw setting, the oldest raw reading still held, the rows in the default partition, and the oldest
    live value that is past the setting by more than ``SLACK`` (None: live values are on time)."""
    live = connections.behind_values(s, now or datetime.now(timezone.utc), SLACK)
    return [{"tenant_id": str(r.tenant_id), "raw_days": int(r.raw_days), "oldest": r.oldest,
             "default_rows": int(r.default_rows), "live_oldest": live.get(r.tenant_id)}
            for r in rows(s, "select * from ts_retention_health()")]
