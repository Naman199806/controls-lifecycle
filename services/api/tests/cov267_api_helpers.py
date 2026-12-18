"""Tiny helpers for the brief-267 coverage tests: a fake tenant session and MagicMock repos, no database."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace as N
from unittest.mock import MagicMock

import store

from v3_harness import FakeSession, make_client, principal  # noqa: F401  (re-exported)

READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def install_session(monkeypatch):
    """Replace the tenant session with a recording fake; returns the list of (tenant, user) opened."""
    opened = []

    @contextmanager
    def fake(engine, tenant_id, user_id):
        opened.append((tenant_id, user_id))
        yield FakeSession(tenant_id=tenant_id, user_id=user_id)

    monkeypatch.setattr(store, "tenant_session", fake)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    return opened


def repo(monkeypatch, name: str, **methods) -> MagicMock:
    """Put a MagicMock repo at store.<name> with the given method return values / side effects."""
    m = MagicMock(name=name)
    for k, v in methods.items():
        if isinstance(v, BaseException) or (isinstance(v, type) and issubclass(v, BaseException)):
            getattr(m, k).side_effect = v
        else:
            getattr(m, k).return_value = v
    monkeypatch.setattr(store, name, m, raising=False)
    return m


def client_for(*routers, scopes=WRITE):
    c, who = make_client(*routers)
    who.current = principal(scopes=scopes)
    return c, who


ns = N
