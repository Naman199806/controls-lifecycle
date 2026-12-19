"""Public trust page support (brief 276): POST /public/trust/requests.

The /trust page shows the security summary, sub-processors and the downloadable pack to anyone. The filled-in
questionnaire (with evidence links per answer) is given to a named person at a company who asks for it here.
No login; no data about the visitor beyond what they type. Per-IP limit in memory (bounded); a hidden field
catches simple bots. Delivery: one structured log line (event ``trust request``) that the on-call mailbox rule
picks up. A persisted queue is planned (docs/security/README.md, status table).
"""
from __future__ import annotations

import logging
import re
import time
from collections import deque

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

log = logging.getLogger("api.trust")
router = APIRouter(tags=["trust"])

LIMIT, WINDOW = 5, 3600.0
_hits: dict[str, deque] = {}
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


class TrustRequestIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    company: str = Field(min_length=1, max_length=160)
    note: str = Field(default="", max_length=1000)
    website: str = Field(default="", max_length=200, description="Leave empty (bot trap)")


class TrustRequestOut(BaseModel):
    received: bool
    message: str


def _limited(key: str, now: float) -> bool:
    q = _hits.setdefault(key, deque())
    while q and q[0] <= now - WINDOW:
        q.popleft()
    if len(q) >= LIMIT:
        return True
    q.append(now)
    if len(_hits) > 10_000:
        _hits.clear()
    return False


@router.post("/public/trust/requests", response_model=TrustRequestOut, status_code=202)
def request_questionnaire(body: TrustRequestIn, request: Request) -> TrustRequestOut:
    if body.website:                                           # a person never fills the hidden field
        return TrustRequestOut(received=True, message="Thanks. We will reply within two business days.")
    if not _EMAIL.match(body.email.strip()):
        raise HTTPException(422, "Enter a work email address we can reply to")
    ip = request.client.host if request.client else "unknown"
    if _limited(ip, time.monotonic()):
        raise HTTPException(429, "Too many requests from this address; try again later")
    log.info("trust request", extra={"company": body.company.strip(), "requester": body.name.strip(),
                                     "reply_to": body.email.strip().lower(), "has_note": bool(body.note.strip())})
    return TrustRequestOut(received=True, message="Thanks. We will reply within two business days with the filled-in "
                                                  "questionnaire.")


__all__ = ["router"]
