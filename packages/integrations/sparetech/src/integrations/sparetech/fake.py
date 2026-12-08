"""A fake SPARETECH Sync API for tests and demos: a Transport answering the documented reads from
in-memory intents, in the documented shapes. Drive the real `SparetechClient` with it. No network.

    server = FakeSparetechServer()
    server.add_intent("change", {"MANU": "Siemens", "ART_NUM": "6ES7 214-1AG40-0XB0", "LIFECYCLE": "Phase-out"},
                      material_number="40001234", plant="1000")
    client = server.client(field_map={"lifecycle": "LIFECYCLE"})
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .client import SparetechClient
from .endpoints import ENDPOINTS, INTENT_KINDS, endpoint_for
from .transport import HttpRequest, HttpResponse, api_path, check_read_only

FAKE_CLIENT_ID = "fake-client"
FAKE_CLIENT_SECRET = "fake-secret-never-logged"
FAKE_CREDENTIALS = f"{FAKE_CLIENT_ID}:{FAKE_CLIENT_SECRET}"


class FakeSparetechServer:
    def __init__(self, *, schema: Optional[list[str]] = None, start: Optional[datetime] = None):
        self.schema = schema or ["MANU", "ART_NUM", "TYP", "DESC", "ECLASS", "LIFECYCLE"]
        self.intents: dict[str, list[dict[str, Any]]] = {k: [] for k in INTENT_KINDS}
        self.sent: list[HttpRequest] = []
        self.tokens_issued = 0
        self.fail: list[int] = []
        self._clock = start or datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        self._ids = 904100
        self._basic = "Basic " + base64.b64encode(FAKE_CREDENTIALS.encode()).decode()

    def add_intent(self, kind: str, metadata: dict[str, Any], *, material_number: Optional[str] = None,
                   plant: Optional[str] = None, status: str = "Done") -> dict[str, Any]:
        self._ids += 1
        self._clock += timedelta(hours=1)
        it: dict[str, Any] = {"id": str(self._ids), "createdAt": self._clock.isoformat().replace("+00:00", "Z"),
                              "createdBy": {"email": "steward@example.com"}, "status": status, "metadata": metadata}
        if kind != "creation":
            it["materialNumber"] = material_number or str(79850000000 + self._ids)
        if kind == "change":
            it["plant"] = plant or ""
        self.intents[kind].append(it)
        return it

    def client(self, **kw: Any) -> SparetechClient:
        return SparetechClient(FAKE_CLIENT_ID, FAKE_CLIENT_SECRET, transport=self, sleep=lambda _s: None, **kw)

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        self.sent.append(request)
        if self.fail:
            return HttpResponse(self.fail.pop(0), {"Retry-After": "0"}, {"message": "synthetic failure"})
        e = endpoint_for(request.method, api_path(request.url))
        assert e is not None
        if e.name == "token":
            if request.headers.get("Authorization") != self._basic:
                return HttpResponse(401, {}, {"message": "Unauthorized"})
            self.tokens_issued += 1
            return HttpResponse(200, {}, {"access_token": f"fake-jwt-{self.tokens_issued}", "expires_in": 86400,
                                          "token_type": "Bearer"})
        if not str(request.headers.get("Authorization", "")).startswith("Bearer fake-jwt-"):
            return HttpResponse(401, {}, {"message": "Unauthorized"})
        if e.name == "schema_export":
            return HttpResponse(200, {}, list(self.schema))
        kind = next(k for k, (name, _) in INTENT_KINDS.items() if name == e.name)
        key = INTENT_KINDS[kind][1]
        p = request.params
        got = list(self.intents[kind])
        if p.get("status"):
            got = [i for i in got if i["status"] == p["status"]]
        if p.get("created.gt"):
            got = [i for i in got if i["createdAt"][:10] >= p["created.gt"]]
        limit = max(1, min(99, int(p.get("limit") or 10)))
        page = max(0, int(p.get("page") or 0))
        chunk = got[page * limit:(page + 1) * limit]
        body = {"hasMore": (page + 1) * limit < len(got), "totalCount": len(got), "limit": limit, "page": page,
                key: chunk}
        return HttpResponse(200, {}, json.loads(json.dumps(body)))


__all__ = ["ENDPOINTS", "FAKE_CLIENT_ID", "FAKE_CLIENT_SECRET", "FAKE_CREDENTIALS", "FakeSparetechServer"]
