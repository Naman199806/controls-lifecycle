"""Brief 276: scripts/execute_deletions.py lists by default and deletes only with --execute."""
import importlib.util
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
import store
from store import tenant_admin

SPEC = importlib.util.spec_from_file_location("execute_deletions", Path(__file__).resolve().parents[2] / "scripts"
                                                                   / "execute_deletions.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)
T = datetime(2027, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def due(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setattr(store, "make_engine", lambda u: object())
    monkeypatch.setattr(store, "service_session", lambda e: nullcontext(None))
    reqs = [NS(id=uuid4(), tenant_id=uuid4(), requested_at=T, hold_until=T) for _ in range(2)]
    monkeypatch.setattr(tenant_admin, "due_deletions", lambda s: reqs)
    ran = []

    def execute(s, rid):
        if rid == reqs[0].id:
            raise RuntimeError("boom")
        ran.append(rid)
        return NS(tenant_id=uuid4(), tenant_name="Example", row_counts={"t": 3}, log_id=uuid4())

    monkeypatch.setattr(tenant_admin, "execute_deletion", execute)
    return reqs, ran


def test_default_is_read_only(due, capsys):
    _, ran = due
    assert mod.main([]) == 0 and ran == [] and capsys.readouterr().out.count("DUE") == 2


def test_execute_continues_after_a_failure_and_reports_it(due, capsys):
    reqs, ran = due
    assert mod.main(["--execute"]) == 1
    out = capsys.readouterr()
    assert ran == [reqs[1].id] and "DELETED" in out.out and "FAILED" in out.err


def test_needs_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert mod.main([]) == 2
