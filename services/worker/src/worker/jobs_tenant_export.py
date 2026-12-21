"""The full company export, as a job (brief 303).

worker.tenant_export   Build the zip (``store.tenant_export.write_export``) on disk, put it in the company's storage,
                       mark the request ready for 7 days and email the signed link to the admin who asked.

Settings read here: DATABASE_URL, the document store (jobqueue), EXPORT_LINK_SECRET (the same value as the API's),
PUBLIC_API_URL (where the link points), ALERTS_EMAIL_PROVIDER. A failure is recorded on the request, never silent.
"""
from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Mapping
from html import escape
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from jobqueue.errors import PermanentJobError

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job
from worker.jobs_alerts import EmailMessage, email_provider

EXPORT_TIME_LIMIT = 3600                 # a year of readings does not fit the default two minutes


def link_email(to: str, url: str, expires_at: Any, *, absolute: bool) -> EmailMessage:
    where = url if absolute else "Sign in and open Settings > Security to download it."
    until = f"{expires_at:%d %B %Y %H:%M} UTC"
    text = (f"Your company export is ready.\n\n{where}\n\nThe link works until {until}. Anyone who has it can download "
            "your company's data, so do not forward it. Every download is recorded.")
    link = f'<p><a href="{escape(url)}">Download the export</a></p>' if absolute else f"<p>{escape(where)}</p>"
    html = (f"<p>Your company export is ready.</p>{link}<p>The link works until {escape(until)}. Anyone who has it "
            "can download your company's data, so do not forward it. Every download is recorded.</p>")
    return EmailMessage(to=to, subject="Your company export is ready", text=text, html=html)


def run_export(engine, docs, *, tenant_id: str, user_id: str, export_id: str, email: Optional[str] = None,
               env: Optional[Mapping[str, str]] = None) -> dict[str, Any]:
    """Build and publish one requested export. The request must be pending and its asker still an owner or admin."""
    from store import service_session, tenant_admin, tenant_export, tenant_session

    env = os.environ if env is None else env
    eid = UUID(str(export_id))
    with tenant_session(engine, tenant_id, user_id) as s:           # admin only: get_export checks the role
        current = tenant_admin.get_export(s, eid)
    if current.status != "pending":
        return {"export_id": str(eid), "status": current.status}    # already done: a redelivered job changes nothing
    try:
        ref = tenant_admin.export_storage_ref(eid)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "export.zip"
            with service_session(engine) as s:
                built = tenant_export.write_export(s, tenant_id, path, docs)
            tenant_export.put_path(docs, tenant_id, ref, path)
        with tenant_session(engine, tenant_id, user_id) as s:
            ready = tenant_admin.complete_export(s, eid, storage_ref=ref, size_bytes=built.size_bytes,
                                                 table_count=built.table_count, file_count=built.file_count,
                                                 ttl=tenant_admin.MAX_EXPORT_TTL)
    except Exception as exc:
        with tenant_session(engine, tenant_id, user_id) as s:
            tenant_admin.fail_export(s, eid, f"export failed ({type(exc).__name__})")
        raise PermanentJobError(f"export failed ({type(exc).__name__})", "EXPORT_FAILED") from exc
    sent = False
    secret = tenant_export.link_secret(env)
    if email and secret:
        base = (env.get("PUBLIC_API_URL") or "").rstrip("/")
        url = base + tenant_export.sign_link(str(tenant_id), str(eid), ready.expires_at, secret)
        try:
            email_provider().send(link_email(email, url, ready.expires_at, absolute=bool(base)))
            sent = True
        except Exception as exc:  # noqa: BLE001 - the export is ready; the link is also in Settings
            logs.log_event("tenant_export_email_failed", logging.WARNING, error_class=type(exc).__name__)
    return {"export_id": str(eid), "status": "ready", "tables": built.table_count, "files": built.file_count,
            "bytes": built.size_bytes, "emailed": sent}


@app.task(bind=True, name="worker.tenant_export", acks_late=True, soft_time_limit=EXPORT_TIME_LIMIT,
          time_limit=EXPORT_TIME_LIMIT + 60)
def tenant_export(self, export_id: str, user_id: str, request_id: str, tenant_id: str, email: Optional[str] = None,
                  job_id: Optional[str] = None) -> dict:
    return run_job(self, "tenant_export", job_id, request_id, tenant_id,
                   lambda: run_export(_store_engine(), deps.documents(), tenant_id=tenant_id, user_id=user_id,
                                      export_id=export_id, email=email))
