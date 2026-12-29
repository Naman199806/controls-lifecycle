"""One command for the whole platform on your machine: `make dev`.

    python scripts/dev/dev.py check              what is missing here, with the fix (same as `make dev-check`)
    python scripts/dev/dev.py up                 postgres + migrations + demo seed, API, worker, sample line, collector, web
    python scripts/dev/dev.py up --headless      the same, wait until web, API and live data are healthy, print the
                                                 result and stop everything (the CI check, `make dev-ci`)
    python scripts/dev/dev.py link               print a fresh sign-in link for the demo owner

What runs (everything on 127.0.0.1 / localhost, synthetic data only, nothing writes to a plant system):
  postgres, redis     your DATABASE_URL / REDIS_URL, else `docker compose` (scripts/dev/compose.yml, pgvector)
  migrate + seed      tests/stack/stack.py (the real-stack harness): every db/migrations file, then the demo tenant
  api                 uvicorn api.main:app on :8000, sign-in checked with a per-run secret
  worker              celery worker when Redis exists; otherwise jobs run inside the API (JOBS_MODE=inline)
  sample line         plantsim OPC UA server (SIMULATED) + the real collector connection  (scripts/dev/live_line.py)
  sign-in stand-in    a fake Supabase Auth on :9100 that knows one user, the demo owner
  web                 `next dev` on :3000
"""
from __future__ import annotations

import argparse
import hashlib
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
STATE = REPO / ".dev"
COMPOSE = HERE / "compose.yml"
LABEL = "Sample line (simulated)"
KEY_NAME = "dev sample-line collector"
COMPOSE_DB = "postgresql://controls:controls@localhost:5432/controls"
COMPOSE_REDIS = "redis://localhost:6379/0"

sys.path.insert(0, str(HERE))
import envcheck  # noqa: E402


def log(event: str, **kw) -> None:
    print(json.dumps({"event": f"dev.{event}", **kw}), flush=True)


def _http_json(method: str, url: str, token: str | None = None, body: dict | None = None, timeout: float = 30.0):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, method=method, headers=headers, data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  (our own local servers)
        raw = r.read().decode()
        return json.loads(raw) if raw else {}


def wait_for(url: str, what: str, procs: list[subprocess.Popen], timeout: float, ok=lambda status, body: status < 500) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for p in procs:
            if p.poll() is not None:
                raise SystemExit(f"{what}: a process exited with code {p.returncode} while waiting (see .dev/logs/)")
        try:
            with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310
                if ok(r.status, r.read().decode(errors="replace")):
                    log("ready", what=what)
                    return
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            pass
        time.sleep(1)
    raise SystemExit(f"{what} not healthy at {url} after {timeout:.0f}s (see .dev/logs/)")


# ---- infrastructure -----------------------------------------------------------------------------------------------

def start_infra() -> tuple[str, str | None, bool]:
    """(database_url, redis_url or None, started_with_docker)."""
    db = os.environ.get("DATABASE_URL")
    redis = os.environ.get("REDIS_URL") or None
    if db:
        return db, redis, False
    if not shutil.which("docker"):
        raise SystemExit("no DATABASE_URL and no docker: run `make dev-check` for the fix")
    subprocess.run(["docker", "compose", "-f", str(COMPOSE), "up", "-d", "--wait", "postgres", "redis"], check=True)
    return COMPOSE_DB, redis or COMPOSE_REDIS, True


def wait_postgres(url: str, timeout: float = 60.0) -> None:
    import psycopg

    dsn = "postgresql://" + url.split("://", 1)[1]
    deadline = time.monotonic() + timeout
    while True:
        try:
            with psycopg.connect(dsn, connect_timeout=3):
                return
        except psycopg.OperationalError as e:
            if time.monotonic() > deadline:
                raise SystemExit(f"postgres is not reachable at DATABASE_URL: {type(e).__name__}") from None
            time.sleep(1)


