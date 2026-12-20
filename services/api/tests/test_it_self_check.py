"""Brief 276: the live self-check (/security/self-check) and the trust-page request form."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core.settings import Settings
from api.routes import it_self_check as sc
from api.routes import trust

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)
GOOD = sc.Facts(https=True, rls=NS(tenant_tables=120, with_rls=120, missing=()),
                audit=NS(append_only=True, entries_30d=40, newest=NOW),
                backup_at=NOW - timedelta(hours=3), backup_configured=True,
                collectors=NS(connections=2, live=2, newest_seen=NOW), why={})


def by(checks):
    return {c.key: c for c in checks}


def test_all_good():
    c = sc.evaluate(GOOD, NOW)
    assert [x.status for x in c] == ["ok"] * 5 and sc.overall(c) == "ok"
    assert all(x.proof for x in c)


@pytest.mark.parametrize("change, key, status", [
    (dict(https=False), "tls", "fail"),
    (dict(https=None), "tls", "unknown"),
    (dict(rls=NS(tenant_tables=120, with_rls=118, missing=("a", "b"))), "rls", "fail"),
    (dict(rls=None, why={"rls": "no db"}), "rls", "unknown"),
    (dict(audit=NS(append_only=False, entries_30d=3, newest=NOW)), "audit", "fail"),
    (dict(audit=NS(append_only=True, entries_30d=0, newest=None)), "audit", "warn"),
    (dict(backup_at=NOW - timedelta(hours=30)), "backups", "fail"),
    (dict(backup_at=None), "backups", "fail"),
    (dict(backup_configured=False, backup_at=None), "backups", "unknown"),
    (dict(collectors=NS(connections=2, live=0, newest_seen=None)), "collector", "warn"),
    (dict(collectors=NS(connections=0, live=0, newest_seen=None)), "collector", "ok"),
])
def test_each_check_flips(change, key, status):
    f = sc.Facts(**{**GOOD.__dict__, **change})
    assert by(sc.evaluate(f, NOW))[key].status == status


def test_overall_ranks_fail_over_warn_over_unknown():
    f = sc.Facts(**{**GOOD.__dict__, "https": False, "backup_configured": False, "backup_at": None})
    assert sc.overall(sc.evaluate(f, NOW)) == "fail"
    f = sc.Facts(**{**GOOD.__dict__, "backup_configured": False, "backup_at": None})
    assert sc.overall(sc.evaluate(f, NOW)) == "unknown"


def test_backup_marker(tmp_path):
    assert sc.read_backup_marker({}) == (False, None)
    assert sc.read_backup_marker({"BACKUP_LAST_OK": "2027-01-05T10:00:00Z"})[1] == NOW - timedelta(hours=2)
    p = tmp_path / "ok.txt"
    p.write_text("2027-01-05T09:00:00+00:00\nignored\n")
    assert sc.read_backup_marker({"BACKUP_LAST_OK_FILE": str(p)})[1] == NOW - timedelta(hours=3)
    assert sc.read_backup_marker({"BACKUP_LAST_OK_FILE": str(tmp_path / "missing")}) == (True, None)
    assert sc.read_backup_marker({"BACKUP_LAST_OK": "yesterday"}) == (True, None)


def test_route_uses_forwarded_proto(monkeypatch):
    seen = {}
    monkeypatch.setattr(sc, "gather", lambda p, https, now: seen.setdefault("https", https) and GOOD or GOOD)
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(sc.router)
    from api.core import auth
    keys = auth.InMemoryKeyStore()
    keys.add("k", auth.ApiKeyRecord(tenant_id="11111111-1111-1111-1111-111111111111", scopes=frozenset({"plant:read"})))
    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret="s"), keys)
    app.dependency_overrides[auth.get_authenticator] = lambda: authn
    c = TestClient(app)
    r = c.get("/security/self-check", headers={"x-forwarded-proto": "https", "X-API-Key": "k"})
    assert r.status_code == 200 and r.json()["overall"] == "ok" and seen["https"] is True


def trust_client():
    trust._hits.clear()
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(trust.router)
    return TestClient(app)


def test_trust_request_accepts_validates_and_limits(caplog):
    c = trust_client()
    ok = {"name": "Pat Example", "email": "pat@plant.example.com", "company": "Example Plant"}
    assert c.post("/public/trust/requests", json=ok).status_code == 202
    assert c.post("/public/trust/requests", json={**ok, "email": "nope"}).status_code == 422
    assert c.post("/public/trust/requests", json={**ok, "website": "spam.example"}).json()["received"] is True
    for _ in range(4):
        c.post("/public/trust/requests", json=ok)
    assert c.post("/public/trust/requests", json=ok).status_code == 429
    assert sum("trust request" in r.getMessage() for r in caplog.records) == 5   # the bot-trap one is not delivered
