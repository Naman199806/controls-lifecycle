"""Collector install flow: first-run config (key encrypted at rest), then `collector doctor` checks the
key's scopes against the real API app, then the installed collector uploads an export as a job.

No network, no database: in-memory API keys and job store, fake DPAPI. Read-only toward plant systems.
"""
from __future__ import annotations

import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

svc = pytest.importorskip("collector.service")

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
TENANT, USER = str(uuid4()), str(uuid4())


class FakeProtector:
    def protect(self, data: bytes) -> bytes:
        return bytes(b ^ 0x33 for b in data)

    def unprotect(self, blob: bytes) -> bytes:
        return bytes(b ^ 0x33 for b in blob)

LINE = "0193c000-0000-7000-8000-00000000000a"                    # a sample line id


class Keys:
    """In-memory key repo shared by the /api-keys routes and the key authenticator."""

    def __init__(self, api_keys):
        self.m, self.rows = api_keys, {}
        self.KEY_PREFIX, self.hash_key = api_keys.KEY_PREFIX, api_keys.hash_key

    def create(self, tenant_id, user_id, name, scopes, line_ids=None):
        key = self.m.generate_key()
        row = self.m.ApiKey(id=uuid4(), tenant_id=UUID(tenant_id), name=name, prefix=key[:8],
                            scopes=tuple(scopes), created_by=UUID(user_id),
                            created_at=datetime.now(timezone.utc), hash=self.hash_key(key),
                            line_ids=None if line_ids is None else tuple(line_ids))
        self.rows[row.id] = row
        return row, key

    def lookup_by_hash(self, s, digest):
        return next((r for r in self.rows.values() if r.hash == digest), None)

    def touch_last_used(self, s, key_id):
        return True


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.auth_store_keys import StoreKeyStore
    from api.main import app
    from api.routes import api_keys as routes
    from jobqueue.status import MemoryJobStore, set_store
    from store import api_keys

    set_store(MemoryJobStore())
    from api.routes import jobs

    sent: dict[str, str] = {}                                           # no database here: who sent which job
    monkeypatch.setattr(jobs, "_note_job", lambda principal, job_id: sent.__setitem__(job_id, principal.key_id))
    monkeypatch.setattr(jobs, "_sent_by", lambda principal, job_id: sent.get(job_id) == principal.key_id)
    if not any(getattr(r, "path", "") == "/api-keys" for r in app.routes):
        app.include_router(routes.router)
    keys = Keys(api_keys)

    @contextmanager
    def session():
        yield object()

    class AdminOrKey(Authenticator):
        def authenticate(self, request):
            if request.headers.get("x-api-key"):
                return super().authenticate(request)
            return Principal("user", USER, TENANT, frozenset({"admin"}))

    auth = AdminOrKey(AuthConfig(), StoreKeyStore(session, repo=keys))
    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[routes.get_api_key_repo] = lambda: keys
    try:
        yield app
    finally:
        app.dependency_overrides.pop(get_authenticator, None)
        app.dependency_overrides.pop(routes.get_api_key_repo, None)


def _as_key(app, key):
    """What the collector's own httpx client is: base URL + X-API-Key, here wired to the app."""
    return TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": key})


def _doctor(paths, app):
    out: list[str] = []

    def http_factory(cfg, key):
        assert cfg.api_url == "https://api.example.test"
        return _as_key(app, key)

    code = svc.doctor(paths.config_file, paths, FakeProtector(), env={}, http_factory=http_factory,
                      network_check=lambda cfg: [], emit=out.append)
    return code, "\n".join(out)


def test_install_configure_doctor_upload(api, tmp_path):
    admin = TestClient(api)  # the tenant admin in the web app (no API key)
    exports = tmp_path / "exports"
    exports.mkdir()
    paths = svc.InstallPaths(program_dir=tmp_path / "pf", data_dir=tmp_path / "pd")

    # an admin creates a key that can only read jobs, and the plant installs with it
    narrow = admin.post("/api-keys", json={"name": "collector", "scopes": ["jobs:read"], "line_ids": [LINE]}).json()["key"]
    svc.first_run(paths, FakeProtector(), api_url="https://api.example.test", api_key=narrow,
                  folders=[str(exports)])
    assert narrow not in paths.config_file.read_text(encoding="utf-8")
    assert narrow.encode() not in paths.key_file.read_bytes()

    # doctor catches the missing scope against the real API and says how to fix it
    code, out = _doctor(paths, api)
    assert code == 1, out
    assert "[PASS] scope jobs:read" in out
    assert "[FAIL] scope ingest:write" in out and "collector configure --key-only" in out
    assert narrow not in out

    # the admin issues the right key; the plant rotates it; doctor is green
    good = admin.post("/api-keys", json={"name": "collector-2",
                                       "scopes": ["ingest:write", "jobs:read"], "line_ids": [LINE]}).json()["key"]
    svc.save_api_key(paths.key_file, good, FakeProtector())
    code, out = _doctor(paths, api)
    assert code == 0, out

    # the installed collector (key from the encrypted file) uploads a dropped export as a job
    shutil.copy(L5X, exports / "line1.L5X")
    collector = svc.build(paths.config_file, paths.key_file, FakeProtector())
    collector.client.http.close()
    collector.client.http = _as_key(api, svc.load_api_key(paths.key_file, FakeProtector()))
    try:
        collector.tick(now=1000.0)
        collector.tick(now=2000.0)
        counts = collector.outbox.counts()
    finally:
        collector.outbox.close()
    assert counts.get("uploaded", 0) + counts.get("done", 0) == 1, counts
    assert counts.get("rejected", 0) == 0, counts
