"""E2E (brief 138): going live with the doctor saying exactly what is missing.

Naman runs `python scripts/doctor.py` with nothing set -> every missing variable is named with where its value comes
from, exit code 1, and no value is printed -> he fills the Render env (here: a synthetic env, probes faked: no network,
no database) -> the doctor is all green, exit 0 -> he makes a platform admin key with --new-admin-key, puts its hash in
API_KEYS_JSON -> the deploy workflow's step (`--api`, the key in DOCTOR_API_KEY) asks GET /admin/doctor through the
real API-key auth and gets the same list -> a plant user's key is refused -> a wrong key fails the step with a fix.
"""
from __future__ import annotations

import importlib.util
import io
import json
import re
import shutil
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

SECRET = "postgresql://postgres.zzproject:VeryS3cretPw@pooler.supabase.com:5432/postgres"
ENV = {
    "APP_ENV": "staging", "DATABASE_URL": SECRET,
    "SUPABASE_JWKS_URL": "https://zzproject.supabase.co/auth/v1/.well-known/jwks.json",
    "SUPABASE_JWT_ISS": "https://zzproject.supabase.co/auth/v1",
    "CORS_ORIGINS": "https://zz-site.netlify.app", "PUBLIC_WEB_URL": "https://zz-site.netlify.app",
    "RENDER_EXTERNAL_URL": "https://zz-api.onrender.com", "JOBS_MODE": "inline", "DOCUMENT_STORE": "s3",
    "S3_BUCKET": "documents", "S3_ENDPOINT_URL": "https://zzproject.storage.supabase.co/storage/v1/s3",
    "S3_REGION": "us-east-1", "S3_ACCESS_KEY_ID": "zzAccessKeyId0001", "S3_SECRET_ACCESS_KEY": "zzSecretAccessKey0001",
}
ALL_VARS = {*ENV, "API_KEYS_JSON", "SUPABASE_JWT_SECRET", "PUBLIC_API_URL", "REDIS_URL", "INGEST_API_KEY"}


