"""read_manual_scans: the scanned pages of an uploaded manual -> proposals in the review queue (brief 332).

OCR runs in this worker (``parser.documents.scan``: Tesseract, no outside service, no AI, so it works with AI off).
The same fixed table rules that read a text manual read the lines. Each row keeps its page, the line as it was read,
a small picture of that place and the engine's confidence, and waits for a person's yes like any other proposal.

A long scan is read a few pages per run: every page is saved with the cursor in ``machine_manual``, then the job
queues itself again, so one run stays far inside the task time limit, holds one page in memory at a time, and a
worker that stops picks up at the next page.
"""
from __future__ import annotations

import base64
import logging
import time
from typing import Any, Optional
from uuid import UUID

from jobqueue.errors import PermanentJobError

from worker import deps, logs
from worker.app import app
from worker.jobs import _store_engine, run_job

KIND = "read_manual_scans"
BATCH_SECONDS = 45          # no new page is started after this; one page takes at most about a minute
BATCH_PAGES = 40
SOURCE_KIND = "manual_pdf"


def start(tenant_id: str, user_id: str, machine_id: str, document_id: str, request_id: str) -> None:
    """Queue (or continue) the reading of a manual's scanned pages."""
    from jobqueue import submit

    submit(KIND, {"machine_id": machine_id, "document_id": document_id, "user_id": user_id},
           request_id=request_id, tenant_id=tenant_id)


def register_and_start(engine, doc, machine_id: str, document_id: UUID, user_id: str, tenant_id: str,
                       request_id: str) -> dict[str, Any]:
    """For an upload: record how many pages have text and how many are pictures, and start reading the latter."""
    import store
    import store.manual_scans as manual_scans
    from parser.documents.scan import ocr_available, scan_pages

    scans = scan_pages(doc)
    with store.tenant_session(engine, tenant_id, user_id) as s:
        row, needed = manual_scans.register(s, UUID(machine_id), document_id, page_count=doc.page_count,
                                            pages_read=len(doc.pages), text_pages=len(doc.pages) - len(scans),
                                            scan_pages=scans)
        state = row.scan_state
        if needed and deps.ocr() is None and not ocr_available():
            manual_scans.set_state(s, row.id, "unavailable")
            state, needed = "unavailable", False
    if needed:
        start(tenant_id, user_id, machine_id, str(document_id), request_id)
    return {"text_pages": row.text_pages, "scan_pages": len(row.scan_pages), "scan_state": state}


def _lines_of(scanned, first: int, last: Optional[int]) -> list:
    return list(scanned.lines[first - 1:max(first, last or first)])


def _evidence(store, scanned, document_id: str, row, lines: list) -> list:
    from parser.documents.scan import crop_png

    box = (min(ln.box[0] for ln in lines), min(ln.box[1] for ln in lines),
           max(ln.box[2] for ln in lines), max(ln.box[3] for ln in lines))
    where = {"document_id": document_id, "page": row.page, "line": row.line}
    return [store.EvidenceIn("text_span", where, row.quote),
            store.EvidenceIn("image_region", {**where, "box": list(box), "png": base64.b64encode(
                crop_png(scanned.image, box)).decode()}, None)]


def _tables(extract, scanned, carry: Optional[str]):
    """Run the table rules on one scanned page, with the header of a table that runs on from the page before."""
    from parser.documents import PdfPage

    n = scanned.page.number
    before = [PdfPage(n - 1, (carry,))] if carry else []
    out = extract([*before, scanned.page])
    mine = [r for r in out.rows if r.page == n]
    headers = [t.line for t in out.tables if t.page == n]
    if headers:
        carry = scanned.lines[headers[-1] - 1].text[:1000]
    elif not mine:
        carry = None
    return mine, carry


