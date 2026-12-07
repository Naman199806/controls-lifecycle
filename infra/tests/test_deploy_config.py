"""Static checks for the deploy configuration (no Docker needed).

The real `docker build` of each image runs in .github/workflows/deploy-staging.yml.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILES = {
    "api": ROOT / "services/api/Dockerfile",
    "worker": ROOT / "services/worker/Dockerfile",
    "web": ROOT / "apps/web/Dockerfile",
}
PINNED = {"api": "python:3.12-slim", "worker": "python:3.12-slim", "web": "node:22-alpine"}
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),           # OpenAI / Anthropic style keys
    re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),  # JWTs (Supabase keys)
    re.compile(r"postgres(?:ql)?://[^:\s]+:(?!\$|controls@)[^@\s]+@"),  # inline DB password
]


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(DOCKERFILES))
def test_dockerfile_multistage_nonroot_pinned_healthcheck(name):
    text = DOCKERFILES[name].read_text(encoding="utf-8")
    froms = re.findall(r"^FROM\s+(\S+)", text, re.M)
    assert len(froms) >= 2, "multi-stage build expected"
    images = [f for f in froms if ":" in f]  # the rest are earlier stage names
    assert images and all(f == PINNED[name] for f in images), froms
    users = re.findall(r"^USER\s+(\S+)", text, re.M)
    assert users and users[-1] not in {"root", "0"}, "final stage must run as non-root"
    assert re.search(r"^HEALTHCHECK\s", text, re.M)


@pytest.mark.parametrize(
    "name, required",
    [
        ("api", {"parser", "rules", "ai", "jobqueue", "store", "services/api"}),
        ("worker", {"parser", "rules", "ai", "jobqueue", "store", "services/worker"}),
    ],
)
def test_python_images_install_only_their_packages(name, required):
    text = DOCKERFILES[name].read_text(encoding="utf-8")
    for pkg in required:
        assert pkg in text, f"{name} image must install {pkg}"
    other = "worker" if name == "api" else "api"
    assert f"services/{other}" not in text, "services never ship each other"
    assert "services/collector" not in text


def test_web_dockerfile_uses_next_standalone():
    text = DOCKERFILES["web"].read_text(encoding="utf-8")
    assert ".next/standalone" in text
    assert "NEXT_PRIVATE_STANDALONE" in text or "standalone" in (ROOT / "apps/web/next.config.ts").read_text()


def test_compose_has_full_stack_and_one_shot_migrate():
    compose = _load_yaml(ROOT / "infra/docker-compose.yml")
    services = compose["services"]
    assert {"postgres", "redis", "migrate", "api", "worker", "web"} <= set(services)
    assert services["migrate"].get("restart", "no") == "no"
    for svc in ("api", "worker"):
        dep = services[svc]["depends_on"]["migrate"]
        assert dep["condition"] == "service_completed_successfully"
        assert services[svc]["build"]["dockerfile"] == f"services/{svc}/Dockerfile"
    assert services["web"]["build"]["dockerfile"] == "Dockerfile"
    for name, svc in services.items():
        if name != "migrate":
            assert "healthcheck" in svc or "healthcheck" in (svc.get("build") or {}), name


def test_migrate_script_tracks_applied_files_and_shim_is_local_only():
    script = (ROOT / "infra/migrate/migrate.sh").read_text(encoding="utf-8")
    assert "schema_migrations" in script
    assert "ON_ERROR_STOP=1" in script
    assert "SUPABASE_SHIM" in script  # shim gated by an env flag, never applied to real Supabase


@pytest.mark.parametrize("name", ["api", "worker"])
def test_fly_configs(name):
    cfg = tomllib.loads((ROOT / f"infra/fly/fly.{name}.toml").read_text(encoding="utf-8"))
    assert cfg["build"]["dockerfile"].endswith(f"services/{name}/Dockerfile")
    assert "app" in cfg and cfg["primary_region"]
    if name == "api":
        checks = cfg["http_service"]["checks"]
        assert any(c["path"] == "/health" for c in checks)
        assert cfg["http_service"]["force_https"] is True


def test_deploy_workflow_is_gated_and_builds_images():
    wf = _load_yaml(ROOT / ".github/workflows/deploy-staging.yml")
    on = wf.get("on") or wf.get(True)  # PyYAML parses bare `on` as True
    assert "pull_request" in on and "push" in on
    pr_paths = on["pull_request"]["paths"]
    assert any("Dockerfile" in p for p in pr_paths)
    jobs = wf["jobs"]
    build = jobs["docker-build"]
    assert "STAGING_ENABLED" not in str(build.get("if", "")), "image builds must run without secrets"
    deploy_jobs = [k for k in jobs if k != "docker-build"]
    assert deploy_jobs
    for k in deploy_jobs:
        cond = str(jobs[k].get("if", ""))
        assert "vars.STAGING_ENABLED == 'true'" in cond, k
        assert "github.event_name == 'push'" in cond, k


def test_no_secrets_committed_in_deploy_files():
    files = [
        *DOCKERFILES.values(),
        ROOT / "infra/docker-compose.yml",
        ROOT / "infra/fly/fly.api.toml",
        ROOT / "infra/fly/fly.worker.toml",
        ROOT / ".github/workflows/deploy-staging.yml",
        ROOT / "Makefile",
        ROOT / "docs/runbooks/deploy.md",
    ]
    for f in files:
        text = f.read_text(encoding="utf-8")
        for pat in SECRET_PATTERNS:
            assert not pat.search(text), f"{f.name}: {pat.pattern}"


def test_makefile_targets():
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in ("up", "down", "test", "lint-imports", "openapi", "build"):
        assert re.search(rf"^{re.escape(target)}:", text, re.M), target
