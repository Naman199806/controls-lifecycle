"""worker.jobs_tenant_export / jobs_tenant_delete without a database (brief 303): signing, verification, the emails,
task and schedule registration. The full flow on Postgres is tests/e2e/test_tenant_lifecycle.py. Synthetic."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from jobqueue.errors import PermanentJobError
from worker import jobs_tenant_delete as delete_jobs
from worker import jobs_tenant_export as export_jobs
from worker.app import app

KEY = base64.b64encode(b"s" * 32).decode()


def test_sign_and_verify():
    sign = delete_jobs.signer({"DELETION_SIGNING_KEY": KEY})
    cert = {"tenant_name": "Sample Plant", "total_rows": 3}
    from store.tenant_delete import canonical

    signature, public = sign(canonical(cert))
    assert delete_jobs.verify(cert, signature, public)
    assert not delete_jobs.verify({**cert, "total_rows": 4}, signature, public)
    assert not delete_jobs.verify(cert, "not base64!", public)


@pytest.mark.parametrize("value", ["", "short", base64.b64encode(b"x" * 16).decode()])
def test_without_a_proper_key_nothing_is_deleted(value):
    with pytest.raises(PermanentJobError, match="nothing was deleted"):
        delete_jobs.signer({"DELETION_SIGNING_KEY": value})


def test_emails_say_what_matters():
    until = datetime(2027, 1, 5, 12, tzinfo=timezone.utc)
    m = export_jobs.link_email("a@example.com", "https://api.example.com/x", until, absolute=True)
    assert "https://api.example.com/x" in m.text and "05 January 2027" in m.text
    relative = export_jobs.link_email("a@example.com", "/tenant/exports/1/download", until, absolute=False)
    assert "/tenant/exports" not in relative.text and "Settings > Security" in relative.text
    cert = {"tenant_name": "Sample <Plant>", "executed_at": "2027-01-05T00:00:00+00:00", "total_rows": 12,
            "files_removed": 2, "backups": {"last_expires_on": "2027-02-04"}, "not_covered": ["the plant PC buffer"]}
    mail = delete_jobs.certificate_email("a@example.com", NS(certificate=cert, signature="SIG", public_key="PUB"))
    assert "12 rows and 2 files" in mail.text and "plant PC buffer" in mail.text and '"signature": "SIG"' in mail.text
    assert "<Plant>" not in mail.html


def test_tasks_and_schedule_are_registered():
    from worker.local import TASKS

    assert "tenant_export" in TASKS
    assert {"worker.tenant_export", "worker.tenant_delete_due", "worker.tenant_retention"} <= set(app.tasks)
    assert app.conf.beat_schedule["tenant-delete-due"]["task"] == "worker.tenant_delete_due"
    assert app.conf.beat_schedule["tenant-retention"]["task"] == "worker.tenant_retention"
