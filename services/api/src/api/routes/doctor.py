"""Go-live doctor (brief 138): every check the live stack needs, one line each, pass or fail, with the exact fix.

GET /admin/doctor          platform admins only (scope ``admin``: an operator key from API_KEYS_JSON, or a founder JWT)

The same checks run from the command line: ``python scripts/doctor.py`` (this process's env) or
``python scripts/doctor.py --api <url>`` (asks a running API). Checks:

  env <NAME>     each variable the free stack needs is present. Only "set" or "missing" is ever shown.
  database       DATABASE_URL connects (select 1).
  migrations     public.schema_migrations is at the repo's latest db/migrations number.
  auth keys      Supabase JWKS loads and has keys (or the legacy HS256 secret is set).
  storage        the bucket takes a 1-byte test object, gives it back, and deletes it.
  jobs           JOBS_MODE agrees with REDIS_URL being set or not.
  cors           CORS_ORIGINS allows the web site's origin.
  web target     the web build's NEXT_PUBLIC_INGEST_URL points at this API.

No value of any variable is ever put in a result: details are fixed phrases, variable names, migration numbers and
exception class names. As a second guard, every result is scrubbed of the values of the variables that carry secrets
or project URLs. Read-only toward plant systems; the only write is the storage probe's own test object. No AI.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..deps import require

router = APIRouter(tags=["doctor"])

WEB_TARGET_PATH = "/admin/go-live/target"      # served by apps/web (route handler): {"ingest_url": ...}
PROBE_TENANT = "go-live-doctor"
TIMEOUT_S = 6.0
MAX_BODY = 256 * 1024


# ---- results -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DoctorResult:
    key: str
    name: str
    ok: bool
    detail: str
    fix: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EnvVar:
    names: tuple[str, ...]          # any one of them satisfies the check
    fix: str


SUPABASE_KEYS = "Supabase > Project Settings > JWT Keys"
RENDER_ENV = "Render > your service > Environment"
#: What the free stack (Render + Netlify + Supabase) needs. The fix says where the value comes from.
REQUIRED_VARS: tuple[EnvVar, ...] = (
    EnvVar(("APP_ENV",), "The Blueprint sets it to staging. Never dev: dev turns sign-in off."),
    EnvVar(("DATABASE_URL",), "Supabase > Connect > Session pooler connection string, with the database password "
                              f"filled in. Paste it in {RENDER_ENV}."),
    EnvVar(("SUPABASE_JWKS_URL", "SUPABASE_JWT_SECRET"),
           "https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json as SUPABASE_JWKS_URL "
           f"(or the legacy secret from {SUPABASE_KEYS} as SUPABASE_JWT_SECRET)."),
    EnvVar(("SUPABASE_JWT_ISS",), "https://<project-ref>.supabase.co/auth/v1 (your project ref from the Supabase URL)."),
    EnvVar(("CORS_ORIGINS",), "The Netlify site URL, e.g. https://<site>.netlify.app, no trailing slash."),
    EnvVar(("PUBLIC_WEB_URL",), "The Netlify site URL again (the doctor checks CORS and the web build against it)."),
    EnvVar(("PUBLIC_API_URL", "RENDER_EXTERNAL_URL"),
           "Render sets RENDER_EXTERNAL_URL itself. On any other host set PUBLIC_API_URL to this API's public URL."),
    EnvVar(("JOBS_MODE",), "The Blueprint and the image set it to inline (no Redis)."),
    EnvVar(("DOCUMENT_STORE",), "The Blueprint sets it to s3 (Supabase Storage)."),
    EnvVar(("S3_BUCKET",), "The Blueprint sets it to documents. Create a private bucket with that name in Supabase > Storage."),
    EnvVar(("S3_ENDPOINT_URL",), "Supabase > Storage > Settings > S3 Connection > Endpoint."),
    EnvVar(("S3_REGION",), "Supabase > Storage > Settings > S3 Connection > Region."),
    EnvVar(("S3_ACCESS_KEY_ID",), "Supabase > Storage > Settings > S3 Connection > New access key (Access key ID)."),
    EnvVar(("S3_SECRET_ACCESS_KEY",), "Same Supabase screen: the Secret access key, shown only once."),
    EnvVar(("API_KEYS_JSON",), "Run python scripts/doctor.py --new-admin-key on your laptop and paste the JSON line it "
                               f"prints in {RENDER_ENV}. The key itself goes in GitHub as STAGING_ADMIN_API_KEY."),
)

#: Values that are secrets or name the project; scrubbed from every result as a second guard.
SCRUB_VARS = (
    "DATABASE_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "SUPABASE_JWT_SECRET", "API_KEYS_JSON",
    "INGEST_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "REDIS_URL", "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS",
    "S3_ENDPOINT_URL", "CORS_ORIGINS", "PUBLIC_WEB_URL", "PUBLIC_API_URL", "RENDER_EXTERNAL_URL",
)


# ---- probes (the only code that touches the network; replaced in tests) ------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # a redirect (e.g. to /login) is an answer, not something to follow
        return None


def _http_json(url: str) -> tuple[int, Any]:
    """GET a URL. Returns (status, parsed JSON or None). Never follows redirects; bounded size and time."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "racklore-doctor"})
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            status, body = resp.status, resp.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, None
    if len(body) > MAX_BODY:
        return status, None
    try:
        return status, json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, None


