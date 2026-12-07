"""Documents are passed by reference. Local filesystem for dev; S3-compatible storage in prod."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from jobqueue.errors import DocumentNotFound, RetryableJobError


class DocumentStore(Protocol):
    def get(self, document_ref: str, tenant_id: str) -> bytes: ...
    def put(self, document_ref: str, tenant_id: str, data: bytes) -> None: ...


class LocalDocumentStore:
    """Layout: <root>/<tenant_id>/<document_ref>. Refuses paths that escape the tenant folder."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def _path(self, document_ref: str, tenant_id: str) -> Path:
        base = (self.root / tenant_id).resolve()
        path = (base / document_ref).resolve()
        if base not in path.parents:
            raise DocumentNotFound("document_ref outside tenant storage")
        return path

    def put(self, document_ref: str, tenant_id: str, data: bytes) -> None:
        path = self._path(document_ref, tenant_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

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


_documents: "DocumentStore | None" = None


def configure_documents(store: "DocumentStore | None") -> None:
    """Set the process-wide document store (None resets to the default)."""
    global _documents
    _documents = store


def get_documents() -> DocumentStore:
    """Configured store; else S3DocumentStore when DOCUMENT_STORE=s3 (S3_BUCKET, S3_ENDPOINT_URL...);
    else LocalDocumentStore at DOCUMENT_ROOT (default ./.data/documents)."""
    global _documents
    if _documents is None:
        import os

        if os.environ.get("DOCUMENT_STORE", "local").strip().lower() == "s3":
            from jobqueue.storage_s3 import S3DocumentStore

            _documents = S3DocumentStore.from_env(os.environ)
        else:
            _documents = LocalDocumentStore(os.environ.get("DOCUMENT_ROOT", ".data/documents"))
    return _documents
