"""Compliance pack (brief 101): audit trail, retention settings, quality evidence, tenant export.

GET  /audit                       search the audit trail (person, line, machine, action, source, date, text)
GET  /audit/export.csv            the same filters as CSV (formula-safe), capped at 100 000 rows
GET  /lines/{line_id}/audit       one line's trail (line-first)
GET  /settings/compliance         retention settings      PUT ... (never under 365 days)
GET  /lines/{line_id}/evidence    8D/3D reports, SOP approvals, PFMEA versions, training sign-offs -> clauses
GET  /lines/{line_id}/evidence.zip   the same for an auditor: index.csv, clauses.csv, evidence.json, audit.csv
POST /tenant/export               full tenant export (POST so the audit trail records who exported): one JSON file per table + stored files (secrets dropped)

The audit trail is append-only (database trigger); these routes only read it. Clause mapping is a fixed
table (store.audit.EVIDENCE_CLAUSES); no AI anywhere here.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["compliance"])
log = logging.getLogger("api.compliance")

EXPORT_MAX_FILE_BYTES = 200 * 1024 * 1024          # stored files in one tenant export
LINE_AUDIT_DAYS = 365

Source = Literal["api", "db", "app"]


# ---- schemas -------------------------------------------------------------------------------------------

class AuditEntryOut(BaseModel):
    id: int
    at: datetime
    user_id: Optional[UUID]
    action: str
    source: Source
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    target_table: Optional[str]
    target_id: Optional[str]
    method: Optional[str]
    route: Optional[str]
    status_code: Optional[int]
    request_id: Optional[str]
    detail: dict[str, Any]


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    next_cursor: Optional[str] = None


class ComplianceSettingsOut(BaseModel):
    audit_retention_days: int
    loto_retention_days: int
    min_retention_days: int = 365
    updated_by: Optional[UUID] = None
    updated_at: Optional[datetime] = None


class ComplianceSettingsIn(BaseModel):
    audit_retention_days: Optional[int] = Field(default=None, ge=365, le=36500)
    loto_retention_days: Optional[int] = Field(default=None, ge=365, le=36500)


class ClauseOut(BaseModel):
    standard: str
    clause: str
    title: str


class EvidenceItemOut(BaseModel):
    kind: Literal["problem_report", "sop", "pfmea", "training"]
    id: str
    title: str
    status: str
    version: Optional[int]
    approved: bool
    approved_at: Optional[datetime]
    machine_id: Optional[UUID]
    clauses: list[ClauseOut]


class ClauseCoverage(BaseModel):
    standard: str
    clause: str
    title: str
    records: int = Field(description="Approved records that are evidence for this clause")


class EvidenceSourceState(BaseModel):
    kind: str
    state: Literal["ok", "not_installed", "unavailable"]


class LineEvidenceOut(BaseModel):
    line_id: UUID
    items: list[EvidenceItemOut]
    coverage: list[ClauseCoverage]
    sources: list[EvidenceSourceState]


# ---- helpers -------------------------------------------------------------------------------------------

def _entry_out(e) -> AuditEntryOut:
    return AuditEntryOut(**e.__dict__)


def _day_start(d: Optional[date]) -> Optional[datetime]:
    return None if d is None else datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _filter(user_id, line_id, machine_id, action, source, since, until, q):
    from store import audit

    # `until` is a calendar day and inclusive: everything before the next midnight (UTC)
    end = _day_start(until + timedelta(days=1)) if until is not None else None
    return audit.AuditFilter(user_id=user_id, line_id=line_id, machine_id=machine_id, action=action or None,
                             source=source, since=_day_start(since), until=end, q=q or None)


class _Filters:
    def __init__(self, user_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
                 action: Optional[str] = Query(default=None, max_length=120),
                 source: Optional[Source] = None, since: Optional[date] = None, until: Optional[date] = None,
                 q: Optional[str] = Query(default=None, max_length=200)):
        self.kw = dict(user_id=user_id, machine_id=machine_id, action=action, source=source, since=since,
                       until=until, q=q)


def _coverage(items: list[EvidenceItemOut]) -> list[ClauseCoverage]:
    from store import audit

    seen: dict[tuple[str, str], ClauseCoverage] = {}
    for kind in ("problem_report", "sop", "pfmea", "training"):
        for c in audit.EVIDENCE_CLAUSES[kind]:
            seen.setdefault((c.standard, c.clause), ClauseCoverage(standard=c.standard, clause=c.clause,
                                                                   title=c.title, records=0))
    for it in items:
        if it.approved:
            for c in it.clauses:
                seen[(c.standard, c.clause)].records += 1
    return sorted(seen.values(), key=lambda c: (c.standard, [int(x) for x in c.clause.split(".")]))


def _evidence_out(ev) -> LineEvidenceOut:
    items = [EvidenceItemOut(kind=i.kind, id=i.id, title=i.title, status=i.status, version=i.version,
                             approved=i.approved, approved_at=i.approved_at, machine_id=i.machine_id,
                             clauses=[ClauseOut(**c.__dict__) for c in i.clauses]) for i in ev.items]
    return LineEvidenceOut(line_id=ev.line_id, items=items, coverage=_coverage(items),
                           sources=[EvidenceSourceState(kind=k, state=v) for k, v in ev.sources.items()])


def _csv(rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    for r in rows:
        w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@") else c for c in r])
    return buf.getvalue()


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# ---- audit trail ---------------------------------------------------------------------------------------

@router.get("/audit", response_model=AuditPage)
def search_audit(f: _Filters = Depends(), line_id: Optional[UUID] = None, cursor: Optional[str] = None,
                 limit: int = Query(default=50, ge=1, le=500),
                 principal=Depends(require("plant:read"))) -> AuditPage:
    from store import audit

    with tenant_db(principal) as s:
        page = audit.search(s, _filter(line_id=line_id, **f.kw), cursor=cursor, limit=limit)
    return AuditPage(items=[_entry_out(e) for e in page.items], next_cursor=page.next_cursor)


@router.get("/lines/{line_id}/audit", response_model=AuditPage)
def line_audit(line_id: UUID, f: _Filters = Depends(), cursor: Optional[str] = None,
               limit: int = Query(default=50, ge=1, le=500),
               principal=Depends(require("plant:read"))) -> AuditPage:
    from store import audit, lines

    with tenant_db(principal) as s:
        lines.get(s, line_id)
        page = audit.search(s, _filter(line_id=line_id, **f.kw), cursor=cursor, limit=limit)
    return AuditPage(items=[_entry_out(e) for e in page.items], next_cursor=page.next_cursor)


@router.get("/audit/export.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "Audit trail as CSV"}})
def export_audit_csv(f: _Filters = Depends(), line_id: Optional[UUID] = None,
                     principal=Depends(require("plant:read"))) -> Response:
    from store import audit

    with tenant_db(principal) as s:
        entries = list(audit.iter_entries(s, _filter(line_id=line_id, **f.kw), max_rows=audit.EXPORT_MAX_ROWS + 1))
    truncated = len(entries) > audit.EXPORT_MAX_ROWS
    body = audit.to_csv(entries[:audit.EXPORT_MAX_ROWS])
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="audit-{_stamp()}.csv"',
        "X-Truncated": "true" if truncated else "false", "Cache-Control": "no-store"})


# ---- retention settings --------------------------------------------------------------------------------

def _settings_out(st) -> ComplianceSettingsOut:
    return ComplianceSettingsOut(audit_retention_days=st.audit_retention_days,
                                 loto_retention_days=st.loto_retention_days, updated_by=st.updated_by,
                                 updated_at=st.updated_at)


@router.get("/settings/compliance", response_model=ComplianceSettingsOut)
def get_compliance_settings(principal=Depends(require("plant:read"))) -> ComplianceSettingsOut:
    from store import audit

    with tenant_db(principal) as s:
        return _settings_out(audit.get_settings(s))


@router.put("/settings/compliance", response_model=ComplianceSettingsOut)
def put_compliance_settings(body: ComplianceSettingsIn,
                            principal=Depends(require("plant:write"))) -> ComplianceSettingsOut:
    from store import audit

    with tenant_db(principal) as s:
        return _settings_out(audit.put_settings(s, audit_retention_days=body.audit_retention_days,
                                                loto_retention_days=body.loto_retention_days))


# ---- quality evidence ----------------------------------------------------------------------------------

@router.get("/lines/{line_id}/evidence", response_model=LineEvidenceOut)
def line_evidence(line_id: UUID, principal=Depends(require("plant:read"))) -> LineEvidenceOut:
    from store import audit

    with tenant_db(principal) as s:
        return _evidence_out(audit.line_evidence(s, line_id))


_README = """Quality evidence pack
=====================
Line: {line} ({line_id})
Exported: {at} (UTC)

