"""Every Copia endpoint this connector may call, and nothing else. Read-only by construction.

Source: Copia's published API specification, "Copia API" v1.9.0 (OpenAPI 3.1), linked from
https://docs.copia.io/docs/devicelink/additional-features/copia-api as the technical documentation:

* viewer: https://app.copia.io/public/api/v1/index
* spec:   https://app.copia.io/public/api/spec.json   (the file the viewer loads)

Facts taken from that spec (read 2026-12-08), quoted in docs/integrations/copia.md:

* All endpoints are prefixed with ``/public/api/v1`` on "the URL of your Copia instance"
  (``https://app.copia.io`` for Copia's cloud).
* Auth: ``Authorization: Bearer {token}`` with a Personal Access Token or Application Token. A token has
  scopes; we need only ``repository read``, ``site read``, ``project read`` and ``job read``.
* Paging: ``page`` (1-based) and ``limit`` (default 30, capped at 50); responses are
  ``{"data": [...], "total_count": n}``.
* Rate limit: 400 requests/minute per user, burst 40; 429 carries ``Retry-After: <seconds>``.
* The API is available to Copia Enterprise customers.

Anything not listed here is not called. Copia's API also has writes (create repo, create job run,
webhooks...): they are deliberately absent, and `check_read_only` refuses any request that is not
one of the GETs below.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SPEC_URL = "https://app.copia.io/public/api/spec.json"
DOC_URL = "https://app.copia.io/public/api/v1/index"
OVERVIEW_URL = "https://docs.copia.io/docs/devicelink/additional-features/copia-api"
SPEC_VERSION = "1.9.0"

DEFAULT_BASE_URL = "https://app.copia.io"
API_PREFIX = "/public/api/v1"
PAGE_LIMIT = 50                 # spec: "limit is capped at 50 items per page"
RATE_LIMIT_PER_MIN = 400        # spec: per-user rolling window


@dataclass(frozen=True)
class Endpoint:
    name: str
    method: str
    path: str              # template after API_PREFIX, as in the spec
    scope: str             # "Required token scope" in the spec
    summary: str           # the spec's summary line

    @property
    def pattern(self) -> re.Pattern[str]:
        return re.compile("^" + re.sub(r"\\\{[A-Za-z]+\\\}", r"[^/]+", re.escape(self.path)) + "$")


ENDPOINTS: dict[str, Endpoint] = {e.name: e for e in (
    Endpoint("list_repos", "GET", "/orgs/{org}/repos", "repository read",
             "List all the repositories for an organization"),
    Endpoint("list_commits", "GET", "/orgs/{org}/repos/{repo}/commits", "repository read",
             "List commits for a repository"),
    Endpoint("list_sites", "GET", "/orgs/{org}/sites", "site read", "List sites for an organization"),
    Endpoint("list_devices", "GET", "/orgs/{org}/sites/{siteName}/devices", "project read",
             "List Devices for a site in an organization"),
    Endpoint("list_job_runs", "GET", "/orgs/{org}/sites/{siteName}/job_runs", "job read",
             "List Job Runs for a site in an organization"),
    Endpoint("job_run_files", "GET", "/orgs/{org}/sites/{siteName}/job_runs/{jobRunId}/files", "job read",
             "Download raw or converted backup files from a job run"),
)}

#: Job run statuses that carry a finished backup (spec enum for the `status` filter).
FINISHED_RUN_STATUSES = ("successful", "modified")


def endpoint_for(method: str, path: str) -> Endpoint | None:
    """The documented read a request maps to, or None. `path` is after API_PREFIX."""
    for e in ENDPOINTS.values():
        if e.method == method and e.pattern.match(path):
            return e
    return None


__all__ = ["API_PREFIX", "DEFAULT_BASE_URL", "DOC_URL", "ENDPOINTS", "FINISHED_RUN_STATUSES", "OVERVIEW_URL",
           "PAGE_LIMIT", "RATE_LIMIT_PER_MIN", "SPEC_URL", "SPEC_VERSION", "Endpoint", "endpoint_for"]
