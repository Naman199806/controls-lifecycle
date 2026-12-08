"""Fakes for tests and demos. No network.

* `FakeCopiaServer` is a Transport that answers the documented reads from in-memory state, in the
  spec's response shapes (``{"data": [...], "total_count": n}``, a ZIP for job run files). Drive the
  real `CopiaClient` with it, so tests exercise the same parsing as production:

      server = FakeCopiaServer(org="acme")
      dev = server.add_device("Line 1", "Filler 3 PLC")
      server.backup(dev, l5x_bytes, message="Raise jam timer", author="Dana Ortiz")
      client = server.client()

* Every request is kept in `sent`; a request that is not a documented read raises before it is kept.
"""
from __future__ import annotations

import hashlib
import io
import json
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .client import CopiaClient
from .endpoints import endpoint_for
from .transport import HttpRequest, HttpResponse, api_path, check_read_only

FAKE_BASE_URL = "https://copia.fake.example"
FAKE_TOKEN = "fake-copia-token-never-logged"


@dataclass
class _Device:
    id: int
    site: str
    name: str
    project_id: int
    repo_id: int
    repo_name: str
    type: str = "rockwell_plc"


@dataclass
class _Run:
    id: int
    project_id: int
    repo_name: str
    sha: str
    ended_at: int
    files: dict[str, bytes] = field(default_factory=dict)        # converted output
    status: str = "successful"


