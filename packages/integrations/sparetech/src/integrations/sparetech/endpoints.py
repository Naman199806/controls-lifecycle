"""Every SPARETECH endpoint this connector may call, and nothing else.

Source: SPARETECH "Sync API" 0.2.0, published at https://docs.sparetech.io/v1/ (read 2026-12-08;
quoted in docs/integrations/sparetech.md). Facts used:

* Hosts: production ``https://sync.sparetech.io/v1``, sandbox ``https://sync.sandbox.sparetech.io/v1``.
* Auth: ``POST /oauth/token`` with the client id and secret as a Basic Authorization header; the answer is
  ``{"access_token", "expires_in", "token_type": "Bearer"}``. Tokens "can be requested a limited number of
  times per day" (403 when the quota is used up), so one sync asks for one token.
* Reads: ``GET /schema/export`` (the metadata attributes of the organisation's export mapping),
  ``GET /creation-intents``, ``/change-intents``, ``/extension-intents`` with ``status`` (Ready|Done),
  ``created.gt`` / ``created.lt`` (ISO dates, inclusive), ``limit`` (1-99, default 10), ``page`` (from 0);
  lists answer ``{"hasMore", "totalCount", "limit", "page", "<kind>Intents": [...]}``. Change intents take
  ``changes.only`` (default true); we pass false to read every mapped field, not only the changed ones.

Not used, deliberately: every write (``POST /material``, ``PUT /material/{reference}``,
``POST /material/{reference}/extend``, the intents' ``confirm`` and ``reject``) and the deprecated
``POST /auth``. Confirming or rejecting an intent is the customer's ERP's job; reading leaves the intent
untouched. `check_read_only` refuses anything not listed here.

Not in the docs (so not built, see Open questions in docs/integrations/sparetech.md): a GET for the
cleaned material master itself, a lifecycle / obsolescence field, a classification field, storerooms,
webhooks. Material data reaches us through the intents' ``metadata``, whose keys are the organisation's
export mapping; an admin maps them (defaults are the documented sample keys MANU, ART_NUM, DESC).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DOC_URL = "https://docs.sparetech.io/v1/"
SPEC_TITLE = "Sync API"
SPEC_VERSION = "0.2.0"
HOSTS = {"production": "https://sync.sparetech.io", "sandbox": "https://sync.sandbox.sparetech.io"}
API_PREFIX = "/v1"
PAGE_LIMIT = 99                 # docs: "Limit can range between 1 and 99"


@dataclass(frozen=True)
class Endpoint:
    name: str
    method: str
    path: str
    summary: str

    @property
    def pattern(self) -> re.Pattern[str]:
        return re.compile("^" + re.sub(r"\\{[A-Za-z]+\\}", r"[^/]+", re.escape(self.path)) + "$")


ENDPOINTS: dict[str, Endpoint] = {e.name: e for e in (
    Endpoint("token", "POST", "/oauth/token", "Retrieve an access token"),
    Endpoint("schema_export", "GET", "/schema/export", "Export Metadata Schema"),
    Endpoint("creation_intents", "GET", "/creation-intents", "List creation intents"),
    Endpoint("change_intents", "GET", "/change-intents", "List change intents"),
    Endpoint("extension_intents", "GET", "/extension-intents", "List extension intents"),
)}

#: intent kind -> (endpoint name, list key in the answer)
INTENT_KINDS = {"creation": ("creation_intents", "creationIntents"),
                "change": ("change_intents", "changeIntents"),
                "extension": ("extension_intents", "extensionIntents")}


def endpoint_for(method: str, path: str) -> Endpoint | None:
    for e in ENDPOINTS.values():
        if e.method == method and e.pattern.match(path):
            return e
    return None


__all__ = ["API_PREFIX", "DOC_URL", "ENDPOINTS", "HOSTS", "INTENT_KINDS", "PAGE_LIMIT", "SPEC_TITLE", "SPEC_VERSION",
           "Endpoint", "endpoint_for"]
