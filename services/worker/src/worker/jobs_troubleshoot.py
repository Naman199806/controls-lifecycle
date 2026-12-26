"""extract_fault_codes: an OEM manual PDF -> fault-code proposals in the review queue (brief 73).

Rules first (``parser.documents.fault_codes`` reads alarm tables), the AI only for the lines the rules
left (``ai.features.troubleshoot.propose_fault_codes``). Every row becomes an ``extraction`` proposal
(source_kind ``manual_pdf``, target_table ``fault_code``) citing its page and exact quoted line(s).
Nothing reaches the fault-code library until a person confirms it. An AI outage or missing provider
never fails the job: rule rows are still queued and the result says why the AI did not run.

The manual is either one already stored for the tenant (``document_id``, e.g. uploaded for its parts
list) or a new upload (``document_ref`` + ``filename``).
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import PurePath
from typing import Any, Optional
from uuid import UUID

from jobqueue.errors import PermanentJobError

from worker import deps, jobs_passages, jobs_scans, logs
from worker.app import app
from worker.jobs import _store_engine, run_job
from worker.jobs_lifecycle import _ModelRecorder

KIND = "extract_fault_codes"
SOURCE_KIND = "manual_pdf"
TARGET_TABLE = "fault_code"
RULE_CONFIDENCE = 0.95


def _log_usage(llm: _ModelRecorder, tenant_id: str) -> Optional[float]:
    import store
    from ai.features.troubleshoot import EXTRACT_FEATURE

    cost = llm.cost_usd()
    try:
        with store.service_session(_store_engine()) as s:
            store.llm_call_log.record(
                s, tenant_id=tenant_id, feature=EXTRACT_FEATURE, model=llm.model or "unknown",
                input_tokens=llm.input_tokens, output_tokens=llm.output_tokens,
                latency_ms=llm.latency_ms, cost_usd=cost or 0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the job
        logs.log_event("llm_call_log_failed", logging.WARNING, error_class=type(exc).__name__)
    return cost


def _payload(row: Any, machine_id: str) -> dict[str, Any]:
    return {"machine_id": machine_id, "origin": row.origin, "code": row.code, "code_key": row.code_key,
            "meaning": row.meaning, "causes": list(row.causes), "remedy": row.remedy, "page": row.page,
            "line": row.line, "line_end": row.line_end}


def _run_ai(doc, extraction, known: set, hint: Optional[str], tenant_id: str, use_ai: bool = True) -> tuple[list, dict]:
    info: dict[str, Any] = {"ai_status": "not_needed", "ai_calls": 0, "ai_dropped": 0, "ai_skipped_lines": 0,
                            "model": None, "cost_usd": None}
    if not extraction.candidates:
        return [], info
    if not use_ai:  # the person who uploaded has no ai:use scope: rules only
        info["ai_status"] = "no_scope"
        return [], info
    from ai.core.config import ProviderConfigError
    from ai.core.switch import AiOffError
    from ai.features.troubleshoot import propose_fault_codes

    try:
        llm = _ModelRecorder(deps.llm())
    except AiOffError:
        info["ai_status"] = "ai_off"
        return [], info
    except ProviderConfigError:
        info["ai_status"] = "not_configured"
        return [], info
    try:
        out = propose_fault_codes(llm, doc.pages, extraction.candidates, known=known, hint=hint)
    except Exception as exc:  # noqa: BLE001 - provider outage degrades the AI step only
        logs.log_event("fault_codes_ai_failed", logging.WARNING, error_class=type(exc).__name__)
        info.update(ai_status="failed", ai_calls=llm.calls)
        if llm.calls:
            info["cost_usd"] = _log_usage(llm, tenant_id)
        return [], info
    info.update(ai_status="used", ai_calls=out.calls, ai_dropped=len(out.dropped),
                ai_skipped_lines=out.skipped_lines, ai_failed_chunks=out.failed_chunks, model=llm.model)
    if llm.calls:
        info["cost_usd"] = _log_usage(llm, tenant_id)
    return out.proposals, info


def extract(machine_id: str, user_id: str, tenant_id: str, *, document_id: Optional[str] = None,
            document_ref: Optional[str] = None, filename: Optional[str] = None, hint: Optional[str] = None, use_ai: bool = True, request_id: str = "") -> dict:
    import store
    import store.fault_codes as fault_codes
    from parser.documents import ManualPdfError, read_pdf
    from parser.documents.fault_codes import extract_fault_codes

    mid = UUID(machine_id)
    with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
        try:
            m = store.machines.get(s, mid)  # the machine may have been deleted since the request
        except store.StoreNotFound:
            raise PermanentJobError("machine not found", "STORE_NOT_FOUND") from None
        existing = None
        if document_id:
            try:
                existing = store.documents.get(s, UUID(document_id))
            except store.StoreNotFound:
                raise PermanentJobError("document not found", "STORE_NOT_FOUND") from None
    if existing is None and not document_ref:
        raise PermanentJobError("manual not found: no document given", "STORE_NOT_FOUND")
    data = deps.documents().get(existing.storage_ref if existing else document_ref, tenant_id)
    try:
        doc = read_pdf(data)
    except ManualPdfError as exc:
        raise PermanentJobError(str(exc), exc.code) from None
    table = extract_fault_codes(doc.pages)

    with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
        d = existing or store.documents.create(s, "manual", PurePath(filename or "manual.pdf").name,
                                               hashlib.sha256(data).hexdigest(), len(data), document_ref)
        already = fault_codes.existing_keys(s, mid, d.id)

    hint = hint or " ".join(x for x in (getattr(m, "oem", None), getattr(m, "model", None)) if x) or None
    ai_rows, info = _run_ai(doc, table, {r.key() for r in table.rows} | already, hint, tenant_id, use_ai)

    queued = {"rule": 0, "ai": 0}
    duplicates = 0
    with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
        for row in [*table.rows, *ai_rows]:
            if row.key() in already:
                duplicates += 1
                continue
            store.extractions.propose(
                s, source_kind=SOURCE_KIND, target_table=TARGET_TABLE, source_document_id=d.id,
                payload=_payload(row, machine_id),
                confidence=RULE_CONFIDENCE if row.origin == "rule" else row.confidence,
                model=None if row.origin == "rule" else info["model"],
                evidence=[store.EvidenceIn("text_span", {"document_id": str(d.id), "page": row.page,
                                                         "line": row.line, "line_end": row.line_end}, row.quote)])
            queued[row.origin] += 1
    scans = jobs_scans.register_and_start(_store_engine(), doc, machine_id, d.id, user_id, tenant_id, request_id)
    jobs_passages.store_words(_store_engine(), doc.pages, d.id, user_id, tenant_id)
    indexed = jobs_passages.index_manual(_store_engine(), doc.pages, d.id, user_id, tenant_id, use_ai)
    return {**indexed, **scans, "document_id": str(d.id), "machine_id": machine_id, "filename": getattr(d, "filename", filename),
            "pages_read": len(doc.pages), "page_count": doc.page_count, "truncated": doc.truncated,
            "active_content": list(doc.active_content), "tables": len(table.tables),
            "rule_rows": queued["rule"], "ai_rows": queued["ai"], "duplicates": duplicates,
            "candidates": len(table.candidates), "candidates_truncated": table.candidates_truncated, **info}


@app.task(bind=True, name=f"worker.{KIND}", acks_late=True)
def extract_fault_codes(self, machine_id: str, user_id: str, request_id: str, tenant_id: str,
                        job_id: Optional[str] = None, document_id: Optional[str] = None,
                        document_ref: Optional[str] = None, filename: Optional[str] = None,
                        hint: Optional[str] = None, use_ai: bool = True) -> dict:
    return run_job(self, KIND, job_id, request_id, tenant_id,
                   lambda: extract(machine_id, user_id, tenant_id, document_id=document_id,
                                   document_ref=document_ref, filename=filename, hint=hint,
                                   use_ai=use_ai, request_id=request_id))
