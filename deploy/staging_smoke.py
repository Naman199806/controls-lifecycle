#!/usr/bin/env python3
"""Smoke test of the top 10 routes of a deployed release (brief 287). Standard library only, read-only, no AI.

    python deploy/staging_smoke.py --api http://localhost:8000 --web http://localhost:3000

Three API routes and seven web pages. A page counts as up when it answers 200, or sends the visitor to sign in
(3xx) when sign-in is on. The API list route may answer 401/403 for the same reason. A 5xx or no answer is a failure.
Redirects are not followed. Response bodies and credentials are never printed. Exit 0 only when all ten pass.
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

API_ROUTES = [("/health", (200,)), ("/ready", (200,)), ("/plants", (200, 401, 403))]
WEB_ROUTES = [(p, (200, 301, 302, 303, 307, 308)) for p in ("/", "/login", "/plants", "/lines", "/machines", "/my-work", "/reports")]


@dataclass
class Check:
    where: str
    path: str
    status: int
    ok: bool


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def fetch(url: str, timeout: float = 20.0) -> int:
    """HTTP status, or 0 when nothing answered."""
    try:
        with urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(url, headers={"User-Agent": "deploy-smoke"}), timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def run(api: str, web: str, wait: float = 0.0, get=fetch, sleep=time.sleep, clock=time.monotonic) -> list[Check]:
    targets = [("api", api.rstrip("/"), API_ROUTES), ("web", web.rstrip("/"), WEB_ROUTES)]
    deadline = clock() + wait
    results: list[Check] = []
    for where, base, routes in targets:
        for path, accepted in routes:
            while True:
                status = get(base + path)
                if status in accepted or clock() >= deadline:  # only the wait window retries: a cold service needs time
                    break
                sleep(3)
            results.append(Check(where, path, status, status in accepted))
    return results


def render(results: list[Check]) -> str:
    lines = [f"{'PASS' if c.ok else 'FAIL'} {c.where:<3} {c.path:<10} {c.status or 'no answer'}" for c in results]
    return "\n".join(lines + [f"{sum(c.ok for c in results)}/{len(results)} routes up"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", required=True)
    ap.add_argument("--web", required=True)
    ap.add_argument("--wait", type=float, default=0.0, help="seconds to keep retrying a route (a sleeping service wakes slowly)")
    ns = ap.parse_args(argv)
    results = run(ns.api, ns.web, ns.wait)
    print(render(results))
    return 0 if all(c.ok for c in results) else 1


if __name__ == "__main__":
    sys.exit(main())
