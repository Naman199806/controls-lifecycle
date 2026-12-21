"""import_layout: preview a large DXF floor plan off the request path (brief 308).

The result is the same preview the API returns inline; nothing is applied until a person confirms. No database:
the API passes the line's machines in. (Named ``jobs_layout_import`` because ``worker.jobs`` is a module.)
"""
from __future__ import annotations

from typing import Optional

from jobqueue.errors import PermanentJobError

from worker import deps
from worker.app import app
from worker.jobs import run_job

KIND = "import_layout"


@app.task(bind=True, name="worker.import_layout", acks_late=True)
def import_layout(self, document_ref: str, filename: str, machines: list, request_id: str, tenant_id: str,
                  units: Optional[str] = None, machine_layers: Optional[list] = None,
                  job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        from parser.cad_plan import CadPlanError, preview_plan

        data = deps.documents().get(document_ref, tenant_id)
        try:
            return preview_plan(data, filename, [(m[0], m[1]) for m in machines], units=units,
                                machine_layers=machine_layers)
        except CadPlanError as exc:
            raise PermanentJobError(exc.message, exc.code) from None
    return run_job(self, KIND, job_id, request_id, tenant_id, work)
