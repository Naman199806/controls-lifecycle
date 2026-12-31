"""Run the real stack (Postgres, API with inline jobs, built web app) and the browser specs against it.

    python tests/stack/stack.py db  --database-url postgresql://postgres:postgres@localhost:5432/stack
    python tests/stack/stack.py up  --database-url ...      # start auth + API + web, keep running (Ctrl-C stops)
    python tests/stack/stack.py run --database-url ...      # db + up + Playwright (tests/browser/specs/stack)

``db`` applies the Supabase shim, every ``db/migrations`` file in filename order (recorded in
``schema_migrations``, like ``infra/migrate/migrate.sh``) and the local grants, then seeds the demo tenant
with ``scripts/seed_demo.py``. ``up`` starts:
  * a sign-in stand-in for Supabase Auth (``fake_auth.py``) that knows one user, the seeded demo owner;
  * the API (``uvicorn api.main:app``) with ``JOBS_MODE=inline``: jobs run on the worker code in the API
    process (``worker.local``), the single-instance shape of docs/runbooks/deploy-free.md; JWTs are checked
    with an HS256 secret generated for this run, never stored;
  * the web app, built against the real API and the auth stand-in, served by ``next start``.
Everything listens on this machine only (web on localhost, API and auth on 127.0.0.1). Synthetic data only; nothing talks to a plant system.
See docs/runbooks/real-stack-tests.md.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WEB = REPO / "apps" / "web"
BROWSER = REPO / "tests" / "browser"
MIGRATIONS = REPO / "db" / "migrations"
SHIM = REPO / "infra" / "migrate" / "supabase_shim.sql"
GRANTS = REPO / "infra" / "migrate" / "grants.sql"
OUT = HERE / "out"

DEMO_EMAIL = "demo.owner@lakeside-bottling.example"   # the fake auth's only user; not a real mailbox
ANON_KEY = "stack-test-anon-key"                       # placeholder: the stand-in ignores it

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts"))

from people import NEWCOMERS, ROSTER, WALKERS, seed_people  # noqa: E402  (needs the path edit above)


def _log(event: str, **kw) -> None:
    print(json.dumps({"event": f"stack.{event}", **kw}), flush=True)


def _psycopg_dsn(url: str) -> str:
    scheme, rest = url.split("://", 1)
    return "postgresql://" + rest if scheme.startswith("postgres") else url


def _sqlalchemy_url(url: str) -> str:
    return "postgresql+psycopg://" + url.split("://", 1)[1]


# ---- database -----------------------------------------------------------------------------------

def migrate(url: str) -> int:
    """Shim, then every migration not yet recorded, in filename order, each in its own transaction."""
    import psycopg

    applied = 0
    with psycopg.connect(_psycopg_dsn(url), autocommit=True) as conn:
        conn.execute(SHIM.read_text(encoding="utf-8"))
        conn.execute("create table if not exists public.schema_migrations "
                     "(filename text primary key, applied_at timestamptz not null default now())")
        done = {r[0] for r in conn.execute("select filename from public.schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in done:
                continue
            with conn.transaction():
                conn.execute(f.read_text(encoding="utf-8"))
                conn.execute("insert into public.schema_migrations (filename) values (%s)", (f.name,))
            applied += 1
        conn.execute(GRANTS.read_text(encoding="utf-8"))
    _log("migrated", applied=applied)
    return applied


def seed(url: str) -> dict:
    import seed_demo
    from store import make_engine

    engine = make_engine(_sqlalchemy_url(url))
    try:
        summary = seed_demo.seed(engine)
        _log("seeded", created=summary["created"], tenant_id=str(summary["tenant_id"]))
        people = seed_people(engine)   # one member per department, for the journeys (brief 271)
    finally:
        engine.dispose()
    _log("seeded_people", departments=sorted(people))
    return {"tenant_id": str(seed_demo.DEMO_TENANT_ID), "user_id": str(seed_demo.DEMO_USER_ID)}


def demo_ids() -> dict:
    import seed_demo
    return {"tenant_id": str(seed_demo.DEMO_TENANT_ID), "user_id": str(seed_demo.DEMO_USER_ID)}


# ---- processes ----------------------------------------------------------------------------------

def _wait(url: str, what: str, proc: subprocess.Popen | None, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise SystemExit(f"{what} exited with code {proc.returncode} before it was ready")
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status < 500:
                    _log("ready", what=what, url=url)
                    return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(1)
    raise SystemExit(f"{what} not ready at {url} after {timeout:.0f}s")


def _npm() -> str:
    return shutil.which("npm") or shutil.which("npm.cmd") or "npm"


def _npx() -> str:
    return shutil.which("npx") or shutil.which("npx.cmd") or "npx"


def _owner_scopes() -> tuple[str, ...]:
    from api.core.auth import ROUTE_SCOPES
    return tuple(sorted(s for s in ROUTE_SCOPES if not s.startswith("oem:")))   # a plant owner, not an OEM


class Stack:
    def __init__(self, args):
        self.args = args
        self.procs: list[subprocess.Popen] = []
        self.httpd = None
        self.secret = secrets.token_hex(32)
        self.web = f"http://localhost:{args.web_port}"   # Next redirects to localhost: keep cookies on one host
        self.api = f"http://127.0.0.1:{args.api_port}"
        self.auth = None
        self.docs = Path(tempfile.mkdtemp(prefix="racklore-stack-docs-"))

    def start(self) -> dict:
        from fake_auth import AuthState, AuthUser, serve

        ids = demo_ids()
        OUT.mkdir(exist_ok=True)
        shutil.rmtree(OUT / "auth", ignore_errors=True)   # saved browser sign-ins belong to one stack (its secret changes)
        scopes = _owner_scopes()
        users = {DEMO_EMAIL: AuthUser(id=ids["user_id"], email=DEMO_EMAIL, tenant_id=ids["tenant_id"], scopes=scopes)}
        for p in ROSTER:   # one plain member per department (brief 271): what they may do is decided by the database
            users[p.email] = AuthUser(id=str(p.user_id), email=p.email, tenant_id=ids["tenant_id"], scopes=scopes, name=p.name)
        for n in NEWCOMERS:   # signed up, nothing else: the first day starts here (brief 325)
            users[n.email] = AuthUser(id=str(n.user_id), email=n.email, tenant_id="", scopes=(), name=n.name)
        for w in WALKERS:   # brief 386: the role walk's operator, and an equipment builder's person with no company here
            users[w.email] = AuthUser(id=str(w.user_id), email=w.email, name=w.name,
                                      tenant_id=ids["tenant_id"] if w.job else "",
                                      scopes=scopes if w.job else ("oem:read", "oem:write"))
        state = AuthState(secret=self.secret, users=users)
        self.httpd = serve(state, port=self.args.auth_port)
        self.auth = state.base_url
        _log("auth_started", url=self.auth)

        api_env = {**os.environ, "APP_ENV": "test", "DATABASE_URL": _sqlalchemy_url(self.args.database_url),
                   "JOBS_MODE": "inline", "DOCUMENT_STORE": "local", "DOCUMENT_ROOT": str(self.docs),
                   "SUPABASE_JWT_SECRET": self.secret, "CORS_ORIGINS": self.web, "LOG_LEVEL": "INFO",
                   "RATE_LIMIT_PER_MIN": "0", "PUBLIC_WEB_URL": self.web}
        for k in ("REDIS_URL", "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS", "AI_PROVIDER", "LLM_PROVIDER",
                  "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            api_env.pop(k, None)
        api_log = open(OUT / "api.log", "w", encoding="utf-8")
        api = subprocess.Popen([sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1",
                                "--port", str(self.args.api_port)], env=api_env, stdout=api_log,
                               stderr=subprocess.STDOUT)
        self.procs.append(api)
        _wait(f"{self.api}/ready", "api", api, 90)

        if getattr(self.args, "no_web", False):   # the rehearsal's numbers run (brief 345): the API and sign-in only
            return {"web": None, "api": self.api, "auth": self.auth, "email": DEMO_EMAIL, **ids}
        web_env = {**os.environ, "NEXT_PUBLIC_INGEST_URL": self.api, "NEXT_PUBLIC_SUPABASE_URL": self.auth,
                   "NEXT_PUBLIC_SUPABASE_ANON_KEY": ANON_KEY, "NEXT_TELEMETRY_DISABLED": "1"}
        if not self.args.skip_build:
            _log("web_build")
            subprocess.run([_npm(), "run", "build"], cwd=WEB, env=web_env, check=True)
        web_log = open(OUT / "web.log", "w", encoding="utf-8")
        web = subprocess.Popen([_npx(), "next", "start", "-H", "localhost", "-p", str(self.args.web_port)],
                               cwd=WEB, env=web_env, stdout=web_log, stderr=subprocess.STDOUT)
        self.procs.append(web)
        _wait(f"{self.web}/login", "web", web, 120)

        people = {p.department: {"email": p.email, "name": p.name, "user_id": str(p.user_id)} for p in ROSTER}
        info = {"web": self.web, "api": self.api, "auth": self.auth, "email": DEMO_EMAIL, "people": people, **ids}
        (OUT / "stack.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        return info

    def stop(self) -> None:
        for p in reversed(self.procs):
            if p.poll() is None:
                if os.name == "nt":   # next start spawns node children: end the whole tree
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
                else:
                    p.terminate()
                    try:
                        p.wait(15)
                    except subprocess.TimeoutExpired:
                        p.kill()
        if self.httpd is not None:
            self.httpd.shutdown()
        shutil.rmtree(self.docs, ignore_errors=True)
        _log("stopped")


def playwright(info: dict, extra: list[str]) -> int:
    from parser.cad_plan import write_sample_floor_plan   # SAMPLE drawing for the line map spec (brief 315)

    plan = write_sample_floor_plan(OUT / "floor_plan")
    sys.path.insert(0, str(REPO / "scripts" / "sample_plant"))
    import make_files   # "Sample Juice Co., Line 3" (invented): every file kind and truth.json (brief 325)

    make_files.make(OUT / "sample_plant")
    env = {**os.environ, "STACK_SAMPLE_PLANT": str(OUT / "sample_plant"),
           "STACK_NEWCOMERS": json.dumps({n.key: {"email": n.email, "name": n.name} for n in NEWCOMERS}),
           "STACK_WEB_URL": info["web"], "STACK_API_URL": info["api"],
           "STACK_AUTH_URL": info["auth"], "STACK_EMAIL": info["email"], "STACK_PEOPLE": json.dumps(info["people"]),
           "STACK_AUTH_DIR": str(OUT / "auth"),
           "STACK_FLOOR_PLAN": str(OUT / "floor_plan" / plan["file"])}
    cmd = [_npx(), "playwright", "test", "-c", "specs/stack/playwright.config.ts", "--workers=1", *extra]
    return subprocess.run(cmd, cwd=BROWSER, env=env).returncode


# ---- CLI ----------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["db", "up", "run"])
    ap.add_argument("--database-url", default=os.environ.get("STACK_DATABASE_URL") or os.environ.get("DATABASE_URL"))
    ap.add_argument("--web-port", type=int, default=3166)
    ap.add_argument("--api-port", type=int, default=8166)
    ap.add_argument("--auth-port", type=int, default=9166)
    ap.add_argument("--skip-build", action="store_true", help="reuse apps/web/.next from an earlier stack build")
    ap.add_argument("--skip-db", action="store_true", help="the database is already migrated and seeded")
    args, extra = ap.parse_known_args(argv)
    if not args.database_url:
        ap.error("--database-url, STACK_DATABASE_URL or DATABASE_URL is required")

    if args.command in ("db", "run") and not args.skip_db:
        migrate(args.database_url)
        seed(args.database_url)
    if args.command == "db":
        return 0

    stack = Stack(args)
    try:
        info = stack.start()
        _log("up", **{k: info[k] for k in ("web", "api", "auth")})
        if args.command == "run":
            return playwright(info, extra)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        while all(p.poll() is None for p in stack.procs):
            time.sleep(1)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        stack.stop()


if __name__ == "__main__":
    sys.exit(main())
