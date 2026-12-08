"""Replay transport for tests and demos: serves synthetic recorded JSON, never touches the network.

Recordings are JSON files:

* MaintainX: ``{"/assets": [page, page, ...], "/workorders": [...], ...}``; page 1 answers the
  request without ``cursor``, page k answers the ``nextCursor`` of page k-1.
* Fiix: ``{"Asset": [page, ...], "WorkOrder": [...], ...}``; the objects of all pages are served
  as one list, sliced by the request's ``startObjectIndex`` and ``maxObjects``.

`fail` queues HTTP statuses to answer before the recording (for retry tests). Every request is kept
in `sent` so tests can assert it was a read.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

from .transport import HttpRequest, HttpResponse, check_read_only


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
        if request.json is not None:
            return self._fiix(request)
        return self._maintainx(request)

    def _maintainx(self, request: HttpRequest) -> HttpResponse:
        path = "/" + urlparse(request.url).path.rstrip("/").rsplit("/", 1)[-1]
        pages = self.recording.get(path)
        if pages is None:
            return HttpResponse(404, {}, {"message": f"no recording for {path}"})
        cursor = request.params.get("cursor")
        if not cursor:
            return HttpResponse(200, {}, pages[0])
        for i, page in enumerate(pages[:-1]):
            if page.get("nextCursor") == cursor:
                return HttpResponse(200, {}, pages[i + 1])
        return HttpResponse(400, {}, {"message": "unknown cursor"})

    def _fiix(self, request: HttpRequest) -> HttpResponse:
        body = request.json or {}
        pages = self.recording.get(body.get("className"))
        if pages is None:
            return HttpResponse(200, {}, {"_maCn": "FindResponse", "totalObjects": 0, "objects": []})
        objects = [o for page in pages for o in (page.get("objects") or [])]
        start = int(body.get("startObjectIndex") or 0)
        size = int(body.get("maxObjects") or len(objects) or 1)
        return HttpResponse(200, {}, {"_maCn": "FindResponse", "totalObjects": len(objects),
                                      "objects": objects[start:start + size]})


__all__ = ["RecordedTransport"]
