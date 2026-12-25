"""The connections the web knows about: id, kind and name. Never an address or a password (the cloud has neither)."""
from __future__ import annotations

from typing import Any, Optional

import httpx

MAX_PAGES = 20


def list_connections(http: httpx.Client) -> list[dict[str, Any]]:
    """Every connection of this company. Raises httpx.HTTPError or ValueError when the answer cannot be had."""
    items: list[dict[str, Any]] = []
    cursor: Optional[str] = None
    for _ in range(MAX_PAGES):
        r = http.get("/collector/connections", params={"limit": 200, **({"cursor": cursor} if cursor else {})})
        r.raise_for_status()
        doc = r.json()
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            raise ValueError("unexpected answer listing connections")
        items += [i for i in doc["items"] if isinstance(i, dict) and i.get("id")]
        cursor = doc.get("next_cursor")
        if not cursor:
            break
    return items
