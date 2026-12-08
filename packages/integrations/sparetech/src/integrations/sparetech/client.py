"""The real SPARETECH adapter: one token per sync, documented reads only (see endpoints.py).

    client = SparetechClient(client_id, client_secret, environment="production", field_map={...})
    attrs = client.schema_export()                 # what an admin can map fields to
    snap = client.snapshot(since="2026-12-01")     # records from creation, change and extension intents

Intents are read in every status (Ready and Done) and never confirmed or rejected: that stays with the ERP.
Records are folded per catalog number and manufacturer, the newest intent's values winning.
"""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Mapping, Optional

from .endpoints import API_PREFIX, ENDPOINTS, HOSTS, INTENT_KINDS, PAGE_LIMIT
from .errors import (
    SparetechAuthError, SparetechInvalidResponse, SparetechLimitError, SparetechRateLimited, SparetechRequestError,
    SparetechUnavailable,
)
from .models import MaterialRecord, SparetechSnapshot, check_field_map, fold, merge, record_from_intent
from .transport import HttpRequest, Transport, UrllibTransport, check_read_only

MAX_PAGES = 500                 # per intent kind per sync
MAX_INTENTS = 50_000            # per intent kind per sync
MAX_PLANTS = 50


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 4
    base_s: float = 1.0
    cap_s: float = 30.0
    max_retry_after_s: float = 120.0

    def delay(self, attempt: int, retry_after: Optional[str] = None) -> float:
        if retry_after:
            try:
                return max(0.0, min(self.max_retry_after_s, float(retry_after)))
            except ValueError:
                pass
        return min(self.cap_s, self.base_s * (2 ** attempt))


def check_environment(env: Optional[str]) -> str:
    env = (env or "production").strip().lower()
    if env not in HOSTS:
        raise SparetechRequestError("environment must be production or sandbox", details={"field": "environment",
                                                                                          "allowed": list(HOSTS)})
    return env


def split_credentials(secret: str) -> tuple[str, str]:
    """'client_id:client_secret' -> (id, secret). The client id never contains ':' in SPARETECH's samples."""
    cid, sep, csec = (secret or "").strip().partition(":")
    if not sep or not cid.strip() or not csec.strip():
        raise SparetechAuthError("SPARETECH credentials are entered as client_id:client_secret",
                                 details={"field": "api_key"})
    return cid.strip(), csec.strip()


def check_plants(plants: Any) -> list[str]:
    if plants in (None, "", []):
        return []
    if isinstance(plants, str):
        plants = [p for p in plants.replace(";", ",").split(",")]
    out = sorted({str(p).strip() for p in plants if str(p).strip()})
    if len(out) > MAX_PLANTS or any(len(p) > 40 for p in out):
        raise SparetechRequestError("list at most 50 plant codes", details={"field": "plants"})
    return out


def parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class SparetechClient:
    kind = "sparetech"

    def __init__(self, client_id: str, client_secret: str, *, environment: Optional[str] = None,
                 field_map: Optional[Mapping[str, Any]] = None, plants: Any = None,
                 transport: Optional[Transport] = None, retry: RetryPolicy = RetryPolicy(),
                 sleep: Callable[[float], None] = time.sleep, max_pages: int = MAX_PAGES,
                 max_intents: int = MAX_INTENTS):
        if not (client_id or "").strip() or not (client_secret or "").strip():
            raise SparetechAuthError("SPARETECH client id and secret are required", details={"field": "api_key"})
        self.environment = check_environment(environment)
        self.base = HOSTS[self.environment] + API_PREFIX
        self.field_map = check_field_map(field_map)
        self.plants = check_plants(plants)
        basic = base64.b64encode(f"{client_id.strip()}:{client_secret.strip()}".encode()).decode()
        self._basic = {"Authorization": f"Basic {basic}"}
        self._token: Optional[str] = None
        self._transport = transport or UrllibTransport()
        self._retry, self._sleep = retry, sleep
        self.max_pages, self.max_intents = max_pages, max_intents
        self.requests = 0

    def __repr__(self) -> str:  # never shows credentials or the token
        return f"SparetechClient(environment={self.environment!r})"

    # ---- plumbing ----------------------------------------------------------------------------

    def _send(self, req: HttpRequest) -> Any:
        check_read_only(req)
        attempt = 0
        while True:
            try:
                self.requests += 1
                resp = self._transport.send(req)
            except SparetechUnavailable:
                if attempt >= self._retry.max_retries:
                    raise
                self._sleep(self._retry.delay(attempt))
                attempt += 1
                continue
            if 200 <= resp.status < 300:
                return resp.body
            if resp.status in (401, 403):
                quota = " or the daily token quota is used up" if req.method == "POST" and resp.status == 403 else ""
                raise SparetechAuthError(f"SPARETECH refused the credentials (HTTP {resp.status}){quota}",
                                         details={"status": resp.status})
            if not (resp.status == 429 or resp.status >= 500):
                raise SparetechRequestError(f"SPARETECH refused the request (HTTP {resp.status})",
                                            details={"status": resp.status})
            if attempt >= self._retry.max_retries:
                err = SparetechRateLimited if resp.status == 429 else SparetechUnavailable
                raise err(f"SPARETECH still answers HTTP {resp.status} after {attempt} retries",
                          details={"status": resp.status, "retries": attempt})
            headers = {k.lower(): v for k, v in (resp.headers or {}).items()}
            self._sleep(self._retry.delay(attempt, headers.get("retry-after") if resp.status == 429 else None))
            attempt += 1

    def _auth(self) -> dict[str, str]:
        if self._token is None:
            body = self._send(HttpRequest("POST", self.base + ENDPOINTS["token"].path, headers=self._basic))
            tok = body.get("access_token") if isinstance(body, Mapping) else None
            if not isinstance(tok, str) or not tok:
                raise SparetechInvalidResponse("token answer has no access_token", details={"resource": "token"})
            self._token = tok
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, name: str, params: Optional[Mapping[str, str]] = None) -> Any:
        return self._send(HttpRequest("GET", self.base + ENDPOINTS[name].path, params=dict(params or {}),
                                      headers=self._auth()))

    # ---- reads -------------------------------------------------------------------------------

    def schema_export(self) -> list[str]:
        body = self._get("schema_export")
        if not isinstance(body, list) or not all(isinstance(x, str) for x in body):
            raise SparetechInvalidResponse("export schema: expected a list of attribute names",
                                           details={"resource": "schema/export"})
        return body[:2000]

    def intents(self, kind: str, since: Optional[str] = None) -> list[dict]:
        name, key = INTENT_KINDS[kind]
        out: list[dict] = []
        for page in range(self.max_pages):
            params = {"limit": str(PAGE_LIMIT), "page": str(page)}
            if since:
                params["created.gt"] = since
            if kind == "change":
                params["changes.only"] = "false"
            body = self._get(name, params)
            if not isinstance(body, Mapping):
                raise SparetechInvalidResponse(f"{kind} intents: expected a JSON object", details={"resource": name})
            items = body.get(key) or []
            if not isinstance(items, list) or not all(isinstance(x, Mapping) for x in items):
                raise SparetechInvalidResponse(f"{kind} intents: {key!r} is not a list of objects",
                                               details={"resource": name})
            out.extend(dict(x) for x in items)
            if len(out) > self.max_intents:
                raise SparetechLimitError(f"SPARETECH {kind} intents: more than one sync reads",
                                          details={"resource": name, "max": self.max_intents})
            if not body.get("hasMore") or not items:
                return out
        raise SparetechLimitError(f"SPARETECH {kind} intents: more pages than one sync reads",
                                  details={"resource": name, "max_pages": self.max_pages})

    def snapshot(self, since: Optional[str] = None) -> SparetechSnapshot:
        if since:
            try:
                since = date.fromisoformat(since[:10]).isoformat()
            except ValueError:
                since = None
        snap = SparetechSnapshot()
        found: list[tuple[datetime, int, MaterialRecord]] = []
        newest: Optional[datetime] = None
        for order, kind in enumerate(("creation", "extension", "change")):
            got = self.intents(kind, since)
            snap.intents_read[kind] = len(got)
            for it in got:
                at = parse_time(it.get("createdAt"))
                if at and (newest is None or at > newest):
                    newest = at
                if self.plants and it.get("plant") and str(it["plant"]).strip() not in self.plants:
                    continue
                rec = record_from_intent(kind, it, self.field_map, at)
                if rec is None:
                    snap.skipped += 1
                    continue
                found.append((at or datetime.min.replace(tzinfo=timezone.utc), order, rec))
        snap.records = fold_records(r for _, _, r in sorted(found, key=lambda x: (x[0], x[1])))
        snap.cursor = newest.date().isoformat() if newest else since
        snap.requests = self.requests
        return snap


def fold_records(records) -> list[MaterialRecord]:
    """Oldest first in, one record per (catalog number, manufacturer) out. A record with no manufacturer
    folds into the only record of its catalog number, when there is exactly one."""
    by_ref: dict[str, MaterialRecord] = {}
    for r in records:
        target = r.ref
        if not fold(r.manufacturer):
            same = [k for k, v in by_ref.items() if v.catalog_number == r.catalog_number]
            if len(same) == 1:
                target = same[0]
        old = by_ref.get(target)
        merged = merge(old, r) if old else r
        if old is not None and merged.ref != target:
            merged = MaterialRecord(**{**merged.__dict__, "ref": target, "manufacturer": old.manufacturer})
        by_ref[target] = merged
    return sorted(by_ref.values(), key=lambda r: r.ref)


__all__ = ["MAX_INTENTS", "MAX_PAGES", "RetryPolicy", "SparetechClient", "check_environment", "check_plants",
           "fold_records", "parse_time", "split_credentials"]
