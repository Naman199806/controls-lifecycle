"""Replay transport: serves recorded JSON written from SPARETECH's published Sync API docs. No network.

Recording keys are API paths (after /v1); list endpoints map to a list of pages (page k answers
``page=k-1``, SPARETECH pages start at 0). Every request is kept in `sent`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional

from .transport import HttpRequest, HttpResponse, api_path, check_read_only


class RecordedTransport:
    def __init__(self, recording: Mapping[str, Any] | str | Path, *, fail: Optional[list[int]] = None,
                 retry_after: Optional[str] = None):
        if not isinstance(recording, Mapping):
            recording = json.loads(Path(recording).read_text(encoding="utf-8"))
        self.recording = {k: v for k, v in recording.items() if not k.startswith("_")}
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
        got = self.recording.get(api_path(request.url))
        if got is None:
            return HttpResponse(404, {}, {"message": "no recording"})
        if isinstance(got, list) and got and isinstance(got[0], dict) and "hasMore" in got[0]:
            page = int(request.params.get("page") or 0)
            return HttpResponse(200, {}, got[page] if page < len(got) else {**got[-1], "hasMore": False})
        return HttpResponse(200, {}, got)


__all__ = ["RecordedTransport"]