class FakeCopiaServer:
    def __init__(self, org: str = "acme", *, token: str = FAKE_TOKEN, start: Optional[datetime] = None):
        self.org, self.token = org, token
        self.sites: list[str] = []
        self.repos: list[dict[str, Any]] = []
        self.devices: list[_Device] = []
        self.commits: dict[str, list[dict[str, Any]]] = {}             # repo -> newest first
        self.runs: list[_Run] = []
        self.sent: list[HttpRequest] = []
        self.fail: list[int] = []
        self._clock = start or datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
        self._ids = 100

    # ---- state ---------------------------------------------------------------------------------

    def _next(self) -> int:
        self._ids += 1
        return self._ids

    def _tick(self) -> datetime:
        self._clock += timedelta(hours=1)
        return self._clock

    def add_repo(self, name: str, description: str = "") -> dict[str, Any]:
        repo = {"id": self._next(), "name": name, "full_name": f"{self.org}/{name}", "description": description,
                "default_branch": "main", "is_archived": False, "topics": []}
        self.repos.append(repo)
        self.commits.setdefault(name, [])
        return repo

    def add_device(self, site: str, name: str, *, repo: Optional[str] = None, type: str = "rockwell_plc") -> _Device:
        if site not in self.sites:
            self.sites.append(site)
        repo_name = repo or name.lower().replace(" ", "-")
        r = next((x for x in self.repos if x["name"] == repo_name), None) or self.add_repo(repo_name)
        d = _Device(id=self._next(), site=site, name=name, project_id=self._next(), repo_id=r["id"],
                    repo_name=repo_name, type=type)
        self.devices.append(d)
        return d

    def commit(self, repo: str, message: str, author: str, files: Optional[dict[str, bytes]] = None) -> str:
        at = self._tick()
        seed = f"{repo}|{message}|{at.isoformat()}|" + "|".join(sorted((files or {}).keys()))
        sha = hashlib.sha1(seed.encode()).hexdigest()           # noqa: S324 - a fake commit id, not security
        login = author.lower().replace(" ", ".")
        self.commits.setdefault(repo, []).insert(0, {
            "sha": sha, "html_url": f"{FAKE_BASE_URL}/{self.org}/{repo}/commit/{sha}",
            "url": f"{FAKE_BASE_URL}/public/api/v1/orgs/{self.org}/repos/{repo}/git/commits/{sha}",
            "author": {"login": login, "full_name": author, "id": self._next()},
            "committer": {"login": login, "full_name": author},
            "commit": {"message": message, "author": {"name": author, "email": f"{login}@example.com",
                                                      "date": at.isoformat().replace("+00:00", "Z")},
                       "committer": {"name": author, "date": at.isoformat().replace("+00:00", "Z")}},
            "files": [{"filename": n} for n in sorted(files or {})], "parents": []})
        return sha

    def backup(self, device: _Device, program: bytes, *, message: str, author: str,
               filename: str = "Controller.L5X", extra: Optional[dict[str, bytes]] = None) -> _Run:
        """A DeviceLink backup that found a change: a commit in the device's repo and a finished job run."""
        files = {filename: program, **(extra or {})}
        sha = self.commit(device.repo_name, message, author, files)
        run = _Run(id=self._next(), project_id=device.project_id, repo_name=device.repo_name, sha=sha,
                   ended_at=int(self._clock.timestamp()), files=files)
        self.runs.append(run)
        return run

    def client(self, **kw: Any) -> CopiaClient:
        return CopiaClient(self.token, org=self.org, base_url=FAKE_BASE_URL, transport=self, sleep=lambda _s: None, **kw)

    # ---- transport -----------------------------------------------------------------------------

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        self.sent.append(request)
        if self.fail:
            return HttpResponse(self.fail.pop(0), {"Retry-After": "0"}, {"message": "synthetic failure"})
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return HttpResponse(403, {}, {"message": "Forbidden"})
        path = api_path(request.url)
        endpoint = endpoint_for("GET", path)
        assert endpoint is not None                                    # check_read_only guarantees it
        parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")]
        if parts[1] != self.org:
            return HttpResponse(404, {}, {"message": "organization not found"})
        p = request.params
        name = endpoint.name
        if name == "list_repos":
            return self._page([r for r in self.repos], p)
        if name == "list_sites":
            return self._page([{"id": i + 1, "name": s} for i, s in enumerate(self.sites)], p)
        if name == "list_devices":
            site = parts[3]
            return self._page([self._device_json(d) for d in self.devices if d.site == site], p)
        if name == "list_commits":
            commits = self.commits.get(parts[3])
            if commits is None:
                return HttpResponse(404, {}, {"message": "repository not found"})
            got = list(commits)
            sha = p.get("sha")
            if sha:
                idx = next((i for i, c in enumerate(got) if c["sha"] == sha), None)
                got = got[idx:] if idx is not None else []
            since = p.get("since")
            if since:
                t0 = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
                got = [c for c in got if datetime.fromisoformat(c["commit"]["author"]["date"].replace("Z", "+00:00")) > t0]
            return self._page(got, p)
        if name == "list_job_runs":
            runs = [r for r in self.runs if str(r.project_id) == str(p.get("projectId"))]
            statuses = p.get("status")
            if statuses:
                wanted = {statuses} if isinstance(statuses, str) else set(statuses)
                runs = [r for r in runs if r.status in wanted]
            runs.sort(key=lambda r: r.ended_at, reverse=(p.get("orderByDirection") == "desc"))
            return self._page([self._run_json(r) for r in runs], p)
        if name == "job_run_files":
            run = next((r for r in self.runs if str(r.id) == parts[5]), None)
            if run is None or not run.files:
                return HttpResponse(404, {}, {"message": "job run has no output"})
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for fn, data in run.files.items():
                    zf.writestr(fn if p.get("convert") == "true" else fn + ".raw", data)
            return HttpResponse(200, {"Content-Type": "application/zip"}, buf.getvalue())
        return HttpResponse(404, {}, {"message": "not found"})  # pragma: no cover

    @staticmethod
    def _page(items: list[dict[str, Any]], params: Any) -> HttpResponse:
        page = max(1, int(params.get("page") or 1))
        limit = max(1, min(50, int(params.get("limit") or 30)))
        chunk = items[(page - 1) * limit: page * limit]
        return HttpResponse(200, {}, json.loads(json.dumps({"data": chunk, "total_count": len(items)})))

    def _device_json(self, d: _Device) -> dict[str, Any]:
        return {"id": d.id, "name": d.name, "name_in_project": d.name.replace(" ", "_"), "type": d.type,
                "site_id": self.sites.index(d.site) + 1, "description": "", "criticality": "high",
                "project": {"id": d.project_id, "name": f"{d.name} project", "repo_id": d.repo_id,
                            "type": "rockwell_logix_designer", "branch_name": "main"}}

    @staticmethod
    def _run_json(r: _Run) -> dict[str, Any]:
        return {"id": r.id, "status": r.status, "auto_commit_sha": r.sha, "default_branch_sha": r.sha,
                "ended_at": r.ended_at, "created_at": r.ended_at - 60, "started_at": r.ended_at - 50,
                "project": {"id": r.project_id, "repo_name": r.repo_name}}


__all__ = ["FAKE_BASE_URL", "FAKE_TOKEN", "FakeCopiaServer"]
