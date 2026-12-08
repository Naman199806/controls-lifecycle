"""Read-only SPARETECH connector (brief 114): cleaned material master data (manufacturer, manufacturer part
number, description; classification and lifecycle when the organisation's export mapping carries them),
matched to our storeroom parts by normalised catalog number. Never writes to SPARETECH: no material
create/update/extend, no intent confirm/reject.

    client = SparetechClient(cid, secret, environment="production", field_map={"lifecycle": "LIFECYCLE"})
    snap = client.snapshot(since=cursor)
    matches, unmatched = match(snap.records, store_items)     # rule SPARETECH-MATCH-1; conflicts -> review
"""
from __future__ import annotations

from .client import (
    MAX_INTENTS, RetryPolicy, SparetechClient, check_environment, check_plants, fold_records, parse_time,
    split_credentials,
)
from .endpoints import API_PREFIX, DOC_URL, ENDPOINTS, HOSTS, INTENT_KINDS, PAGE_LIMIT, SPEC_TITLE, SPEC_VERSION, endpoint_for
from .errors import (
    SparetechAuthError, SparetechError, SparetechInvalidResponse, SparetechLimitError, SparetechRateLimited,
    SparetechRequestError, SparetechUnavailable, SparetechWriteRefused,
)
from .fake import FAKE_CLIENT_ID, FAKE_CLIENT_SECRET, FAKE_CREDENTIALS, FakeSparetechServer
from .matching import RULE, Match, StoreItem, match, same_manufacturer
from .models import (
    DEFAULT_FIELD_MAP, FIELDS, MaterialRecord, SparetechSnapshot, SparetechSource, check_field_map, fold,
    record_from_intent,
)
from .transport import HttpRequest, HttpResponse, Transport, UrllibTransport, check_read_only

PARTNER = "sparetech"
LABEL = "SPARETECH"

__all__ = [
    "API_PREFIX", "DEFAULT_FIELD_MAP", "DOC_URL", "ENDPOINTS", "FAKE_CLIENT_ID", "FAKE_CLIENT_SECRET",
    "FAKE_CREDENTIALS", "FIELDS", "HOSTS", "INTENT_KINDS", "LABEL", "MAX_INTENTS", "PAGE_LIMIT", "PARTNER", "RULE",
    "SPEC_TITLE", "SPEC_VERSION", "FakeSparetechServer", "HttpRequest", "HttpResponse", "Match", "MaterialRecord",
    "RetryPolicy", "SparetechAuthError", "SparetechClient", "SparetechError", "SparetechInvalidResponse",
    "SparetechLimitError", "SparetechRateLimited", "SparetechRequestError", "SparetechSnapshot", "SparetechSource",
    "SparetechUnavailable", "SparetechWriteRefused", "StoreItem", "Transport", "UrllibTransport", "check_environment",
    "check_field_map", "check_plants", "check_read_only", "endpoint_for", "fold", "fold_records", "match",
    "parse_time", "record_from_intent", "same_manufacturer", "split_credentials",
]
