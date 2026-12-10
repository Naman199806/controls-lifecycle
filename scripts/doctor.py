"""Go-live doctor (brief 138): is the live stack ready? One line per check, pass or fail, with the exact fix.

    python scripts/doctor.py                       checks this process's environment (a .env file is read too)
    python scripts/doctor.py --api https://<api>   asks a running API (GET /admin/doctor) with the admin key in
                                                   the DOCTOR_API_KEY environment variable
    python scripts/doctor.py --new-admin-key       makes a platform admin key for the deploy workflow and the doctor

Exit code 0 only when every check passes. No value of any variable is ever printed: only names and "set" / "missing".
The --api mode uses the standard library only, so the deploy workflow can run it without installing the packages.
See docs/runbooks/go-live.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Optional

REPO = Path(__file__).resolve().parents[1]


def format_line(c: dict[str, Any]) -> str:
    """`PASS  name  detail` or `FAIL  name  detail  -> fix`."""
    head = f"{'PASS' if c.get('ok') else 'FAIL'}  {c.get('name', '?'):<34} {c.get('detail', '')}"
    if not c.get("ok") and c.get("fix"):
        head += f"\n      fix: {c['fix']}"
    return head


def print_report(checks: Iterable[dict[str, Any]], out=None) -> bool:
    out = out or sys.stdout
    checks = list(checks)
    failed = [c for c in checks if not c.get("ok")]
    for c in checks:
        print(format_line(c), file=out)
    print("", file=out)
    if failed:
        print(f"{len(failed)} of {len(checks)} checks failed. Fix them top to bottom, then run the doctor again.", file=out)
    else:
        print(f"All {len(checks)} checks pass. The stack is ready to go live.", file=out)
    return not failed


def _load_dotenv(path: Path, env: dict[str, str]) -> None:
    """Minimal .env reader (KEY=VALUE lines); the process environment wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
        env.setdefault(k, v)


def run_local(env_file: Optional[Path]) -> list[dict[str, Any]]:
    try:
        from api.routes.doctor import run_doctor
    except ImportError:
        print("The API package is not installed here. Either install it (pip install -e services/api and the packages),"
              " or ask the running API: python scripts/doctor.py --api https://<your-api>", file=sys.stderr)
        raise SystemExit(2)
    env = dict(os.environ)
    if env_file is not None:
        _load_dotenv(env_file, env)
    os.environ.update({k: v for k, v in env.items() if k not in os.environ})  # the storage probe reads os.environ
    return [r.as_dict() for r in run_doctor(env, migrations_dir=REPO / "db" / "migrations")]


def run_remote(api: str, key: Optional[str], timeout: float = 90.0) -> list[dict[str, Any]]:
    """GET <api>/admin/doctor. A free Render service may take about a minute to wake up, hence the long timeout."""
    if not key:
        return [{"key": "doctor_key", "name": "admin key", "ok": False, "detail": "DOCTOR_API_KEY is missing",
                 "fix": "Set DOCTOR_API_KEY to the platform admin key (python scripts/doctor.py --new-admin-key)."}]
    url = api.rstrip("/") + "/admin/doctor"
    req = urllib.request.Request(url, headers={"X-API-Key": key, "Accept": "application/json",
                                               "User-Agent": "racklore-doctor"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        fix = {401: "The API does not know this key: paste the JSON line from --new-admin-key into API_KEYS_JSON on "
                    "Render, and use the matching key.",
               403: "The key is known but has no admin scope: make one with --new-admin-key.",
               404: "This API has no /admin/doctor yet: deploy the current main branch."}.get(exc.code,
              "Open the API's logs on Render for this request.")
        return [{"key": "doctor_call", "name": "doctor endpoint", "ok": False,
                 "detail": f"the API answered HTTP {exc.code}", "fix": fix}]
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return [{"key": "doctor_call", "name": "doctor endpoint", "ok": False,
                 "detail": f"the API did not answer ({type(exc).__name__})",
                 "fix": "Check the API URL and that the Render service is live (Render > your service > Events)."}]
    checks = body.get("checks") if isinstance(body, dict) else None
    if not isinstance(checks, list):
        return [{"key": "doctor_call", "name": "doctor endpoint", "ok": False, "detail": "the answer was not a report",
                 "fix": "Check that --api points at the API, not at the web site."}]
    return checks


def new_admin_key() -> int:
    key = "rk_admin_" + secrets.token_urlsafe(32)
    entry = [{"hash": hashlib.sha256(key.encode("utf-8")).hexdigest(), "tenant_id": "default",
              "scopes": ["admin"], "name": "go-live doctor"}]
    print("A new platform admin key. It is shown once, here only; nothing is saved.\n")
    print("1. GitHub > Settings > Environments > staging > Add secret, name STAGING_ADMIN_API_KEY, value:")
    print(f"   {key}\n")
    print("2. Render > your service > Environment, variable API_KEYS_JSON, value (a hash, not the key):")
    print(f"   {json.dumps(entry)}\n")
    print("Then run: DOCTOR_API_KEY=<the key> python scripts/doctor.py --api https://<your-api>")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Check that the live stack is ready, one line per check.")
    ap.add_argument("--api", help="ask a running API instead of checking this environment")
    ap.add_argument("--env-file", type=Path, default=REPO / ".env", help="extra KEY=VALUE file for local mode")
    ap.add_argument("--json", action="store_true", help="print the checks as JSON (names and results only)")
    ap.add_argument("--new-admin-key", action="store_true", help="make a platform admin key and its API_KEYS_JSON line")
    args = ap.parse_args(argv)
    if args.new_admin_key:
        return new_admin_key()
    checks = run_remote(args.api, os.environ.get("DOCTOR_API_KEY")) if args.api else run_local(args.env_file)
    if args.json:
        print(json.dumps({"ok": all(c.get("ok") for c in checks), "checks": checks}, indent=2))
        return 0 if all(c.get("ok") for c in checks) else 1
    return 0 if print_report(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
