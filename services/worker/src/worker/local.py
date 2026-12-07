"""Run jobs in-process instead of through Redis: for tests and single-process dev only.

    from jobqueue import set_dispatcher
    from worker.local import dispatch
    set_dispatcher(dispatch)
"""
from __future__ import annotations

from typing import Any

from worker import jobs, jobs_lifecycle

TASKS = {"refresh_lifecycle_into_review": jobs_lifecycle.refresh_lifecycle_into_review,
         "ingest_file": jobs.ingest_file, "ingest_into_machine": jobs.ingest_into_machine,
         "extract_nameplate": jobs.extract_nameplate,
         "refresh_lifecycle": jobs.refresh_lifecycle, "import_work_orders": jobs.import_work_orders}


def dispatch(kind: str, kwargs: dict[str, Any]) -> None:
    TASKS[kind].apply_async(kwargs=kwargs)
