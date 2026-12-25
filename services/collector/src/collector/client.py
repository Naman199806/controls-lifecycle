"""HTTP client for the public API (contracts/openapi.json). Outbound only; no other service imported."""
from __future__ import annotations

from pathlib import Path

import httpx

from collector import __version__, tls
from collector.errors import CollectorUploadError

# 4xx that will never succeed on retry (bad file, too large, unsupported). Everything else is retried.
PERMANENT_STATUSES = {400, 413, 415, 422}


def _unreachable(e: Exception) -> str:
    return (f"API unreachable: {type(e).__name__}. Nothing is lost: it is sent later. Check this PC's internet "
            "connection or proxy; `collector doctor` says what to fix")


class ApiClient:
    def __init__(self, api_url: str, api_key: str, *, proxy: str | None = None, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(
            base_url=api_url, proxy=proxy, timeout=timeout, transport=transport, verify=tls.context(),
            headers={"X-API-Key": api_key, "User-Agent": f"controls-lifecycle-collector/{__version__}"})

    def close(self) -> None:
        self.http.close()

    def upload(self, path: Path, sha256: str) -> str:
        """POST /jobs/ingest (multipart `file`). Idempotency-Key = sha256, so a resend is harmless."""
        try:
            with open(path, "rb") as f:  # read-only
                r = self.http.post("/jobs/ingest", files={"file": (Path(path).name, f)},
                                   headers={"Idempotency-Key": sha256})
        except httpx.HTTPError as e:
            raise CollectorUploadError(_unreachable(e), retryable=True) from e
        if r.status_code == 202:
            return r.json()["job_id"]
        raise _error_from(r)

    def job_status(self, job_id: str) -> dict:
        try:
            r = self.http.get(f"/jobs/{job_id}")
        except httpx.HTTPError as e:
            raise CollectorUploadError(_unreachable(e), retryable=True) from e
        if r.status_code == 200:
            return r.json()
        raise _error_from(r)

    def check_key(self) -> tuple[bool, str]:
        """Probe an authenticated route with a job id that cannot exist: 404 means the key was accepted."""
        try:
            r = self.http.get("/jobs/00000000-0000-0000-0000-000000000000")
        except httpx.HTTPError as e:
            return False, f"API unreachable: {type(e).__name__}"
        if r.status_code in (401, 403):
            return False, f"key rejected (HTTP {r.status_code})"
        if r.status_code in (200, 404):
            return True, "key accepted"
        return False, f"unexpected HTTP {r.status_code}"


def _error_from(r: httpx.Response) -> CollectorUploadError:
    code = None
    try:
        code = (r.json().get("error") or {}).get("code")
    except Exception:
        pass
    # 401/403 stay retryable: a bad key gets fixed by an admin, and files must not be dropped meanwhile.
    retryable = r.status_code not in PERMANENT_STATUSES
    return CollectorUploadError(f"API returned HTTP {r.status_code}" + (f" ({code})" if code else ""),
                                details={"status": r.status_code, "code": code}, retryable=retryable)
