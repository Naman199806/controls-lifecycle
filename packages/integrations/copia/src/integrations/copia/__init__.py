"""Read-only Copia connector (brief 114): PLC projects and their revisions from Copia, for our PLC change
tracking. Never writes to Copia: only the documented GETs in `endpoints.ENDPOINTS` can be sent.

    client = CopiaClient(token, org="acme")               # base_url defaults to https://app.copia.io
    objects = client.list_objects()                        # repositories + DeviceLink devices
    proposals = propose(objects, machines)                 # fixed name rule; a person confirms
    for rev in client.new_revisions(obj, last_seen):       # new backups (with the L5X) or commits
        ...

Tests use `FakeCopiaServer` (a transport over in-memory state) or `testing.RecordedTransport`.
"""
from __future__ import annotations

from .client import MAX_COMMITS, MAX_OBJECTS, NO_PROGRAM_REPO, CopiaClient, RetryPolicy, check_org, parse_time
from .endpoints import (
    API_PREFIX, DEFAULT_BASE_URL, DOC_URL, ENDPOINTS, OVERVIEW_URL, SPEC_URL, SPEC_VERSION, Endpoint, endpoint_for,
)
from .errors import (
    CopiaAuthError, CopiaError, CopiaInvalidResponse, CopiaLimitError, CopiaRateLimited, CopiaRequestError,
    CopiaUnavailable, CopiaWriteRefused,
)
from .fake import FAKE_BASE_URL, FAKE_TOKEN, FakeCopiaServer
from .matching import MIN_SCORE, MachineName, MatchProposal, best_for, propose, score
from .models import CopiaObject, CopiaRevision, CopiaSource, ProgramFile
from .program import MAX_PROGRAM_BYTES, extract_program
from .transport import HttpRequest, HttpResponse, Transport, UrllibTransport, check_base_url, check_read_only

PARTNER = "copia"
LABEL = "Copia"

__all__ = [
    "API_PREFIX", "DEFAULT_BASE_URL", "DOC_URL", "ENDPOINTS", "FAKE_BASE_URL", "FAKE_TOKEN", "LABEL", "MAX_COMMITS",
    "MAX_OBJECTS", "MAX_PROGRAM_BYTES", "MIN_SCORE", "NO_PROGRAM_REPO", "OVERVIEW_URL", "PARTNER", "SPEC_URL",
    "SPEC_VERSION", "CopiaAuthError", "CopiaClient", "CopiaError", "CopiaInvalidResponse", "CopiaLimitError",
    "CopiaObject", "CopiaRateLimited", "CopiaRequestError", "CopiaRevision", "CopiaSource", "CopiaUnavailable",
    "CopiaWriteRefused", "Endpoint", "FakeCopiaServer", "HttpRequest", "HttpResponse", "MachineName",
    "MatchProposal", "ProgramFile", "RetryPolicy", "Transport", "UrllibTransport", "best_for", "check_base_url",
    "check_org", "check_read_only", "endpoint_for", "extract_program", "parse_time", "propose", "score",
]
