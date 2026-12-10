"""Go-live doctor (brief 138): every check against a fake environment, and no value ever in the output."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.routes import doctor as d
from v3_harness import make_client, principal

SECRET_DB = ("postgresql://postgres.abcdefghij:Sup3rS3cretPw"  # invented test value, split so the secret scan does not flag it
             "@aws-0-us-east-1.pooler.supabase.com:5432/postgres")
GOOD_ENV = {
    "APP_ENV": "staging",
    "DATABASE_URL": SECRET_DB,
    "SUPABASE_JWKS_URL": "https://abcdefghij.supabase.co/auth/v1/.well-known/jwks.json",
    "SUPABASE_JWT_ISS": "https://abcdefghij.supabase.co/auth/v1",
    "CORS_ORIGINS": "https://racklore-staging.netlify.app",
    "PUBLIC_WEB_URL": "https://racklore-staging.netlify.app",
    "RENDER_EXTERNAL_URL": "https://controls-lifecycle-api-staging.onrender.com",
    "JOBS_MODE": "inline",
    "DOCUMENT_STORE": "s3",
    "S3_BUCKET": "documents",
    "S3_ENDPOINT_URL": "https://abcdefghij.storage.supabase.co/storage/v1/s3",
    "S3_REGION": "us-east-1",
    "S3_ACCESS_KEY_ID": "AKIAFAKEACCESSKEY123",
    "S3_SECRET_ACCESS_KEY": "fakeSecretAccessKeyValue987654321",
    "API_KEYS_JSON": json.dumps([{"hash": "a" * 64, "tenant_id": "default", "scopes": ["admin"]}]),
}
SECRET_VALUES = [v for k, v in GOOD_ENV.items() if k not in ("APP_ENV", "JOBS_MODE", "DOCUMENT_STORE", "S3_BUCKET",
                                                               "S3_REGION")]


class FakeProbes(d.DoctorProbes):
    def __init__(self, *, applied=("0001_init.sql", "0002_rls.sql"), db_error=None, storage_error=None, http=None):
        self.calls: list[str] = []
        self._applied, self._db_error, self._storage_error = applied, db_error, storage_error
        self._http = http or {}
        super().__init__(http_json=self._http_json, db_ping=self._ping, db_migrations=self._migs,
                         storage_roundtrip=self._storage)

    def _http_json(self, url):
        self.calls.append(url)
        for prefix, answer in self._http.items():
            if url.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if url.endswith("/jwks.json"):
            return 200, {"keys": [{"kid": "k1", "kty": "EC"}]}
        if url.endswith(d.WEB_TARGET_PATH):
            return 200, {"ingest_url": GOOD_ENV["RENDER_EXTERNAL_URL"]}
        return 404, None

    def _ping(self, url):
        if self._db_error:
            raise self._db_error

    def _migs(self, url):
        if self._db_error:
            raise self._db_error
        return None if self._applied is None else list(self._applied)

    def _storage(self):
        if self._storage_error:
            raise self._storage_error


@pytest.fixture
def mig_dir(tmp_path) -> Path:
    for n in ("0001_init.sql", "0002_rls.sql"):
        (tmp_path / n).write_text("select 1;", encoding="utf-8")
    return tmp_path


def run(env=None, probes=None, mig=None):
    return {r.key: r for r in d.run_doctor(GOOD_ENV if env is None else env, probes or FakeProbes(), mig)}


def assert_no_values(text: str):
    for v in SECRET_VALUES:
        assert v not in text, "a value leaked"
    assert "Sup3rS3cretPw" not in text and "abcdefghij" not in text


def test_all_green_on_a_complete_environment(mig_dir):
    got = run(mig=mig_dir)
    bad = [(r.name, r.detail) for r in got.values() if not r.ok]
    assert bad == []
    assert got["migrations"].detail == "at 0002, the repo's latest"
    assert got["storage"].detail.startswith("wrote, read back and deleted")


def test_missing_var_is_named_with_where_it_comes_from(mig_dir):
    env = {k: v for k, v in GOOD_ENV.items() if k != "S3_SECRET_ACCESS_KEY"}
    got = run(env, mig=mig_dir)
    r = got["env:S3_SECRET_ACCESS_KEY"]
    assert not r.ok and r.detail == "missing" and "Supabase" in r.fix
    assert got["env:DATABASE_URL"].detail == "DATABASE_URL set"
    assert not got["storage"].ok and "S3_SECRET_ACCESS_KEY" in got["storage"].detail


def test_alternatives_satisfy_a_var(mig_dir):
    env = {**{k: v for k, v in GOOD_ENV.items() if k not in ("SUPABASE_JWKS_URL", "RENDER_EXTERNAL_URL")},
           "SUPABASE_JWT_SECRET": "legacy-hs256-secret-value", "PUBLIC_API_URL": GOOD_ENV["RENDER_EXTERNAL_URL"]}
    got = run(env, mig=mig_dir)
    assert got["env:SUPABASE_JWKS_URL"].ok and got["env:SUPABASE_JWKS_URL"].detail == "SUPABASE_JWT_SECRET set"
    assert got["jwks"].ok and "legacy" in got["jwks"].detail
    assert got["env:PUBLIC_API_URL"].ok and got["web_target"].ok


def test_bad_database_url_and_refused_connection(mig_dir):
    got = run({**GOOD_ENV, "DATABASE_URL": "mysql://user:pw@host/db"}, mig=mig_dir)
    assert not got["database"].ok and "postgresql://" in got["database"].detail
    p = FakeProbes(db_error=ConnectionRefusedError("could not connect to " + SECRET_DB))
    got = run(probes=p, mig=mig_dir)
    assert not got["database"].ok and got["database"].detail == "could not connect (ConnectionRefusedError)"
    assert "Session pooler" in got["database"].fix
    assert not got["migrations"].ok
    assert_no_values(json.dumps([r.as_dict() for r in got.values()]))


def test_wrong_migration_level(mig_dir):
    (mig_dir / "0003_more.sql").write_text("select 1;", encoding="utf-8")
    got = run(probes=FakeProbes(applied=("0001_init.sql", "0002_rls.sql")), mig=mig_dir)
    r = got["migrations"]
    assert not r.ok and r.detail == "database at 0002, the repo at 0003" and "migrate" in r.fix
    got = run(probes=FakeProbes(applied=None), mig=mig_dir)
    assert got["migrations"].detail == "no migrations applied yet; the repo is at 0003"
    got = run(mig=mig_dir / "nope")
    assert not got["migrations"].ok and "not found" in got["migrations"].detail


def test_jwks_failures(mig_dir):
    jwks = GOOD_ENV["SUPABASE_JWKS_URL"]
    got = run(probes=FakeProbes(http={jwks: (404, None)}), mig=mig_dir)
    assert not got["jwks"].ok and got["jwks"].detail == "JWKS did not load (HTTP 404)"
    got = run(probes=FakeProbes(http={jwks: (200, {"keys": []})}), mig=mig_dir)
    assert not got["jwks"].ok and "SUPABASE_JWT_SECRET" in got["jwks"].fix
    got = run(probes=FakeProbes(http={jwks: TimeoutError("timed out")}), mig=mig_dir)
    assert got["jwks"].detail == "JWKS did not load (TimeoutError)"
    got = run({**GOOD_ENV, "SUPABASE_JWT_ISS": "https://otherproject.supabase.co/auth/v1"}, mig=mig_dir)
    assert not got["jwks"].ok and "different hosts" in got["jwks"].detail


def test_storage_refused_at_each_step(mig_dir):
    got = run(probes=FakeProbes(storage_error=d.StorageStepError("write", PermissionError("AccessDenied"))), mig=mig_dir)
    assert not got["storage"].ok and got["storage"].detail == "write refused (PermissionError)"
    assert "S3 protocol" in got["storage"].fix
    got = run(probes=FakeProbes(storage_error=d.StorageStepError("delete", RuntimeError("x"))), mig=mig_dir)
    assert got["storage"].detail == "delete refused (RuntimeError)"
    got = run(probes=FakeProbes(storage_error=OSError("endpoint " + GOOD_ENV["S3_ENDPOINT_URL"])), mig=mig_dir)
    assert got["storage"].detail == "storage not reachable (OSError)"
    got = run({**GOOD_ENV, "DOCUMENT_STORE": "local"}, mig=mig_dir)
    assert not got["storage"].ok and "Render wipes" in got["storage"].detail


def test_storage_roundtrip_on_the_local_store(tmp_path, monkeypatch):
    import jobqueue

    store = jobqueue.LocalDocumentStore(tmp_path)
    jobqueue.configure_documents(store)
    try:
        d._storage_roundtrip()
    finally:
        jobqueue.configure_documents(None)
    assert list((tmp_path / d.PROBE_TENANT).glob("*")) == []  # the test object was deleted


def test_jobs_mode_consistency():
    assert d.check_jobs({"JOBS_MODE": "inline"}).ok
    assert d.check_jobs({"JOBS_MODE": "celery", "REDIS_URL": "redis://x:6379"}).ok
    r = d.check_jobs({"JOBS_MODE": "inline", "REDIS_URL": "redis://x:6379"})
    assert not r.ok and "remove REDIS_URL" in r.fix
    r = d.check_jobs({})
    assert not r.ok and "REDIS_URL is missing" in r.detail
    assert not d.check_jobs({"JOBS_MODE": "threads"}).ok


def test_cors():
    base = {"PUBLIC_WEB_URL": "https://racklore-staging.netlify.app"}
    assert d.check_cors({**base, "CORS_ORIGINS": "https://a.example, https://racklore-staging.netlify.app"}).ok
    assert d.check_cors({**base, "CORS_ORIGINS": '["https://racklore-staging.netlify.app"]'}).ok
    r = d.check_cors({**base, "CORS_ORIGINS": "https://racklore-staging.netlify.app/"})
    assert not r.ok and "trailing slash" in r.detail
    r = d.check_cors({**base, "CORS_ORIGINS": "https://other.netlify.app"})
    assert not r.ok and "not in CORS_ORIGINS" in r.detail
    assert not d.check_cors({**base, "CORS_ORIGINS": "*"}).ok
    assert not d.check_cors({"CORS_ORIGINS": "https://x"}).ok


def test_web_target(mig_dir):
    web = GOOD_ENV["PUBLIC_WEB_URL"] + d.WEB_TARGET_PATH
    got = run(probes=FakeProbes(http={web: (200, {"ingest_url": "https://someone-else.onrender.com"})}), mig=mig_dir)
    assert not got["web_target"].ok and got["web_target"].detail == "the web build calls a different API"
    assert "NEXT_PUBLIC_INGEST_URL" in got["web_target"].fix
    got = run(probes=FakeProbes(http={web: (200, {"ingest_url": ""})}), mig=mig_dir)
    assert "sample data" in got["web_target"].detail
    got = run(probes=FakeProbes(http={web: (307, None)}), mig=mig_dir)
    assert got["web_target"].detail.endswith("(HTTP 307)")
    got = run({k: v for k, v in GOOD_ENV.items() if k != "RENDER_EXTERNAL_URL"}, mig=mig_dir)
    assert not got["web_target"].ok and "not checked" in got["web_target"].detail


def test_no_output_ever_contains_a_value(mig_dir):
    """Worst case: every probe fails with the secret inside its message; nothing of it may come out."""
    boom = RuntimeError(SECRET_DB + " " + GOOD_ENV["S3_SECRET_ACCESS_KEY"])
    p = FakeProbes(db_error=boom, storage_error=boom,
                   http={"https://": RuntimeError(GOOD_ENV["SUPABASE_JWKS_URL"])})
    results = d.run_doctor(GOOD_ENV, p, mig_dir)
    assert_no_values(json.dumps([r.as_dict() for r in results]))
    forged = [d.DoctorResult("x", "x", False, "oops " + SECRET_DB, "fix " + GOOD_ENV["S3_ACCESS_KEY_ID"])]
    assert_no_values(json.dumps([r.as_dict() for r in d.scrub(forged, GOOD_ENV)]))


# ---- route -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(mig_dir, monkeypatch):
    monkeypatch.setenv("MIGRATIONS_DIR", str(mig_dir))
    c, who = make_client(d.router)
    probes = FakeProbes()
    c.app.dependency_overrides[d.get_doctor_probes] = lambda: probes
    c.app.dependency_overrides[d.get_doctor_env] = lambda: dict(GOOD_ENV)
    who.current = principal(scopes=frozenset({"admin"}))
    return c, who


def test_route_platform_admin_only(client):
    c, who = client
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get("/admin/doctor").status_code == 403


def test_route_reports_all_checks_without_values(client):
    c, who = client
    r = c.get("/admin/doctor")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["failed"] == 0 and body["passed"] == len(body["checks"])
    keys = [x["key"] for x in body["checks"]]
    assert keys[-7:] == ["database", "migrations", "jwks", "storage", "jobs", "cors", "web_target"]
    assert len([k for k in keys if k.startswith("env:")]) == len(d.REQUIRED_VARS)
    assert_no_values(r.text)
    c.app.dependency_overrides[d.get_doctor_env] = lambda: {k: v for k, v in GOOD_ENV.items() if k != "DATABASE_URL"}
    body = c.get("/admin/doctor").json()
    assert body["ok"] is False and body["failed"] >= 3