def _engine(url: str):
    from store import make_engine

    return make_engine(url, pool_pre_ping=False, connect_args={"connect_timeout": int(TIMEOUT_S)})


def _db_ping(url: str) -> None:
    from sqlalchemy import text

    eng = _engine(url)
    try:
        with eng.connect() as c:
            c.execute(text("select 1"))
    finally:
        eng.dispose()


def _db_migrations(url: str) -> Optional[list[str]]:
    """Applied migration file names, or None when public.schema_migrations does not exist."""
    from sqlalchemy import text

    eng = _engine(url)
    try:
        with eng.connect() as c:
            exists = c.execute(text("select to_regclass('public.schema_migrations')")).scalar()
            if exists is None:
                return None
            return [r[0] for r in c.execute(text("select filename from public.schema_migrations"))]
    finally:
        eng.dispose()


def _storage_roundtrip() -> None:
    """Write a 1-byte object, read it back, delete it. Raises with a step name on failure."""
    import jobqueue

    docs = jobqueue.get_documents()
    ref = f"probe-{uuid.uuid4().hex}.bin"
    try:
        docs.put(ref, PROBE_TENANT, b"\x01")
    except Exception as exc:
        raise StorageStepError("write", exc) from None
    try:
        got = docs.get(ref, PROBE_TENANT)
    except Exception as exc:
        raise StorageStepError("read", exc) from None
    if got != b"\x01":
        raise StorageStepError("read", None)
    try:
        _delete(docs, ref)
    except Exception as exc:
        raise StorageStepError("delete", exc) from None


def _delete(docs: Any, ref: str) -> None:
    if hasattr(docs, "delete"):
        docs.delete(ref, PROBE_TENANT)
    elif hasattr(docs, "client") and hasattr(docs, "config"):      # S3 store: no delete on the protocol yet
        docs.client.delete_object(Bucket=docs.config.bucket, Key=f"{PROBE_TENANT}/{ref}")
    elif hasattr(docs, "root"):                                       # local disk store
        (Path(docs.root) / PROBE_TENANT / ref).unlink(missing_ok=True)


class StorageStepError(Exception):
    def __init__(self, step: str, cause: Optional[BaseException]):
        super().__init__(step)
        self.step = step
        self.cause_name = type(cause).__name__ if cause is not None else None


@dataclass
class DoctorProbes:
    http_json: Callable[[str], tuple[int, Any]] = _http_json
    db_ping: Callable[[str], None] = _db_ping
    db_migrations: Callable[[str], Optional[list[str]]] = _db_migrations
    storage_roundtrip: Callable[[], None] = _storage_roundtrip


def default_migrations_dir() -> Optional[Path]:
    """MIGRATIONS_DIR (the image copies db/migrations there), else the repo's db/migrations next to this checkout."""
    env = os.environ.get("MIGRATIONS_DIR")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        cand = parent / "db" / "migrations"
        if cand.is_dir():
            return cand
    return None


# ---- the checks ----------------------------------------------------------------------------------------------------

_NUM = re.compile(r"^(\d{4})_")


def _get(env: Mapping[str, str], name: str) -> str:
    return (env.get(name) or "").strip()


def _first(env: Mapping[str, str], *names: str) -> str:
    for n in names:
        if _get(env, n):
            return _get(env, n)
    return ""


def _origin(url: str) -> Optional[str]:
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    port = f":{p.port}" if p.port and not ((p.scheme == "https" and p.port == 443) or (p.scheme == "http" and p.port == 80)) else ""
    return f"{p.scheme}://{p.hostname.lower()}{port}"


