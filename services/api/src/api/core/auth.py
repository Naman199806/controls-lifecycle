"""Authentication and tenancy: who is calling, for which tenant, with which scopes.

Three paths, tried in order by `Authenticator.authenticate(request)`:
  1. `Authorization: Bearer <jwt>`  Supabase Auth JWT (HS256 secret or JWKS), exp/aud/iss checked,
     tenant from the `app_metadata.tenant_id` claim (never user_metadata: users can edit that).
     Brief 111: when the tenant has "SSO required" on (tenant_sso_config), the JWT must come from its
     identity provider for an address in its domain (core/sso.py); otherwise 401 `sso_required`.
     With SSO off, email sign-in works as before. API keys are not user sign-ins and are not affected.
     Brief 325: a person who signed up themselves has no claim. Their company is then one they are a member of
     (`tenant_member`): the one `X-Tenant-ID` names, or their only one (core/self_serve.py).
  2. `X-API-Key`                    on-prem collector key, looked up by SHA-256 hash in a KeyStore.
  3. dev mode                       APP_ENV=dev and no JWT secret/JWKS configured: a fixed principal.

401 (`AUTH_INVALID`) means "we don't know who you are"; 403 (`FORBIDDEN`) means "we do, and no".
Neither tokens nor keys are ever logged or put in error messages.
See docs/auth.md.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from fastapi import Depends, HTTPException, Request

from ai.core import switch as ai_switch

from . import collector_keys, deprovision, self_serve
from . import sso as sso_mod
from .request_id import tenant_id_var

log = logging.getLogger("api.auth")

DEV_TENANT_ID = "dev-tenant"
DEV_USER_ID = "dev-user"
#: Every scope a route can require. Routes name exactly one (see docs/auth.md).
ROUTE_SCOPES = frozenset({
    "ingest:write", "jobs:read", "inventory:write", "ai:use", "rules:read",
    "plant:read", "plant:write", "review:read", "review:write", "metrics:read",
    "oem:read", "oem:write",  # OEM portal users (brief 100); never granted to API keys
})
DEV_SCOPES = frozenset({"read", *ROUTE_SCOPES, "admin"})
#: What a member of a company may ask for when no claim sets their scopes (brief 325). Never `admin` (Racklore staff)
#: or `oem:*` (equipment builders). Many write routes are guarded by a scope alone (tests/inventory: scope_only), so a
#: view-only person, or a role this code does not know, gets the read scopes and nothing else.
PLANT_SCOPES = frozenset(s for s in ROUTE_SCOPES if not s.startswith("oem:"))
READ_SCOPES = frozenset(s for s in PLANT_SCOPES if s.endswith(":read"))
WRITING_ROLES = frozenset({"owner", "admin", "member"})
TENANT_HEADER = "X-Tenant-ID"
LEEWAY_SECONDS = 5


@dataclass(frozen=True)
class Principal:
    kind: Literal["user", "service"]
    user_id: str | None
    tenant_id: str
    scopes: frozenset[str] = frozenset()
    # Brief 111: how a user signed in. `sso` is True when the access token came from an identity provider
    # (amr oauth/sso); `email` is the address the token asserts. Both stay default for keys and dev.
    sso: bool = False
    email: str | None = None
    # Brief 325: the company came from `tenant_member`, not from a claim in the token.
    from_membership: bool = False
    # Brief 371: the API key behind a service principal, and the lines it serves. None = every line.
    key_id: str | None = None
    line_ids: frozenset[str] | None = None

    def has_scope(self, scope: str) -> bool:
        # `admin` is a bypass for service principals (operator keys) only; a user's JWT claim of
        # `admin` grants nothing beyond what its scopes list says.
        return scope in self.scopes or (self.kind == "service" and "admin" in self.scopes)


# ---- API keys ------------------------------------------------------------------------------

@dataclass(frozen=True)
class ApiKeyRecord:
    tenant_id: str
    scopes: frozenset[str]
    name: str = ""
    # The user who created the key. Database routes act as this user (RLS needs a member);
    # None for env/legacy keys, which cannot use database routes.
    created_by: str | None = None
    key_id: str | None = None
    line_ids: frozenset[str] | None = None  # brief 371: None = every line


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@runtime_checkable
class KeyStore(Protocol):
    """Interface for the store package. `lookup` takes the raw key and returns its record or None.

    Implementations must persist only hashes (see `hash_api_key`) and should compare in constant time.
    """

    def lookup(self, api_key: str) -> ApiKeyRecord | None: ...


@dataclass
class InMemoryKeyStore:
    _records: dict[str, ApiKeyRecord] = field(default_factory=dict)

    def add(self, api_key: str, record: ApiKeyRecord) -> None:
        self._records[hash_api_key(api_key)] = record

    def add_hashed(self, key_hash: str, record: ApiKeyRecord) -> None:
        """Register a key by its SHA-256 hex digest (`hash_api_key`), as stored in API_KEYS_JSON."""
        self._records[key_hash.strip().lower()] = record

    def lookup(self, api_key: str) -> ApiKeyRecord | None:
        digest = hash_api_key(api_key)
        found = None
        for stored, rec in self._records.items():  # no early exit: constant-time per entry
            if hmac.compare_digest(stored, digest):
                found = rec
        return found


# ---- config --------------------------------------------------------------------------------

@dataclass(frozen=True)
class AuthConfig:
    app_env: str = "prod"
    jwt_secret: str | None = None
    jwks_url: str | None = None
    jwt_audience: str | None = "authenticated"
    jwt_issuer: str | None = None

    @property
    def dev_mode(self) -> bool:
        return self.app_env == "dev" and not self.jwt_secret and not self.jwks_url

    @classmethod
    def from_env(cls, env=None) -> "AuthConfig":
        e = os.environ if env is None else env
        return cls(
            app_env=e.get("APP_ENV", "prod"),
            jwt_secret=e.get("SUPABASE_JWT_SECRET") or None,
            jwks_url=e.get("SUPABASE_JWKS_URL") or None,
            jwt_audience=e.get("SUPABASE_JWT_AUD", "authenticated") or None,
            jwt_issuer=e.get("SUPABASE_JWT_ISS") or None,
        )


# ---- JWT -----------------------------------------------------------------------------------

class _Invalid(Exception):
    """Internal: carries a log-safe reason, never the token."""


def _unauthorized(reason: str) -> HTTPException:
    log.info("auth rejected", extra={"reason": reason})
    return HTTPException(401, "Invalid or missing credentials", headers={"WWW-Authenticate": "Bearer"})


def _b64d(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError):
        raise _Invalid("malformed base64")


def _decode_hs256(token: str, secret: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise _Invalid("malformed token")
    try:
        header = json.loads(_b64d(parts[0]))
        claims = json.loads(_b64d(parts[1]))
    except (ValueError, UnicodeDecodeError):
        raise _Invalid("malformed json")
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise _Invalid("malformed json")
    if header.get("alg") != "HS256":
        raise _Invalid("unsupported alg")
    expected = hmac.new(secret.encode("utf-8"), f"{parts[0]}.{parts[1]}".encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64d(parts[2])):
        raise _Invalid("bad signature")
    return claims


def _decode_jwks(token: str, url: str, audience, issuer) -> dict:
    try:
        import jwt  # PyJWT[crypto]; only needed for the JWKS path
    except ImportError as e:  # pragma: no cover
        raise _Invalid("JWKS needs PyJWT[crypto] installed") from e
    try:
        key = jwt.PyJWKClient(url).get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256", "ES256"], audience=audience, issuer=issuer,
                          leeway=LEEWAY_SECONDS, options={"require": ["exp"]})
    except jwt.PyJWTError as e:
        raise _Invalid(f"jwks verify failed: {type(e).__name__}")


def _check_claims(claims: dict, cfg: AuthConfig) -> None:
    now = time.time()
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or now > exp + LEEWAY_SECONDS:
        raise _Invalid("expired or missing exp")
    nbf = claims.get("nbf")
    if isinstance(nbf, (int, float)) and now + LEEWAY_SECONDS < nbf:
        raise _Invalid("not yet valid")
    if cfg.jwt_audience:
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        if cfg.jwt_audience not in auds:
            raise _Invalid("wrong audience")
    if cfg.jwt_issuer and claims.get("iss") != cfg.jwt_issuer:
        raise _Invalid("wrong issuer")


def _principal_from_claims(claims: dict, header: str | None = None,
                           memberships: "self_serve.Memberships | None" = None) -> Principal:
    meta = claims.get("app_metadata")
    meta = meta if isinstance(meta, dict) else {}
    tenant = meta.get("tenant_id")
    claimed = isinstance(tenant, str) and bool(tenant.strip())
    sub = claims.get("sub")
    role = None
    if not claimed:
        found = self_serve.tenant_for(sub, header, memberships) if isinstance(sub, str) and sub else None
        if found is None:
            raise _Invalid("missing tenant claim")
        tenant, role = found
    if not isinstance(sub, str) or not sub:
        raise _Invalid("missing sub")
    scopes = meta.get("scopes", [])
    scopes = frozenset(s for s in scopes if isinstance(s, str)) if isinstance(scopes, list) else frozenset()
    if not claimed:
        scopes |= PLANT_SCOPES if role in WRITING_ROLES else READ_SCOPES
    ident = sso_mod.identity_from_claims(claims)
    return Principal("user", sub, tenant, scopes, sso=ident.via_sso, email=ident.email, from_membership=not claimed)


def _sso_required() -> HTTPException:
    return HTTPException(401, "Your organization requires single sign-on. Sign in with your company account.",
                         headers={"WWW-Authenticate": 'Bearer error="sso_required"'})


# ---- authenticator -------------------------------------------------------------------------

class Authenticator:
    def __init__(self, config: AuthConfig | None = None, key_store: KeyStore | None = None,
                 sso_policies: "sso_mod.PolicyLookup | None" = None,
                 active_members: "deprovision.ActiveLookup | None" = None,
                 memberships: "self_serve.Memberships | None" = None):
        self.config = config or AuthConfig.from_env()
        self.key_store = key_store
        self.sso_policies = sso_policies
        self.active_members = active_members
        self.memberships = memberships

    def _enforce_membership(self, principal: Principal) -> None:
        """Brief 276: a person the identity provider deprovisioned (SCIM) or who was removed loses access within
        minutes, even while their access token is still valid. Fails closed."""
        if self.active_members is None:
            return
        try:
            ok = self.active_members(str(principal.tenant_id), str(principal.user_id))
        except Exception as e:  # noqa: BLE001 - never let someone through that we could not check
            log.warning("membership unavailable", extra={"error": type(e).__name__})
            raise HTTPException(503, "Sign-in policy is unavailable; try again shortly") from None
        if not ok:
            log.info("auth rejected", extra={"reason": "access revoked"})
            raise HTTPException(401, "Your access to this organization has ended. Ask your administrator.",
                                headers={"WWW-Authenticate": 'Bearer error="access_revoked"'})

    def _enforce_sso(self, claims: dict, principal: Principal) -> None:
        if self.sso_policies is None:
            return
        try:
            policy = self.sso_policies(principal.tenant_id)
        except Exception as e:  # noqa: BLE001 - fail closed: never let a user past a policy we could not read
            log.warning("sso policy unavailable", extra={"error": type(e).__name__})
            raise HTTPException(503, "Sign-in policy is unavailable; try again shortly") from None
        reason = sso_mod.check(sso_mod.identity_from_claims(claims), policy)
        if reason is not None:
            log.info("auth rejected", extra={"reason": reason})
            raise _sso_required()

    def authenticate(self, request: Request) -> Principal:
        cfg = self.config
        authz = request.headers.get("authorization")
        api_key = request.headers.get("x-api-key")

        if authz is not None:
            scheme, _, token = authz.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise _unauthorized("bad authorization header")
            if not (cfg.jwt_secret or cfg.jwks_url):
                if cfg.dev_mode:
                    return self._dev()
                raise _unauthorized("jwt auth not configured")
            try:
                if cfg.jwt_secret:
                    claims = _decode_hs256(token.strip(), cfg.jwt_secret)
                else:
                    claims = _decode_jwks(token.strip(), cfg.jwks_url, cfg.jwt_audience, cfg.jwt_issuer)
                _check_claims(claims, cfg)
                principal = _principal_from_claims(claims, request.headers.get(TENANT_HEADER), self.memberships)
            except _Invalid as e:
                raise _unauthorized(str(e))
            self._enforce_sso(claims, principal)
            self._enforce_membership(principal)
            return principal

        if api_key is not None:
            rec = self.key_store.lookup(api_key) if self.key_store is not None and api_key else None
            if rec is None:
                if cfg.dev_mode and self.key_store is None:
                    return self._dev()
                raise _unauthorized("unknown api key")
            return Principal("service", rec.created_by, rec.tenant_id, frozenset(rec.scopes), key_id=rec.key_id,
                             line_ids=rec.line_ids)

        if cfg.dev_mode:
            return self._dev()
        raise _unauthorized("no credentials")

    @staticmethod
    def _dev() -> Principal:
        # DEV_TENANT_ID / DEV_USER_ID let local dev act as the seeded demo tenant (scripts/seed_demo.py).
        return Principal("user", os.environ.get("DEV_USER_ID", DEV_USER_ID),
                         os.environ.get("DEV_TENANT_ID", DEV_TENANT_ID), DEV_SCOPES)

    def require(self, scope: str | None = None):
        """FastAPI dependency factory. Authenticates, checks `scope`, and sets tenant_id_var for the
        request so every log line (and downstream job/RLS call) carries the tenant."""
        authenticator = self

        async def dependency(request: Request):
            principal = authenticator.authenticate(request)
            if scope is not None and not principal.has_scope(scope):
                log.info("auth forbidden", extra={"scope": scope, "tenant_id_checked": principal.tenant_id})
                raise HTTPException(403, "Not allowed to perform this action")
            # Brief 370: a collector's key is held to the collector's routes. The app turns this on (main.py).
            if (getattr(request.app.state, "hold_collector_keys", False)
                    and collector_keys.is_collector_key(principal.kind, principal.scopes)
                    and not collector_keys.allowed(request.method, getattr(request.scope.get("route"), "path", ""),
                                                   tied=principal.line_ids is not None)):
                log.info("auth forbidden", extra={"reason": "collector key", "tenant_id_checked": principal.tenant_id})
                raise HTTPException(403, "Not allowed to perform this action")
            # Not reset on exit: each request runs in its own context, and the access-log middleware
            # reads the tenant after the response, so the value must outlive this dependency.
            tenant_id_var.set(principal.tenant_id)
            ai_switch.set_company(principal.tenant_id)  # brief 321: model clients check this company's switch
            request.state.principal = principal
            yield principal

        return dependency


def key_store_from_env(env=None) -> InMemoryKeyStore:
    """Env-backed key store: `API_KEYS_JSON` (list of {hash, tenant_id, scopes[, name]}) plus the
    legacy `INGEST_API_KEY`, accepted as a service principal with every scope for
    `DEFAULT_TENANT_ID`. The store package will supply a persistent KeyStore behind the same protocol."""
    e = os.environ if env is None else env
    store = InMemoryKeyStore()
    raw = (e.get("API_KEYS_JSON") or "").strip()
    if raw:
        try:
            items = json.loads(raw)
            for it in items:
                store.add_hashed(str(it["hash"]), ApiKeyRecord(
                    tenant_id=str(it["tenant_id"]), scopes=frozenset(it.get("scopes") or ()),
                    name=str(it.get("name") or "")))
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError("API_KEYS_JSON must be a JSON list of {hash, tenant_id, scopes}") from exc
    legacy = e.get("INGEST_API_KEY") or None
    if legacy:
        tenant = e.get("DEFAULT_TENANT_ID") or "default"
        store.add(legacy, ApiKeyRecord(tenant_id=tenant, scopes=frozenset({*ROUTE_SCOPES, "admin"}),
                                       name="legacy INGEST_API_KEY"))
    return store


class ChainKeyStore:
    """Try each store in order; first hit wins (persistent keys first, then env/legacy)."""

    def __init__(self, *stores: KeyStore):
        self.stores = stores

    def lookup(self, api_key: str) -> ApiKeyRecord | None:
        for store in self.stores:
            rec = store.lookup(api_key)
            if rec is not None:
                return rec
        return None


_persistent_keys: dict[str, KeyStore] = {}


def _persistent_key_store() -> KeyStore | None:
    """One StoreKeyStore per DATABASE_URL for the process (engine created once, not per request)."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return None
    if url not in _persistent_keys:
        from .auth_store_keys import StoreKeyStore

        _persistent_keys[url] = StoreKeyStore.from_url(url)
    return _persistent_keys[url]


