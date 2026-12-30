"""Celery app. JSON only, acks_late, prefetch 1, time limits. Broker/backend from REDIS_URL."""
from __future__ import annotations

import os
import random

from celery import Celery
from celery.schedules import crontab

MAX_RETRIES = 5


def backoff_seconds(retries: int) -> float:
    """Exponential backoff with full jitter: random(0, base * 2**retries), capped at 5 min."""
    base = float(os.environ.get("WORKER_BACKOFF_BASE", "2"))
    return random.uniform(0, min(300.0, base * (2 ** retries)))


def make_app() -> Celery:
    url = os.environ.get("REDIS_URL", "memory://")
    app = Celery("worker", broker=url, backend=url if url.startswith("redis") else "cache+memory://",
                 include=["worker.jobs", "worker.jobs_lifecycle", "worker.jobs_alerts", "worker.jobs_alert_rules", "worker.jobs_manuals", "worker.jobs_passages", "worker.jobs_scans", "worker.jobs_troubleshoot", "worker.jobs_cmms", "worker.jobs_cad", "worker.jobs_cad_model", "worker.jobs_layout_import", "worker.jobs_cockpit_digest", "worker.jobs_chat", "worker.jobs_suggestions", "worker.jobs_escalation", "worker.jobs_data_quality", "worker.jobs_usage_meters", "worker.jobs_timeseries", "worker.jobs_kpi_library",
                          "worker.tasks.bulletins", "worker.schedules.jobs",
                          "worker.tasks.partner_sync",
                          "worker.jobs_weekly_review", "worker.jobs_my_team_note", "worker.jobs_project_health", "worker.jobs_my_lines", "worker.jobs_onboarding",
                          "worker.jobs_tenant_export", "worker.jobs_tenant_delete"])
    app.conf.update(
        task_serializer="json", result_serializer="json", accept_content=["json"],
        task_acks_late=True, worker_prefetch_multiplier=1,
        task_soft_time_limit=int(os.environ.get("TASK_SOFT_TIME_LIMIT", "120")),
        task_time_limit=int(os.environ.get("TASK_TIME_LIMIT", "150")),
        task_reject_on_worker_lost=True, broker_connection_retry_on_startup=True,
        result_expires=24 * 3600,
        task_always_eager=os.environ.get("CELERY_EAGER") == "1",
        task_eager_propagates=False,
        # Weekly alerts scan + digest (needs a `celery beat` process; Monday 06:00 UTC).
        beat_schedule={"weekly-alerts": {"task": "worker.weekly_alerts",
                                          "schedule": crontab(minute=0, hour=6, day_of_week=1)},
                       "daily-cmms-sync": {"task": "worker.daily_cmms_sync",
                                           "schedule": crontab(minute=30, hour=4)},
                       "nightly-bulletins": {"task": "worker.nightly_bulletins",
                                             "schedule": crontab(minute=15, hour=3)},
                       "notifications-tick": {"task": "worker.notifications_tick",
                                              "schedule": crontab(minute="*/5")},
                       "notifications-queue": {"task": "worker.notifications_queue_tick",
                                               "schedule": crontab(minute="*")},
                       "cockpit-digest": {"task": "worker.send_cockpit_digest",
                                          "schedule": crontab(minute="*/5")},
                       "ticket-escalation": {"task": "worker.escalate_tickets",
                                             "schedule": crontab(minute="*")},
                       "manual-words": {"task": "worker.index_manual_words",
                                        "schedule": crontab(minute="*/2")},
                       "usage-pm": {"task": "worker.refresh_usage_pm",
                                    "schedule": crontab(minute="7-59/15")},
                       "kpi-library": {"task": "worker.refresh_kpi_values", "schedule": crontab(minute=20)},
                       "data-quality-watch": {"task": "worker.scan_data_quality",
                                              "schedule": crontab(minute="*/5")},
                       "weekly-suggestions": {"task": "worker.run_suggestions",
                                              "schedule": crontab(minute=30, hour=5, day_of_week=1)},
                       "daily-partner-sync": {"task": "worker.daily_partner_sync",
                                              "schedule": crontab(minute=45, hour=4)},
                       "weekly-review-snapshot": {"task": "worker.weekly_review_snapshot",
                                                  "schedule": crontab(minute="*/15")},
                       "my-lines-weekly-summary": {"task": "worker.my_lines_weekly_summary",
                                                   "schedule": crontab(minute=40, hour="6-23", day_of_week=1)},
                       "onboarding-people": {"task": "worker.onboarding_people", "schedule": crontab(minute="*/10")},
                       "project-weekly-drafts": {"task": "worker.project_weekly_drafts",
                                                 "schedule": crontab(minute=0, hour=5, day_of_week=1)},
                       "ts-refresh-rollups": {"task": "worker.ts_refresh_rollups", "schedule": crontab(minute="*")},
                       "store-changeovers": {"task": "worker.store_changeovers", "schedule": crontab(minute=5)},
                       "ts-maintenance": {"task": "worker.ts_maintenance", "schedule": crontab(minute=10, hour=2)},
                       "tenant-delete-due": {"task": "worker.tenant_delete_due", "schedule": crontab(minute=50)},
                       "tenant-retention": {"task": "worker.tenant_retention", "schedule": crontab(minute=35, hour=2)},
                       "my-team-weekly-note": {"task": "worker.my_team_weekly_note",
                                               "schedule": crontab(minute=20, hour="6-23", day_of_week=1)}},
    )
    return app


app = make_app()

from worker import telemetry  # noqa: E402  (no-op unless OTEL/SENTRY env is set)

telemetry.install(app)
