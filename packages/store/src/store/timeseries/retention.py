"""Apply each tenant's retention (brief 293, every row since brief 322). Run daily by the worker as the service role.

Whole day partitions are dropped (cheap, no vacuum) once they are older than the longest raw setting of any tenant.
Everything else that is older than its own tenant's setting (late rows in the default partition, the part of a day past
the line, shorter settings, the old ``process_sample`` table) is deleted tag by tag in small batches, each in its own
transaction, so a large plant never holds a long lock. The minute and hour roll-ups are built before any raw row goes.
Readings that came from an imported history file are not removed by this schedule.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from .._sql import one_or_none, rows
from ..session import ServiceSession, service_session

BATCH = 5000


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


def retention_health(s: ServiceSession) -> list[dict[str, Any]]:
    """Per tenant: the raw setting, the oldest raw reading still held and the rows in the default partition."""
    return [{"tenant_id": str(r.tenant_id), "raw_days": int(r.raw_days), "oldest": r.oldest,
             "default_rows": int(r.default_rows)} for r in rows(s, "select * from ts_retention_health()")]