def _sso_policy_lookup() -> "sso_mod.PolicyLookup | None":
    """Tenant SSO policies from the database (cached 30 s per tenant), or None without DATABASE_URL."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return None
    return sso_mod.policy_lookup_for_url(url)


def _active_members_lookup() -> "deprovision.ActiveLookup | None":
    """Membership / deprovisioning check from the database (cached 60 s), or None without DATABASE_URL."""
    url = os.environ.get("DATABASE_URL", "").strip()
    return deprovision.lookup_for_url(url) if url else None


def _memberships_lookup() -> "self_serve.Memberships | None":
    """The companies a person belongs to, from the database, or None without DATABASE_URL."""
    url = os.environ.get("DATABASE_URL", "").strip()
    return self_serve.lookup_for_url(url) if url else None


def get_authenticator() -> Authenticator:
    """Per-request authenticator (cheap: env read + cached key store and SSO policies). Tests override
    this with `app.dependency_overrides[get_authenticator]`."""
    env_keys = key_store_from_env()
    db_keys = _persistent_key_store()
    keys = ChainKeyStore(db_keys, env_keys) if db_keys is not None else env_keys
    return Authenticator(AuthConfig.from_env(), keys, sso_policies=_sso_policy_lookup(),
                         active_members=_active_members_lookup(), memberships=_memberships_lookup())


def require(scope: str | None = None, authenticator: Authenticator | None = None):
    """Route dependency: `Depends(require("ingest:write"))`. With no authenticator given, one is
    resolved per request through `get_authenticator` (so env changes and test overrides apply)."""
    if authenticator is not None:
        return authenticator.require(scope)

    async def dependency(request: Request, authn: Authenticator = Depends(get_authenticator)):
        gen = authn.require(scope)(request)
        principal = await gen.__anext__()
        try:
            yield principal
        finally:
            await gen.aclose()

    return dependency
