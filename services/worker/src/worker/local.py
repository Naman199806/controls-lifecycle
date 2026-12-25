"""Run jobs in-process instead of through Redis.

    from jobqueue import set_dispatcher
    from worker.local import dispatch
    set_dispatcher(dispatch)          # tests/dev: needs Celery eager mode

``run_inline`` is the runner the API's ``JOBS_MODE=inline`` loads by name
(``JOBS_INLINE_RUNNER=worker.local:run_inline``) for single-instance staging: it runs the job
synchronously in the calling thread with ``Task.apply``, so no broker and no eager setting are
needed. Retries happen in the same thread (Celery's eager retry, no countdown) up to MAX_RETRIES.
"""
from __future__ import annotations

from typing import Any

from worker import jobs, jobs_alerts, jobs_alert_rules, jobs_cad, jobs_chat, jobs_cockpit_digest, jobs_suggestions, jobs_lifecycle, jobs_cmms, jobs_manuals, jobs_troubleshoot
from worker.tasks import bulletins as tasks_bulletins
from worker.tasks import partner_sync as tasks_partner_sync
from worker import jobs_tenant_export
from worker import jobs_scans
from worker import jobs_cad_model
from worker import jobs_layout_import

TASKS = {"match_bulletins": tasks_bulletins.match_bulletins, "sync_partner": tasks_partner_sync.sync_partner,
         "refresh_lifecycle_into_review": jobs_lifecycle.refresh_lifecycle_into_review,
         "ingest_file": jobs.ingest_file, "ingest_into_machine": jobs.ingest_into_machine,
         "extract_nameplate": jobs.extract_nameplate,
         "refresh_lifecycle": jobs.refresh_lifecycle, "import_work_orders": jobs.import_work_orders,
         "scan_alerts": jobs_alerts.scan_alerts, "send_alert_digest": jobs_alerts.send_alert_digest,
         "import_assets": jobs.import_assets, "extract_manual_parts": jobs_manuals.extract_manual_parts,
         "extract_fault_codes": jobs_troubleshoot.extract_fault_codes,
         "sync_cmms": jobs_cmms.sync_cmms,
         "build_cad_part": jobs_cad.build_cad_part, "evaluate_alert_rules": jobs_alert_rules.evaluate_alert_rules,
         "send_cockpit_digest": jobs_cockpit_digest.send_cockpit_digest, "chat_answer": jobs_chat.chat_answer,
         "run_suggestions": jobs_suggestions.run_suggestions,
         "tenant_export": jobs_tenant_export.tenant_export,
         "convert_machine_model": jobs_cad_model.convert_machine_model,
         "import_layout": jobs_layout_import.import_layout,
         "read_manual_scans": jobs_scans.read_manual_scans}


def dispatch(kind: str, kwargs: dict[str, Any]) -> None:
    TASKS[kind].apply_async(kwargs=kwargs)


def run_inline(kind: str, kwargs: dict[str, Any]) -> None:
    """Run one job now, in this thread. Job failures land in the job status, never raise here."""
    TASKS[kind].apply(kwargs=kwargs, throw=False)
