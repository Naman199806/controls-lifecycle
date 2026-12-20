"""Apply each tenant's retention (brief 293). Run daily by the worker as the service role.

Whole day partitions are dropped (cheap and instant, no vacuum) once they are older than the longest raw setting of any
tenant and every tenant's rollups are complete past that day; shorter per-tenant settings are applied with a delete.
Partitions that hold imported history files are never dropped: only their live rows are removed.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from .._sql import one_or_none
from ..session import ServiceSession


def apply_retention(s: ServiceSession, *, now: Optional[datetime] = None) -> dict[str, Any]:
    r = one_or_none(s, "select ts_apply_retention(coalesce(cast(:n as timestamptz), now())) as r", n=now)
    return r.r if isinstance(r.r, dict) else json.loads(r.r)
