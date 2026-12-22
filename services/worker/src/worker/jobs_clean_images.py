"""One-off, re-runnable: remove hidden data (GPS, EXIF, thumbnails) from pictures stored before brief 323.

Run by ``scripts/clean_stored_images.py``. Only pictures that still hold hidden data are rewritten, so a second run
changes nothing and reports 0. A file is rewritten under the same ref; the rows that carry its size and hash follow.
Pictures that cannot be cleaned (HEIC, TIFF, broken) are left in place and counted. Logs carry ids and counts only.
"""
from __future__ import annotations

import base64
import hashlib
import logging
from dataclasses import dataclass, field
from itertools import chain

from parser.core import ImageRefused, clean_image, has_hidden_data, image_type

log = logging.getLogger("worker.clean_images")


@dataclass
class CleanReport:
    pictures: int = 0                  # stored files and screenshots that are pictures
    changed: int = 0                   # held hidden data: rewritten (or would be, on a dry run)
    refused: list[tuple[str, str]] = field(default_factory=list)   # (company, ref): cannot be cleaned
    failed: list[tuple[str, str]] = field(default_factory=list)    # (company, ref): read or write failed


def clean_stored_images(engine, docs, *, execute: bool = False) -> CleanReport:
    from store import image_cleanup, service_session

    with service_session(engine) as s:
        tenants = image_cleanup.tenant_ids(s)
    report = CleanReport()
    for tenant in tenants:
        _files(engine, docs, tenant, execute, report)
        _screenshots(engine, tenant, execute, report)
    log.info("images_cleaned", extra={"event": "images_cleaned", "pictures": report.pictures,
                                      "changed": report.changed, "refused": len(report.refused),
                                      "failed": len(report.failed), "dry_run": not execute})
    return report


def _files(engine, docs, tenant, execute: bool, report: CleanReport) -> None:
    from store import image_cleanup, service_session, tenant_export

    for ref in tenant_export.list_files(docs, str(tenant)):
        if ref.startswith("exports/"):
            continue
        try:
            chunks = tenant_export.read_file(docs, str(tenant), ref)
            first = next(chunks, b"")
            if image_type(first) is None:
                chunks.close()
                continue
            data = b"".join(chain([first], chunks))
            report.pictures += 1
            if has_hidden_data(data):
                data = clean_image(data)
                report.changed += 1
                if execute:
                    docs.put(ref, str(tenant), data)
            if execute:  # also for a clean file: a run that stopped between the two writes is finished here
                with service_session(engine) as s:
                    image_cleanup.record_cleaned(s, tenant, ref, hashlib.sha256(data).hexdigest(), len(data))
        except ImageRefused:
            report.refused.append((str(tenant), ref))
        except Exception as exc:  # one bad file must not stop the rest
            log.error("image_clean_failed", extra={"event": "image_clean_failed", "tenant_id": str(tenant),
                                                   "code": getattr(exc, "code", type(exc).__name__)})
            report.failed.append((str(tenant), ref))


def _screenshots(engine, tenant, execute: bool, report: CleanReport) -> None:
    from store import image_cleanup, service_session

    after = None
    while True:
        with service_session(engine) as s:
            page = image_cleanup.screenshots(s, tenant, after)
        if not page:
            return
        for papercut_id, url in page:
            after = papercut_id
            head, _, body = url.partition(";base64,")
            try:
                data = base64.b64decode(body, validate=True)
                if image_type(data) is None:
                    continue
                report.pictures += 1
                if not has_hidden_data(data):
                    continue
                clean = base64.b64encode(clean_image(data)).decode()
            except (ImageRefused, ValueError):
                report.refused.append((str(tenant), f"papercut {papercut_id}"))
                continue
            report.changed += 1
            if execute:
                with service_session(engine) as s:
                    image_cleanup.set_screenshot(s, tenant, papercut_id, f"{head};base64,{clean}")