def load_script():
    spec = importlib.util.spec_from_file_location("doctor_script", ROOT / "scripts" / "doctor.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(script, argv) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = script.main(argv)
    return code, buf.getvalue()


@pytest.fixture
def world(monkeypatch, tmp_path):
    from api.routes import doctor as d

    for k in ALL_VARS:
        monkeypatch.delenv(k, raising=False)
    mig = tmp_path / "migrations"
    mig.mkdir()
    for n in ("0001_init.sql", "0002_rls.sql"):
        (mig / n).write_text("select 1;", encoding="utf-8")
    monkeypatch.setenv("MIGRATIONS_DIR", str(mig))

    class Fake(d.DoctorProbes):
        def __init__(self):
            super().__init__(
                http_json=lambda url: (200, {"keys": [{"kid": "k"}]}) if url.endswith("jwks.json")
                else (200, {"ingest_url": "https://zz-api.onrender.com"}),
                db_ping=lambda url: None,
                db_migrations=lambda url: ["0001_init.sql", "0002_rls.sql"],
                storage_roundtrip=lambda: None)

    monkeypatch.setattr(d, "DoctorProbes", Fake)
    script = load_script()
    script.REPO = tmp_path  # run_local passes REPO/db/migrations; point it at the synthetic folder
    shutil.copytree(mig, tmp_path / "db" / "migrations")
    return script, d


def test_go_live_with_the_doctor(world, monkeypatch, tmp_path):
    script, d = world
    nothing = tmp_path / "none.env"

    # 1. Nothing set: every missing variable is named, with where it comes from. Exit 1.
    code, out = run(script, ["--env-file", str(nothing)])
    assert code == 1
    for name in ("DATABASE_URL", "S3_SECRET_ACCESS_KEY", "CORS_ORIGINS", "PUBLIC_WEB_URL", "API_KEYS_JSON"):
        assert re.search(rf"FAIL  env [^\n]*{name}[^\n]*missing", out), name
    assert "fix: Supabase > Connect > Session pooler" in out

    # 2. He makes the admin key: the key once, and the hash line for Render.
    code, out = run(script, ["--new-admin-key"])
    assert code == 0
    key = re.search(r"(rk_admin_\S+)", out).group(1)
    line = next(l.strip() for l in out.splitlines() if l.strip().startswith("[{"))
    assert key not in line and json.loads(line)[0]["scopes"] == ["admin"]

    # 3. The Render env is filled in: all green, exit 0, and no value printed.
    for k, v in {**ENV, "API_KEYS_JSON": line}.items():
        monkeypatch.setenv(k, v)
    code, out = run(script, ["--env-file", str(nothing)])
    assert code == 0, out
    assert "FAIL" not in out and "All " in out and "checks pass" in out
    for v in (*ENV.values(), line):
        if len(v) > 8:
            assert v not in out

    # 4. The deploy workflow's step: --api with the admin key, through the real API-key auth.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("APP_ENV", "staging")
    app = FastAPI()
    app.include_router(d.router)
    client = TestClient(app, raise_server_exceptions=False)

    class Resp:
        def __init__(self, r):
            self._r, self.status = r, r.status_code

        def read(self):
            return self._r.content

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        import urllib.error
        r = client.get(req.full_url.replace("https://zz-api.onrender.com", ""), headers=dict(req.header_items()))
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "err", {}, None)
        return Resp(r)

    monkeypatch.setattr(script.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("DOCTOR_API_KEY", key)
    code, out = run(script, ["--api", "https://zz-api.onrender.com"])
    assert code == 0, out
    assert "PASS  database" in out and "PASS  web target" in out
    assert SECRET not in out and "VeryS3cretPw" not in out

    # 5. A wrong key fails the step with a fix; a missing key too.
    monkeypatch.setenv("DOCTOR_API_KEY", "rk_admin_wrong")
    code, out = run(script, ["--api", "https://zz-api.onrender.com"])
    assert code == 1 and "HTTP 401" in out and "API_KEYS_JSON" in out
    monkeypatch.delenv("DOCTOR_API_KEY")
    code, out = run(script, ["--api", "https://zz-api.onrender.com"])
    assert code == 1 and "DOCTOR_API_KEY is missing" in out


def test_a_plant_key_cannot_read_the_doctor(world, monkeypatch):
    _, d = world
    import hashlib

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    plant_key = "rk_plant_synthetic"
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("API_KEYS_JSON", json.dumps([{"hash": hashlib.sha256(plant_key.encode()).hexdigest(),
                                                      "tenant_id": "default", "scopes": ["plant:read"]}]))
    app = FastAPI()
    app.include_router(d.router)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/admin/doctor", headers={"X-API-Key": plant_key}).status_code == 403
    assert c.get("/admin/doctor").status_code == 401


def test_blueprint_image_and_workflow_match_the_doctor():
    """Every variable the doctor needs is set by the Blueprint, the image or Render itself; the image ships what the
    API imports and the migrations the doctor compares against; the deploy workflow ends with the doctor."""
    import yaml

    from api.routes import doctor as d

    bp = yaml.safe_load((ROOT / "infra/render/render.yaml").read_text(encoding="utf-8"))
    svc = bp["services"][0]
    keys = {e["key"] for e in svc["envVars"]}
    image = (ROOT / "infra/render/Dockerfile").read_text(encoding="utf-8")
    for v in d.REQUIRED_VARS:
        assert any(n in keys or f"{n}=" in image or n == "RENDER_EXTERNAL_URL" for n in v.names), v.names
    for e in svc["envVars"]:
        assert e.get("sync") is False or "value" in e
        if e.get("sync") is False:
            assert "value" not in e, e["key"]
    assert svc.get("autoDeployTrigger") == "off" and "autoDeploy" not in svc
    for pkg in ("packages/cad", "packages/reports", "db/migrations"):
        assert f"COPY {pkg}" in image, pkg
        assert f"!{pkg}" in (ROOT / "infra/render/Dockerfile.dockerignore").read_text(encoding="utf-8"), pkg
    assert "MIGRATIONS_DIR=/srv/migrations" in image

    wf = yaml.safe_load((ROOT / ".github/workflows/deploy-staging.yml").read_text(encoding="utf-8"))
    job = wf["jobs"]["go-live-doctor"]
    assert set(job["needs"]) == {"deploy-render", "deploy-netlify"}
    assert job["env"]["DOCTOR_API_KEY"] == "${{ secrets.STAGING_ADMIN_API_KEY }}"
    run = job["steps"][-1]["run"]
    assert "/ready" in run and "scripts/doctor.py --api" in run and "exit 1" in run