index.csv     one row per record and clause it is evidence for (approved records only count as evidence)
clauses.csv   every mapped clause with the number of approved records behind it
evidence.json the same data as JSON, plus which record sources were available
audit.csv     this line's audit trail for the last {days} days (append-only log)

Clause titles: IATF 16949:2016 and ISO 9001:2015. The mapping is a fixed table (no AI); auditors decide
conformity. Records stay in the system of record; this pack is a read-only copy.
"""


@router.get("/lines/{line_id}/evidence.zip", response_class=Response,
            responses={200: {"content": {"application/zip": {}}, "description": "Evidence pack for an audit"}})
def line_evidence_zip(line_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from store import audit, lines

    with tenant_db(principal) as s:
        line = lines.get(s, line_id)
        ev = _evidence_out(audit.line_evidence(s, line_id))
        since = datetime.now(timezone.utc) - timedelta(days=LINE_AUDIT_DAYS)
        trail = audit.to_csv(audit.iter_entries(s, audit.AuditFilter(line_id=line_id, since=since)))
    index = [["kind", "id", "title", "status", "version", "approved", "approved_at", "standard", "clause",
              "clause_title"]]
    for it in ev.items:
        for c in it.clauses:
            index.append([it.kind, it.id, it.title, it.status, it.version, it.approved,
                          it.approved_at.isoformat() if it.approved_at else "", c.standard, c.clause, c.title])
    clauses = [["standard", "clause", "title", "approved_records"]] + [
        [c.standard, c.clause, c.title, c.records] for c in ev.coverage]
    at = datetime.now(timezone.utc)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", _README.format(line=line.name, line_id=line_id, at=at.isoformat(),
                                                days=LINE_AUDIT_DAYS))
        z.writestr("index.csv", _csv(index))
        z.writestr("clauses.csv", _csv(clauses))
        z.writestr("evidence.json", ev.model_dump_json(indent=2))
        z.writestr("audit.csv", trail)
    return Response(buf.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="evidence-{line_id}-{_stamp()}.zip"',
        "Cache-Control": "no-store"})


# ---- tenant export -------------------------------------------------------------------------------------

def _tenant_zip(principal) -> bytes:
    from store import audit

    with tenant_db(principal) as s:
        exp = audit.export_tenant(s)
    files: list[dict[str, Any]] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for table, data in sorted(exp.tables.items()):
            z.writestr(f"tables/{table}.json", json.dumps(data, indent=1, ensure_ascii=False))
        total = 0
        try:
            from jobqueue import get_documents
            docs = get_documents()
        except Exception:  # noqa: BLE001 - no object storage configured: tables only
            docs = None
        for d in exp.tables.get("document", []):
            entry = {"document_id": d.get("id"), "filename": d.get("filename"), "included": False}
            ref, size = d.get("storage_path"), int(d.get("size_bytes") or 0)
            if docs is not None and ref and total + size <= EXPORT_MAX_FILE_BYTES:
                try:
                    data = docs.get(ref, principal.tenant_id)
                    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(d.get("filename")))
                    z.writestr(f"files/{d.get('id')}_{safe[:120]}", data)
                    total += len(data)
                    entry["included"] = True
                except Exception:  # noqa: BLE001 - missing in storage: listed as not included
                    pass
            files.append(entry)
        z.writestr("manifest.json", json.dumps({
            "exported_at": exp.exported_at.isoformat(), "tenant_id": principal.tenant_id,
            "format": "one JSON array per table (tables/<name>.json), stored files under files/",
            "tables": {t: len(v) for t, v in sorted(exp.tables.items())}, "truncated": exp.truncated,
            "dropped_columns": exp.dropped_columns, "files": files,
            "files_cap_bytes": EXPORT_MAX_FILE_BYTES,
        }, indent=1))
    return buf.getvalue()


@router.post("/tenant/export", response_class=Response,
            responses={200: {"content": {"application/zip": {}}, "description": "Full tenant export"}})
async def tenant_export(principal=Depends(require("plant:write"))) -> Response:
    data = await run_in_threadpool(_tenant_zip, principal)
    log.info("tenant export", extra={"bytes": len(data)})
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="tenant-export-{_stamp()}.zip"', "Cache-Control": "no-store"})