def _save_page(store, s, row, scanned, user_id: str) -> Optional[dict[str, Any]]:
    """Propose what one page holds, in the same transaction as the cursor. None: another run has this page."""
    import store.fault_codes as fault_codes
    import store.manual_parts as manual_parts
    import store.manual_scans as manual_scans
    from parser.documents import extract_parts
    from parser.documents.fault_codes import extract_fault_codes
    from parser.documents.scan import why_no_rows

    from worker.jobs_manuals import RULE_CONFIDENCE, _payload
    from worker.jobs_troubleshoot import _payload as fault_payload

    machine_id, doc_id = str(row.machine_id), str(row.document_id)
    parts, codes, carry_parts, carry_faults, unread = [], [], None, None, None
    if scanned is not None:
        follows = row.scan_done and row.scan_pages[row.scan_done - 1] == scanned.page.number - 1
        parts, carry_parts = _tables(extract_parts, scanned, row.carry_parts if follows else None)
        codes, carry_faults = _tables(extract_fault_codes, scanned, row.carry_faults if follows else None)
        if not (parts or codes):      # asked before rows already on file are dropped: those are not unread
            unread = why_no_rows(scanned, header_seen=bool(carry_parts or carry_faults))
        have = manual_parts.existing_keys(s, row.machine_id, row.document_id)
        parts = [p for p in parts if (p.catalog_number, p.series, p.page) not in have]
        known = fault_codes.existing_keys(s, row.machine_id, row.document_id)
        codes = [c for c in codes if c.key() not in known]
    if not manual_scans.advance(s, row.id, expected_done=row.scan_done, failed=scanned is None, parts=len(parts),
                                codes=len(codes), carry_parts=carry_parts, carry_faults=carry_faults,
                                unread=unread):
        return None
    for target, found, payload in (("machine_spare_part", parts, _payload), ("fault_code", codes, fault_payload)):
        for item in found:
            lines = _lines_of(scanned, item.line, getattr(item, "line_end", None))
            sure = min(ln.confidence for ln in lines)
            store.extractions.propose(
                s, source_kind=SOURCE_KIND, target_table=target, source_document_id=row.document_id,
                payload={**payload(item, machine_id), "from_scan": True, "ocr_confidence": round(sure, 3)},
                confidence=round(min(RULE_CONFIDENCE, sure), 3), model=None,
                evidence=_evidence(store, scanned, doc_id, item, lines))
    return {"parts": len(parts), "codes": len(codes)}


def read_scans(machine_id: str, document_id: str, user_id: str, tenant_id: str, request_id: str = "") -> dict:
    import store
    import store.manual_scans as manual_scans
    from parser.documents.scan import OcrError, OcrUnavailable, read_scanned_page

    engine = _store_engine()
    mid, did = UUID(machine_id), UUID(document_id)

    def session():
        return store.tenant_session(engine, tenant_id, user_id)

    with session() as s:
        row = manual_scans.get(s, mid, did)
        if row is None or row.scan_state != "reading":      # deleted, or finished by another run
            return {"document_id": document_id, "pages_done": 0}
        try:
            ref = store.documents.get(s, did).storage_ref
        except store.StoreNotFound:
            raise PermanentJobError("document not found", "STORE_NOT_FOUND") from None
    data = deps.documents().get(ref, tenant_id)
    started, done = time.monotonic(), 0
    while row.scan_done < len(row.scan_pages) and done < BATCH_PAGES and time.monotonic() - started < BATCH_SECONDS:
        number = row.scan_pages[row.scan_done]
        try:
            scanned = read_scanned_page(data, number, engine=deps.ocr())
        except OcrUnavailable:
            with session() as s:
                manual_scans.set_state(s, row.id, "unavailable")
            return {"document_id": document_id, "pages_done": done, "scan_state": "unavailable"}
        except (OcrError, IndexError) as exc:               # this page only; it is counted as not read
            logs.log_event("manual_scan_page_failed", logging.WARNING, error_class=type(exc).__name__, page=number)
            scanned = None
        with session() as s:
            if _save_page(store, s, row, scanned, user_id) is None:
                return {"document_id": document_id, "pages_done": done}
        del scanned                                          # one page in memory at a time
        done += 1
        with session() as s:
            row = manual_scans.get(s, mid, did)
    if row.scan_state == "reading":
        start(tenant_id, user_id, machine_id, document_id, request_id)
    return {"document_id": document_id, "pages_done": done, "scan_state": row.scan_state}


@app.task(bind=True, name=f"worker.{KIND}", acks_late=True)
def read_manual_scans(self, machine_id: str, document_id: str, user_id: str, request_id: str, tenant_id: str,
                      job_id: Optional[str] = None) -> dict:
    return run_job(self, KIND, job_id, request_id, tenant_id,
                   lambda: read_scans(machine_id, document_id, user_id, tenant_id, request_id))
