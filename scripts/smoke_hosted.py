#!/usr/bin/env python3
"""Smoke test for a hosted API (brief 172). Standard library only; read-only; no AI.

    python scripts/smoke_hosted.py --base-url https://<api>.onrender.com --origin https://<site>.netlify.app
    SMOKE_API_KEY=<test tenant key> python scripts/smoke_hosted.py --base-url ... --origin ...

Checks, in order (each prints PASS, FAIL or SKIP and a plain reason):
  health  GET /health answers 200 {"status":"ok"}. Waits up to --wait seconds: a free Render service
          takes about a minute to wake.
  ready   GET /ready answers 200 (database, jobs and the rest are up).
  auth    GET <read-path> with no credentials is refused (401 or 403). Proves sign-in is switched on.
  read    GET <read-path> with the test tenant's key answers 200 and a JSON body. SKIPPED, and said so,
          when no key is given. The key is read from the SMOKE_API_KEY environment variable only
          (never a command-line argument, so it stays out of shell history and process lists).
  cors    A browser preflight from --origin is allowed, and one from a made-up origin is not.

Exit code 0 only when nothing failed. On failure the last line says which check and what to do.
The key and the response bodies are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

STRANGER_ORIGIN = "https://not-allowed.example.invalid"
DEFAULT_READ_PATH = "/plants"


@dataclass
class Result:
    name: str
    status: str  # PASS | FAIL | SKIP
    detail: str
    fix: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # a redirect is an answer in itself; do not follow it
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _request(method: str, url: str, headers: Optional[dict] = None, timeout: float = 20.0):
    """Returns (status, headers, body_bytes). status 0 means no answer at all (reason in body)."""
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers.items()), r.read(65536)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read(65536)
    except Exception as e:  # DNS, refused, timeout, TLS
        return 0, {}, type(e).__name__.encode()


def _lower(h: dict) -> dict:
    return {k.lower(): v for k, v in h.items()}


def check_health(base: str, wait: float, sleep: Callable[[float], None] = time.sleep) -> Result:
    deadline = time.monotonic() + wait
    last = "no answer"
    while True:
        status, _, body = _request("GET", base + "/health")
        if status == 200:
            try:
                if json.loads(body).get("status") == "ok":
                    return Result("health", "PASS", "GET /health answered ok")
            except ValueError:
                pass
            last = "HTTP 200 but not the API's {\"status\":\"ok\"} (wrong URL?)"
        elif status == 0:
            last = f"no answer ({body.decode()})"
        else:
            last = f"HTTP {status}"
        if time.monotonic() >= deadline:
            return Result("health", "FAIL", f"GET /health: {last} after waiting {int(wait)} s",
                          "Check the base URL, and that the Render service is live (Render > Events).")
        sleep(5)


def check_ready(base: str) -> Result:
    status, _, body = _request("GET", base + "/ready")
    if status == 200:
        return Result("ready", "PASS", "GET /ready answered ready")
    if status == 503:
        try:
            failing = ", ".join(json.loads(body).get("failing", []))
        except ValueError:
            failing = "unknown"
        return Result("ready", "FAIL", f"/ready says not ready: failing {failing}",
                      "Open the Render logs; run python scripts/doctor.py --api <url>.")
    return Result("ready", "FAIL", f"GET /ready: HTTP {status}", "Check the base URL.")


def check_auth(base: str, read_path: str) -> Result:
    status, _, _ = _request("GET", base + read_path)
    if status in (401, 403):
        return Result("auth", "PASS", f"{read_path} without credentials is refused (HTTP {status})")
    if status == 200:
        return Result("auth", "FAIL", f"{read_path} answered 200 with no credentials: tenant data is open",
                      "APP_ENV must be staging or prod, never dev, and a JWKS URL or JWT secret must be set. "
                      "Suspend the service until fixed.")
    return Result("auth", "FAIL", f"{read_path} without credentials: HTTP {status}, expected 401",
                  "Check the base URL and --read-path.")


def check_read(base: str, read_path: str, key: Optional[str]) -> Result:
    if not key:
        return Result("read", "SKIP", "no SMOKE_API_KEY set: read check not run",
                      "Set SMOKE_API_KEY to a test tenant's key to run it.")
    status, _, body = _request("GET", base + read_path, {"X-API-Key": key})
    if status == 200:
        try:
            json.loads(body)
        except ValueError:
            return Result("read", "FAIL", f"{read_path} answered 200 but not JSON", "Check --read-path.")
        return Result("read", "PASS", f"{read_path} with the test key answered 200")
    if status in (401, 403):
        return Result("read", "FAIL", f"{read_path} refused the test key (HTTP {status})",
                      "The key is wrong, revoked, or lacks the plant:read scope.")
    return Result("read", "FAIL", f"{read_path} with the test key: HTTP {status}",
                  "Run python scripts/doctor.py --api <url>; the database may be down.")


def _preflight(base: str, origin: str, read_path: str):
    status, h, _ = _request("OPTIONS", base + read_path, {
        "Origin": origin, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type"})
    return status, _lower(h).get("access-control-allow-origin")


def check_cors(base: str, origin: str, read_path: str) -> Result:
    status, allowed = _preflight(base, origin, read_path)
    if allowed not in (origin,):
        return Result("cors", "FAIL", f"preflight from {origin}: not allowed (HTTP {status})",
                      "CORS_ORIGINS on Render must be exactly the site URL: https, no trailing slash. Redeploy after.")
    _, stranger = _preflight(base, STRANGER_ORIGIN, read_path)
    if stranger in ("*", STRANGER_ORIGIN):
        return Result("cors", "FAIL", "preflight from an unknown origin was allowed",
                      "CORS_ORIGINS must list the site URL, never *.")
    return Result("cors", "PASS", f"{origin} is allowed; an unknown origin is not")


def run(base: str, origin: str, key: Optional[str], read_path: str = DEFAULT_READ_PATH,
        wait: float = 90.0) -> list[Result]:
    base = base.rstrip("/")
    results = [check_health(base, wait)]
    if results[0].status == "FAIL":
        return results
    results += [check_ready(base), check_auth(base, read_path), check_read(base, read_path, key),
                check_cors(base, origin.rstrip("/"), read_path)]
    return results


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Smoke test for a hosted API")
    p.add_argument("--base-url", required=True, help="the API URL, e.g. https://<api>.onrender.com")
    p.add_argument("--origin", required=True, help="the web site URL (Netlify), for the CORS check")
    p.add_argument("--read-path", default=DEFAULT_READ_PATH, help="a read-only tenant route (default /plants)")
    p.add_argument("--wait", type=float, default=90.0, help="seconds to wait for a sleeping service")
    a = p.parse_args(argv)
    if not a.base_url.startswith(("http://", "https://")):
        print("FAIL base-url: must start with https://")
        return 2
    results = run(a.base_url, a.origin, os.environ.get("SMOKE_API_KEY") or None, a.read_path, a.wait)
    for r in results:
        print(f"{r.status:<4} {r.name:<7} {r.detail}")
    failed = [r for r in results if r.status == "FAIL"]
    if failed:
        print(f"\nSMOKE FAILED at '{failed[0].name}': {failed[0].detail}. Fix: {failed[0].fix}")
        return 1
    skipped = sum(r.status == "SKIP" for r in results)
    print(f"\nSMOKE OK: {len(results) - skipped} passed" + (f", {skipped} skipped" if skipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
