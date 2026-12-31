"""Job entry points. Each is a thin adapter over a package's public API."""
from __future__ import annotations

import dataclasses
import functools
import logging
import time
from pathlib import PurePath
from typing import Any, Callable, Optional

from celery.exceptions import Retry, SoftTimeLimitExceeded

from worker import deps, logs
from worker.app import MAX_RETRIES, app, backoff_seconds
from ai.core import switch as ai_switch
from jobqueue.errors import JobError, PermanentJobError, RetryableJobError
from jobqueue.status import JobError as StatusError
from jobqueue.status import get_store, transition
from parser.core import clean_image

_TRANSIENT = (OSError, TimeoutError, ConnectionError, SoftTimeLimitExceeded)


def _to_dict(obj: Any) -> dict:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    raise TypeError(type(obj).__name__)


def _classify(exc: Exception) -> JobError:
    """Map any exception to a coded Retryable/Permanent error. Messages stay generic: no file contents."""
    if isinstance(exc, JobError):
        return exc
    from ai.core.config import ProviderConfigError
    from ai.core.switch import AiOffError
    from ai.features.nameplate import NameplateExtractionError, NameplateInputError
    from parser import AMLParseError, GXParseError, L5XParseError
    if isinstance(exc, L5XParseError):
        return PermanentJobError(str(exc), "PARSER_L5X_INVALID")
    if isinstance(exc, AMLParseError):
        return PermanentJobError(str(exc), "PARSER_AML_INVALID")
    if isinstance(exc, GXParseError):
        return PermanentJobError(str(exc), "PARSER_GX_INVALID")
    if isinstance(exc, NameplateInputError):
        return PermanentJobError(str(exc), "AI_NAMEPLATE_INPUT_INVALID")
    if isinstance(exc, NameplateExtractionError):
        return PermanentJobError(str(exc), "AI_NAMEPLATE_EXTRACTION_FAILED")
    if isinstance(exc, AiOffError):
        return PermanentJobError(exc.message, exc.code)
    if isinstance(exc, ProviderConfigError):
        return PermanentJobError("AI provider not configured", "AI_PROVIDER_NOT_CONFIGURED")
    if isinstance(exc, _TRANSIENT):
        return RetryableJobError(f"transient failure: {type(exc).__name__}")
    return PermanentJobError(f"unexpected error: {type(exc).__name__}", "JOB_INTERNAL_ERROR")


def run_job(task, kind: str, job_id: Optional[str], request_id: str, tenant_id: str,
            fn: Callable[[], dict]) -> dict:
    token = logs.bind(request_id=request_id, tenant_id=tenant_id, job_id=job_id, job_kind=kind)
    started = time.monotonic()
    attempt = task.request.retries
    try:
        if job_id and get_store().get(job_id):
            transition(job_id, "running")
        logs.log_event("job_started", attempt=attempt)
        try:
            with ai_switch.company(tenant_id):  # brief 321: model calls in this job check its company's switch
                result = fn()
        except Retry:
            raise
        except Exception as raw:
            err = _classify(raw)
            ms = round((time.monotonic() - started) * 1000, 1)
            if isinstance(err, RetryableJobError) and attempt < MAX_RETRIES:
                delay = backoff_seconds(attempt)
                logs.log_event("job_retry", logging.WARNING, code=err.code, attempt=attempt,
                               retry_in_s=round(delay, 2), duration_ms=ms)
                if job_id and get_store().get(job_id):
                    transition(job_id, "queued")
                raise task.retry(exc=err, countdown=delay, max_retries=MAX_RETRIES)
            code = "JOB_RETRIES_EXHAUSTED" if isinstance(err, RetryableJobError) else err.code
            logs.log_event("job_dead_letter", logging.ERROR, code=code, attempt=attempt, duration_ms=ms,
                           error_class=type(raw).__name__)
            if job_id and get_store().get(job_id):
                transition(job_id, "failed", error=StatusError(code=code, message=err.message or code))
            return {"ok": False, "code": code}
        ms = round((time.monotonic() - started) * 1000, 1)
        if job_id and get_store().get(job_id):
            transition(job_id, "succeeded", result=result)
        logs.log_event("job_succeeded", duration_ms=ms)
        return {"ok": True}
    finally:
        logs.unbind(token)


def _parse(document_ref: str, filename: str, tenant_id: str):
    """Parse a stored document by extension; unsupported types fail permanently.

    Robot exports (brief 74): .ls/.dg (FANUC), .mod/.modx/.sys/.xml (ABB), and a .csv whose header
    is an alarm log. Robot results carry `document_kind` and `metadata()` for the machine page.
    """
    from parser import parse_aml, parse_gxworks_csv, parse_l5x
    from parser.robots import ROBOT_EXTENSIONS, RobotParseError, looks_like_robot_alarm_csv, parse_robot_file

    data = deps.documents().get(document_ref, tenant_id)
    ext = PurePath(filename).suffix.lower()
    if ext in ROBOT_EXTENSIONS or ext == ".xml" or (ext == ".csv" and looks_like_robot_alarm_csv(data)):
        try:
            return parse_robot_file(filename, data)
        except RobotParseError as exc:
            raise PermanentJobError(str(exc), "PARSER_ROBOT_INVALID") from exc
    parsers = {".l5x": parse_l5x, ".aml": parse_aml, ".csv": parse_gxworks_csv}
    if ext not in parsers:
        raise PermanentJobError(f"unsupported file type {ext or '(none)'}", "WORKER_UNSUPPORTED_FILE_TYPE")
    return parsers[ext](data)


