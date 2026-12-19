"""Live security self-check for plant IT (brief 276): GET /security/self-check.

Five checks, each measured now, each with the code or config that makes it true:

* TLS             this request reached the API over HTTPS (directly or through the proxy's X-Forwarded-Proto)
* RLS on          every table with a ``tenant_id`` column has row-level security switched on (catalog query)
* Audit on        the audit table is append-only (trigger present) and has recent entries for this company
* Backups recent  the last good backup is younger than 26 h. The API cannot see a managed provider's backups, so it
                  reads ``BACKUP_LAST_OK`` (ISO time) or the first line of the file ``BACKUP_LAST_OK_FILE`` that the
                  backup job writes; without either the answer is *unknown*, never a made-up *ok*
* Collector outbound-only
                  the collector source has no listening socket (proved by a test) and the company's collectors have
                  reported in; the page shows how many and how fresh

A check that cannot be measured is ``unknown`` with the reason. Nothing here writes to a plant system, calls an AI,
or returns company content: only counts and table names.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from ..db import get_engine, tenant_db
from ..deps import require

log = logging.getLogger("api.self_check")
router = APIRouter(tags=["it-review"])

Status = Literal["ok", "warn", "fail", "unknown"]
BACKUP_MAX_AGE = timedelta(hours=26)
COLLECTOR_FRESH = timedelta(hours=24)


class CheckOut(BaseModel):
    key: str
    label: str
    status: Status
    detail: str
    proof: str


class SelfCheckOut(BaseModel):
    checked_at: datetime
    overall: Status
    checks: list[CheckOut]


@dataclass(frozen=True)
class Facts:
    """What was measured. ``None`` for a group means it could not be measured (and ``why`` says so)."""
    https: Optional[bool] = None
    rls: Any = None                       # store.it_status.RlsCoverage
    audit: Any = None                     # store.it_status.AuditFacts
    backup_at: Optional[datetime] = None
    backup_configured: bool = False
    collectors: Any = None                # store.it_status.CollectorFacts
    why: dict = None                      # group -> reason it is unknown


def _ago(now: datetime, t: datetime) -> str:
    h = (now - t).total_seconds() / 3600
    return f"{h:.0f} h ago" if h >= 1 else "under an hour ago"


def evaluate(f: Facts, now: datetime) -> list[CheckOut]:
    why = f.why or {}
    out: list[CheckOut] = []

    def add(key, label, status, detail, proof):
        out.append(CheckOut(key=key, label=label, status=status, detail=detail, proof=proof))

    if f.https is None:
        add("tls", "TLS", "unknown", "could not tell", "deploy/onprem/Caddyfile")
    elif f.https:
        add("tls", "TLS", "ok", "This connection is encrypted (HTTPS).", "deploy/onprem/Caddyfile; docs/security/encryption.md")
    else:
        add("tls", "TLS", "fail", "This request arrived without HTTPS. Put the API behind the TLS proxy.",
            "deploy/onprem/Caddyfile; docs/security/encryption.md")

    if f.rls is None:
        add("rls", "Row-level security on", "unknown", why.get("rls", "not measured"), "db/tests/test_migrations.py")
    elif f.rls.missing:
        add("rls", "Row-level security on", "fail",
            f"{len(f.rls.missing)} of {f.rls.tenant_tables} company tables have it off: {', '.join(f.rls.missing[:5])}",
            "db/tests/test_migrations.py")
    else:
        add("rls", "Row-level security on", "ok", f"On for all {f.rls.tenant_tables} company tables.",
            "db/tests/test_migrations.py; packages/store/src/store/it_status.py")

    if f.audit is None:
        add("audit", "Audit trail on", "unknown", why.get("audit", "not measured"), "docs/compliance/audit-trail.md")
    elif not f.audit.append_only:
        add("audit", "Audit trail on", "fail", "The audit table is not protected against edits.",
            "db/migrations/0035_audit.sql")
    elif f.audit.entries_30d == 0:
        add("audit", "Audit trail on", "warn", "Append-only, but no entries in the last 30 days for your company.",
            "db/migrations/0035_audit.sql")
    else:
        add("audit", "Audit trail on", "ok",
            f"Append-only; {f.audit.entries_30d} entries in the last 30 days.", "db/migrations/0035_audit.sql")

    if not f.backup_configured:
        add("backups", "Backups recent", "unknown",
            "Backups run at your hosting provider (cloud) or by deploy/onprem/backup.sh; set BACKUP_LAST_OK_FILE to "
            "show the last good backup here.", "deploy/onprem/backup.sh; docs/security/retention-and-deletion.md")
    elif f.backup_at is None:
        add("backups", "Backups recent", "fail", "The backup marker is unreadable or empty.", "deploy/onprem/backup.sh")
    elif now - f.backup_at > BACKUP_MAX_AGE:
        add("backups", "Backups recent", "fail", f"Last good backup {_ago(now, f.backup_at)}.", "deploy/onprem/backup.sh")
    else:
        add("backups", "Backups recent", "ok", f"Last good backup {_ago(now, f.backup_at)}.", "deploy/onprem/backup.sh")

    proof = "services/collector/tests/test_no_listener.py; docs/security/data-flow.md"
    if f.collectors is None:
        add("collector", "Collector outbound-only", "unknown", why.get("collector", "not measured"), proof)
    elif f.collectors.connections == 0:
        add("collector", "Collector outbound-only", "ok",
            "No collector connected yet. When one does, it only connects out: it listens on no port.", proof)
    elif f.collectors.live == 0:
        add("collector", "Collector outbound-only", "warn",
            f"{f.collectors.connections} connection(s), none reported in the last 24 h. It only connects out: "
            "check the host's outbound HTTPS (443) with the pre-flight tool.", proof)
    else:
        add("collector", "Collector outbound-only", "ok",
            f"{f.collectors.live} of {f.collectors.connections} connection(s) reported in the last 24 h. The "
            "collector connects out only and listens on no port.", proof)
    return out


def overall(checks: list[CheckOut]) -> Status:
    s = {c.status for c in checks}
    return "fail" if "fail" in s else "warn" if "warn" in s else "unknown" if "unknown" in s else "ok"


def read_backup_marker(env: Optional[dict] = None) -> tuple[bool, Optional[datetime]]:
    """(configured, time). Parses an ISO 8601 time from BACKUP_LAST_OK or the file named by BACKUP_LAST_OK_FILE."""
    e = os.environ if env is None else env
    raw = (e.get("BACKUP_LAST_OK") or "").strip()
    path = (e.get("BACKUP_LAST_OK_FILE") or "").strip()
    if not raw and path:
        try:
            raw = Path(path).read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            return True, None
    elif not raw:
        return False, None
    try:
        t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return True, None
    return True, t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def gather(principal: Any, https: bool, now: datetime) -> Facts:
    from store import it_status, service_session

    why: dict = {}
    rls = audit = collectors = None
    try:
        with service_session(get_engine()) as ss:
            rls = it_status.rls_coverage(ss)
    except Exception as e:  # noqa: BLE001 - one probe failing must not hide the others
        why["rls"] = f"could not read the database catalog ({type(e).__name__})"
    try:
        with tenant_db(principal) as s:
            audit = it_status.audit_facts(s)
            collectors = it_status.collector_facts(s)
    except Exception as e:  # noqa: BLE001
        why["audit"] = why["collector"] = f"could not read your company's records ({type(e).__name__})"
    configured, at = read_backup_marker()
    return Facts(https=https, rls=rls, audit=audit, backup_at=at, backup_configured=configured,
                 collectors=collectors, why=why)


def _is_https(request: Request) -> bool:
    fwd = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return (fwd or request.url.scheme) == "https"


@router.get("/security/self-check", response_model=SelfCheckOut)
def self_check(request: Request, principal=Depends(require("plant:read")),
               now: datetime = Depends(get_now)) -> SelfCheckOut:
    checks = evaluate(gather(principal, _is_https(request), now), now)
    return SelfCheckOut(checked_at=now, overall=overall(checks), checks=checks)


__all__ = ["Facts", "evaluate", "overall", "read_backup_marker", "router"]
