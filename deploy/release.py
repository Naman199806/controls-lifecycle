#!/usr/bin/env python3
"""Deploy and one-command rollback of the web and API to the previous release (brief 287).

    python deploy/release.py rollback                       # hosted staging: Render (API) + Netlify (web), the previous release
    python deploy/release.py rollback --dry-run             # say what would happen, change nothing
    python deploy/release.py rollback --backend docker      # the rehearsal stack (tests the same step in CI)
    python deploy/release.py deploy --backend docker --api-image IMG --web-image IMG --database-url URL

Hosted credentials come from the environment only (never arguments, never printed): RENDER_API_KEY, RENDER_SERVICE_ID,
NETLIFY_AUTH_TOKEN, NETLIFY_SITE_ID. Rolling back changes only which build serves traffic. The database is not touched:
migrations stay one release backwards-compatible (deploy/migration_check.py), so the previous build runs on the new schema.
Standard library only. Exit 0 only when both halves rolled back.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable

STATE = Path(os.environ.get("RELEASE_STATE", "deploy/.release-state.json"))
NETWORK_ARGS = ["--network", "host"]
CONTAINERS = {"api": "cl-api", "web": "cl-web"}


# ----------------------------------------------------------------------------------------------- hosted (Render + Netlify)
def http_json(method: str, url: str, token: str, body: dict | None = None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def previous_render_deploy(deploys: list[dict]) -> tuple[str, str]:
    """(current_id, previous_id) from Render's newest-first deploy list. Previous = the next deploy that went live."""
    items = [d.get("deploy", d) for d in deploys]
    went_live = [d for d in items if d.get("status") in ("live", "deactivated")]
    if len(went_live) < 2:
        raise SystemExit("no previous API release to roll back to (Render lists fewer than two deploys that went live)")
    return went_live[0]["id"], went_live[1]["id"]


def previous_netlify_deploy(deploys: list[dict], published_id: str) -> str:
    older = [d for d in deploys if d.get("id") != published_id and d.get("state") == "ready" and d.get("context", "production") == "production"]
    if not older:
        raise SystemExit("no previous web release to roll back to (Netlify has no other ready production deploy)")
    return older[0]["id"]


def rollback_hosted(env: dict, dry_run: bool, call: Callable = http_json) -> list[str]:
    log: list[str] = []
    missing = [k for k in ("RENDER_API_KEY", "RENDER_SERVICE_ID", "NETLIFY_AUTH_TOKEN", "NETLIFY_SITE_ID") if not env.get(k)]
    if missing:
        raise SystemExit("missing environment: " + ", ".join(missing))
    render = "https://api.render.com/v1/services/" + env["RENDER_SERVICE_ID"]
    cur, prev = previous_render_deploy(call("GET", render + "/deploys?limit=10", env["RENDER_API_KEY"]))
    log.append(f"api: deploy {cur} -> {prev}")
    site = call("GET", "https://api.netlify.com/api/v1/sites/" + env["NETLIFY_SITE_ID"], env["NETLIFY_AUTH_TOKEN"])
    published = (site.get("published_deploy") or {}).get("id", "")
    deploys = call("GET", f"https://api.netlify.com/api/v1/sites/{env['NETLIFY_SITE_ID']}/deploys?per_page=15", env["NETLIFY_AUTH_TOKEN"])
    prev_web = previous_netlify_deploy(deploys, published)
    log.append(f"web: deploy {published} -> {prev_web}")
    if dry_run:
        return log + ["dry run: nothing changed"]
    call("POST", render + "/rollback", env["RENDER_API_KEY"], {"deployId": prev})
    call("POST", f"https://api.netlify.com/api/v1/deploys/{prev_web}/restore", env["NETLIFY_AUTH_TOKEN"], {})
    return log + ["rolled back api and web"]


# ----------------------------------------------------------------------------------------------- docker (rehearsal)
REHEARSAL_TENANT_ID = "00000000-0000-4000-8000-000000000287"
REHEARSAL_USER_ID = "00000000-0000-4000-8000-000000000288"


def read_state(path: Path = STATE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def run_release(rel: dict, run: Callable) -> None:
    """Replace the api and web containers with the images in ``rel`` (host network; the database URL comes from rel)."""
    for name in CONTAINERS.values():
        run(["docker", "rm", "-f", name])
    run(["docker", "run", "-d", "--name", CONTAINERS["api"], *NETWORK_ARGS, "-e", f"DATABASE_URL={rel['database_url']}",
         "-e", "APP_ENV=dev",
         # The dev principal's tenant and user must be UUIDs: tenant sessions (/plants) cast both.
         "-e", f"DEV_TENANT_ID={REHEARSAL_TENANT_ID}", "-e", f"DEV_USER_ID={REHEARSAL_USER_ID}", rel["api_image"]])
    run(["docker", "run", "-d", "--name", CONTAINERS["web"], *NETWORK_ARGS, rel["web_image"]])


def deploy_docker(api_image: str, web_image: str, database_url: str, run: Callable, path: Path = STATE) -> dict:
    rel = {"api_image": api_image, "web_image": web_image, "database_url": database_url}
    run_release(rel, run)
    history = read_state(path) + [rel]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, indent=1), encoding="utf-8")
    return rel


def rollback_docker(run: Callable, path: Path = STATE, dry_run: bool = False) -> list[str]:
    history = read_state(path)
    if len(history) < 2:
        raise SystemExit("no previous release recorded; deploy at least twice first")
    cur, prev = history[-1], history[-2]
    log = [f"api: {cur['api_image']} -> {prev['api_image']}", f"web: {cur['web_image']} -> {prev['web_image']}"]
    if dry_run:
        return log + ["dry run: nothing changed"]
    run_release(prev, run)
    path.write_text(json.dumps(history[:-1], indent=1), encoding="utf-8")
    return log + ["rolled back api and web"]


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=cmd[1] != "rm", capture_output=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["deploy", "rollback"])
    ap.add_argument("--backend", choices=["hosted", "docker"], default="hosted")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--api-image")
    ap.add_argument("--web-image")
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    ns = ap.parse_args(argv)
    if ns.command == "deploy":
        if ns.backend != "docker" or not (ns.api_image and ns.web_image and ns.database_url):
            raise SystemExit("deploy is for the docker rehearsal: --backend docker --api-image --web-image --database-url (hosted deploys are the deploy-staging workflow)")
        deploy_docker(ns.api_image, ns.web_image, ns.database_url, _run)
        print(f"deployed {ns.api_image} and {ns.web_image}")
        return 0
    lines = rollback_hosted(dict(os.environ), ns.dry_run) if ns.backend == "hosted" else rollback_docker(_run, dry_run=ns.dry_run)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