@functools.lru_cache(maxsize=1)
def _store_engine():
    """One SQLAlchemy engine per worker process for persistent ingests."""
    import os

    import store

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise PermanentJobError("DATABASE_URL not set", "WORKER_NO_DATABASE")
    return store.make_engine(url)


@app.task(bind=True, name="worker.ingest_file", acks_late=True)
def ingest_file(self, document_ref: str, filename: str, request_id: str, tenant_id: str,
                job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        return _to_dict(_parse(document_ref, filename, tenant_id))
    return run_job(self, "ingest_file", job_id, request_id, tenant_id, work)


@app.task(bind=True, name="worker.ingest_into_machine", acks_late=True)
def ingest_into_machine(self, document_ref: str, filename: str, machine_id: str, user_id: str,
                        request_id: str, tenant_id: str, job_id: Optional[str] = None) -> dict:
    """Parse a project file and upsert its devices into a machine (tenant session, RLS)."""
    def work() -> dict:
        import hashlib

        import store
        from store import documents as store_documents

        result = _parse(document_ref, filename, tenant_id)
        data = deps.documents().get(document_ref, tenant_id)  # second read: _parse keeps its signature
        kind = getattr(result, "document_kind", None) or {".l5x": "l5x", ".aml": "aml", ".csv": "gxworks_csv"}.get(
            PurePath(filename).suffix.lower(), "other")
        with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
            doc = store_documents.create(s, kind, PurePath(filename).name, hashlib.sha256(data).hexdigest(),
                                         len(data), f"{tenant_id}/{document_ref}", user_id)
            # source=None: the store derives device.source from the document kind.
            rows = store.devices.upsert_from_ingest(s, machine_id, doc.id, result.devices)
            if hasattr(result, "metadata"):  # robot program / summary / alarm log: attach to the machine
                store_documents.attach_to_machine(s, doc.id, machine_id, result.metadata())
        return {"document_ref": document_ref, "document_id": str(doc.id), "document_kind": kind,
                "devices_upserted": len(rows), "warnings": list(result.warnings)}
    return run_job(self, "ingest_into_machine", job_id, request_id, tenant_id, work)


@app.task(bind=True, name="worker.import_work_orders", acks_late=True)
def import_work_orders(self, document_ref: str, filename: str, user_id: str, request_id: str, tenant_id: str,
                       format: Optional[str] = None, column_map: Optional[dict] = None,  # noqa: A002
                       day_first: Optional[bool] = None, job_id: Optional[str] = None,
                       decimal: Optional[str] = None) -> dict:
    """Large CMMS export: parse, match and store work orders (tenant session, RLS). Read-only toward the CMMS."""
    def work() -> dict:
        import store
        from parser.workorders import WorkOrderParseError

        data = deps.documents().get(document_ref, tenant_id)
        try:
            with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
                imp = store.work_orders.import_csv(s, data, PurePath(filename).name, format=format,
                                                   column_map=column_map, day_first=day_first, decimal=decimal)
        except WorkOrderParseError as exc:
            raise PermanentJobError(str(exc), exc.code) from exc
        return _to_dict(imp)
    return run_job(self, "import_work_orders", job_id, request_id, tenant_id, work)


@app.task(bind=True, name="worker.import_assets", acks_late=True)
def import_assets(self, document_ref: str, filename: str, user_id: str, request_id: str, tenant_id: str,
                  plant_id: Optional[str] = None, format: Optional[str] = None,  # noqa: A002
                  column_map: Optional[dict] = None, job_id: Optional[str] = None,
                  device_rows: Optional[dict] = None, **_ignored: Any) -> dict:
    """Large equipment-master export: parse and store machines (tenant session, RLS). Read-only toward the CMMS."""
    def work() -> dict:
        from uuid import UUID

        import store.assets
        from parser.assets import AssetParseError, import_assets as parse

        data = deps.documents().get(document_ref, tenant_id)
        try:
            result = parse(data, format=format, column_map=column_map)
        except AssetParseError as exc:
            raise PermanentJobError(str(exc), exc.code) from exc
        import store
        with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
            imp = store.assets.save_import(s, PurePath(filename).name, result,
                                           plant_id=UUID(plant_id) if plant_id else None,
                                           **({"devices": device_rows} if device_rows else {}))
        return {"import_id": str(getattr(imp, "id", imp))}
    return run_job(self, "import_assets", job_id, request_id, tenant_id, work)


@app.task(bind=True, name="worker.extract_nameplate", acks_late=True)
def extract_nameplate(self, document_ref: str, media_type: str, hint: Optional[str], request_id: str,
                      tenant_id: str, job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        from ai.features.nameplate import extract_nameplate as extract
        image = clean_image(deps.documents().get(document_ref, tenant_id))  # a job queued before brief 323
        return _to_dict(extract(deps.llm(), image, media_type, hint))
    return run_job(self, "extract_nameplate", job_id, request_id, tenant_id, work)


@app.task(bind=True, name="worker.refresh_lifecycle", acks_late=True)
def refresh_lifecycle(self, catalog_number: str, manufacturer: str, candidate_urls: list[str],
                      request_id: str, tenant_id: str, job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        from ai.features.lifecycle_research import research_lifecycle
        return _to_dict(research_lifecycle(deps.llm(), deps.fetcher(), catalog_number, manufacturer,
                                           candidate_urls))
    return run_job(self, "refresh_lifecycle", job_id, request_id, tenant_id, work)
