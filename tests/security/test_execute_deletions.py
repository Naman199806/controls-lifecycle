"""Briefs 276 and 303: scripts/execute_deletions.py lists by default and deletes only with --execute."""
import importlib.util
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import jobqueue
import pytest
import store
from store import tenant_delete
from worker import jobs_tenant_delete

SPEC = importlib.util.spec_from_file_location("execute_deletions", Path(__file__).resolve().parents[2] / "scripts"
                                                                   / "execute_deletions.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


@pytest.fixture
def due(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setattr(store, "make_engine", lambda u: object())
    monkeypatch.setattr(store, "service_session", lambda e: nullcontext(None))
    reqs = [NS(id=uuid4(), tenant_id=uuid4()) for _ in range(2)]
    monkeypatch.setattr(tenant_delete, "due", lambda s: reqs)
    monkeypatch.setattr(jobqueue, "get_documents", lambda: object())
    ran = []

    def run_due(engine, docs):
        ran.append(True)
        return {"due": 2, "failed": 1, "deleted": [{"tenant_id": str(reqs[1].tenant_id), "rows": 3, "files": 1,
                                                    "certificate_id": "c"}]}

    monkeypatch.setattr(jobs_tenant_delete, "run_due", run_due)
    return reqs, ran


def test_default_is_read_only(due, capsys):
    _, ran = due
    assert mod.main([]) == 0 and ran == [] and capsys.readouterr().out.count("DUE") == 2


def test_execute_reports_what_was_deleted_and_what_failed(due, capsys):
    assert mod.main(["--execute"]) == 1
    out = capsys.readouterr()
    assert "DELETED" in out.out and "FAILED" in out.err


def test_nothing_due(due, monkeypatch, capsys):
    monkeypatch.setattr(tenant_delete, "due", lambda s: [])
    assert mod.main([]) == 0 and "no deletion is due" in capsys.readouterr().out


def test_needs_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert mod.main([]) == 2
