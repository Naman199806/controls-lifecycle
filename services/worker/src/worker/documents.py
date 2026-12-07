"""Documents are passed by reference. Local filesystem for dev; object storage plugs in later."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from worker.errors import DocumentNotFound, RetryableJobError


class DocumentStore(Protocol):
    def get(self, document_ref: str, tenant_id: str) -> bytes: ...


class LocalDocumentStore:
    """Layout: <root>/<tenant_id>/<document_ref>. Refuses paths that escape the tenant folder."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def get(self, document_ref: str, tenant_id: str) -> bytes:
        base = (self.root / tenant_id).resolve()
        path = (base / document_ref).resolve()
        if base not in path.parents:
            raise DocumentNotFound("document_ref outside tenant storage")
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise DocumentNotFound("document not found") from None
        except OSError as exc:
            raise RetryableJobError(f"storage read failed: {type(exc).__name__}") from exc
