"""project_weekly_drafts: every Monday, draft each open project's status from facts (brief 238).

Nothing is posted: the owner reads the draft on the project, edits it and posts it. A fixed template, no model;
read-only toward the plant. Drafting is once per project and week, so a retry adds nothing.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from worker import logs
from worker.app import app

KIND = "project_weekly_drafts"


def draft_all(engine, *, at: Optional[datetime] = None) -> dict[str, int]:
    import store
    import store.alerts as alerts
    from rules import project_health as H
    from rules.kpi_library import get_def
    from store import project_health

    today = (at or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    with store.service_session(engine) as svc:
        targets = alerts.schedule_targets(svc)
    totals = {"drafts": 0, "tenant_errors": 0}
    for t in targets:
        try:
            with store.tenant_session(engine, t.tenant_id, t.user_id) as s:
                for pid in project_health.open_project_ids(s):
                    totals["drafts"] += project_health.ensure_draft(s, pid, today, H=H, kpi_def=get_def) is not None
        except Exception as e:  # noqa: BLE001 - one tenant never blocks the others
            totals["tenant_errors"] += 1
            logs.log_event("project_drafts_tenant_failed", logging.WARNING, error_class=type(e).__name__)
    logs.log_event("project_drafts", logging.INFO, **totals)
    return totals


@app.task(name=f"worker.{KIND}", acks_late=True)
def project_weekly_drafts(**_ignored) -> dict[str, int]:
    from worker.jobs import _store_engine

    return draft_all(_store_engine())


__all__ = ["KIND", "draft_all", "project_weekly_drafts"]
