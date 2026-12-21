"""Due company deletions, and nightly retention (brief 303).

worker.tenant_delete_due   Hourly: every deletion two people approved whose 7-day hold is over. Files, then rows, in one
                           transaction per company (``store.tenant_delete.execute``), then the signed certificate is
                           emailed to both people. One failing company is logged and tried again next hour.
worker.tenant_retention    Daily: each company's photo setting and audit log setting. Readings are
                           ``worker.ts_maintenance``.

The certificate is signed with Ed25519 (DELETION_SIGNING_KEY: base64 of 32 random bytes), so the customer can check it
with the public key alone. Without the key nothing is deleted. BACKUP_RETENTION_DAYS (default 30) is the date the
certificate gives for the last backup to expire: set it to what the deployment really keeps.
"""
from __future__ import annotations

import base64
import json
import logging
import os
from collections.abc import Mapping
from datetime import datetime
from html import escape
from typing import Any, Optional
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from jobqueue.errors import PermanentJobError
from sqlalchemy import text

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job
from worker.jobs_alerts import EmailMessage, email_provider

DEFAULT_BACKUP_DAYS = 30


def signer(env: Mapping[str, str]):
    """(bytes) -> (signature, public key), both base64. Refuses to work without a proper key."""
    raw = (env.get("DELETION_SIGNING_KEY") or "").strip()
    try:
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw, validate=True))
    except ValueError as exc:
        raise PermanentJobError("DELETION_SIGNING_KEY must be base64 of 32 bytes; nothing was deleted",
                                "DELETION_KEY_NOT_CONFIGURED") from exc
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                            serialization.PublicFormat.Raw)).decode()
    return lambda data: (base64.b64encode(key.sign(data)).decode(), public)


def verify(certificate: dict[str, Any], signature: str, public_key: str) -> bool:
    """True when the certificate is exactly what was signed with that key."""
    from store.tenant_delete import canonical

    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(base64.b64decode(signature),
                                                                               canonical(certificate))
    except (InvalidSignature, ValueError):
        return False
    return True


def _remove_all(docs, tenant_id: UUID) -> int:
    from store import tenant_export

    return sum(tenant_export.delete_file(docs, str(tenant_id), ref)
               for ref in tenant_export.list_files(docs, str(tenant_id)))


def _emails(engine, request_id: UUID) -> list[str]:
    """Addresses of the two people, read before their company goes. Best effort: an install without them still deletes."""
    from store import service_session

    try:
        with service_session(engine) as s:
            return list(s.conn.execute(text("select * from deletion_certificate_recipients(:i)"),
                                       {"i": request_id}).scalars())
    except Exception as exc:  # noqa: BLE001
        logs.log_event("tenant_delete_no_addresses", logging.WARNING, error_class=type(exc).__name__)
        return []


def certificate_email(to: str, deletion) -> EmailMessage:
    cert = deletion.certificate
    body = json.dumps({"certificate": cert, "signature": deletion.signature, "public_key": deletion.public_key},
                      indent=1, sort_keys=True)
    intro = (f"{cert['tenant_name']} was deleted on {cert['executed_at'][:10]}: {cert['total_rows']} rows and "
             f"{cert['files_removed']} files. Backups expire by {cert['backups']['last_expires_on']}.\n\n"
             "Not covered by this deletion:\n" + "".join(f"- {n}\n" for n in cert["not_covered"])
             + "\nKeep the signed certificate below; we cannot send it again from your account, which no longer exists.")
    return EmailMessage(to=to, subject=f"Deletion certificate for {cert['tenant_name']}", text=f"{intro}\n\n{body}\n",
                        html=f"<p>{escape(intro).replace(chr(10), '<br>')}</p><pre>{escape(body)}</pre>")


def run_due(engine, docs, *, env: Optional[Mapping[str, str]] = None, now: Optional[datetime] = None,
            only: Optional[UUID] = None) -> dict[str, Any]:
    from store import service_session, tenant_delete

    env = os.environ if env is None else env
    with service_session(engine) as s:
        due = [d for d in tenant_delete.due(s, now) if only is None or d.id == only]
    out: dict[str, Any] = {"due": len(due), "deleted": [], "failed": 0}
    if not due:
        return out
    sign = signer(env)
    backup_days = int(env.get("BACKUP_RETENTION_DAYS") or DEFAULT_BACKUP_DAYS)
    for d in due:
        to = _emails(engine, d.id)
        try:
            with service_session(engine) as s:
                done = tenant_delete.execute(s, d.id, remove_files=lambda t: _remove_all(docs, t), sign=sign,
                                             backup_days=backup_days, now=now)
        except Exception as exc:  # noqa: BLE001 - one company must not stop the others
            out["failed"] += 1
            logs.log_event("tenant_delete_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(d.tenant_id))
            continue
        _remove_all(docs, d.tenant_id)          # anything uploaded while the transaction ran
        cert = done.certificate
        out["deleted"].append({"tenant_id": cert["tenant_id"], "certificate_id": cert["id"],
                               "rows": cert["total_rows"], "files": cert["files_removed"]})
        for address in to:
            try:
                email_provider().send(certificate_email(address, done))
            except Exception as exc:  # noqa: BLE001 - the certificate is also in tenant_deletion_log
                logs.log_event("tenant_delete_email_failed", logging.WARNING, error_class=type(exc).__name__)
    return out


def apply_retention(engine, docs, *, now: Optional[datetime] = None) -> dict[str, int]:
    from store import audit, service_session, tenant_delete, tenant_export

    with service_session(engine) as s:
        tenants = tenant_delete.retention_targets(s)
    total = {"tenants": 0, "failed": 0, "photos_removed": 0, "audit_rows_removed": 0}
    for tid in tenants:
        try:
            with service_session(engine) as s:
                refs = tenant_delete.expired_photos(s, tid, now)
                purged = audit.purge_expired(s, tid)
            removed = sum(tenant_export.delete_file(docs, str(tid), ref.removeprefix(f"{tid}/")) for ref in refs)
        except Exception as exc:  # noqa: BLE001
            total["failed"] += 1
            logs.log_event("tenant_retention_failed", logging.ERROR, error_class=type(exc).__name__, tenant_id=str(tid))
            continue
        total["tenants"] += 1
        total["photos_removed"] += removed
        total["audit_rows_removed"] += purged
    return total


@app.task(bind=True, name="worker.tenant_delete_due", acks_late=True, soft_time_limit=3600, time_limit=3660)
def tenant_delete_due(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "tenant_delete_due", job_id, request_id, "all",
                   lambda: run_due(_store_engine(), deps.documents()))


@app.task(bind=True, name="worker.tenant_retention", acks_late=True, soft_time_limit=1800, time_limit=1860)
def tenant_retention(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "tenant_retention", job_id, request_id, "all",
                   lambda: apply_retention(_store_engine(), deps.documents()))
