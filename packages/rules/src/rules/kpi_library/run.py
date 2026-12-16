"""Read, compute, store for one tenant. The store (and the providers of other briefs) are passed in, so this package
never imports them; the API and the worker both call it."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from .compute import Data, Goals, WorkCounts, compute_all, trust_rows
from .custom import CustomSpec

DAYS, WEEKS = 14, 8


def refresh(s: Any, *, store: Any, now: datetime, goals: Optional[Goals] = None,
            work_counts: Optional[WorkCounts] = None, days: int = DAYS, weeks: int = WEEKS) -> int:
    """Recompute and save every value of the tenant. Returns how many were written."""
    loaded = store.load_data(s, now=now, weeks=weeks)
    trust = trust_rows(loaded.pop("trust_inputs", ()), now=now)
    data = Data(**loaded, trust=trust)
    custom = [CustomSpec(**c) for c in store.custom_specs(s)]
    values = compute_all(data, tenant_id=s.tenant_id, now=now, days=days, weeks=weeks, goals=goals,
                         work_counts=work_counts, custom=custom)
    return store.save_values(s, values)
