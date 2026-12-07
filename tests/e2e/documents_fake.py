"""In-memory stand-in for ``store.documents`` (dedupe by tenant + sha256), for e2e flows that use
the v3 fake store. The real repository is covered by packages/store/tests/test_documents.py."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import store
import store.documents  # noqa: F401  (submodule; makes the attribute patchable)


class FakeDocuments:
    def __init__(self):
        self.rows: dict[tuple[str, str], SimpleNamespace] = {}

    def create(self, s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by=None):
        key = (str(s.tenant_id), sha256)
        if key not in self.rows:
            self.rows[key] = SimpleNamespace(id=uuid4(), kind=kind, filename=filename, sha256=sha256,
                                             size_bytes=size_bytes, storage_ref=storage_ref,
                                             uploaded_by=uploaded_by, status="uploaded")
        return self.rows[key]


def install_fake_documents(monkeypatch) -> FakeDocuments:
    fake = FakeDocuments()
    monkeypatch.setattr(store, "documents", fake)
    return fake
