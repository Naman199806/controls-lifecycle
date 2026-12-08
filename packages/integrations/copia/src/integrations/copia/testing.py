"""Replay transport: serves recorded JSON written from Copia's published spec. No network.

Recording files map an API path (after /public/api/v1, no query) to a list of pages: page k answers the
request with ``page=k`` (1-based; no ``page`` means 1). `files` maps a job-run files path to ZIP bytes.
`fail` queues HTTP statuses to answer first (retry tests). Every request is kept in `sent`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.parse import unquote

from .transport import HttpRequest, HttpResponse, api_path, check_read_only


class RecordedTransport:
    def __init__(self, recording: Mapping[str, Any] | str | Path, *, files: Optional[Mapping[str, bytes]] = None,
                 fail: Optional[list[int]] = None, retry_after: Optional[str] = None):
        if not isinstance(recording, Mapping):
            recording = json.loads(Path(recording).read_text(encoding="utf-8"))
        self.recording = {k: v for k, v in recording.items() if not k.startswith("_")}
        self.files = dict(files or {})
        self.fail = list(fail or [])
        self.retry_after = retry_after
        self.sent: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        self.sent.append(request)
        if self.fail:
            status = self.fail.pop(0)
            headers = {"Retry-After": self.retry_after} if (status == 429 and self.retry_after) else {}
            return HttpResponse(status, headers, {"message": "synthetic failure"})
        path = unquote(api_path(request.url))
        if request.binary:
            data = self.files.get(path)
            return HttpResponse(200, {}, data) if data is not None else HttpResponse(404, {}, {"message": "no output"})
        pages = self.recording.get(path)
        if pages is None:
            return HttpResponse(404, {}, {"message": f"no recording for {path}"})
        page = int(request.params.get("page") or 1)
        if page > len(pages):
            return HttpResponse(200, {}, {"data": [], "total_count": 0})
        return HttpResponse(200, {}, pages[page - 1])


__all__ = ["RecordedTransport"]