def load_stack_module():
    sys.path.insert(0, str(REPO / "tests" / "stack"))
    sys.path.insert(0, str(REPO / "scripts"))
    import importlib.util

    spec = importlib.util.spec_from_file_location("racklore_stack", REPO / "tests" / "stack" / "stack.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["racklore_stack"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---- the live connection ------------------------------------------------------------------------------------------

def provision_live(api: str, token: str, plc_port: int) -> str:
    """Create (once) the sample line's OPC UA connection through the real API, confirm its signal map, turn it on."""
    from plantsim.servers.opcua import OpcuaPlc

    import live_line

    line_id, machine_id = _find_filler(api, token)
    existing = [c for c in _items(api, token, "/connections") if c.get("endpoint_label") == LABEL]
    if existing:
        cid = existing[0]["id"]
    else:
        cid = _http_json("POST", f"{api}/connections", token, {"line_id": line_id, "kind": "opcua", "endpoint_label": LABEL})["id"]
    plc = OpcuaPlc(port=plc_port)   # not started here: only asked for its node ids
    _http_json("PUT", f"{api}/connections/{cid}/map", token, {"items": live_line.map_items(machine_id, plc)})
    _http_json("POST", f"{api}/connections/{cid}/status", token, {"on": True})
    return cid


def mint_collector_key(api: str, token: str) -> str:
    """A fresh collector API key (ingest:write only) through POST /api-keys; last run's key of the same name is revoked."""
    for k in _items(api, token, "/api-keys"):
        if k["name"] == KEY_NAME and not k.get("revoked_at"):
            _http_json("DELETE", f"{api}/api-keys/{k['id']}", token)
    return _http_json("POST", f"{api}/api-keys", token, {"name": KEY_NAME, "scopes": ["ingest:write"],
                                                    "line_ids": [_find_filler(api, token)[0]]})["key"]


def _items(api: str, token: str, path: str) -> list[dict]:
    return _http_json("GET", f"{api}{path}", token).get("items", [])


def _find_filler(api: str, token: str) -> tuple[str, str]:
    for plant in _items(api, token, "/plants"):
        for line in _items(api, token, f"/plants/{plant['id']}/lines"):
            for m in _items(api, token, f"/lines/{line['id']}/machines"):
                if m["name"] == "Filler":
                    return line["id"], m["id"]
    raise SystemExit("the demo seed has no machine called Filler, so the sample line has nowhere to land")


def live_is_flowing(api: str, token: str, cid: str) -> bool:
    h = _http_json("GET", f"{api}/connections/{cid}/health", token)
    return h.get("status") == "ok" and h.get("last_seen") is not None


# ---- the stack ----------------------------------------------------------------------------------------------------

class Dev:
    def __init__(self, args) -> None:
        self.args = args
        self.procs: list[subprocess.Popen] = []
        self.httpd = None
        self.logs = STATE / "logs"
        self.docs = Path(tempfile.mkdtemp(prefix="racklore-dev-docs-"))
        self.secret = secrets.token_hex(32)
        self.web = f"http://localhost:{args.web_port}"
        self.api = f"http://127.0.0.1:{args.api_port}"

    def spawn(self, name: str, cmd: list[str], env: dict, cwd: Path = REPO) -> subprocess.Popen:
        self.logs.mkdir(parents=True, exist_ok=True)
        (STATE / ".gitignore").write_text("*\n", encoding="utf-8")   # .dev/ holds logs and buffers: never committed
        f = open(self.logs / f"{name}.log", "w", encoding="utf-8")
        p = subprocess.Popen(cmd, env=env, cwd=cwd, stdout=f, stderr=subprocess.STDOUT)
        self.procs.append(p)
        log("started", what=name, pid=p.pid)
        return p

    def start(self) -> dict:
        args = self.args
        problems = [c for c in envcheck.run_checks() if not c["ok"] and c["required"]]
        if problems:
            envcheck.report(envcheck.run_checks())
            raise SystemExit(1)

        db, redis, _docker = start_infra()
        wait_postgres(db)
        stack = load_stack_module()
        stack.migrate(db)
        ids = stack.seed(db)

        from fake_auth import AuthState, AuthUser, serve
        from people import ROSTER

        scopes = stack._owner_scopes()
        users = {stack.DEMO_EMAIL: AuthUser(id=ids["user_id"], email=stack.DEMO_EMAIL, tenant_id=ids["tenant_id"], scopes=scopes)}
        for p in ROSTER:
            users[p.email] = AuthUser(id=str(p.user_id), email=p.email, tenant_id=ids["tenant_id"], scopes=scopes, name=p.name)
        self.auth_state = AuthState(secret=self.secret, users=users)
        self.httpd = serve(self.auth_state, port=args.auth_port)
        auth = self.auth_state.base_url
        log("auth_started", url=auth)

        inline = redis is None
        env = {**os.environ, "APP_ENV": "test", "DATABASE_URL": stack._sqlalchemy_url(db), "DOCUMENT_STORE": "local",
               "DOCUMENT_ROOT": str(self.docs), "SUPABASE_JWT_SECRET": self.secret, "CORS_ORIGINS": self.web,
               "LOG_LEVEL": "INFO", "RATE_LIMIT_PER_MIN": "0", "PUBLIC_WEB_URL": self.web}
        for k in ("SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS", "AI_PROVIDER", "LLM_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            env.pop(k, None)
        if inline:
            env["JOBS_MODE"] = "inline"
            env.pop("REDIS_URL", None)
        else:
            env["REDIS_URL"] = redis
            env.pop("JOBS_MODE", None)

        api = self.spawn("api", [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", str(args.api_port)], env)
        wait_for(f"{self.api}/ready", "api", [api], 90)

        if inline:
            log("worker", mode="inline", note="no Redis: jobs run inside the API process")
        else:
            self.spawn("worker", [sys.executable, "-m", "celery", "-A", "worker.app:app", "worker", "-l", "INFO", "-P", "solo"], env)

        now = int(time.time())
        from fake_auth import sign_hs256
        token = sign_hs256({"sub": ids["user_id"], "aud": "authenticated", "role": "authenticated", "email": stack.DEMO_EMAIL,
                            "iat": now, "exp": now + 6 * 3600,
                            "app_metadata": {"provider": "email", "tenant_id": ids["tenant_id"], "scopes": [*scopes, "admin"]}}, self.secret)   # admin: this token may mint the collector key
        cid = provision_live(self.api, token, args.plc_port)
        collector_key = mint_collector_key(self.api, token)   # per run: held in memory, handed over by environment, never printed
        line_env = {**os.environ, "COLLECTOR_API_KEY": collector_key}
        self.spawn("sample-line", [sys.executable, str(HERE / "live_line.py"), "--api", self.api, "--connection", cid,
                                   "--state-dir", str(STATE / "collector"), "--port", str(args.plc_port)], line_env)

        web = None
        if not args.no_web:
            web_env = {**os.environ, "NEXT_PUBLIC_INGEST_URL": self.api, "NEXT_PUBLIC_SUPABASE_URL": auth,
                       "NEXT_PUBLIC_SUPABASE_ANON_KEY": stack.ANON_KEY, "NEXT_TELEMETRY_DISABLED": "1"}
            npx = shutil.which("npx") or shutil.which("npx.cmd") or "npx"
            web = self.spawn("web", [npx, "next", "dev", "-H", "localhost", "-p", str(args.web_port)], web_env, cwd=WEB)
            wait_for(f"{self.web}/login", "web", [web], args.web_timeout)

        deadline = time.monotonic() + args.live_timeout
        while not live_is_flowing(self.api, token, cid):
            if time.monotonic() > deadline:
                raise SystemExit("live data: the sample line connected but no values reached the API (see .dev/logs/sample-line.log)")
            for p in self.procs:
                if p.poll() is not None:
                    raise SystemExit(f"live data: a process exited with code {p.returncode} (see .dev/logs/)")
            time.sleep(2)
        log("ready", what="live data", connection=cid)
        info = {"web": self.web, "api": self.api, "auth": auth, "email": stack.DEMO_EMAIL, "connection": cid,
                "worker": "inline" if inline else "celery"}
        STATE.mkdir(exist_ok=True)
        (STATE / "stack.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        return info

    def stop(self) -> None:
        for p in reversed(self.procs):
            if p.poll() is None:
                if os.name == "nt":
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
        log("stopped")


def cmd_up(args) -> int:
    dev = Dev(args)
    try:
        info = dev.start()
        if args.headless:
            print("HEALTHY web=ok api=ok live-data=ok worker=" + info["worker"], flush=True)
            return 0
        print(f"""
Racklore is running (sample data, SIMULATED line).
  web      {info['web']}
  api      {info['api']}/docs
  sign in  open {info['web']}/login, enter {info['email']}, then run `make dev-link` for the one-time link
  logs     .dev/logs/*.log        stop: Ctrl-C (or `make dev-down` from another terminal)
""", flush=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        while all(p.poll() is None for p in dev.procs):
            time.sleep(1)
        dead = [p for p in dev.procs if p.poll() is not None]
        print(f"a process exited (code {dead[0].returncode}); see .dev/logs/", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        dev.stop()   # postgres/redis stay up between runs on purpose: `make dev-down` stops them


def cmd_link(args) -> int:
    f = STATE / "stack.json"
    if not f.exists():
        print("no running stack: run `make dev` first", file=sys.stderr)
        return 1
    info = json.loads(f.read_text(encoding="utf-8"))
    try:
        out = _http_json("GET", f"{info['auth']}/_test/magic-link?email={info['email']}")
    except urllib.error.HTTPError:
        print(f"no link yet: open {info['web']}/login and enter {info['email']} first", file=sys.stderr)
        return 1
    print(out["link"])
    return 0


def cmd_down(args) -> int:
    if shutil.which("docker") and not os.environ.get("DATABASE_URL"):
        subprocess.run(["docker", "compose", "-f", str(COMPOSE), "down"], check=False)
    print("postgres and redis stopped; stop `make dev` itself with Ctrl-C in its terminal")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    up = sub.add_parser("up")
    up.add_argument("--headless", action="store_true", help="wait until healthy, print HEALTHY, stop everything")
    up.add_argument("--no-web", action="store_true", help="skip the web app (API and live data only)")
    up.add_argument("--web-port", type=int, default=3000)
    up.add_argument("--api-port", type=int, default=8000)
    up.add_argument("--auth-port", type=int, default=9100)
    up.add_argument("--plc-port", type=int, default=4851)
    up.add_argument("--web-timeout", type=float, default=240.0)
    up.add_argument("--live-timeout", type=float, default=90.0)
    sub.add_parser("link")
    sub.add_parser("down")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        return 0 if envcheck.report(envcheck.run_checks()) else 1
    return {"up": cmd_up, "link": cmd_link, "down": cmd_down}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