def _cors_list(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("["):
        try:
            got = json.loads(raw)
            return [str(x).strip() for x in got if str(x).strip()] if isinstance(got, list) else []
        except ValueError:
            return []
    return [o.strip() for o in raw.split(",") if o.strip()]


def _exc(exc: BaseException) -> str:
    return type(exc).__name__


def check_env(env: Mapping[str, str]) -> list[DoctorResult]:
    out = []
    for v in REQUIRED_VARS:
        label = " or ".join(v.names)
        present = [n for n in v.names if _get(env, n)]
        if present:
            out.append(DoctorResult(f"env:{v.names[0]}", f"env {label}", True, f"{present[0]} set"))
        else:
            out.append(DoctorResult(f"env:{v.names[0]}", f"env {label}", False, "missing", v.fix))
    return out


def _skip(key: str, name: str, needs: str) -> DoctorResult:
    return DoctorResult(key, name, False, f"not checked: {needs} is missing", f"Set {needs} first (see env {needs}).")


def check_database(env: Mapping[str, str], probes: DoctorProbes) -> DoctorResult:
    url = _get(env, "DATABASE_URL")
    if not url:
        return _skip("database", "database", "DATABASE_URL")
    if not re.match(r"^postgres(ql)?(\+\w+)?://", url):
        return DoctorResult("database", "database", False, "DATABASE_URL is not a postgresql:// URL",
                            "Copy the Session pooler string from Supabase > Connect (it starts with postgresql://).")
    try:
        probes.db_ping(url)
    except Exception as exc:
        return DoctorResult("database", "database", False, f"could not connect ({_exc(exc)})",
                            "Use the Session pooler string (IPv4, port 5432), check the password you filled in, "
                            "and that the Supabase project is not paused.")
    return DoctorResult("database", "database", True, "connects")


def check_migrations(env: Mapping[str, str], probes: DoctorProbes, migrations_dir: Optional[Path]) -> DoctorResult:
    name = "migrations"
    url = _get(env, "DATABASE_URL")
    if not url:
        return _skip(name, name, "DATABASE_URL")
    files = sorted(p.name for p in migrations_dir.glob("*.sql")) if migrations_dir and migrations_dir.is_dir() else []
    nums = [m.group(1) for f in files if (m := _NUM.match(f))]
    if not nums:
        return DoctorResult(name, name, False, "the repo's db/migrations folder was not found",
                            "Run the doctor from the repo, or set MIGRATIONS_DIR (the image sets it).")
    latest = max(nums)
    fix = "Run Actions > deploy-staging with migrate ticked (needs the GitHub secret STAGING_DATABASE_URL)."
    try:
        applied = probes.db_migrations(url)
    except Exception as exc:
        return DoctorResult(name, name, False, f"could not read applied migrations ({_exc(exc)})",
                            "Fix the database check first.")
    if applied is None:
        return DoctorResult(name, name, False, f"no migrations applied yet; the repo is at {latest}", fix)
    have = [m.group(1) for f in applied if (m := _NUM.match(str(f)))]
    at = max(have) if have else "none"
    if have and at >= latest:
        return DoctorResult(name, name, True, f"at {latest}, the repo's latest")
    return DoctorResult(name, name, False, f"database at {at}, the repo at {latest}", fix)


def check_auth_keys(env: Mapping[str, str], probes: DoctorProbes) -> DoctorResult:
    name = "auth keys"
    jwks, iss = _get(env, "SUPABASE_JWKS_URL"), _get(env, "SUPABASE_JWT_ISS")
    if not jwks:
        if _get(env, "SUPABASE_JWT_SECRET"):
            return DoctorResult("jwks", name, True, "legacy HS256 secret set; no JWKS to load")
        return _skip("jwks", name, "SUPABASE_JWKS_URL")
    if not _origin(jwks):
        return DoctorResult("jwks", name, False, "SUPABASE_JWKS_URL is not an http(s) URL",
                            "Use https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json.")
    if iss and _origin(iss) != _origin(jwks):
        return DoctorResult("jwks", name, False, "SUPABASE_JWKS_URL and SUPABASE_JWT_ISS name different hosts",
                            "Both come from the same Supabase project: <project-ref>.supabase.co.")
    try:
        status, body = probes.http_json(jwks)
    except Exception as exc:
        return DoctorResult("jwks", name, False, f"JWKS did not load ({_exc(exc)})",
                            "Check the project ref in SUPABASE_JWKS_URL and that the project is not paused.")
    keys = body.get("keys") if isinstance(body, dict) else None
    if status != 200 or not isinstance(keys, list):
        return DoctorResult("jwks", name, False, f"JWKS did not load (HTTP {status})",
                            "Use https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json.")
    if not keys:
        return DoctorResult("jwks", name, False, "JWKS loaded but lists no keys",
                            f"Your project still signs with the legacy secret: set SUPABASE_JWT_SECRET from "
                            f"{SUPABASE_KEYS}, or migrate to signing keys there.")
    return DoctorResult("jwks", name, True, f"JWKS loads ({len(keys)} key{'s' if len(keys) != 1 else ''})")


def check_storage(env: Mapping[str, str], probes: DoctorProbes) -> DoctorResult:
    name = "storage"
    if _get(env, "DOCUMENT_STORE").lower() != "s3":
        return DoctorResult(name, name, False, "DOCUMENT_STORE is not s3: uploads would go to the server's disk, "
                            "which Render wipes", "Set DOCUMENT_STORE=s3 (the Blueprint does).")
    for need in ("S3_BUCKET", "S3_ENDPOINT_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"):
        if not _get(env, need):
            return _skip(name, name, need)
    try:
        probes.storage_roundtrip()
    except StorageStepError as exc:
        why = f" ({exc.cause_name})" if exc.cause_name else ""
        fixes = {
            "write": "Check the bucket exists and is named like S3_BUCKET, the S3 protocol is on (Supabase > Storage > "
                     "Settings > S3 Connection), and the access key pair is current.",
            "read": "The object was written but did not come back the same: check S3_FORCE_PATH_STYLE=true.",
            "delete": "The access key can write but not delete: create a new access key pair in Supabase.",
        }
        return DoctorResult(name, name, False, f"{exc.step} refused{why}", fixes.get(exc.step))
    except Exception as exc:
        return DoctorResult(name, name, False, f"storage not reachable ({_exc(exc)})",
                            "Check S3_ENDPOINT_URL and S3_REGION from Supabase > Storage > Settings > S3 Connection.")
    return DoctorResult(name, name, True, "wrote, read back and deleted a 1-byte test object")


def check_jobs(env: Mapping[str, str]) -> DoctorResult:
    name = "jobs"
    mode = _get(env, "JOBS_MODE").lower() or "celery"
    redis = bool(_get(env, "REDIS_URL"))
    if mode not in ("inline", "celery"):
        return DoctorResult(name, name, False, "JOBS_MODE is neither inline nor celery", "Set JOBS_MODE=inline (free stack).")
    if mode == "inline" and redis:
        return DoctorResult(name, name, False, "JOBS_MODE is inline but REDIS_URL is set",
                            "On the free stack remove REDIS_URL; with a worker and Redis use JOBS_MODE=celery.")
    if mode == "celery" and not redis:
        return DoctorResult(name, name, False, "JOBS_MODE is celery (or unset) but REDIS_URL is missing",
                            "Set JOBS_MODE=inline on the free stack (no Redis), or set REDIS_URL for the worker.")
    return DoctorResult(name, name, True, "inline, no Redis" if mode == "inline" else "celery with Redis")


def check_cors(env: Mapping[str, str]) -> DoctorResult:
    name = "cors"
    web = _get(env, "PUBLIC_WEB_URL")
    if not web:
        return _skip(name, name, "PUBLIC_WEB_URL")
    origin = _origin(web)
    if not origin:
        return DoctorResult(name, name, False, "PUBLIC_WEB_URL is not an http(s) URL", "Use https://<site>.netlify.app.")
    raw = _get(env, "CORS_ORIGINS")
    if not raw:
        return _skip(name, name, "CORS_ORIGINS")
    allowed = _cors_list(raw)
    if "*" in allowed:
        return DoctorResult(name, name, False, "CORS_ORIGINS allows every site (*)",
                            "List only the Netlify site URL, e.g. https://<site>.netlify.app.")
    if origin in allowed:
        return DoctorResult(name, name, True, "the web site's origin is allowed")
    if any(_origin(a) == origin for a in allowed):
        return DoctorResult(name, name, False, "the web site is listed with a path or trailing slash",
                            "Browsers send the origin only: write https://<site>.netlify.app with no slash at the end.")
    return DoctorResult(name, name, False, "the web site's origin is not in CORS_ORIGINS",
                        "Add the Netlify site URL to CORS_ORIGINS (comma separated), then redeploy the API.")


def check_web_target(env: Mapping[str, str], probes: DoctorProbes) -> DoctorResult:
    name = "web target"
    web = _get(env, "PUBLIC_WEB_URL")
    api = _first(env, "PUBLIC_API_URL", "RENDER_EXTERNAL_URL")
    if not web:
        return _skip("web_target", name, "PUBLIC_WEB_URL")
    if not api:
        return _skip("web_target", name, "PUBLIC_API_URL")
    web_o, api_o = _origin(web), _origin(api)
    if not web_o or not api_o:
        return DoctorResult("web_target", name, False, "PUBLIC_WEB_URL or the API URL is not an http(s) URL",
                            "Use full https:// URLs.")
    redeploy = "In Netlify > Project configuration > Environment variables set NEXT_PUBLIC_INGEST_URL to this API's " \
               "Render URL, then run the deploy workflow again (the value is baked in at build time)."
    try:
        status, body = probes.http_json(web_o + WEB_TARGET_PATH)
    except Exception as exc:
        return DoctorResult("web_target", name, False, f"the web site did not answer ({_exc(exc)})",
                            "Check PUBLIC_WEB_URL and that the Netlify site is deployed.")
    if status != 200 or not isinstance(body, dict):
        return DoctorResult("web_target", name, False, f"the web site did not answer {WEB_TARGET_PATH} (HTTP {status})",
                            "Deploy the web app from this repo's main branch (the page ships with it).")
    target = str(body.get("ingest_url") or "")
    if not target:
        return DoctorResult("web_target", name, False, "the web build has no NEXT_PUBLIC_INGEST_URL (it shows sample data)",
                            redeploy)
    if _origin(target) != api_o:
        return DoctorResult("web_target", name, False, "the web build calls a different API", redeploy)
    return DoctorResult("web_target", name, True, "NEXT_PUBLIC_INGEST_URL points at this API")


def scrub(results: list[DoctorResult], env: Mapping[str, str]) -> list[DoctorResult]:
    """Second guard: no secret or project URL value survives in a result, even if a message ever quoted one."""
    values = sorted({_get(env, n) for n in SCRUB_VARS if len(_get(env, n)) >= 6}, key=len, reverse=True)
    parts = set(values)
    for n in ("CORS_ORIGINS",):
        parts.update(p for p in _cors_list(_get(env, n)) if len(p) >= 6)
    ordered = sorted(parts, key=len, reverse=True)

    def clean(s: Optional[str]) -> Optional[str]:
        if not s:
            return s
        for v in ordered:
            s = s.replace(v, "[hidden]")
        return s

    return [DoctorResult(r.key, r.name, r.ok, clean(r.detail) or "", clean(r.fix)) for r in results]


def run_doctor(env: Optional[Mapping[str, str]] = None, probes: Optional[DoctorProbes] = None,
               migrations_dir: Optional[Path] = None) -> list[DoctorResult]:
    env = dict(os.environ) if env is None else env
    probes = probes or DoctorProbes()
    if migrations_dir is None:
        migrations_dir = default_migrations_dir()
    results = [
        *check_env(env),
        check_database(env, probes),
        check_migrations(env, probes, migrations_dir),
        check_auth_keys(env, probes),
        check_storage(env, probes),
        check_jobs(env),
        check_cors(env),
        check_web_target(env, probes),
    ]
    return scrub(results, env)


# ---- route ---------------------------------------------------------------------------------------------------------

class DoctorCheckOut(BaseModel):
    key: str
    name: str
    ok: bool
    detail: str
    fix: Optional[str] = None


class DoctorReportOut(BaseModel):
    ok: bool
    passed: int
    failed: int
    checks: list[DoctorCheckOut] = Field(default_factory=list)


def get_doctor_probes() -> DoctorProbes:
    """Overridable in tests."""
    return DoctorProbes()


def get_doctor_env() -> dict[str, str]:
    """Overridable in tests."""
    return dict(os.environ)


@router.get("/admin/doctor", response_model=DoctorReportOut)
def doctor(principal=Depends(require("admin")), probes: DoctorProbes = Depends(get_doctor_probes),
           env: dict = Depends(get_doctor_env)) -> DoctorReportOut:
    if not principal.has_scope("admin"):  # belt and braces: the dependency already checked
        raise HTTPException(403, "Not allowed to perform this action")
    results = run_doctor(env, probes)
    failed = sum(1 for r in results if not r.ok)
    return DoctorReportOut(ok=failed == 0, passed=len(results) - failed, failed=failed,
                           checks=[DoctorCheckOut(**r.as_dict()) for r in results])
