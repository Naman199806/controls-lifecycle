"""The real Copia adapter: documented GETs only (see endpoints.py), bounded retries and limits.

    client = CopiaClient(token, org="acme", base_url="https://app.copia.io")
    objects = client.list_objects()                       # repos + DeviceLink devices, to map to machines
    revs = client.new_revisions(obj, last_seen="ab12...")  # new backups / commits since the last sync

Device revisions: the latest finished job run of the device's project (``job_runs``), its program files
(``job_runs/{id}/files``, converted first, raw as fallback) and the commit it made (``commits?sha=``) for
message, author and link. Repo revisions: ``commits?since=`` (no file download is documented for a commit).
"""
from __future__ import annotations

import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional

from .endpoints import API_PREFIX, FINISHED_RUN_STATUSES, PAGE_LIMIT
from .errors import (
    CopiaAuthError, CopiaError, CopiaInvalidResponse, CopiaLimitError, CopiaRateLimited, CopiaRequestError,
    CopiaUnavailable,
)
from .models import CopiaObject, CopiaRevision
from .program import extract_program
from .transport import HttpRequest, ParamValue, Transport, UrllibTransport, check_base_url, check_read_only

MAX_PAGES = 200               # per listing per sync
MAX_OBJECTS = 5000            # repos + devices read for mapping
MAX_COMMITS = 200             # commits of one repo read in one sync
NO_PROGRAM_REPO = ("Copia's API documents no file download for a commit; link the DeviceLink device to bring in "
                   "program files")


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff (base * 2**attempt, capped). 429 honours Retry-After up to a cap."""
    max_retries: int = 4
    base_s: float = 1.0
    cap_s: float = 30.0
    max_retry_after_s: float = 120.0

    def delay(self, attempt: int, retry_after: Optional[str] = None) -> float:
        if retry_after:
            try:
                return max(0.0, min(self.max_retry_after_s, float(retry_after)))
            except ValueError:
                pass
        return min(self.cap_s, self.base_s * (2 ** attempt))


def check_org(org: Optional[str]) -> str:
    org = (org or "").strip()
    if not org or len(org) > 100 or any(c in org for c in "/?#%\\ "):
        raise CopiaRequestError("enter your Copia organization name (as in your Copia address)",
                                details={"field": "org"})
    return org


def parse_time(value: Any) -> Optional[datetime]:
    """RFC 3339 text, or a Unix timestamp (seconds; milliseconds when very large) -> aware UTC."""
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        secs = value / 1000.0 if value > 1e11 else float(value)
        return datetime.fromtimestamp(secs, tz=timezone.utc)
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return None


class CopiaClient:
    kind = "copia"

    def __init__(self, token: str, *, org: str, base_url: Optional[str] = None,
                 transport: Optional[Transport] = None, retry: RetryPolicy = RetryPolicy(),
                 sleep: Callable[[float], None] = time.sleep, max_pages: int = MAX_PAGES,
                 max_objects: int = MAX_OBJECTS):
        if not token or not token.strip():
            raise CopiaAuthError("the Copia token is empty", details={"field": "token"})
        self.base_url = check_base_url(base_url)
        self.org = check_org(org)
        self._headers = {"Authorization": f"Bearer {token.strip()}"}
        self._transport = transport or UrllibTransport()
        self._retry, self._sleep = retry, sleep
        self.max_pages, self.max_objects = max_pages, max_objects
        self.requests = 0

    def __repr__(self) -> str:  # never shows the token
        return f"CopiaClient(base_url={self.base_url!r}, org={self.org!r})"

    # ---- plumbing ----------------------------------------------------------------------------

    def _url(self, *parts: str) -> str:
        quoted = "/".join(urllib.parse.quote(p, safe="") for p in parts)
        return f"{self.base_url}{API_PREFIX}/orgs/{urllib.parse.quote(self.org, safe='')}/{quoted}"

    def _send(self, url: str, params: Optional[Mapping[str, ParamValue]] = None, *, binary: bool = False,
              allow_404: bool = False) -> Any:
        req = HttpRequest("GET", url, params=dict(params or {}), headers=self._headers, binary=binary)
        check_read_only(req)
        attempt = 0
        while True:
            try:
                self.requests += 1
                resp = self._transport.send(req)
            except CopiaUnavailable:
                if attempt >= self._retry.max_retries:
                    raise
                self._sleep(self._retry.delay(attempt))
                attempt += 1
                continue
            if 200 <= resp.status < 300:
                return resp.body
            if resp.status == 404 and allow_404:
                return None
            if resp.status in (401, 403):
                raise CopiaAuthError(f"Copia refused the token (HTTP {resp.status}); check it has repository, site, "
                                     "project and job read access", details={"status": resp.status})
            if not (resp.status == 429 or resp.status >= 500):
                raise CopiaRequestError(f"Copia refused the request (HTTP {resp.status})", details={"status": resp.status})
            if attempt >= self._retry.max_retries:
                err = CopiaRateLimited if resp.status == 429 else CopiaUnavailable
                raise err(f"Copia still answers HTTP {resp.status} after {attempt} retries",
                          details={"status": resp.status, "retries": attempt})
            headers = {k.lower(): v for k, v in (resp.headers or {}).items()}
            self._sleep(self._retry.delay(attempt, headers.get("retry-after") if resp.status == 429 else None))
            attempt += 1

    @staticmethod
    def _data(body: Any, what: str) -> tuple[list[dict], Optional[int]]:
        if isinstance(body, list):                       # spec: a few endpoints return a plain array
            items, total = body, None
        elif isinstance(body, Mapping):
            items, total = body.get("data") or [], body.get("total_count")
        else:
            raise CopiaInvalidResponse(f"{what}: expected a JSON object", details={"resource": what})
        if not isinstance(items, list) or not all(isinstance(x, Mapping) for x in items):
            raise CopiaInvalidResponse(f"{what}: 'data' is not a list of objects", details={"resource": what})
        return [dict(x) for x in items], (int(total) if isinstance(total, int) else None)

    def _pages(self, url: str, what: str, params: Optional[Mapping[str, ParamValue]] = None,
               max_items: Optional[int] = None) -> list[dict]:
        out: list[dict] = []
        cap = max_items or self.max_objects
        for page in range(1, self.max_pages + 1):
            body = self._send(url, {**dict(params or {}), "page": str(page), "limit": str(PAGE_LIMIT)})
            items, total = self._data(body, what)
            out.extend(items)
            if len(out) > cap:
                raise CopiaLimitError(f"Copia {what}: more than one sync reads", details={"resource": what, "max": cap})
            if not items or len(items) < PAGE_LIMIT or (total is not None and len(out) >= total):
                return out
        raise CopiaLimitError(f"Copia {what}: more pages than one sync reads",
                              details={"resource": what, "max_pages": self.max_pages})

    # ---- reads -------------------------------------------------------------------------------

    def list_repos(self) -> list[dict]:
        return self._pages(self._url("repos"), "repos")

    def list_sites(self) -> list[dict]:
        return self._pages(self._url("sites"), "sites")

    def list_devices(self, site: str) -> list[dict]:
        return self._pages(self._url("sites", site, "devices"), "devices")

    def list_objects(self) -> list[CopiaObject]:
        repos = [r for r in self.list_repos() if not r.get("is_archived")]
        repo_names = {r.get("id"): r.get("name") for r in repos}
        out = [CopiaObject(kind="repo", ref=f"repo:{r['name']}", name=str(r["name"]), repo_name=str(r["name"]),
                           description=r.get("description") or None)
               for r in repos if r.get("name")]
        for site in self.list_sites():
            site_name = site.get("name")
            if not site_name:
                continue
            for d in self.list_devices(str(site_name)):
                if d.get("id") is None or not d.get("name"):
                    continue
                proj = d.get("project") or {}
                out.append(CopiaObject(
                    kind="device", ref=f"device:{site_name}/{d['id']}", name=str(d["name"]), site=str(site_name),
                    project_id=proj.get("id"), repo_name=repo_names.get(proj.get("repo_id")),
                    description=d.get("description") or None,
                    detail={k: v for k, v in {"type": d.get("type"), "name_in_project": d.get("name_in_project"),
                                              "project": proj.get("name"), "criticality": d.get("criticality")}.items()
                            if v}))
                if len(out) > self.max_objects:
                    raise CopiaLimitError("Copia: more repositories and devices than one sync reads",
                                          details={"max": self.max_objects})
        return out

    def commit(self, repo: str, sha: str) -> Optional[dict]:
        body = self._send(self._url("repos", repo, "commits"), {"sha": sha, "limit": "1"}, allow_404=True)
        if body is None:
            return None
        items, _ = self._data(body, "commits")
        return items[0] if items and items[0].get("sha") == sha else None

    def latest_run(self, site: str, project_id: int) -> Optional[dict]:
        body = self._send(self._url("sites", site, "job_runs"), {
            "projectId": str(project_id), "status": list(FINISHED_RUN_STATUSES), "orderByField": "ended_at",
            "orderByDirection": "desc", "page": "1", "limit": "1"})
        items, _ = self._data(body, "job_runs")
        return items[0] if items else None

    def run_files(self, site: str, run_id: str, *, convert: bool) -> Optional[bytes]:
        params = {"convert": "true"} if convert else {}
        body = self._send(self._url("sites", site, "job_runs", run_id, "files"), params, binary=True, allow_404=True)
        if body is not None and not isinstance(body, (bytes, bytearray)):
            raise CopiaInvalidResponse("job run files: expected a ZIP file", details={"resource": "files"})
        return bytes(body) if body is not None else None

    def new_revisions(self, obj: CopiaObject, last_seen: Optional[str],
                      since: Optional[datetime] = None) -> list[CopiaRevision]:
        if obj.kind == "device":
            rev = self._device_revision(obj, last_seen)
            return [rev] if rev else []
        return self._repo_revisions(obj, last_seen, since)

    def _device_revision(self, obj: CopiaObject, last_seen: Optional[str]) -> Optional[CopiaRevision]:
        if not obj.site or obj.project_id is None:
            return None
        run = self.latest_run(obj.site, int(obj.project_id))
        if not run or run.get("id") is None:
            return None
        run_id = str(run["id"])
        sha = run.get("auto_commit_sha") or run.get("default_branch_sha") or ""
        revision = sha or f"run:{run_id}"
        if revision == last_seen:
            return None
        proj = run.get("project") or (run.get("job") or {}).get("project") or {}
        repo = proj.get("repo_name") or obj.repo_name
        info = self.commit(repo, sha) if (repo and sha) else None
        message, author, at, url = _commit_fields(info)
        at = at or parse_time(run.get("ended_at"))
        program, skipped = None, None
        for convert in (True, False):
            blob = self.run_files(obj.site, run_id, convert=convert)
            if blob is None:
                continue
            program, names = extract_program(blob)
            if program:
                break
            skipped = f"no .L5X file in the backup ({len(names)} files)"
        if program is None and skipped is None:
            skipped = "the job run has no output yet"
        return CopiaRevision(object_ref=obj.ref, revision=revision, message=message, author=author, committed_at=at,
                             url=url, job_run_id=run_id, program=program, skipped=None if program else skipped)

    def _repo_revisions(self, obj: CopiaObject, last_seen: Optional[str],
                        since: Optional[datetime]) -> list[CopiaRevision]:
        repo = obj.repo_name or obj.name
        params: dict[str, ParamValue] = {}
        if last_seen is None and since is None:           # first sync: the head commit is the baseline
            items, _ = self._data(self._send(self._url("repos", repo, "commits"), {"page": "1", "limit": "1"}),
                                  "commits")
            items = items[:1]
        else:
            if since is not None:
                params["since"] = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            items = self._pages(self._url("repos", repo, "commits"), "commits", params, max_items=MAX_COMMITS)
        out: list[CopiaRevision] = []
        for c in items:                                   # newest first; stop at the last one we saw
            if c.get("sha") == last_seen:
                break
            if not c.get("sha"):
                continue
            message, author, at, url = _commit_fields(c)
            out.append(CopiaRevision(object_ref=obj.ref, revision=str(c["sha"]), message=message, author=author,
                                     committed_at=at, url=url, skipped=NO_PROGRAM_REPO))
        return list(reversed(out))


def _commit_fields(c: Optional[Mapping[str, Any]]) -> tuple[Optional[str], Optional[str], Optional[datetime], Optional[str]]:
    if not c:
        return None, None, None, None
    inner = c.get("commit") or {}
    who = inner.get("author") or {}
    user = c.get("author") or {}
    author = who.get("name") or user.get("full_name") or user.get("login") or None
    message = (inner.get("message") or "").strip() or None
    return message, author, parse_time(who.get("date")), c.get("html_url") or None


__all__ = ["MAX_COMMITS", "MAX_OBJECTS", "MAX_PAGES", "NO_PROGRAM_REPO", "CopiaClient", "CopiaError", "RetryPolicy",
           "check_org", "parse_time"]
